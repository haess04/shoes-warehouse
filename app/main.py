from datetime import date, datetime
import os
import re
import sys
from pathlib import Path

# Allow running both as module: `python -m app.main`
# and as file: `python app/main.py`
if __package__ is None or __package__ == "":
    sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import joinedload

from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto
from app.media import IMAGE_EXTENSIONS, THUMB_SIZES, safe_media_path, thumbnail_for
from app.validation import FormError, calendar_date, form_handler, identifier, money, read_form, text
from app.analytics import PERIOD_OPTIONS, build_sales_analytics, valid_sale_price
from app.backup import BackupError, backup_status, create_backup
from app.formatting import pln
from app.labels import (code_range, label_address, label_count, label_start, make_label, next_label_start,
                        pallet_prefix, sheets, split_code)
from app.photo_compress import has_webp_twin, photo_compression
from app.photo_upload import UploadError, save_uploads


routes = Blueprint("inventory", __name__)

PALLET_FORM = {
    "code": lambda v: identifier(v, "Kod palety"),
    "delivery_date": lambda v: calendar_date(v, "Data dostawy"),
    "purchase_gross": lambda v: money(v, "Koszt zakupu"),
    "notes": lambda v: text(v, "Notatki", 10000, False),
}
SHOE_FORM = {
    "internal_id": lambda v: identifier(v, "ID buta"),
    "name": lambda v: text(v, "Nazwa", 255),
    "description": lambda v: text(v, "Opis", 10000, False),
}
# Deleted photos leave the shoe folder, or the next synchronization would link
# them again. The folder sits in the data root, outside PALETY, so it is never served.
PHOTO_TRASH = "KOSZ_ZDJEC"
INSPECTOR_PHOTOS_PER_PAGE = 200
SALE_FORM = {
    "sale_price": lambda v: money(v, "Cena sprzedaży"),
    "sale_date": lambda v: calendar_date(v, "Data sprzedaży"),
}
LABEL_FORM = {"label_start": label_start, "label_count": label_count}
DEFAULT_LABEL_COUNT = 15


def all_terms_filters(query_text, *fields):
    """AND between whitespace-separated terms, OR between fields; literal LIKE."""
    for term in dict.fromkeys(query_text.split()):
        escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        yield or_(*(field.ilike(f"%{escaped}%", escape="!") for field in fields))


def expected_shoe_dir(pallet_code: str, shoe_internal_id: str) -> Path:
    return current_app.config["PHOTOS_ROOT"] / pallet_code / shoe_internal_id


def shoe_photo_folder(pallet: Pallet, shoe: Shoe) -> Path | None:
    """The existing folder that synchronization reads for this shoe, if any."""
    folder = expected_shoe_dir(pallet.code, shoe.internal_id)
    if folder.is_dir():
        return folder
    legacy_folder = current_app.config["DATA_ROOT"] / pallet.code / shoe.internal_id
    return legacy_folder if legacy_folder.is_dir() else None


def move_to_photo_trash(path: Path) -> Path:
    """Move a photo under KOSZ_ZDJEC, keeping its relative path; never overwrite."""
    root = current_app.config["DATA_ROOT"].resolve()
    target = root / PHOTO_TRASH / path.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    stem, suffix, counter = target.stem, target.suffix, 2
    while target.exists():
        target = target.with_name(f"{stem}-{counter}{suffix}")
        counter += 1
    os.rename(path, target)  # Same volume; fails instead of replacing an existing file.
    return target


def next_internal_id_for_pallet(pallet_code: str, internal_ids: list[str]) -> str:
    prefix = pallet_prefix(pallet_code)
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$", re.IGNORECASE)

    max_num = 0
    for item in internal_ids:
        match = pattern.match((item or "").strip())
        if match:
            max_num = max(max_num, int(match.group(1)))

    return f"{prefix}{max_num + 1:03d}"


def to_rel_path(path_obj: Path) -> str:
    return path_obj.relative_to(current_app.config["DATA_ROOT"]).as_posix()


def is_supported_image(path_obj: Path) -> bool:
    return path_obj.is_file() and path_obj.suffix.lower() in IMAGE_EXTENSIONS


