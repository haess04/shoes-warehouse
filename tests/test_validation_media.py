from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError, OperationalError

from app import create_app
from app.database import get_session
from app.media import safe_media_path
from app.models import Pallet, Shoe, ShoePhoto
from app.validation import identifier, money


class ValidationMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = create_app({"TESTING": True, "DATA_ROOT": self.root / "data", "AUTH_DISABLED": True, "WTF_CSRF_ENABLED": False})
        self.addCleanup(self.app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(self.app.extensions["offline_gate"].close)
        self.client = self.app.test_client()
        with self.app.app_context(), get_session() as session:
            pallet = Pallet(code="BOX_A", delivery_date=date.today(), purchase_gross=100)
            session.add(pallet)
            session.flush()
            shoe = Shoe(pallet_id=pallet.id, internal_id="A001", name="Original")
            session.add(shoe)
            session.commit()
            self.pid, self.sid = pallet.id, shoe.id

    def pallet_data(self):
        return dict(code="BOX_B", delivery_date="2026-01-01", purchase_gross="125,50", notes="Keep notes")

    def photo(self, relative="PALETY/BOX_A/A001/1.jpg", registered=False):
        path = self.app.config["DATA_ROOT"] / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test image")
        if registered:
            with self.app.app_context(), get_session() as session:
                session.add(ShoePhoto(shoe_id=self.sid, file_path=relative))
                session.commit()
        return path

    def test_money_accepts_comma_and_dot(self):
        for value in ("12,50", "12.50", "0", " 12.50 "):
            with self.subTest(value=value):
                self.assertGreaterEqual(money(value, "Kwota"), 0)
        response = self.client.post("/pallets", data=self.pallet_data())
        self.assertEqual(response.status_code, 302)
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(Pallet).filter_by(code="BOX_B").one().purchase_gross, 125.50)

    def test_bad_money_is_rejected_by_all_money_forms(self):
        for value in ("", "-1", "nan", "NaN", "inf", "Infinity", "1e9", "12.345", "1,2,3", "10000000000", "abc"):
            for path, data in (
                ("/pallets", {**self.pallet_data(), "purchase_gross": value}),
                (f"/pallets/{self.pid}/price", {"purchase_gross": value}),
                (f"/shoes/{self.sid}/toggle-status", {"target_status": "sold", "sale_price": value, "sale_date": "2026-01-01"}),
                (f"/shoes/{self.sid}/sale", {"sale_price": value, "sale_date": "2026-01-01"}),
            ):
                with self.subTest(value=value, path=path):
                    response = self.client.post(path, data=data)
                    self.assertEqual(response.status_code, 422)
                    self.assertIn("Nie zapisano zmian", response.get_data(as_text=True))
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(Pallet).count(), 1)
            self.assertEqual(session.get(Pallet, self.pid).purchase_gross, 100)
            self.assertEqual(session.get(Shoe, self.sid).status, "available")

    def test_dates_reject_invalid_and_preserve_input(self):
        for value in ("", "2026-02-30", "2026-1-1", "0000-01-01", "2026-13-01"):
            with self.subTest(value=value):
                data = {**self.pallet_data(), "delivery_date": value}
                response = self.client.post("/pallets", data=data)
                self.assertEqual(response.status_code, 422)
                html = response.get_data(as_text=True)
                self.assertIn('value="BOX_B"', html)
                self.assertIn(f'value="{value}"', html)
                self.assertIn('value="125,50"', html)
                self.assertIn("Keep notes", html)

    def test_multiple_errors_and_missing_fields_do_not_crash(self):
        response = self.client.post("/pallets", data={})
        self.assertEqual(response.status_code, 422)
        html = response.get_data(as_text=True)
        for label in ("Kod palety", "Data dostawy", "Koszt zakupu"):
            self.assertIn(label, html)
        response = self.client.post(f"/pallets/{self.pid}/shoes", data={})
        self.assertEqual(response.status_code, 422)

    def test_duplicate_pallet_preserves_form(self):
        response = self.client.post("/pallets", data={**self.pallet_data(), "code": "BOX_A"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("takim kodzie już istnieje", response.get_data(as_text=True))
        self.assertIn("Keep notes", response.get_data(as_text=True))

    def test_duplicate_shoe_and_edit_preserve_values(self):
        response = self.client.post(f"/pallets/{self.pid}/shoes", data={
            "internal_id": "A001", "name": "Keep name", "description": "Keep description",
        })
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="Keep name"', response.get_data(as_text=True))
        response = self.client.post(f"/shoes/{self.sid}/details", data={
            "internal_id": "A002", "name": "", "description": "Keep description",
        })
        self.assertEqual(response.status_code, 422)
        html = response.get_data(as_text=True)
        self.assertIn('value="A002"', html)
        self.assertIn("Keep description", html)
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.get(Shoe, self.sid).internal_id, "A001")

    def test_text_limits(self):
        response = self.client.post(f"/pallets/{self.pid}/shoes", data={"internal_id": "A002", "name": "x" * 256})
        self.assertEqual(response.status_code, 422)
        response = self.client.post(f"/pallets/{self.pid}/notes", data={"notes": "x" * 10001})
        self.assertEqual(response.status_code, 422)

    def test_windows_identifiers(self):
        for value in ("../other", "A/B", "A\\B", "C:foo", "CON", "nul.jpg", "COM1", "LPT9", "..", "A.", "A\x00B", "A\nB"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                identifier(value, "ID")
        self.assertEqual(identifier("BOX_ŁÓDŹ-1", "Kod"), "BOX_ŁÓDŹ-1")

    def test_missing_parent_does_not_create_orphan(self):
        response = self.client.post("/pallets/99999/shoes", data={"internal_id": "X001", "name": "Test"})
        self.assertEqual(response.status_code, 404)
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(Shoe).count(), 1)

    def test_commit_conflict_rolls_back_and_shows_error(self):
        with self.assertLogs(self.app.logger, level="WARNING"), patch(
            "sqlalchemy.orm.Session.commit", side_effect=IntegrityError("test", {}, Exception("duplicate"))
        ):
            response = self.client.post(f"/shoes/{self.sid}/details", data={"internal_id": "A009", "name": "New name"})
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="New name"', response.get_data(as_text=True))
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.get(Shoe, self.sid).name, "Original")

    def test_sale_errors_do_not_erase_existing_sale(self):
        data = {"target_status": "sold", "sale_price": "123,45", "sale_date": "2026-01-01"}
        self.assertEqual(self.client.post(f"/shoes/{self.sid}/toggle-status", data=data).status_code, 302)
        response = self.client.post(f"/shoes/{self.sid}/sale", data={"sale_price": "99,00", "sale_date": "2026-02-30"})
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="99,00"', response.get_data(as_text=True))
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.get(Shoe, self.sid).sale_price, 123.45)

    def sell(self, **changes):
        data = {"target_status": "sold", "sale_price": "150,00", "sale_date": "2026-01-02", **changes}
        return self.client.post(f"/shoes/{self.sid}/toggle-status", data=data)

    def sale_state(self):
        with self.app.app_context(), get_session() as session:
            shoe = session.get(Shoe, self.sid)
            return shoe.status, shoe.sale_price, shoe.sale_date

    def test_status_forms_name_their_target(self):
        html = self.client.get(f"/shoes/{self.sid}").get_data(as_text=True)
        self.assertIn('name="target_status" value="sold"', html)
        self.sell()
        html = self.client.get(f"/shoes/{self.sid}").get_data(as_text=True)
        self.assertIn('name="target_status" value="available"', html)

    def test_repeated_sale_submission_keeps_the_first_sale(self):
        # A double click or an old tab used to flip the sale back and erase it.
        self.assertEqual(self.sell().status_code, 302)
        response = self.sell(sale_price="1,00", sale_date="2026-02-02")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sale_state(), ("sold", 150.0, date(2026, 1, 2)))
        html = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("notice-info", html)
        self.assertIn("już oznaczony jako sprzedany", html)

    def test_repeated_restore_keeps_the_shoe_available(self):
        self.sell()
        for _ in range(2):
            response = self.client.post(f"/shoes/{self.sid}/toggle-status", data={"target_status": "available"})
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sale_state(), ("available", None, None))
        self.sell(sale_price="99,00")
        self.assertEqual(self.sale_state(), ("sold", 99.0, date(2026, 1, 2)))

    def test_status_form_without_a_valid_target_changes_nothing(self):
        self.sell()
        for data in ({}, {"target_status": "toggle"}, {"sale_price": "1", "sale_date": "2026-01-01"}):
            with self.subTest(data=data):
                response = self.client.post(f"/shoes/{self.sid}/toggle-status", data=data)
                self.assertEqual(response.status_code, 422)
                self.assertIn("Formularz jest nieaktualny", response.get_data(as_text=True))
        self.assertEqual(self.sale_state(), ("sold", 150.0, date(2026, 1, 2)))

    def test_success_message_appears_once(self):
        response = self.client.post(f"/pallets/{self.pid}/notes", data={"notes": "Saved"}, follow_redirects=True)
        self.assertIn("Zapisano notatki", response.get_data(as_text=True))
        self.assertNotIn("Zapisano notatki", self.client.get(f"/pallets/{self.pid}").get_data(as_text=True))

    def test_private_files_and_traversal_are_blocked(self):
        self.photo("private.jpg")
        for path in ("inventory.db", ".session-key", "private.jpg", "../private.jpg", "PALETY/../private.jpg",
                     "PALETY/../../private.jpg", "C:/private.jpg", "//server/share/private.jpg",
                     "PALETY/x.jpg:secret", "PALETY/./x.jpg", "PALETY/%2e%2e/private.jpg"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get("/media/" + path).status_code, 404)
        with self.app.app_context():
            self.assertIsNone(safe_media_path(str(self.app.config["DATABASE_PATH"])))
            self.assertIsNone(safe_media_path("..\\private.jpg"))

    def test_regular_images_can_be_viewed_and_registered(self):
        self.photo()
        response = self.client.get("/media/PALETY/BOX_A/A001/1.jpg")
        self.assertEqual(response.status_code, 200)
        response.close()
        data = {"file_path": "PALETY\\BOX_A\\A001\\1.jpg"}
        self.assertEqual(self.client.post(f"/shoes/{self.sid}/photos", data=data).status_code, 302)
        self.assertEqual(self.client.post(f"/shoes/{self.sid}/photos", data=data).status_code, 422)

    def test_invalid_photo_path_preserved_without_write(self):
        response = self.client.post(f"/shoes/{self.sid}/photos", data={"file_path": "../private.jpg"})
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="../private.jpg"', response.get_data(as_text=True))
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(ShoePhoto).count(), 0)

    def test_only_registered_legacy_images_are_served(self):
        self.photo("BOX_A/A001/1.jpg", registered=True)
        self.photo("BOX_A/A001/2.jpg")
        response = self.client.get("/media/BOX_A/A001/1.jpg")
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertEqual(self.client.get("/media/BOX_A/A001/2.jpg").status_code, 404)

    def test_sync_reports_changes_and_missing_folder(self):
        response = self.client.post(f"/shoes/{self.sid}/photos/sync", follow_redirects=True)
        self.assertIn("Nie znaleziono folderu", response.get_data(as_text=True))
        self.photo()
        response = self.client.post(f"/shoes/{self.sid}/photos/sync", follow_redirects=True)
        self.assertIn("dodano 1", response.get_data(as_text=True))

    def test_sync_failure_rolls_back_and_keeps_old_photos(self):
        self.photo(registered=True)
        with self.assertLogs(self.app.logger, level="ERROR"), patch(
            "pathlib.Path.iterdir", side_effect=PermissionError("test error")
        ):
            response = self.client.post(f"/shoes/{self.sid}/photos/sync")
        self.assertEqual(response.status_code, 422)
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(ShoePhoto).count(), 1)

    def photo_ids(self):
        with self.app.app_context(), get_session() as session:
            return [p.id for p in session.query(ShoePhoto).order_by(ShoePhoto.id)]

    def delete_photo(self, photo_id, shoe_id=None):
        return self.client.post(f"/shoes/{shoe_id or self.sid}/photos/{photo_id}/delete", follow_redirects=True)

    def test_each_gallery_photo_has_a_confirmed_delete_form(self):
        self.photo(registered=True)
        html = self.client.get(f"/shoes/{self.sid}").get_data(as_text=True)
        form = f'action="/shoes/{self.sid}/photos/{self.photo_ids()[0]}/delete" data-confirm="'
        self.assertIn(form, html)

    def test_deleted_photo_moves_to_trash_and_does_not_return_on_sync(self):
        data = self.app.config["DATA_ROOT"]
        path = self.photo(registered=True)
        self.photo("PALETY/BOX_A/A001/2.jpg", registered=True)
        response = self.delete_photo(self.photo_ids()[0])
        self.assertIn("KOSZ_ZDJEC/PALETY/BOX_A/A001/1.jpg", response.get_data(as_text=True))
        self.assertFalse(path.exists())
        self.assertEqual((data / "KOSZ_ZDJEC/PALETY/BOX_A/A001/1.jpg").read_bytes(), b"test image")
        self.client.post(f"/shoes/{self.sid}/photos/sync")
        with self.app.app_context(), get_session() as session:
            self.assertEqual([p.file_path for p in session.query(ShoePhoto)], ["PALETY/BOX_A/A001/2.jpg"])
        # The trash is never served as a photo.
        self.assertEqual(self.client.get("/media/KOSZ_ZDJEC/PALETY/BOX_A/A001/1.jpg").status_code, 404)

    def test_trash_never_overwrites_an_earlier_deleted_photo(self):
        data = self.app.config["DATA_ROOT"]
        earlier = data / "KOSZ_ZDJEC/PALETY/BOX_A/A001/1.jpg"
        earlier.parent.mkdir(parents=True)
        earlier.write_bytes(b"earlier")
        self.photo(registered=True)
        self.delete_photo(self.photo_ids()[0])
        self.assertEqual(earlier.read_bytes(), b"earlier")
        self.assertEqual((earlier.parent / "1-2.jpg").read_bytes(), b"test image")

    def test_photo_from_another_folder_is_only_unlinked(self):
        outside = self.photo("PALETY/BOX_A/SHARED/1.jpg", registered=True)
        response = self.delete_photo(self.photo_ids()[0])
        self.assertIn("został na miejscu", response.get_data(as_text=True))
        self.assertTrue(outside.exists())
        self.assertEqual(self.photo_ids(), [])

    def test_photo_shared_with_another_shoe_stays_in_its_folder(self):
        path = self.photo(registered=True)
        with self.app.app_context(), get_session() as session:
            other = Shoe(pallet_id=self.pid, internal_id="A002", name="Other")
            session.add(other)
            session.flush()
            session.add(ShoePhoto(shoe_id=other.id, file_path="PALETY/BOX_A/A001/1.jpg"))
            session.commit()
        response = self.delete_photo(self.photo_ids()[0])
        self.assertEqual(response.status_code, 422)
        self.assertIn("przypisane także do innego buta", response.get_data(as_text=True))
        self.assertTrue(path.exists())
        self.assertEqual(len(self.photo_ids()), 2)

    def test_photo_of_another_shoe_cannot_be_deleted_through_this_shoe(self):
        self.photo(registered=True)
        with self.app.app_context(), get_session() as session:
            other = Shoe(pallet_id=self.pid, internal_id="A002", name="Other")
            session.add(other)
            session.commit()
            other_id = other.id
        self.assertEqual(self.delete_photo(self.photo_ids()[0], shoe_id=other_id).status_code, 404)
        self.assertEqual(len(self.photo_ids()), 1)

    def test_failed_move_keeps_the_file_for_the_next_sync(self):
        path = self.photo(registered=True)
        with self.assertLogs(self.app.logger, level="ERROR"), patch("app.main.os.rename", side_effect=PermissionError("in use")):
            response = self.delete_photo(self.photo_ids()[0])
        self.assertIn("wróci przy następnej synchronizacji", response.get_data(as_text=True))
        self.assertTrue(path.exists())
        self.client.post(f"/shoes/{self.sid}/photos/sync")
        self.assertEqual(len(self.photo_ids()), 1)

    def test_error_content_is_escaped(self):
        response = self.client.post(f"/pallets/{self.pid}/shoes", data={"internal_id": "", "name": '<script>alert("x")</script>'})
        html = response.get_data(as_text=True)
        self.assertNotIn('<script>alert("x")</script>', html)
        self.assertIn("&lt;script&gt;", html)

    def test_signing_key_is_stable_between_restarts(self):
        other = create_app({"TESTING": True, "DATA_ROOT": self.app.config["DATA_ROOT"]})
        self.addCleanup(other.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(other.extensions["offline_gate"].close)
        self.assertEqual(self.app.secret_key, other.secret_key)

    def test_database_failure_has_safe_error_and_rolls_back(self):
        with self.assertLogs(self.app.logger, level="ERROR"), patch(
            "sqlalchemy.orm.Session.commit", side_effect=OperationalError("private SQL", {}, Exception("locked"))
        ):
            response = self.client.post(f"/pallets/{self.pid}/notes", data={"notes": "New notes"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private SQL", response.get_data(as_text=True))
        with self.app.app_context(), get_session() as session:
            self.assertIsNone(session.get(Pallet, self.pid).notes)

    def test_resolved_path_cannot_escape_media_root(self):
        inside = self.photo()
        outside = self.root / "private.jpg"
        outside.write_bytes(b"private bytes")
        original = Path.resolve

        def resolve(path, *args, **kwargs):
            # Simulate a symlink even on Windows accounts without symlink privileges.
            return outside if path == inside else original(path, *args, **kwargs)

        with patch.object(Path, "resolve", resolve):
            self.assertEqual(self.client.get("/media/PALETY/BOX_A/A001/1.jpg").status_code, 404)

    def test_pallet_sync_rolls_back_earlier_additions_on_later_error(self):
        self.photo()
        with self.app.app_context(), get_session() as session:
            session.add(Shoe(pallet_id=self.pid, internal_id="../unsafe", name="Legacy unsafe ID"))
            session.commit()
        response = self.client.post(f"/pallets/{self.pid}/photos/sync-all")
        self.assertEqual(response.status_code, 422)
        with self.app.app_context(), get_session() as session:
            self.assertEqual(session.query(ShoePhoto).count(), 0)

    def test_notes_failure_does_not_clear_other_forms(self):
        response = self.client.post(f"/pallets/{self.pid}/notes", data={"notes": "x" * 10001})
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="100.00"', html)
        self.assertIn('value="A002"', html)

    def test_confirmation_uses_data_not_inline_javascript(self):
        with self.app.app_context(), get_session() as session:
            session.get(Shoe, self.sid).name = "'); alert('injected'); //"
            session.commit()
        html = self.client.get(f"/shoes/{self.sid}").get_data(as_text=True)
        self.assertNotIn("onsubmit=", html)
        self.assertIn("data-confirm=", html)


if __name__ == "__main__":
    unittest.main()
