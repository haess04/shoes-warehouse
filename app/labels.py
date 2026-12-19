"""Printable QR labels for 100x150 mm thermal labels.

A shoe box label shows the shoe code with a QR code under it; a carton label
(foil-wrapped shoes, one label per carton) shows the pallet code beside its QR.
Labels are often printed before the shoes are entered, so a code does not have
to exist yet: scanning it later offers to add that shoe.
"""

import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit

import segno
from flask import current_app, request, url_for
from markupsafe import Markup

from app.backup import local_setting
from app.validation import identifier

MAX_LABELS = 100
# Box labels are small and cut by hand: 3 columns x 5 rows on one 100x150 mm sheet.
LABELS_PER_SHEET = 15


def sheets(labels: list[dict]) -> list[list[dict]]:
    """Box labels fill grid sheets; a carton label takes a whole sheet."""
    if labels and labels[0]["layout"] == "carton":
        return [[label] for label in labels]
    return [labels[i:i + LABELS_PER_SHEET] for i in range(0, len(labels), LABELS_PER_SHEET)]
CODE = re.compile(r"^(.*?)(\d+)$")


def pallet_prefix(pallet_code: str) -> str:
    """BOX_BL -> BL, PALETA_A -> A: the prefix of the pallet's shoe codes."""
    raw = (pallet_code.split("_")[-1] if "_" in pallet_code else pallet_code).strip()
    return raw.upper() if raw else "X"


def split_code(code: str):
    """'BL030' -> ('BL', 30, 3); None when the code does not end with a number."""
    match = CODE.match(code)
    if not match:
        return None
    return match.group(1), int(match.group(2)), len(match.group(2))


def code_range(start: str, count: int) -> list[str]:
    prefix, number, width = split_code(start)
    return [f"{prefix}{n:0{width}d}" for n in range(number, number + count)]


def next_label_start(pallet_code: str, internal_ids, printed_to) -> str:
    """The first number of this pallet that has neither a shoe nor a printed label."""
    prefix = pallet_prefix(pallet_code)
    highest = printed_to or 0
    for item in internal_ids:
        parts = split_code((item or "").strip())
        if parts and parts[0].upper() == prefix:
            highest = max(highest, parts[1])
    return f"{prefix}{highest + 1:03d}"


def label_start(value: str) -> str:
    value = identifier(value, "Od numeru")
    if not split_code(value):
        raise ValueError("Od numeru: kod musi kończyć się liczbą, np. BL030.")
    return value


def label_count(value: str) -> int:
    value = value.strip()
    if not re.fullmatch(r"\d{1,3}", value, re.ASCII) or not 1 <= int(value) <= MAX_LABELS:
        raise ValueError(f"Ile naklejek: podaj liczbę od 1 do {MAX_LABELS}.")
    return int(value)


def init_labels(app):
    """The address printed into QR codes: config, environment, then magazynier.ini."""
    address = (app.config.get("LABEL_ADDRESS") or os.environ.get("MAGAZYNIER_LABEL_ADDRESS")
               or local_setting(app, "labels", "address"))
    if address:
        parts = urlsplit(address.strip())
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("Adres naklejek musi zaczynać się od http:// lub https://, "
                             "np. http://192.168.1.20:5000")
        address = address.strip().rstrip("/")
    app.config["LABEL_ADDRESS"] = address or None


def lan_ip() -> str | None:
    """This computer's address in the local network, or None when offline."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # Connecting a UDP socket only picks a route: nothing is sent.
            probe.connect(("10.254.254.254", 1))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if ipaddress.ip_address(address).is_loopback else address


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def label_address() -> tuple[str, bool]:
    """(address for QR codes, whether a phone in the same network can open it)."""
    configured = current_app.config.get("LABEL_ADDRESS")
    if configured:
        return configured, True
    current = urlsplit(request.host_url)
    if not is_loopback(current.hostname or ""):
        return request.host_url.rstrip("/"), True
    # Printing from this computer at localhost: a phone needs the network address.
    found = lan_ip()
    if found:
        return f"{current.scheme}://{found}:{current.port or 5000}", True
    return request.host_url.rstrip("/"), False


def qr_svg(data: str) -> Markup:
    svg = segno.make(data, error="m", micro=False).svg_inline(
        border=0, omitsize=True, dark="#000", svgclass="qr-code")
    return Markup(svg)


def text_size(text: str, width_mm: float, largest_mm: float) -> float:
    """Font size in mm that fits a single line of bold capitals into width_mm."""
    return round(min(largest_mm, width_mm / (0.7 * max(len(text), 1))), 1)


def make_label(code: str, caption: str, address: str, layout: str) -> dict:
    url = address + url_for("inventory.scan_label", code=code)
    # Text width left by the template: a 33 mm grid cell minus margins for a box
    # label; 150 mm minus margins, the 70 mm QR code and the gap for a carton label.
    width, largest = (30, 6) if layout == "box" else (56, 18)
    return {"code": code, "caption": caption, "url": url, "qr": qr_svg(url),
            "size": text_size(code, width, largest), "layout": layout}