def sync_shoe_photos(session, pallet: Pallet, shoe: Shoe, compression=None) -> dict:
    try:
        identifier(pallet.code, "Kod palety")
        identifier(shoe.internal_id, "ID buta")
    except ValueError as exc:
        raise FormError({"_form": str(exc)}) from exc
    folder = shoe_photo_folder(pallet, shoe)
    if folder is None:
        return {"added": 0, "removed": 0, "missing": 1}

    root = current_app.config["DATA_ROOT"].resolve()
    if not folder.resolve().is_relative_to(root) or folder.resolve() != folder:
        raise FormError({"_form": "Folder zdjęć wychodzi poza dozwolony katalog."})
    if compression is not None:
        for old_path, new_path in compression.compress_folder(folder).items():
            # Every row of this file keeps its id and order: any shoe, any older spelling.
            (session.query(ShoePhoto)
             .filter(func.lower(func.replace(ShoePhoto.file_path, "\\", "/")) == old_path.lower())
             .update({ShoePhoto.file_path: new_path}, synchronize_session="fetch"))
    disk_photos = sorted([p for p in folder.iterdir()
                          if is_supported_image(p) and p.resolve().is_relative_to(folder.resolve())
                          and not has_webp_twin(p, to_rel_path(p))],
                         key=lambda x: x.name.lower())
    disk_rel_paths = [to_rel_path(p) for p in disk_photos]

    existing = session.query(ShoePhoto).filter(ShoePhoto.shoe_id == shoe.id).all()
    existing_map = {photo.file_path: photo for photo in existing}
    disk_rel_path_set = set(disk_rel_paths)
    added = removed = 0

    for index, rel_path in enumerate(disk_rel_paths):
        if rel_path in existing_map:
            existing_map[rel_path].sort_order = index
        else:
            session.add(ShoePhoto(shoe_id=shoe.id, file_path=rel_path, sort_order=index))
            added += 1

    for old_path, photo in existing_map.items():
        if old_path not in disk_rel_path_set:
            session.delete(photo)
            removed += 1
    return {"added": added, "removed": removed, "missing": 0}


def local_today() -> date:
    return datetime.now().astimezone().date()


@routes.get("/health")
def health():
    return {"status": "ok"}


@routes.get("/media/<path:rel_path>", merge_slashes=False)
def media_file(rel_path: str):
    size = request.args.get("size")
    if size is not None and size not in THUMB_SIZES:
        abort(404)
    abs_path = safe_media_path(rel_path)
    if not abs_path or not abs_path.exists() or not abs_path.is_file():
        abort(404)
    served = (thumbnail_for(abs_path, size) if size else None) or abs_path
    response = send_file(served, conditional=True)
    # Only this browser may keep photos (never shared caches). A versioned URL
    # changes with the file, so it can be reused without asking the server;
    # an unversioned original is revalidated by ETag on every use.
    response.headers["Cache-Control"] = ("private, max-age=31536000, immutable"
                                         if request.args.get("v") else "private, no-cache")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@routes.get("/")
