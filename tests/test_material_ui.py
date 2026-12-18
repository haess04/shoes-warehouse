from html.parser import HTMLParser
from html import unescape
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import unittest

from app import create_app
from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto


class DetailsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.panels = {}

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "details":
            self.panels[attributes.get("id")] = "open" in attributes


class MaterialUITests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app({"TESTING": True, "DATA_ROOT": self.temp.name, "AUTH_DISABLED": True, "WTF_CSRF_ENABLED": False})
        self.addCleanup(self.app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(self.app.extensions["offline_gate"].close)
        self.client = self.app.test_client()

    def seed_product(self, sold=False):
        with self.app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_UI", delivery_date=date.today(), purchase_gross=100)
            session.add(pallet)
            session.flush()
            shoe = Shoe(pallet_id=pallet.id, internal_id="UI001", name="UI test", status="sold" if sold else "available",
                        sale_price=125 if sold else None, sale_date=date.today() if sold else None)
            session.add(shoe)
            session.commit()
            return pallet.id, shoe.id

    def panels(self, response):
        parser = DetailsParser()
        parser.feed(response.get_data(as_text=True))
        return parser.panels

    def test_new_shoe_form_is_open_but_other_pallet_editors_are_collapsed(self):
        pid, _ = self.seed_product()
        panels = self.panels(self.client.get(f"/pallets/{pid}"))
        self.assertTrue(panels["new-shoe"])
        for panel in ("pallet-notes", "pallet-cost"):
            self.assertFalse(panels[panel])

    def test_pallet_errors_open_only_matching_form(self):
        pid, _ = self.seed_product()
        cases = (("notes", {"notes": "x" * 10001}, "pallet-notes"),
                 ("price", {"purchase_gross": "bad"}, "pallet-cost"),
                 ("shoes", {"internal_id": "UI001", "name": "Duplicate"}, "new-shoe"))
        for endpoint, data, expected in cases:
            with self.subTest(endpoint=endpoint):
                response = self.client.post(f"/pallets/{pid}/{endpoint}", data=data)
                self.assertEqual(response.status_code, 422)
                panels = self.panels(response)
                self.assertTrue(panels[expected])
                self.assertTrue(panels["new-shoe"])
                for panel in ("pallet-notes", "pallet-cost"):
                    self.assertEqual(panels[panel], panel == expected)

    def test_new_shoe_form_stays_open_after_successful_additions(self):
        pid, _ = self.seed_product()
        for internal_id in ("UI002", "UI003", "UI004"):
            with self.subTest(internal_id=internal_id):
                response = self.client.post(f"/pallets/{pid}/shoes", data={"internal_id": internal_id, "name": "New pair"}, follow_redirects=True)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(self.panels(response)["new-shoe"])

    def test_product_editors_closed_and_sale_visible(self):
        _, sid = self.seed_product()
        response = self.client.get(f"/shoes/{sid}")
        panels = self.panels(response)
        for panel in ("product-edit", "photo-settings", "product-more"):
            self.assertFalse(panels[panel])
        self.assertIn("Oznacz jako sprzedane", response.get_data(as_text=True))

    def test_product_heading_includes_code_and_complete_name(self):
        _, sid = self.seed_product()
        name = 'Pull&Bear 40 czarne botki na platformie masywna podeszwa chunky — pełna długa nazwa produktu'
        with self.app.app_context(), get_session() as db:
            db.get(Shoe, sid).name = name
            db.commit()
        html = self.client.get(f'/shoes/{sid}').get_data(as_text=True)
        heading = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S).group(1)
        self.assertEqual(unescape(heading), 'UI001 - ' + name)
        self.assertIn('data-copy-target="product-copy-title"', html)
        self.assertIn('data-copy-plain', html)

    def test_product_errors_open_only_matching_form(self):
        _, sid = self.seed_product(sold=True)
        cases = (("details", {"internal_id": "UI001", "name": ""}, "product-edit"),
                 ("photos", {"file_path": "../private.jpg"}, "photo-settings"),
                 ("sale", {"sale_price": "bad", "sale_date": "2026-01-01"}, "sale-edit"))
        for endpoint, data, expected in cases:
            with self.subTest(endpoint=endpoint):
                response = self.client.post(f"/shoes/{sid}/{endpoint}", data=data)
                self.assertEqual(response.status_code, 422)
                panels = self.panels(response)
                self.assertTrue(panels[expected])
                self.assertEqual(sum(panels.values()), 1)

    def test_shared_ui_script_is_local_and_available(self):
        self.assertIn('src="/static/app-ui.js"', self.client.get("/").get_data(as_text=True))
        response = self.client.get("/static/app-ui.js")
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_confirmation_dialog_has_explicit_cancel_and_confirm(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('<dialog class="confirm-dialog"', html)
        self.assertIn('aria-describedby="confirm-description"', html)
        self.assertIn('value="cancel" autofocus', html)
        self.assertIn('value="confirm"', html)
        self.assertNotIn('window.confirm', html)

    def test_inspector_empty_states_and_read_only_notice(self):
        html = self.client.get("/db-inspector").get_data(as_text=True)
        for message in ("Tylko podgląd", "Brak zapisanych palet", "Brak zapisanych produktów", "Brak powiązań zdjęć",
                        "Kopie zapasowe bazy"):
            self.assertIn(message, html)
        self.assertNotIn('method="post"', html)

    def test_inspector_links_records_and_exposes_filter(self):
        pid, sid = self.seed_product()
        html = self.client.get("/db-inspector").get_data(as_text=True)
        self.assertIn(f'href="/pallets/{pid}"', html)
        self.assertIn(f'href="/shoes/{sid}"', html)
        self.assertIn('data-filter-table="table-shoes"', html)

    def add_photo_links(self, shoe_id, count, folder="PALETY/BOX_UI/UI001"):
        with self.app.app_context(), get_session() as session:
            session.add_all(ShoePhoto(shoe_id=shoe_id, file_path=f"{folder}/{n:04d}.jpg", sort_order=n)
                            for n in range(count))
            session.commit()

    def inspector_photo_paths(self, query=""):
        html = self.client.get("/db-inspector" + query).get_data(as_text=True)
        return html, re.findall(r'<td class="photo-path">([^<]+)</td>', html)

    def test_inspector_pages_photo_links(self):
        _, sid = self.seed_product()
        self.add_photo_links(sid, 450)
        html, paths = self.inspector_photo_paths()
        self.assertEqual(len(paths), 200)
        self.assertIn("Łącznie: 450", html)
        self.assertIn("Rekordy 1–200 z 450 · strona 1 z 3", html)
        self.assertIn('href="/db-inspector?photos_page=2#inspector-photos"', html)
        self.assertNotIn('rel="prev"', html)
        html, paths = self.inspector_photo_paths("?photos_page=3")
        self.assertEqual(len(paths), 50)
        self.assertNotIn('rel="next"', html)
        for page in ("99", "0", "abc"):
            with self.subTest(page=page):
                html, paths = self.inspector_photo_paths(f"?photos_page={page}")
                self.assertEqual(len(paths), 50 if page == "99" else 200)

    def test_inspector_searches_photo_links_on_the_server(self):
        _, sid = self.seed_product()
        self.add_photo_links(sid, 3)
        self.add_photo_links(sid, 2, folder="PALETY/BOX_UI/50%_off")
        html, paths = self.inspector_photo_paths("?photos_q=50%25_off")
        self.assertEqual(paths, ["PALETY/BOX_UI/50%_off/0000.jpg", "PALETY/BOX_UI/50%_off/0001.jpg"])
        self.assertIn('value="50%_off"', html)
        self.assertIn("z 2 pasujących", html)
        html, paths = self.inspector_photo_paths(f"?photos_q={sid}")
        self.assertEqual(len(paths), 5)
        html, paths = self.inspector_photo_paths("?photos_q=" + "9" * 40)
        self.assertEqual(paths, [])
        self.assertIn("Brak pasujących powiązań", html)
        self.assertNotIn('method="post"', html)

    def test_gallery_dialog_has_navigation_and_error_state(self):
        _, sid = self.seed_product()
        html = self.client.get(f"/shoes/{sid}").get_data(as_text=True)
        self.assertIn('<dialog class="image-lightbox"', html)
        for label in ("Poprzednie zdjęcie", "Następne zdjęcie", "Zamknij podgląd", "Spróbuj ponownie"):
            self.assertIn(label, html)

    def test_missing_page_has_safe_recovery_link(self):
        response = self.client.get("/missing-page-test")
        self.assertEqual(response.status_code, 404)
        html = response.get_data(as_text=True)
        self.assertIn("Powrót do magazynu", html)
        self.assertNotIn("Traceback", html)

    def test_new_pallet_form_closed_by_default(self):
        html = self.client.get("/").get_data(as_text=True)
        parser = DetailsParser()
        parser.feed(html)
        self.assertFalse(parser.panels["new-pallet"])
        self.assertIn('data-open-form="new-pallet"', html)

    def test_invalid_form_opens_and_preserves_values(self):
        response = self.client.post("/pallets", data={"code": "MY_BOX", "purchase_gross": "bad", "notes": "Keep me"})
        parser = DetailsParser()
        html = response.get_data(as_text=True)
        parser.feed(html)
        self.assertEqual(response.status_code, 422)
        self.assertTrue(parser.panels["new-pallet"])
        self.assertIn('value="MY_BOX"', html)
        self.assertIn("Keep me", html)

    def test_skip_link_and_local_icons(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="#main-content"', html)
        self.assertIn('aria-label="Nawigacja główna"', html)
        self.assertIn('<svg class="icon', html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("bg-glow", html)

    def test_important_text_color_pairs_have_aa_contrast(self):
        css = (Path(__file__).resolve().parent.parent / "app/static/styles.css").read_text(encoding="utf-8")
        tokens = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-f]{6});", css))

        def luminance(hex_color):
            channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
            return sum(a * b for a, b in zip(linear, (0.2126, 0.7152, 0.0722)))

        pairs = (("on-surface", "surface"), ("on-surface-variant", "surface-container-highest"),
                 ("on-primary", "primary"), ("on-primary-container", "primary-container"),
                 ("on-secondary-container", "secondary-container"), ("error", "error-container"),
                 ("success", "success-container"), ("warning", "warning-container"),
                 ("on-available", "available-container"), ("on-sold", "sold-container"))
        for foreground, background in pairs:
            with self.subTest(foreground=foreground, background=background):
                low, high = sorted((luminance(tokens[foreground]), luminance(tokens[background])))
                self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5)
