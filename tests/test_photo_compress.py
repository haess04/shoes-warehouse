from datetime import date
import hashlib
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from app import create_app, photo_compress
from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto
from app.photo_compress import LOG_NAME, photo_compression, twin_path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PhotoCompressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.originals = self.base / "originals"
        self.app = self.make_app(self.base / "data", PHOTO_ORIGINALS_DIR=str(self.originals))
        self.client = self.app.test_client()
        self.root = self.app.config["DATA_ROOT"]
        with self.app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_A", delivery_date=date.today(), purchase_gross=100)
            session.add(pallet)
            session.flush()
            shoes = [Shoe(pallet_id=pallet.id, internal_id=code, name=code) for code in ("A001", "A002")]
            session.add_all(shoes)
            session.commit()
            self.pid, self.sid, self.other = pallet.id, shoes[0].id, shoes[1].id

    def make_app(self, data_root, **config):
        app = create_app({"TESTING": True, "DATA_ROOT": data_root, "AUTH_DISABLED": True,
                          "WTF_CSRF_ENABLED": False, **config})
        self.addCleanup(app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(app.extensions["offline_gate"].close)
        return app

    def jpeg(self, relative="PALETY/BOX_A/A001/1.jpg", size=(2000, 1500)):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.effect_noise(size, 40).convert("RGB").save(path, format="JPEG", quality=95)
        return path

    def register(self, relative, shoe_id=None):
        with self.app.app_context(), get_session() as session:
            photo = ShoePhoto(shoe_id=shoe_id or self.sid, file_path=relative)
            session.add(photo)
            session.commit()
            return photo.id

    def sync(self, shoe_id=None):
        return self.client.post(f"/shoes/{shoe_id or self.sid}/photos/sync", follow_redirects=True).get_data(as_text=True)

    def rows(self, shoe_id=None):
        with self.app.app_context(), get_session() as session:
            return [(p.id, p.file_path, p.sort_order) for p in
                    session.query(ShoePhoto).filter_by(shoe_id=shoe_id or self.sid).order_by(ShoePhoto.sort_order)]

    def folder(self, shoe="A001"):
        return sorted(p.name for p in (self.root / "PALETY/BOX_A" / shoe).iterdir())

    def test_sync_replaces_new_photos_with_webp_and_keeps_verified_originals(self):
        sources = [self.jpeg("PALETY/BOX_A/A001/1.jpg"), self.jpeg("PALETY/BOX_A/A001/2.JPG")]
        hashes = [sha(p) for p in sources]
        page = self.sync()
        self.assertIn("Skompresowano do WebP: 2", page)
        self.assertIn("notice-success", page)
        expected = [twin_path(p, p.relative_to(self.root).as_posix()) for p in sources]
        self.assertEqual(self.folder(), sorted(p.name for p in expected))
        for source, digest in zip(sources, hashes):
            self.assertEqual(sha(self.originals / source.relative_to(self.root)), digest)
        self.assertEqual([path for _, path, _ in self.rows()],
                         [p.relative_to(self.root).as_posix() for p in expected])
        with Image.open(expected[0]) as image:
            self.assertEqual((image.format, max(image.size)), ("WEBP", 1600))
        log = [json.loads(line) for line in (self.originals / LOG_NAME).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([entry["sha256"] for entry in log], hashes)

    def test_linked_full_photo_keeps_its_row_and_shared_links_follow(self):
        source = self.jpeg()
        photo_id = self.register("PALETY/BOX_A/A001/1.jpg")
        shared_id = self.register("PALETY\\BOX_A\\A001\\1.jpg", self.other)
        self.sync()
        new_path = twin_path(source, "PALETY/BOX_A/A001/1.jpg").relative_to(self.root).as_posix()
        self.assertEqual(self.rows(), [(photo_id, new_path, 0)])
        self.assertEqual([(i, p) for i, p, _ in self.rows(self.other)], [(shared_id, new_path)])

    def test_without_an_originals_folder_photos_stay_as_they_are(self):
        with patch.dict(os.environ):
            os.environ.pop("MAGAZYNIER_ORIGINALS_DIR", None)
            app = self.make_app(self.base / "plain")
        self.assertIsNone(app.config["PHOTO_ORIGINALS_DIR"])
        with app.app_context(), photo_compression() as compression:
            self.assertIsNone(compression)
        self.app.config["PHOTO_ORIGINALS_DIR"] = None  # the same switch, on the seeded application
        self.jpeg()
        page = self.sync()
        self.assertNotIn("Skompresowano", page)
        self.assertEqual(self.folder(), ["1.jpg"])
        self.assertEqual([p for _, p, _ in self.rows()], ["PALETY/BOX_A/A001/1.jpg"])

    def test_unavailable_originals_folder_keeps_full_photos_linked(self):
        blocker = self.base / "not-a-folder"
        blocker.write_text("x")
        self.app.config["PHOTO_ORIGINALS_DIR"] = blocker / "originals"
        source = self.jpeg()
        page = self.sync()
        self.assertIn("Nie skompresowano nowych zdjęć", page)
        self.assertIn("notice-info", page)
        self.assertEqual(self.folder(), ["1.jpg"])
        self.assertEqual([p for _, p, _ in self.rows()], ["PALETY/BOX_A/A001/1.jpg"])
        self.assertTrue(source.exists())

    def test_unreadable_photo_is_kept_once_decided(self):
        broken = self.root / "PALETY/BOX_A/A001/1.jpg"
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b"not an image")
        with patch("app.photo_compress.encode", wraps=photo_compress.encode) as spy:
            self.assertIn("Bez kompresji, bo plik jest uszkodzony albo już mały: 1", self.sync())
            self.assertNotIn("Bez kompresji", self.sync())
        self.assertEqual(spy.call_count, 1)
        self.assertEqual([p for _, p, _ in self.rows()], ["PALETY/BOX_A/A001/1.jpg"])
        self.assertFalse((self.originals / "PALETY").exists())

    def test_interrupted_compression_is_finished_without_duplicates(self):
        source = self.jpeg()
        self.register("PALETY/BOX_A/A001/1.jpg")
        # Published and archived, but the database never switched (a crash before the commit).
        with self.app.test_request_context(), photo_compression() as compression:
            compression.compress_folder(source.parent)
        twin = twin_path(source, "PALETY/BOX_A/A001/1.jpg")
        self.assertTrue(source.exists() and twin.exists())
        # Even with compression off, the full file is never linked next to its WebP.
        self.app.config["PHOTO_ORIGINALS_DIR"] = None
        self.client.post(f"/pallets/{self.pid}/photos/sync-all")
        self.assertEqual([p for _, p, _ in self.rows()], [twin.relative_to(self.root).as_posix()])
        self.app.config["PHOTO_ORIGINALS_DIR"] = self.originals
        self.assertIn("Skompresowano do WebP: 1", self.sync())
        self.assertEqual(self.folder(), [twin.name])
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(sorted(p.name for p in (self.originals / "PALETY/BOX_A/A001").iterdir()), ["1.jpg"])

    def test_database_switch_survives_a_failed_removal(self):
        source = self.jpeg()
        photo_id = self.register("PALETY/BOX_A/A001/1.jpg")
        os.chmod(source, stat.S_IREAD)
        self.addCleanup(lambda: source.exists() and os.chmod(source, stat.S_IWRITE | stat.S_IREAD))
        with self.assertLogs(self.app.logger, "ERROR"):
            page = self.sync()
        self.assertIn("Pełnych plików nie usunięto jeszcze z folderu: 1", page)
        twin = twin_path(source, "PALETY/BOX_A/A001/1.jpg").relative_to(self.root).as_posix()
        self.assertEqual(self.rows(), [(photo_id, twin, 0)])
        os.chmod(source, stat.S_IWRITE | stat.S_IREAD)
        self.sync()
        self.assertFalse(source.exists())
        self.assertEqual(self.rows(), [(photo_id, twin, 0)])

    def test_archive_never_overwrites_another_original(self):
        source = self.jpeg()
        taken = self.originals / "PALETY/BOX_A/A001/1.jpg"
        taken.parent.mkdir(parents=True)
        taken.write_bytes(b"an older, different photo")
        digest = sha(source)
        self.sync()
        self.assertEqual(taken.read_bytes(), b"an older, different photo")
        self.assertEqual(sha(taken.with_name("1-2.jpg")), digest)

    def test_time_limit_leaves_the_rest_for_the_next_sync(self):
        self.jpeg("PALETY/BOX_A/A001/1.jpg")
        self.jpeg("PALETY/BOX_A/A001/2.jpg")
        self.app.config["PHOTO_COMPRESS_SECONDS"] = 0
        page = self.sync()
        self.assertIn("Do kompresji zostało: 2", page)
        before = self.rows()
        self.assertEqual([p for _, p, _ in before], ["PALETY/BOX_A/A001/1.jpg", "PALETY/BOX_A/A001/2.jpg"])
        self.app.config["PHOTO_COMPRESS_SECONDS"] = 45
        self.sync()
        after = self.rows()
        self.assertEqual([(i, o) for i, _, o in after], [(i, o) for i, _, o in before])
        self.assertTrue(all(p.endswith(".webp") for _, p, _ in after))

    def test_pallet_sync_compresses_every_shoe(self):
        self.jpeg("PALETY/BOX_A/A001/1.jpg")
        self.jpeg("PALETY/BOX_A/A002/1.png")
        page = self.client.post(f"/pallets/{self.pid}/photos/sync-all", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Skompresowano do WebP: 2", page)
        self.assertTrue(all(name.endswith(".webp") for name in self.folder("A001") + self.folder("A002")))

    def test_originals_folder_must_be_absolute_and_outside_the_data(self):
        for folder in (str(self.base / "data" / "originals"), "originals", str(self.base)):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                self.make_app(self.base / "data", PHOTO_ORIGINALS_DIR=folder)

    def test_settings_file_enables_compression(self):
        data = self.base / "configured"
        data.mkdir()
        (data / "magazynier.ini").write_text(f"[photos]\noriginals = {self.base / 'kopie'}\n", encoding="utf-8")
        with patch.dict(os.environ):
            os.environ.pop("MAGAZYNIER_ORIGINALS_DIR", None)
            app = self.make_app(data)
        self.assertEqual(app.config["PHOTO_ORIGINALS_DIR"], self.base / "kopie")


if __name__ == "__main__":
    unittest.main()