def home():
    shoe_q = request.args.get("shoe_q", "").strip()
    requested_period = request.args.get("period", request.form.get("period", "month"))

    with get_session() as session:
        pallets = session.query(Pallet).order_by(Pallet.id.desc()).all()

        sales_by_pallet = {
            pallet_id: {
                "total_count": total_count,
                "sold_count": sold_count,
                "sold_value": float(sold_value or 0.0),
            }
            for pallet_id, total_count, sold_count, sold_value in (
                session.query(
                    Shoe.pallet_id,
                    func.count(Shoe.id).label("total_count"),
                    func.sum(case((Shoe.status == "sold", 1), else_=0)).label("sold_count"),
                    func.sum(case((Shoe.status == "sold", Shoe.sale_price), else_=0.0)).label("sold_value"),
                )
                .group_by(Shoe.pallet_id)
                .all()
            )
        }

        pallet_returns = {}
        for pallet in pallets:
            sales = sales_by_pallet.get(pallet.id, {"total_count": 0, "sold_count": 0, "sold_value": 0.0})
            purchase_cost = float(pallet.purchase_gross or 0.0)
            sold_value = sales["sold_value"]
            return_percent = (sold_value / purchase_cost * 100.0) if purchase_cost > 0 else 0.0
            pallet_returns[pallet.id] = {
                "total_count": sales["total_count"],
                "sold_count": sales["sold_count"],
                "sold_value": sold_value,
                "return_percent": return_percent,
                "bar_percent": min(return_percent, 100.0),
            }

        all_shoes = (
            session.query(Shoe)
            .options(joinedload(Shoe.pallet))
            .order_by(Shoe.id.desc())
            .all()
        )
        sold_shoes = [shoe for shoe in all_shoes if shoe.status == "sold"]
        available_shoes = [shoe for shoe in all_shoes if shoe.status != "sold"]
        sold_prices = [price for shoe in sold_shoes if (price := valid_sale_price(shoe.sale_price)) is not None]

        total_purchase_cost = sum(float(pallet.purchase_gross or 0.0) for pallet in pallets)
        total_sales_value = float(sum(sold_prices))
        financial_surplus = total_sales_value - total_purchase_cost
        global_return_percent = (
            total_sales_value / total_purchase_cost * 100.0 if total_purchase_cost > 0 else 0.0
        )
        sold_share_percent = len(sold_shoes) / len(all_shoes) * 100.0 if all_shoes else 0.0

        inventory_summary = {
            "total_purchase_cost": total_purchase_cost,
            "total_sales_value": total_sales_value,
            "financial_surplus": financial_surplus,
            "global_return_percent": global_return_percent,
            "total_shoes": len(all_shoes),
            "sold_shoes": len(sold_shoes),
            "available_shoes": len(available_shoes),
            "sold_share_percent": sold_share_percent,
        }

        today = local_today()
        analytics = build_sales_analytics(all_shoes, requested_period, today)
        top_sold_shoes = analytics["top_shoes"]
        month_summary = analytics if analytics["period"].key == "month" else build_sales_analytics(all_shoes, "month", today)
        polish_months = (
            "styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec",
            "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień",
        )
        monthly_statistics = {
            "current": {"value": month_summary["current"]["revenue"], "count": month_summary["current"]["count"]},
            "current_label": f"{polish_months[today.month - 1]} {today.year}",
        }

        dashboard_shoe_ids = [shoe.id for shoe in top_sold_shoes]
        dashboard_photos = (
            session.query(ShoePhoto)
            .filter(ShoePhoto.shoe_id.in_(dashboard_shoe_ids))
            .order_by(ShoePhoto.sort_order.asc(), ShoePhoto.id.asc())
            .all()
            if dashboard_shoe_ids
            else []
        )
        dashboard_first_photo_by_shoe = {}
        for photo in dashboard_photos:
            dashboard_first_photo_by_shoe.setdefault(photo.shoe_id, photo)

        global_shoes = []
        first_photo_by_shoe = {}
        if shoe_q:
            global_shoes = (
                session.query(Shoe)
                .options(joinedload(Shoe.pallet))
                .join(Pallet)
                .filter(
                    *all_terms_filters(shoe_q, Shoe.internal_id, Shoe.name, Pallet.code)
                )
                .order_by(Shoe.id.desc())
                .limit(100)
                .all()
            )

            shoe_ids = [s.id for s in global_shoes]
            photos = (
                session.query(ShoePhoto)
                .filter(ShoePhoto.shoe_id.in_(shoe_ids))
                .order_by(ShoePhoto.sort_order.asc(), ShoePhoto.id.asc())
                .all()
                if shoe_ids
                else []
            )

            photos_by_shoe = {}
            for photo in photos:
                photos_by_shoe.setdefault(photo.shoe_id, []).append(photo)

            first_photo_by_shoe = {
                shoe_id: shoe_photos[0] for shoe_id, shoe_photos in photos_by_shoe.items() if shoe_photos
            }

    return render_template(
        "home.html",
        pallets=pallets,
        shoe_q=shoe_q,
        global_shoes=global_shoes,
        first_photo_by_shoe=first_photo_by_shoe,
        pallet_returns=pallet_returns,
        inventory_summary=inventory_summary,
        analytics=analytics,
        period_options=PERIOD_OPTIONS,
        top_sold_shoes=top_sold_shoes,
        dashboard_first_photo_by_shoe=dashboard_first_photo_by_shoe,
        monthly_statistics=monthly_statistics,
    )


@routes.post("/")
def home_post():
    return redirect(url_for("inventory.home"), code=303)


