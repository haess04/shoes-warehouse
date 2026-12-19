"""QR labels: printing ranges before shoes exist, scanning, and the address in the codes."""

from contextlib import closing
from datetime import date
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import create_app
from app.database import get_session
from app.labels import code_range, label_address, next_label_start, pallet_prefix, split_code
from app.models import Pallet, Shoe


class LabelTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.make_app(self.root / "data")
        self.client = self.app.test_client()
        with self.app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_BL", delivery_date=date(2026, 12, 1), purchase_gross=100)
            session.add(pallet)
            session.flush()
            session.add_all([Shoe(pallet_id=pallet.id, internal_id=f"BL{n:03d}", name=f"But {n}", status="available")
                             for n in (1, 2, 29)])
            session.commit()
            self.pallet_id = pallet.id
            self.shoe_id = session.query(Shoe).filter(Shoe.internal_id == "BL029").one().id

    def make_app(self, root, **config):
        app = create_app({"TESTING": True, "DATA_ROOT": root, "AUTH_DISABLED": True, "WTF_CSRF_ENABLED": False,
                          **config})
        self.addCleanup(app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(app.extensions["offline_gate"].close)
        return app

    def printed_to(self):
        with self.app.app_context(), get_session() as session:
            return session.get(Pallet, self.pallet_id).labels_printed_to

    def label_urls(self, response):
        return re.findall(r'data-url="([^"]+)"', response.get_data(as_text=True))

    def test_code_helpers(self):
        self.assertEqual(split_code("BL030"), ("BL", 30, 3))
        self.assertIsNone(split_code("BOX_BL"))
        self.assertEqual(code_range("BL098", 3), ["BL098", "BL099", "BL100"])
        self.assertEqual(code_range("A9", 2), ["A9", "A10"])
        self.assertEqual(pallet_prefix("BOX_BL"), "BL")
        self.assertEqual(pallet_prefix("PALETA_A"), "A")
        # Printed labels count as used numbers, so the next print does not repeat them.
        self.assertEqual(next_label_start("BOX_BL", ["BL001", "BL029"], None), "BL030")
        self.assertEqual(next_label_start("BOX_BL", ["BL001", "BL029"], 44), "BL045")
        self.assertEqual(next_label_start("BOX_BL", ["XX900"], None), "BL001")

    def test_pallet_page_suggests_first_number_without_shoe_or_label(self):
        page = self.client.get(f"/pallets/{self.pallet_id}").get_data(as_text=True)
        self.assertIn('name="label_start" value="BL030"', page)
        self.assertIn(f'href="/pallets/{self.pallet_id}/labels/karton"', page)

    def test_printing_a_range_records_it_and_shows_one_label_per_code(self):
        response = self.client.post(f"/pallets/{self.pallet_id}/labels",
                                    data={"label_start": "BL030", "label_count": "15"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("od=BL030", response.headers["Location"])
        self.assertEqual(self.printed_to(), 44)

        sheet = self.client.get(response.headers["Location"])
        self.assertEqual(sheet.status_code, 200)
        urls = self.label_urls(sheet)
        self.assertEqual(len(urls), 15)
        self.assertTrue(urls[0].endswith("/k/BL030") and urls[-1].endswith("/k/BL044"))
        html = sheet.get_data(as_text=True)
        self.assertEqual(html.count("<svg"), 15)
        self.assertIn("size: 100mm 150mm", html)
        self.assertIn("window.print()", html)
        # Fifteen small box labels share one sheet; the sixteenth starts a new one.
        self.assertEqual(html.count('<section class="page"'), 1)
        more = self.client.get(f"/pallets/{self.pallet_id}/labels/print?od=BL030&ile=16").get_data(as_text=True)
        self.assertEqual(more.count('<section class="page"'), 2)
        self.assertIn("Arkusze: 2.", more)

        page = self.client.get(f"/pallets/{self.pallet_id}").get_data(as_text=True)
        self.assertIn('value="BL045"', page)
        self.assertIn("Ostatnia wydrukowana: BL044", page)
        self.assertIn("Przygotowano naklejki BL030–BL044 do druku.", page)

    def test_reprinting_older_numbers_or_another_prefix_keeps_the_next_start(self):
        self.client.post(f"/pallets/{self.pallet_id}/labels", data={"label_start": "BL030", "label_count": "5"})
        self.client.post(f"/pallets/{self.pallet_id}/labels", data={"label_start": "BL003", "label_count": "2"})
        self.client.post(f"/pallets/{self.pallet_id}/labels", data={"label_start": "ZZ100", "label_count": "1"})
        self.assertEqual(self.printed_to(), 34)

    def test_invalid_range_is_rejected_without_recording(self):
        for start, count in (("BL030", "0"), ("BL030", "101"), ("BL030", "²"), ("BOX", "3"), ("BL/30", "3")):
            with self.subTest(start=start, count=count):
                response = self.client.post(f"/pallets/{self.pallet_id}/labels",
                                            data={"label_start": start, "label_count": count})
                self.assertEqual(response.status_code, 422)
        self.assertIsNone(self.printed_to())
        bad = self.client.get(f"/pallets/{self.pallet_id}/labels/print?od=BL030&ile=500")
        self.assertEqual(bad.headers["Location"], f"/pallets/{self.pallet_id}")

    def test_preview_does_not_open_the_print_dialog(self):
        sheet = self.client.get(f"/pallets/{self.pallet_id}/labels/print?od=BL030&ile=1&podglad=1")
        self.assertNotIn("window.addEventListener('load'", sheet.get_data(as_text=True))

    def test_carton_and_single_shoe_labels(self):
        carton = self.client.get(f"/pallets/{self.pallet_id}/labels/karton")
        self.assertEqual([url.rsplit("/", 1)[1] for url in self.label_urls(carton)], ["BOX_BL"])
        self.assertIn('class="page label carton"', carton.get_data(as_text=True))
        single = self.client.get(f"/shoes/{self.shoe_id}/label")
        self.assertEqual([url.rsplit("/", 1)[1] for url in self.label_urls(single)], ["BL029"])
        self.assertIn("BOX_BL", single.get_data(as_text=True))
        self.assertIn(f'href="/shoes/{self.shoe_id}/label"', self.client.get(f"/shoes/{self.shoe_id}").get_data(as_text=True))
        self.assertIsNone(self.printed_to())  # reprints do not move the numbering

    def test_scanning_opens_shoe_pallet_or_new_shoe_form(self):
        self.assertEqual(self.client.get("/k/BL029").headers["Location"], f"/shoes/{self.shoe_id}")
        self.assertEqual(self.client.get("/k/bl029").headers["Location"], f"/shoes/{self.shoe_id}")
        self.assertEqual(self.client.get("/k/BOX_BL").headers["Location"], f"/pallets/{self.pallet_id}")

        response = self.client.get("/k/BL031")
        self.assertEqual(response.headers["Location"], f"/pallets/{self.pallet_id}?nowy=BL031#new-shoe")
        page = self.client.get(f"/pallets/{self.pallet_id}?nowy=BL031").get_data(as_text=True)
        self.assertIn('name="internal_id" value="BL031"', page)
        self.assertIn("Numer z zeskanowanej naklejki.", page)
        self.assertIn("Buta BL031 nie ma jeszcze w magazynie.", page)

        # A code taken in the meantime is not offered again.
        page = self.client.get(f"/pallets/{self.pallet_id}?nowy=BL029").get_data(as_text=True)
        self.assertIn('name="internal_id" value="BL030"', page)

        response = self.client.get("/k/QQ001")
        self.assertEqual(response.headers["Location"], "/")
        self.assertIn("Nie znaleziono buta ani palety o kodzie QQ001.", self.client.get("/").get_data(as_text=True))

    def test_codes_use_the_network_address_when_printing_from_this_computer(self):
        with patch("app.labels.lan_ip", return_value="192.168.1.20"):
            sheet = self.client.get(f"/shoes/{self.shoe_id}/label")
        self.assertEqual(self.label_urls(sheet), ["http://192.168.1.20:5000/k/BL029"])

        sheet = self.client.get(f"/shoes/{self.shoe_id}/label", base_url="http://10.0.0.7:5000")
        self.assertEqual(self.label_urls(sheet), ["http://10.0.0.7:5000/k/BL029"])

        with patch("app.labels.lan_ip", return_value=None):
            sheet = self.client.get(f"/shoes/{self.shoe_id}/label")
        self.assertIn("Nie udało się ustalić adresu komputera w sieci", sheet.get_data(as_text=True))

    def test_address_from_settings_file(self):
        root = self.root / "configured"
        root.mkdir()
        (root / "magazynier.ini").write_text("[labels]\naddress = http://magazyn.local:5000/\n", encoding="utf-8")
        with patch.dict(os.environ):
            os.environ.pop("MAGAZYNIER_LABEL_ADDRESS", None)
            app = self.make_app(root)
        self.assertEqual(app.config["LABEL_ADDRESS"], "http://magazyn.local:5000")
        with patch("app.labels.lan_ip", side_effect=AssertionError("configured address wins")), \
                app.test_request_context("/", base_url="http://localhost:5000"):
            self.assertEqual(label_address(), ("http://magazyn.local:5000", True))
        with self.assertRaisesRegex(ValueError, "http://"):
            self.make_app(self.root / "bad", LABEL_ADDRESS="magazyn:5000")

    def test_older_database_gains_the_printed_labels_column(self):
        root = self.root / "older"
        root.mkdir()
        with closing(sqlite3.connect(root / "inventory.db")) as conn, conn:
            conn.execute("CREATE TABLE pallets (id INTEGER PRIMARY KEY, code VARCHAR(100) NOT NULL UNIQUE, "
                         "delivery_date DATE NOT NULL, purchase_gross FLOAT NOT NULL, notes TEXT, "
                         "created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL)")
            conn.execute("INSERT INTO pallets (id, code, delivery_date, purchase_gross) VALUES (1, 'OLD', '2025-01-01', 10)")
        self.make_app(root)
        with closing(sqlite3.connect(root / "inventory.db")) as conn:
            self.assertEqual(conn.execute("SELECT code, labels_printed_to FROM pallets").fetchall(), [("OLD", None)])


if __name__ == "__main__":
    unittest.main()
