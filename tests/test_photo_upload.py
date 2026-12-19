"""Photos sent from a phone straight to the shoe card."""

from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from app import create_app
from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto


def image_bytes(fmt="JPEG", size=(1600, 1200)):
    buffer = BytesIO()
    Image.effect_noise(size, 40).convert("RGB").save(buffer, format=fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    return buffer.getvalue()


class PhotoUploadTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def make_app(self, **config):
        app = create_app({"TESTING": True, "DATA_ROOT": self.base / "data", "AUTH_DISABLED": True,
                          "WTF_CSRF_ENABLED": False, **config})
        self.addCleanup(app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(app.extensions["offline_gate"].close)
        with app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_BL", delivery_date=date.today(), purchase_gross=100)
            session.add(pallet)
            session.flush()
            shoe = Shoe(pallet_id=pallet.id, internal_id="BL030", name="Test", status="available")
            session.add(shoe)
            session.commit()
            self.shoe_id = shoe.id
        self.folder = app.config["PHOTOS_ROOT"] / "BOX_BL" / "BL030"
        return app

    def upload(self, client, *files):
        data = {"photos": [(BytesIO(content), name) for name, content in files]}
        return client.post(f"/shoes/{self.shoe_id}/photos/upload", data=data, content_type="multipart/form-data")

    def linked(self, app):
        with app.app_context(), get_session() as session:
            return [p.file_path for p in session.query(ShoePhoto).order_by(ShoePhoto.sort_order)]

    def test_photos_land_in_a_new_shoe_folder_and_are_linked(self):
        app = self.make_app()
        client = app.test_client()
        self.assertFalse(self.folder.exists())
        response = self.upload(client, ("IMG_1.jpg", image_bytes()), ("zrzut.png", image_bytes("PNG", (300, 200))))
        self.assertEqual(response.status_code, 302)
        names = sorted(p.name for p in self.folder.iterdir())
        self.assertEqual(len(names), 2)
        self.assertRegex(names[0], r"^\d{8}_\d{6}\.(jpg|png)$")
        self.assertRegex(names[1], r"^\d{8}_\d{6}(_2)?\.(jpg|png)$")
        self.assertEqual(len(self.linked(app)), 2)
        page = client.get(f"/shoes/{self.shoe_id}").get_data(as_text=True)
        self.assertIn("Dodano zdjęcia z telefonu: 2.", page)

    def test_same_second_never_replaces_an_earlier_photo(self):
        app = self.make_app()
        client = app.test_client()
        first, second = image_bytes(size=(64, 64)), image_bytes(size=(80, 80))
        self.upload(client, ("a.jpg", first), ("b.jpg", second))
        self.upload(client, ("c.jpg", first))
        files = list(self.folder.iterdir())
        self.assertEqual(len(files), 3)
        self.assertEqual(sorted(p.read_bytes() for p in files), sorted([first, second, first]))

    def test_upload_is_compressed_when_originals_folder_is_set(self):
        originals = self.base / "originals"
        app = self.make_app(PHOTO_ORIGINALS_DIR=str(originals))
        client = app.test_client()
        content = image_bytes(size=(2400, 1800))
        self.assertEqual(self.upload(client, ("IMG_1.jpg", content)).status_code, 302)
        files = list(self.folder.iterdir())
        self.assertEqual([p.suffix for p in files], [".webp"])
        self.assertLess(files[0].stat().st_size, len(content))
        kept = list((originals / "PALETY" / "BOX_BL" / "BL030").glob("*.jpg"))
        self.assertEqual([p.read_bytes() for p in kept], [content])
        self.assertTrue(self.linked(app)[0].endswith(".webp"))
        self.assertIn("Skompresowano do WebP: 1", client.get(f"/shoes/{self.shoe_id}").get_data(as_text=True))

    def test_bad_uploads_keep_nothing(self):
        app = self.make_app()
        client = app.test_client()
        cases = [
            ((("notatka.jpg", b"to nie jest zdjecie"),), "nie jest zdjęciem"),
            ((("animacja.gif", image_bytes("GIF", (40, 40))),), "ma format GIF"),
            ((("dobre.jpg", image_bytes(size=(64, 64))), ("puste.jpg", b"")), "pusty"),
            ((), "Wybierz co najmniej jedno zdjęcie"),
            (tuple((f"{n}.jpg", b"x") for n in range(31)), "najwyżej 30"),
        ]
        for files, message in cases:
            with self.subTest(message=message):
                response = self.upload(client, *files)
                self.assertEqual(response.status_code, 422)
                self.assertIn(message, response.get_data(as_text=True))
                self.assertEqual(list(self.folder.iterdir()) if self.folder.exists() else [], [])
        self.assertEqual(self.linked(app), [])

    def test_too_large_request_is_refused(self):
        app = self.make_app(MAX_CONTENT_LENGTH=1000)
        response = self.upload(app.test_client(), ("big.jpg", image_bytes(size=(200, 200))))
        self.assertEqual(response.status_code, 413)
        self.assertIn("Wyślij mniej zdjęć", response.get_data(as_text=True))

    def test_shoe_page_offers_the_upload_button(self):
        app = self.make_app()
        page = app.test_client().get(f"/shoes/{self.shoe_id}").get_data(as_text=True)
        self.assertIn(f'action="/shoes/{self.shoe_id}/photos/upload"', page)
        self.assertIn('enctype="multipart/form-data"', page)
        self.assertIn('accept="image/*" multiple', page)


if __name__ == "__main__":
    unittest.main()