@routes.get("/db-inspector")
def db_inspector():
    # Photo links run into the tens of thousands: page and search them on the
    # server. Pallets and shoes stay complete for the instant in-page filter.
    photos_q = request.args.get("photos_q", "").strip()[:200]
    try:
        requested_page = int(request.args.get("photos_page", "1"))
    except ValueError:
        requested_page = 1
    with get_session() as session:
        pallets = session.query(Pallet).order_by(Pallet.id.asc()).all()
        shoes = session.query(Shoe).order_by(Shoe.id.asc()).all()
        photos_query = session.query(ShoePhoto)
        if photos_q:
            path_matches = and_(*all_terms_filters(photos_q, ShoePhoto.file_path))
            if photos_q.isascii() and photos_q.isdigit() and len(photos_q) <= 18:
                path_matches = or_(ShoePhoto.shoe_id == int(photos_q), path_matches)
            photos_query = photos_query.filter(path_matches)
        found = photos_query.count()
        pages = max(1, -(-found // INSPECTOR_PHOTOS_PER_PAGE))
        page = min(max(requested_page, 1), pages)
        photos = (photos_query.order_by(ShoePhoto.id.asc())
                  .offset((page - 1) * INSPECTOR_PHOTOS_PER_PAGE).limit(INSPECTOR_PHOTOS_PER_PAGE).all())

        stats = {
            "pallets_count": len(pallets),
            "shoes_count": len(shoes),
            "photos_count": session.query(func.count(ShoePhoto.id)).scalar(),
            "sold_shoes_count": sum(1 for s in shoes if s.status == "sold"),
            "sold_total": sum((s.sale_price or 0.0) for s in shoes if s.status == "sold"),
        }

    return render_template(
        "db_inspector.html",
        pallets=pallets,
        shoes=shoes,
        photos=photos,
        photo_page={"q": photos_q, "page": page, "pages": pages, "found": found,
                    "first": (page - 1) * INSPECTOR_PHOTOS_PER_PAGE + 1 if photos else 0,
                    "last": (page - 1) * INSPECTOR_PHOTOS_PER_PAGE + len(photos)},
        stats=stats,
        backup=backup_status(current_app),
    )


@routes.get("/pallets/<int:pallet_id>")
def pallet_detail(pallet_id: int):
    query_text = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip().lower()

    with get_session() as session:
        pallet = session.query(Pallet).filter(Pallet.id == pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        shoes_query = session.query(Shoe).filter(Shoe.pallet_id == pallet_id)
        if status_filter in {"available", "sold"}:
            shoes_query = shoes_query.filter(Shoe.status == status_filter)
        if query_text:
            shoes_query = shoes_query.filter(
                *all_terms_filters(query_text, Shoe.internal_id, Shoe.name)
            )

        shoes = shoes_query.order_by(Shoe.id.desc()).all()

        all_shoes_in_pallet = session.query(Shoe).filter(Shoe.pallet_id == pallet_id).all()
        pallet_ids = [s.internal_id for s in all_shoes_in_pallet]
        default_internal_id = next_internal_id_for_pallet(pallet.code, pallet_ids)
        # A scanned label of a shoe that is not entered yet: offer exactly that code.
        scanned = scanned_new_code(session, request.args.get("nowy", ""))
        if scanned:
            default_internal_id = scanned
        next_label = next_label_start(pallet.code, pallet_ids, pallet.labels_printed_to)
        last_label = (f"{pallet_prefix(pallet.code)}{pallet.labels_printed_to:03d}"
                      if pallet.labels_printed_to else None)
        total_shoes_count = len(all_shoes_in_pallet)
        sold_shoes_count = sum(1 for item in all_shoes_in_pallet if item.status == "sold")
        sold_value = sum((item.sale_price or 0.0) for item in all_shoes_in_pallet if item.status == "sold")
        sold_value_label = f"{pln(sold_value)} zł"

        shoe_ids = [s.id for s in shoes]
        photos = (
            session.query(ShoePhoto)
            .filter(ShoePhoto.shoe_id.in_(shoe_ids))
            .order_by(ShoePhoto.sort_order.asc(), ShoePhoto.id.asc())
            .all()
            if shoe_ids
            else []
        )

        photos_by_shoe = {}
        for photo in photos:
            photos_by_shoe.setdefault(photo.shoe_id, []).append(photo)

        first_photo_by_shoe = {
            shoe_id: shoe_photos[0] for shoe_id, shoe_photos in photos_by_shoe.items() if shoe_photos
        }

    return render_template(
        "pallet_detail.html",
        pallet=pallet,
        shoes=shoes,
        q=query_text,
        status_filter=status_filter,
        first_photo_by_shoe=first_photo_by_shoe,
        default_internal_id=default_internal_id,
        scanned=scanned,
        next_label=next_label,
        last_label=last_label,
        default_label_count=DEFAULT_LABEL_COUNT,
        total_shoes_count=total_shoes_count,
        sold_shoes_count=sold_shoes_count,
        sold_value_label=sold_value_label,
    )


def scanned_new_code(session, value: str) -> str | None:
    """A valid shoe code that no shoe uses yet, else None."""
    try:
        code = identifier(value, "ID buta")
    except ValueError:
        return None
    return None if session.query(Shoe.id).filter(Shoe.internal_id == code).first() else code


@routes.get("/k/<code>")
def scan_label(code: str):
    """Target of every QR label: a shoe, a pallet, or a shoe still to be added."""
    code = code.strip()
    with get_session() as session:
        for exact in (True, False):
            column = Shoe.internal_id if exact else func.upper(Shoe.internal_id)
            shoe = session.query(Shoe).filter(column == (code if exact else code.upper())).order_by(Shoe.id).first()
            if shoe:
                return redirect(url_for("inventory.shoe_detail", shoe_id=shoe.id))
        pallet = session.query(Pallet).filter(func.upper(Pallet.code) == code.upper()).first()
        if pallet:
            return redirect(url_for("inventory.pallet_detail", pallet_id=pallet.id))
        parts = split_code(code)
        owners = ([p for p in session.query(Pallet).all() if pallet_prefix(p.code) == parts[0].upper()]
                  if parts else [])
        if len(owners) == 1:
            flash(f"Buta {code} nie ma jeszcze w magazynie. Uzupełnij nazwę i dodaj go.", "info")
            return redirect(url_for("inventory.pallet_detail", pallet_id=owners[0].id, nowy=code,
                                    _anchor="new-shoe"))
    flash(f"Nie znaleziono buta ani palety o kodzie {code}.", "error")
    return redirect(url_for("inventory.home"))


def render_labels(labels, title: str, back: str, address: str, reachable: bool):
    return render_template("labels_print.html", labels=labels, sheets=sheets(labels), title=title, back=back,
                           address=address,
                           reachable=reachable, autoprint=not request.args.get("podglad"))


@routes.post("/pallets/<int:pallet_id>/labels")
@form_handler("pallet_detail", "Przygotowano naklejki do druku.", LABEL_FORM, "label_start")
def prepare_box_labels(pallet_id: int):
    start, count = g.validated["label_start"], g.validated["label_count"]
    codes = code_range(start, count)
    prefix, first, _ = split_code(start)
    with get_session() as session:
        pallet = session.get(Pallet, pallet_id)
        last = first + count - 1
        # Only this pallet's own numbering moves the next suggested start.
        if prefix.upper() == pallet_prefix(pallet.code) and last > (pallet.labels_printed_to or 0):
            pallet.labels_printed_to = last
            session.commit()
    g.success_message = f"Przygotowano naklejki {codes[0]}–{codes[-1]} do druku."
    return redirect(url_for("inventory.box_labels", pallet_id=pallet_id, od=start, ile=count))


@routes.get("/pallets/<int:pallet_id>/labels/print")
def box_labels(pallet_id: int):
    with get_session() as session:
        pallet = session.get(Pallet, pallet_id)
        if not pallet:
            return redirect(url_for("inventory.home"))
        pallet_code = pallet.code
    back = url_for("inventory.pallet_detail", pallet_id=pallet_id)
    try:
        codes = code_range(label_start(request.args.get("od", "")), label_count(request.args.get("ile", "")))
    except ValueError:
        return redirect(back)
    address, reachable = label_address()
    labels = [make_label(code, pallet_code, address, "box") for code in codes]
    title = codes[0] if len(codes) == 1 else f"{codes[0]}–{codes[-1]}"
    return render_labels(labels, f"Naklejki {title}", back, address, reachable)


@routes.get("/pallets/<int:pallet_id>/labels/karton")
def carton_label(pallet_id: int):
    with get_session() as session:
        pallet = session.get(Pallet, pallet_id)
        if not pallet:
            return redirect(url_for("inventory.home"))
        pallet_code = pallet.code
    address, reachable = label_address()
    labels = [make_label(pallet_code, "", address, "carton")]
    return render_labels(labels, f"Naklejka na karton {pallet_code}",
                         url_for("inventory.pallet_detail", pallet_id=pallet_id), address, reachable)


@routes.get("/shoes/<int:shoe_id>/label")
def shoe_label(shoe_id: int):
    with get_session() as session:
        shoe = session.get(Shoe, shoe_id)
        if not shoe:
            return redirect(url_for("inventory.home"))
        code, pallet_code = shoe.internal_id, shoe.pallet.code
    address, reachable = label_address()
    labels = [make_label(code, pallet_code, address, "box")]
    return render_labels(labels, f"Naklejka {code}", url_for("inventory.shoe_detail", shoe_id=shoe_id),
                         address, reachable)


@routes.get("/shoes/<int:shoe_id>")
def shoe_detail(shoe_id: int):
    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        pallet = session.query(Pallet).filter(Pallet.id == shoe.pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        photos = (
            session.query(ShoePhoto)
            .filter(ShoePhoto.shoe_id == shoe.id)
            .order_by(ShoePhoto.sort_order.asc(), ShoePhoto.id.asc())
            .all()
        )

        expected_dir = str(expected_shoe_dir(pallet.code, shoe.internal_id))

    return render_template(
        "shoe_detail.html",
        shoe=shoe,
        pallet=pallet,
        photos=photos,
        expected_dir=expected_dir,
        default_sale_date=local_today().isoformat(),
    )


@routes.post("/pallets")
@form_handler("home", "Dodano paletę.", PALLET_FORM, "code")
def create_pallet():
    code = g.validated["code"]
    delivery_date = g.validated["delivery_date"]
    purchase_gross = g.validated["purchase_gross"]
    notes = g.validated["notes"] or None

    with get_session() as session:
        if session.query(Pallet.id).filter(Pallet.code == code).first():
            raise FormError({"code": "Paleta o takim kodzie już istnieje."})
        pallet = Pallet(
            code=code,
            delivery_date=delivery_date,
            purchase_gross=purchase_gross,
            notes=notes,
        )
        session.add(pallet)
        session.commit()

    return redirect(url_for("inventory.home"))


@routes.post("/pallets/<int:pallet_id>/delete")
@form_handler("pallet_detail", "Usunięto paletę i jej rekordy z bazy. Pliki zdjęć pozostały na dysku.")
def delete_pallet(pallet_id: int):
    # Deleting a pallet cascades to every shoe and sale in it: keep a copy first.
    if current_app.config["BACKUP_ENABLED"]:
        try:
            create_backup(current_app._get_current_object(), "pre-delete")
        except BackupError as exc:
            current_app.logger.exception("Backup before pallet deletion failed")
            raise FormError({"_form": "Nie udało się wykonać kopii zapasowej przed usunięciem palety. "
                                      "Nic nie usunięto — sprawdź folder kopii w Inspektorze."}) from exc
    with get_session() as session:
        pallet = session.query(Pallet).filter(Pallet.id == pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        session.delete(pallet)
        session.commit()

    return redirect(url_for("inventory.home"))


@routes.post("/pallets/<int:pallet_id>/price")
@form_handler("pallet_detail", "Zapisano koszt zakupu.", {"purchase_gross": PALLET_FORM["purchase_gross"]})
def update_pallet_price(pallet_id: int):
    price = g.validated["purchase_gross"]

    with get_session() as session:
        pallet = session.query(Pallet).filter(Pallet.id == pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        pallet.purchase_gross = price
        session.commit()

    return redirect(url_for("inventory.pallet_detail", pallet_id=pallet_id))


@routes.post("/pallets/<int:pallet_id>/notes")
@form_handler("pallet_detail", "Zapisano notatki.", {"notes": PALLET_FORM["notes"]})
def update_pallet_notes(pallet_id: int):
    notes = g.validated["notes"] or None

    with get_session() as session:
        pallet = session.query(Pallet).filter(Pallet.id == pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        pallet.notes = notes
        session.commit()

    return redirect(url_for("inventory.pallet_detail", pallet_id=pallet_id))


@routes.post("/pallets/<int:pallet_id>/shoes")
@form_handler("pallet_detail", "Dodano buta.", SHOE_FORM, "internal_id")
def create_shoe(pallet_id: int):
    internal_id = g.validated["internal_id"]
    name = g.validated["name"]
    description = g.validated["description"] or None

    with get_session() as session:
        exists = session.query(Shoe).filter(Shoe.internal_id == internal_id).first()
        if exists:
            raise FormError({"internal_id": "But o takim ID już istnieje. Wybierz inny identyfikator."})

        shoe = Shoe(
            pallet_id=pallet_id,
            internal_id=internal_id,
            name=name,
            description=description,
            status="available",
        )
        session.add(shoe)
        session.commit()

    return redirect(url_for("inventory.pallet_detail", pallet_id=pallet_id))


@routes.post("/shoes/<int:shoe_id>/details")
@form_handler("shoe_detail", "Zapisano dane buta.", SHOE_FORM, "internal_id")
def update_shoe_details(shoe_id: int):
    internal_id = g.validated["internal_id"]
    name = g.validated["name"]
    description = g.validated["description"] or None

    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        duplicate = session.query(Shoe).filter(Shoe.internal_id == internal_id, Shoe.id != shoe_id).first()
        if duplicate:
            raise FormError({"internal_id": "But o takim ID już istnieje."})

        shoe.internal_id = internal_id
        shoe.name = name
        shoe.description = description
        session.commit()

    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


@routes.post("/pallets/<int:pallet_id>/photos/sync-all")
@form_handler("pallet_detail", "Zakończono synchronizację zdjęć.")
def sync_all_photos_in_pallet(pallet_id: int):
    with photo_compression() as compression, get_session() as session:
        pallet = session.query(Pallet).filter(Pallet.id == pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        shoes = session.query(Shoe).filter(Shoe.pallet_id == pallet_id).all()
        totals = {"added": 0, "removed": 0, "missing": 0}
        for shoe in shoes:
            stats = sync_shoe_photos(session, pallet, shoe, compression)
            for key in totals:
                totals[key] += stats[key]

        session.commit()
        report_sync(f"Synchronizacja: dodano {totals['added']}, usunięto powiązania {totals['removed']}. "
                    f"Brak folderu dla {totals['missing']} produktów. Plików nie usunięto z dysku.", compression)

    return redirect(url_for("inventory.pallet_detail", pallet_id=pallet_id))


def report_sync(message: str, compression):
    """After the commit: finish the compression and describe the whole synchronization."""
    if compression is not None:
        compression.remove_sources()
        details, category = compression.summary()
        if details:
            message = f"{message} {details}"
            g.flash_category = category
    g.success_message = message


@routes.post("/shoes/<int:shoe_id>/toggle-status")
@form_handler("shoe_detail", "Zmieniono status buta.")
def toggle_shoe_status(shoe_id: int):
    # The form names the status it wants. A repeated click or a stale tab must
    # never flip a sale back to available and erase its price and date.
    target = request.form.get("target_status", "")
    if target not in {"sold", "available"}:
        raise FormError({"_form": "Formularz jest nieaktualny. Odśwież stronę i sprawdź status produktu przed zapisem."})

    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        if shoe.status == target:
            g.flash_category = "info"
            g.success_message = ("Ten but jest już oznaczony jako sprzedany — nic nie zmieniono. Sprawdź zapisaną cenę i datę."
                                 if target == "sold" else "Ten but jest już dostępny — nic nie zmieniono.")
            return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))

        if target == "sold":
            g.form_fields = SALE_FORM
            values = read_form(SALE_FORM)
            shoe.status = "sold"
            shoe.sale_price = values["sale_price"]
            shoe.sale_date = values["sale_date"]
            g.success_message = "Oznaczono jako sprzedane."
        else:
            shoe.status = "available"
            shoe.sale_price = None
            shoe.sale_date = None
            g.success_message = "Przywrócono dostępność. Dane sprzedaży zostały usunięte."
        session.commit()

    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


@routes.post("/shoes/<int:shoe_id>/sale")
@form_handler("shoe_detail", "Zapisano dane sprzedaży.", SALE_FORM)
def update_shoe_sale_details(shoe_id: int):

    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        if shoe.status != "sold":
            raise FormError({"_form": "Najpierw oznacz buta jako sprzedanego."})

        shoe.sale_price = g.validated["sale_price"]
        shoe.sale_date = g.validated["sale_date"]
        session.commit()

    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


@routes.post("/shoes/<int:shoe_id>/delete")
@form_handler("shoe_detail", "Usunięto buta z bazy. Pliki zdjęć pozostały na dysku.")
def delete_shoe(shoe_id: int):
    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        pallet_id = shoe.pallet_id
        session.delete(shoe)
        session.commit()

    return redirect(url_for("inventory.pallet_detail", pallet_id=pallet_id))


@routes.post("/shoes/<int:shoe_id>/photos/sync")
@form_handler("shoe_detail", "Zakończono synchronizację zdjęć.")
def sync_photos_for_shoe(shoe_id: int):
    with photo_compression() as compression, get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        pallet = session.query(Pallet).filter(Pallet.id == shoe.pallet_id).first()
        if not pallet:
            return redirect(url_for("inventory.home"))

        stats = sync_shoe_photos(session, pallet, shoe, compression)
        session.commit()
        report_sync("Nie znaleziono folderu zdjęć. Nic nie zmieniono." if stats["missing"] else
                    f"Zdjęcia: dodano {stats['added']}, usunięto powiązania {stats['removed']}. "
                    "Plików nie usunięto z dysku.", compression)

    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


@routes.post("/shoes/<int:shoe_id>/photos/upload")
@form_handler("shoe_detail", "Dodano zdjęcia.")
def upload_photos(shoe_id: int):
    """Photos from the phone go to the shoe folder, then the usual synchronization links them."""
    with photo_compression() as compression, get_session() as session:
        shoe = session.get(Shoe, shoe_id)
        pallet = shoe.pallet
        try:
            identifier(pallet.code, "Kod palety")
            identifier(shoe.internal_id, "ID buta")
        except ValueError as exc:
            raise FormError({"photos": str(exc)}) from exc
        folder = shoe_photo_folder(pallet, shoe) or expected_shoe_dir(pallet.code, shoe.internal_id)
        if not folder.resolve().is_relative_to(current_app.config["DATA_ROOT"].resolve()):
            raise FormError({"photos": "Folder zdjęć wychodzi poza dozwolony katalog."})
        try:
            saved = save_uploads(request.files.getlist("photos"), folder)
        except UploadError as exc:
            raise FormError({"photos": str(exc)}) from exc
        sync_shoe_photos(session, pallet, shoe, compression)
        session.commit()
        report_sync(f"Dodano zdjęcia z telefonu: {len(saved)}.", compression)
    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id, _anchor="product-photos-title"))


@routes.post("/shoes/<int:shoe_id>/photos")
@form_handler("shoe_detail", "Dodano zdjęcie.", {"file_path": lambda v: text(v, "Ścieżka zdjęcia", 1000)})
def add_photo_path(shoe_id: int):
    file_path = g.validated["file_path"].replace("\\", "/")
    if safe_media_path(file_path) is None:
        raise FormError({"file_path": "Wskaż istniejący obraz w katalogu PALETY. Ścieżki poza magazynem są zabronione."})
    with get_session() as session:
        shoe = session.query(Shoe).filter(Shoe.id == shoe_id).first()
        if not shoe:
            return redirect(url_for("inventory.home"))

        exists = (
            session.query(ShoePhoto.id)
            .filter(ShoePhoto.shoe_id == shoe.id, ShoePhoto.file_path == file_path)
            .first()
        )
        if exists:
            raise FormError({"file_path": "To zdjęcie jest już przypisane do buta."})
        max_order = (
            session.query(ShoePhoto.sort_order)
            .filter(ShoePhoto.shoe_id == shoe.id)
            .order_by(ShoePhoto.sort_order.desc())
            .first()
        )
        next_order = (max_order[0] + 1) if max_order else 0
        session.add(ShoePhoto(shoe_id=shoe.id, file_path=file_path, sort_order=next_order))
        session.commit()

    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


@routes.post("/shoes/<int:shoe_id>/photos/<int:photo_id>/delete")
@form_handler("shoe_detail", "Usunięto zdjęcie.")
def delete_photo(shoe_id: int, photo_id: int):
    with get_session() as session:
        photo = session.get(ShoePhoto, photo_id)
        if photo.shoe_id != shoe_id:
            abort(404)
        shoe = session.get(Shoe, shoe_id)
        pallet = session.get(Pallet, shoe.pallet_id)
        path = safe_media_path(photo.file_path)
        folder = shoe_photo_folder(pallet, shoe)
        # Only a file in this shoe's own folder would come back on the next sync.
        own_file = path is not None and folder is not None and path.parent == folder.resolve()
        if own_file and session.query(ShoePhoto.id).filter(
                ShoePhoto.file_path == photo.file_path, ShoePhoto.id != photo.id).first():
            raise FormError({"_form": "To zdjęcie jest przypisane także do innego buta, więc plik musi zostać "
                                      "w folderze. Najpierw usuń je przy tamtym bucie."})
        session.delete(photo)
        session.commit()

    # Database first: if the move fails, the file stays in the folder and the
    # next synchronization simply links it again. Nothing is lost either way.
    if own_file:
        try:
            trashed = move_to_photo_trash(path)
        except OSError:
            current_app.logger.exception("Moving a deleted photo to the trash failed")
            g.flash_category = "error"
            g.success_message = ("Odpięto zdjęcie, ale nie udało się przenieść pliku do kosza. "
                                 "Plik został w folderze buta i wróci przy następnej synchronizacji.")
        else:
            g.success_message = (f"Usunięto zdjęcie. Plik przeniesiono do {to_rel_path(trashed)} — aby je przywrócić, "
                                 "przenieś go z powrotem do folderu buta i zsynchronizuj zdjęcia.")
    elif path is None:
        g.success_message = "Usunięto powiązanie z brakującym plikiem."
    else:
        g.success_message = "Odpięto zdjęcie. Plik leży poza folderem tego buta, więc został na miejscu."
    return redirect(url_for("inventory.shoe_detail", shoe_id=shoe_id))


if __name__ == "__main__":
    from app import create_app

    app = create_app()
    try:
        from waitress import serve
    except ImportError:
        print("Brak pakietu waitress (pip install -r requirements.txt) - uruchamiam serwer testowy Flaska.")
        app.run(host="0.0.0.0", port=5000, debug=False)
    else:
        print("Magazynier działa: http://localhost:5000 (Ctrl+C zatrzymuje aplikację).")
        # Several threads, so a phone, a computer and slow first-time photo
        # previews do not wait for each other.
        serve(app, host="0.0.0.0", port=5000, threads=8)

