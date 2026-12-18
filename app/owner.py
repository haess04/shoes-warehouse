"""Owner account commands that also work while the application is running.

    python -m app.owner init-owner
    python -m app.owner reset-owner-password

They only touch .auth.sqlite3, whose writes SQLite serializes, and never open
the inventory or the photos. That is why they do not need the exclusive lock
the running application holds, unlike `python -m flask ... init-owner`.
"""

from pathlib import Path

import click
from flask import Flask

from app.auth import INIT_OWNER_PROMPT, RESET_OWNER_PROMPT, ensure_auth_storage, run_owner_command
from app.config import configure_paths


@click.group(help="Konto właściciela magazynu (działa także przy włączonej aplikacji).")
@click.option("--data-root", type=click.Path(file_okay=False, path_type=Path), hidden=True)
@click.pass_context
def cli(context, data_root):
    app = Flask(__name__)  # Paths only: no database, photos, backups or lock.
    if data_root is not None:
        app.config["DATA_ROOT"] = data_root
    configure_paths(app)
    app.config["DATA_ROOT"].mkdir(parents=True, exist_ok=True)
    ensure_auth_storage(app.config["AUTH_DATABASE_PATH"])
    context.with_resource(app.app_context())


@cli.command("init-owner")
@click.password_option(**INIT_OWNER_PROMPT)
def init_owner(password):
    """Utwórz konto właściciela. Nigdy nie nadpisuje istniejącego konta."""
    run_owner_command(password, initialize=True)


@cli.command("reset-owner-password")
@click.password_option(**RESET_OWNER_PROMPT)
def reset_owner_password(password):
    """Zmień hasło i wyloguj wszystkie urządzenia."""
    run_owner_command(password, initialize=False)


if __name__ == "__main__":
    cli(prog_name="python -m app.owner")
