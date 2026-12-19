from contextlib import contextmanager

from flask import current_app
from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.orm import declarative_base, sessionmaker


Base = declarative_base()


def init_database(app):
    """Explicit initialization, once per application, never on module import."""
    from app import models  # Register models before creating tables.

    root = app.config["DATA_ROOT"]
    root.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(app.config["DATABASE_PATH"])),
        connect_args={"check_same_thread": False},
    )
    event.listen(engine, "connect", enforce_foreign_keys)
    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as conn:
            columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(shoes)")}
            if "sale_price" not in columns:
                conn.exec_driver_sql("ALTER TABLE shoes ADD COLUMN sale_price FLOAT")
            if "sale_date" not in columns:
                conn.exec_driver_sql("ALTER TABLE shoes ADD COLUMN sale_date DATE")
            remove_vinted_accounts(conn, columns)
            pallet_columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(pallets)")}
            if "labels_printed_to" not in pallet_columns:
                conn.exec_driver_sql("ALTER TABLE pallets ADD COLUMN labels_printed_to INTEGER")
            add_missing_indexes(conn)
        app.config["PHOTOS_ROOT"].mkdir(parents=True, exist_ok=True)
    except Exception:
        engine.dispose()
        raise
    app.extensions["inventory_db"] = {
        "engine": engine,
        "session_factory": sessionmaker(bind=engine, autoflush=False),
    }


def enforce_foreign_keys(dbapi_connection, _record):
    # SQLite ignores declared foreign keys unless each connection enables them.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def remove_vinted_accounts(conn, shoe_columns):
    """The owner stopped using Vinted accounts: drop what that feature left behind.

    The startup backup runs before this, so its copy still holds the accounts.
    """
    if "vinted_account_id" in shoe_columns:
        conn.exec_driver_sql("ALTER TABLE shoes DROP COLUMN vinted_account_id")
    conn.exec_driver_sql("DROP TABLE IF EXISTS vinted_accounts")


def add_missing_indexes(conn):
    """create_all() skips existing tables, so older databases get the new indexes here."""
    from app.models import Shoe, ShoePhoto

    inspector = inspect(conn)
    for table, column in ((Shoe.__table__, "pallet_id"), (ShoePhoto.__table__, "shoe_id")):
        # A hand-made legacy table may lack the column: never block startup over an index.
        if column not in {found["name"] for found in inspector.get_columns(table.name)}:
            continue
        index = next(index for index in table.indexes if index.name == f"ix_{table.name}_{column}")
        index.create(conn, checkfirst=True)


@contextmanager
def get_session():
    session = current_app.extensions["inventory_db"]["session_factory"]()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

