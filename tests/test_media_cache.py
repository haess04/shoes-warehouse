"""Photo previews and browser cache policy, on temporary synthetic images only."""

from datetime import date
import html
import io
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from app import create_app
from app.database import get_session
from app.models import Pallet, Shoe, ShoePhoto


RELATIVE = "PALETY/BOX_A/A001/1.jpg"


class MediaCacheTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = create_app({"TESTING": True, "DATA_ROOT": Path(temp.name),
                               "AUTH_DISABLED": True, "WTF_CSRF_ENABLED": False})
        self.addCleanup(self.app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(self.app.extensions["offline_gate"].close)
        self.client = self.app.test_client()
        self.root = self.app.config["DATA_ROOT"]
        self.image(RELATIVE, (1600, 1200))
        with self.app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_A", delivery_date=date(2026, 1, 1), purchase_gross=100)
            session.add(pallet)
            session.flush()
            shoe = Shoe(pallet_id=pallet.id, internal_id="A001", name="Pier One 43")
            session.add(shoe)
            session.flush()
            session.add(ShoePhoto(shoe_id=shoe.id, file_path=RELATIVE, sort_order=0))
            session.commit()
            self.pid, self.sid = pallet.id, shoe.id

    def image(self, relative, size, **save):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.effect_noise(size, 60).convert("RGB").save(path, "JPEG", quality=92, **save)
        return path

    def get(self, url, **kwargs):
        response = self.client.get(url, **kwargs)
        self.addCleanup(response.close)  # release the file handle before cleanup on Windows
        return response

    def page_sources(self, url):
        markup = self.get(url).get_data(as_text=True)
        return [html.unescape(src) for src in re.findall(r'(?<![-\w])src="(/media/[^"]+)"', markup)], markup

    def decode(self, response):
        with Image.open(io.BytesIO(response.get_data())) as image:
            return image.format, image.size

    def test_small_preview_is_a_much_smaller_webp(self):
        response = self.get(f"/media/{RELATIVE}?size=s")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/webp")
        self.assertEqual(self.decode(response), ("WEBP", (320, 240)))
        self.assertLess(len(response.get_data()) * 5, (self.root / RELATIVE).stat().st_size)
        cached = list((self.app.config["THUMB_CACHE_ROOT"]).rglob("*.webp"))
        self.assertEqual(len(cached), 1)

    def test_medium_preview_limits_the_longer_edge(self):
        self.assertEqual(self.decode(self.get(f"/media/{RELATIVE}?size=m")), ("WEBP", (960, 720)))

    def test_small_images_are_never_enlarged(self):
        self.image("PALETY/BOX_A/A001/small.jpg", (200, 150))
        self.assertEqual(self.decode(self.get("/media/PALETY/BOX_A/A001/small.jpg?size=s"))[1], (200, 150))

    def test_camera_orientation_is_applied_to_previews(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # rotate 90 degrees for display
        self.image("PALETY/BOX_A/A001/rotated.jpg", (1600, 1200), exif=exif.tobytes())
        self.assertEqual(self.decode(self.get("/media/PALETY/BOX_A/A001/rotated.jpg?size=s"))[1], (240, 320))

    def test_unreadable_image_falls_back_to_the_original_file(self):
        broken = self.root / "PALETY/BOX_A/A001/broken.jpg"
        broken.write_bytes(b"not really an image")
        with self.assertLogs(self.app.logger, level="WARNING"):
            response = self.get("/media/PALETY/BOX_A/A001/broken.jpg?size=s")
        self.assertEqual((response.status_code, response.get_data()), (200, b"not really an image"))

    def test_unknown_preview_size_is_rejected(self):
        self.assertEqual(self.get(f"/media/{RELATIVE}?size=xl").status_code, 404)

    def test_lists_use_versioned_previews_cached_only_by_this_browser(self):
        for url in (f"/pallets/{self.pid}", "/?shoe_q=pier"):
            with self.subTest(url=url):
                sources, _ = self.page_sources(url)
                self.assertTrue(sources)
                self.assertTrue(all("size=s" in src and "v=" in src for src in sources))
                response = self.get(sources[0])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "private, max-age=31536000, immutable")

    def test_preview_url_and_cache_change_when_the_photo_is_replaced(self):
        before, _ = self.page_sources(f"/pallets/{self.pid}")
        self.get(before[0])
        path = self.image(RELATIVE, (1200, 1600))
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
        after, _ = self.page_sources(f"/pallets/{self.pid}")
        self.assertNotEqual(before[0], after[0])
        self.assertEqual(self.decode(self.get(after[0]))[1], (240, 320))
        self.assertEqual(len(list(self.app.config["THUMB_CACHE_ROOT"].rglob("*.webp"))), 2)

    def test_gallery_shows_a_preview_but_the_lightbox_opens_the_original(self):
        sources, markup = self.page_sources(f"/shoes/{self.sid}")
        self.assertIn("size=m", sources[0])
        self.assertIn(f'data-src="/media/{RELATIVE}"', markup)

    def test_unversioned_original_is_revalidated_by_etag(self):
        response = self.get(f"/media/{RELATIVE}")
        self.assertEqual(response.headers["Cache-Control"], "private, no-cache")
        again = self.get(f"/media/{RELATIVE}", headers={"If-None-Match": response.headers["ETag"]})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.headers["Cache-Control"], "private, no-cache")

    def test_media_errors_and_pages_are_never_stored(self):
        self.assertEqual(self.get("/media/PALETY/BOX_A/A001/missing.jpg?size=s&v=1").headers["Cache-Control"], "no-store")
        self.assertEqual(self.get(f"/pallets/{self.pid}").headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
