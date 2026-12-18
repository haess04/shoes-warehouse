"""Automatic database backups, on temporary data only."""

from contextlib import closing
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import create_app
from app.backup import AUTH_COPY, SETTINGS_FILE, BackupError, configured_folder, create_backup, entries, prune
from app.database import get_session
from app.models import Pallet, Shoe


class BackupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "data"
        self.backups = self.root / "backups"
        # Never follow a real machine's backup folder from the environment.
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("MAGAZYNIER_BACKUP_DIR", None)

    def make_app(self, fresh=False, **config):
        # Every start after the very first one finds an existing database.
        if not fresh and not (self.root / "inventory.db").exists():
            self.make_app(fresh=True, BACKUP_ENABLED=False).extensions["offline_gate"].close()
        app = create_app({"TESTING": True, "DATA_ROOT": self.root, "AUTH_DISABLED": True,
                          "WTF_CSRF_ENABLED": False, "BACKUP_ENABLED": True, **config})
        self.addCleanup(app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(app.extensions["offline_gate"].close)
        return app

    def seed(self, app, code="BOX_A"):
        with app.app_context(), get_session() as session:
            pallet = Pallet(code=code, delivery_date=date(2026, 1, 1), purchase_gross=100)
            session.add(pallet)
            session.flush()
            session.add(Shoe(pallet_id=pallet.id, internal_id=f"{code}-1", name="Pier One 43",
                             status="sold", sale_price=150, sale_date=date(2026, 1, 2)))
            session.commit()
            return pallet.id

    def codes(self, path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            return {row[0] for row in db.execute("SELECT code FROM pallets")}

    def files(self, reason=None):
        return [e.path for e in entries(self.backups) if reason in (None, e.reason)]

    def post(self, client, url, data=None):
        response = client.post(url, data=data or {})
        response.close()  # runs the after-response backup, like a real server
        return response

    def test_startup_copy_contains_existing_data(self):
        seeded = self.make_app(BACKUP_ENABLED=False)
        self.seed(seeded)
        seeded.extensions["offline_gate"].close()
        self.make_app()
        startup = self.files("startup")
        self.assertEqual(len(startup), 1)
        self.assertEqual(self.codes(startup[0]), {"BOX_A"})

    def test_new_installation_is_copied_after_its_first_write(self):
        app = self.make_app(fresh=True)
        self.assertEqual(self.files(), [])
        self.assertIsNone(app.extensions["inventory_backup"]["last_error"])
        self.post(app.test_client(), "/pallets", {"code": "BOX_NEW", "delivery_date": "2026-01-01", "purchase_gross": "10"})
        self.assertEqual([self.codes(path) for path in self.files("auto")], [{"BOX_NEW"}])

    def test_startup_copy_is_taken_before_the_schema_update(self):
        self.root.mkdir(parents=True)
        with closing(sqlite3.connect(self.root / "inventory.db")) as db, db:
            db.executescript("""
                CREATE TABLE pallets (id INTEGER PRIMARY KEY, code VARCHAR(100) NOT NULL UNIQUE,
                    delivery_date DATE NOT NULL, purchase_gross FLOAT NOT NULL, notes TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL);
                CREATE TABLE shoes (id INTEGER PRIMARY KEY, pallet_id INTEGER NOT NULL REFERENCES pallets(id),
                    internal_id VARCHAR(100) NOT NULL, name VARCHAR(255) NOT NULL, description TEXT,
                    status VARCHAR(20) NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL);
                INSERT INTO pallets (id, code, delivery_date, purchase_gross) VALUES (1, 'OLD', '2025-01-01', 10);
            """)
        self.make_app()
        indexes = "SELECT name FROM sqlite_master WHERE type='index' AND name='ix_shoes_pallet_id'"
        with closing(sqlite3.connect(self.files("startup")[0])) as copy:
            self.assertEqual(copy.execute(indexes).fetchall(), [])
            self.assertEqual({row[1] for row in copy.execute("PRAGMA table_info(shoes)")} & {"sale_price"}, set())
        with closing(sqlite3.connect(self.root / "inventory.db")) as live:
            self.assertEqual(live.execute(indexes).fetchall(), [("ix_shoes_pallet_id",)])

    def test_account_database_is_copied_alongside_and_never_rotated(self):
        self.make_app()
        account = self.backups / AUTH_COPY
        with closing(sqlite3.connect(account.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertIn(("owner",), db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
        prune(self.backups, now=datetime(2030, 1, 1))
        self.assertTrue(account.exists())

    def test_tests_and_disabled_apps_make_no_copies(self):
        create_app_config = {"TESTING": True, "DATA_ROOT": self.root, "AUTH_DISABLED": True, "WTF_CSRF_ENABLED": False}
        app = create_app(create_app_config)
        self.addCleanup(app.extensions["inventory_db"]["engine"].dispose)
        self.addCleanup(app.extensions["offline_gate"].close)
        self.assertFalse(app.config["BACKUP_ENABLED"])
        self.assertEqual(self.files(), [])

    def test_unchanged_database_is_not_copied_twice(self):
        app = self.make_app()
        first = create_backup(app, "auto")
        self.assertEqual(create_backup(app, "startup"), first)
        self.assertEqual(len(self.files()), 1)

    def test_successful_write_triggers_copy_once_interval_passed(self):
        app = self.make_app(BACKUP_INTERVAL_SECONDS=0)
        client = app.test_client()
        response = self.post(client, "/pallets", {"code": "BOX_NEW", "delivery_date": "2026-01-01", "purchase_gross": "10"})
        self.assertEqual(response.status_code, 302)
        automatic = self.files("auto")
        self.assertEqual(len(automatic), 1)
        self.assertEqual(self.codes(automatic[0]), {"BOX_NEW"})

    def test_reads_failed_forms_and_recent_copies_do_not_trigger_copies(self):
        app = self.make_app(BACKUP_INTERVAL_SECONDS=0)
        client = app.test_client()
        before = self.files()
        client.get("/").close()
        self.assertEqual(self.post(client, "/pallets", {"code": ""}).status_code, 422)
        self.assertEqual(self.files(), before)
        app.config["BACKUP_INTERVAL_SECONDS"] = 3600
        self.post(client, "/pallets", {"code": "BOX_NEW", "delivery_date": "2026-01-01", "purchase_gross": "10"})
        self.assertEqual(self.files(), before)

    def test_pallet_deletion_is_preceded_by_a_copy(self):
        app = self.make_app()
        pallet_id = self.seed(app)
        response = self.post(app.test_client(), f"/pallets/{pallet_id}/delete")
        self.assertEqual(response.status_code, 302)
        saved = self.files("pre-delete")
        self.assertEqual(len(saved), 1)
        self.assertEqual(self.codes(saved[0]), {"BOX_A"})
        with app.app_context(), get_session() as session:
            self.assertEqual(session.query(Pallet).count(), 0)

    def test_failed_copy_blocks_pallet_deletion(self):
        app = self.make_app()
        pallet_id = self.seed(app)
        with patch("app.main.create_backup", side_effect=BackupError("disk full")), \
                self.assertLogs(app.logger, level="ERROR"):
            response = self.post(app.test_client(), f"/pallets/{pallet_id}/delete")
        self.assertEqual(response.status_code, 422)
        self.assertIn("Nic nie usunięto", response.get_data(as_text=True))
        with app.app_context(), get_session() as session:
            self.assertEqual(session.query(Pallet).count(), 1)

    def test_unwritable_backup_folder_does_not_stop_the_app(self):
        self.root.mkdir(parents=True)
        blocker = self.root / "not-a-folder"
        blocker.write_text("file in the way")
        with self.assertLogs(level="ERROR"):
            app = self.make_app(BACKUP_DIR=str(blocker))
        html = app.test_client().get("/db-inspector").get_data(as_text=True)
        self.assertIn("Ostatnia próba kopii nie powiodła się", html)
        self.assertEqual(blocker.read_text(), "file in the way")

    def test_backup_folder_can_come_from_the_environment(self):
        target = self.root.parent / "second-disk"
        with patch.dict(os.environ, {"MAGAZYNIER_BACKUP_DIR": str(target)}):
            app = self.make_app()
        self.assertEqual(app.config["BACKUP_DIR"], target)
        self.assertEqual(len(entries(target)), 1)

    def settings(self, text, encoding="utf-8"):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / SETTINGS_FILE).write_text(text, encoding=encoding)

    def test_local_settings_file_chooses_the_folder(self):
        target = self.root.parent / "kopie dysk I"
        # Windows backslashes stay literal; Notepad's UTF-8 BOM is accepted.
        self.settings(f"# lokalne\n[backup]\nfolder = {target}\n".replace("/", "\\"), encoding="utf-8-sig")
        app = self.make_app()
        self.assertEqual(app.config["BACKUP_DIR"], target)
        self.assertEqual(len(entries(target)), 1)
        self.assertEqual(self.files(), [])

    def test_environment_overrides_the_settings_file(self):
        self.settings("[backup]\nfolder = from-file\n")
        with patch.dict(os.environ, {"MAGAZYNIER_BACKUP_DIR": "from-env"}):
            app = self.make_app(BACKUP_ENABLED=False)
        self.assertEqual(app.config["BACKUP_DIR"], self.root / "from-env")

    def test_settings_without_folder_keep_the_default(self):
        self.settings("[backup]\n")
        self.assertEqual(configured_folder(SimpleNamespace(config={"DATA_ROOT": self.root})), "backups")

    def test_broken_settings_file_stops_startup_with_a_clear_message(self):
        self.settings("folder = I:\\bez sekcji\n")
        with self.assertRaisesRegex(ValueError, "magazynier.ini"):
            configured_folder(SimpleNamespace(config={"DATA_ROOT": self.root}))

    def test_inspector_shows_status_and_copies_are_not_served(self):
        app = self.make_app()
        client = app.test_client()
        html = client.get("/db-inspector").get_data(as_text=True)
        self.assertIn("Kopie: 1", html)
        self.assertIn(str(self.backups), html)
        self.assertNotIn('method="post"', html.split('id="backups"')[1].split("</section>")[0])
        name = self.files()[0].name
        self.assertEqual(client.get(f"/media/backups/{name}").status_code, 404)

    def test_rotation_keeps_recent_daily_monthly_and_pre_delete_copies(self):
        self.backups.mkdir(parents=True)
        now = datetime(2026, 12, 18, 12, 0)

        def make(moment, reason="auto"):
            path = self.backups / f"inventory-{moment:%Y%m%d-%H%M%S}-{reason}.db"
            path.write_bytes(b"")
            return path.name

        today = [make(now.replace(hour=h)) for h in range(12)]
        days = {ago: make(now - timedelta(days=ago, hours=2)) for ago in range(1, 21)}
        months = {(2025 + (m - 1) // 12, (m - 1) % 12 + 1): make(datetime(2025 + (m - 1) // 12, (m - 1) % 12 + 1, 15))
                  for m in range(1, 23)}  # Jan 2025 .. Oct 2026
        recent_delete = make(now - timedelta(days=60), "pre-delete")
        old_delete = make(now - timedelta(days=100), "pre-delete")
        foreign = ["notes.txt", "inventory-manual.db", "inventory.db"]
        for name in foreign:
            (self.backups / name).write_bytes(b"keep me")

        prune(self.backups, now=now)
        kept = set(os.listdir(self.backups))

        self.assertTrue(set(foreign) <= kept)  # never touches files it did not create
        self.assertEqual({name for name in today if name in kept}, set(today[2:]))  # 10 newest
        self.assertTrue(all(days[ago] in kept for ago in range(1, 15)))  # newest per day, 14 days
        self.assertTrue(all(days[ago] not in kept for ago in (15, 16, 17, 19, 20)))
        self.assertIn(days[18], kept)  # 30 Nov: newest copy of November
        # October's newest copy is the pre-delete one, so it represents that month.
        self.assertTrue(all(months[(2026, m)] in kept for m in range(1, 10)))
        self.assertTrue(all(name not in kept for (year, _), name in months.items() if year == 2025))
        self.assertIn(recent_delete, kept)
        self.assertNotIn(old_delete, kept)


if __name__ == "__main__":
    unittest.main()
