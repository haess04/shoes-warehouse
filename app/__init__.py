from flask import Flask, render_template

from app.config import configure_paths, configure_session
from app.database import init_database


def create_app(config=None):
    """Build independent applications without a shared database engine."""
    app = Flask(__name__, static_folder="static", template_folder="templates")
    if config is not None:
        app.config.update(config)
    if (app.config.get("AUTH_DISABLED") or app.config.get("WTF_CSRF_ENABLED") is False) and not app.testing:
        raise ValueError("Authentication and CSRF may only be disabled in isolated tests")
    configure_paths(app)
    from app.photo_upload import MAX_REQUEST_BYTES

    app.config.setdefault("MAX_CONTENT_LENGTH", MAX_REQUEST_BYTES)
    from tools.offline_lock import init_gate

    init_gate(app)
    configure_session(app)
    from app.photo_compress import init_photo_compression

    init_photo_compression(app)  # a wrong originals folder stops the start before the database opens
    from app.labels import init_labels

    init_labels(app)

    from app.main import routes

    app.register_blueprint(routes)
    from app.backup import init_backups
    from app.formatting import decimal_comma, pln
    from app.media import media_url
    from app.validation import form_value

    # The startup copy comes first, so it holds the database exactly as it was
    # before init_database() applies any schema update.
    init_backups(app)
    init_database(app)
    app.jinja_env.globals["form_value"] = form_value
    app.jinja_env.globals["media_url"] = media_url
    app.jinja_env.filters["pln"] = pln
    app.jinja_env.filters["decimal_comma"] = decimal_comma
    from app.auth import init_auth

    init_auth(app)

    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", status=404, message="Nie znaleziono strony lub pliku."), 404

    @app.errorhandler(413)
    def too_large(error):
        return render_template("error.html", status=413,
                               message="Za dużo danych naraz. Wyślij mniej zdjęć w jednej partii."), 413

    @app.errorhandler(500)
    def server_error(error):
        return render_template("error.html", status=500, message="Nie udało się wykonać operacji."), 500

    return app
