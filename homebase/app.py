"""The application factory. The app.py in the repo folder starts it.

The SQLite database file is created and initialized automatically on first
start (see config.DATABASE_PATH).
"""

import logging
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from homebase import cli, config, database
from homebase.common.errors import ConflictError, ValidationError
from homebase.features import auth
from homebase.routes.activity import bp as activity_bp
from homebase.routes.archive import bp as archive_bp
from homebase.routes.auth import bp as auth_bp
from homebase.routes.automation import bp as automation_bp
from homebase.routes.cards import bp as cards_bp
from homebase.routes.categories import bp as categories_bp
from homebase.routes.comments import bp as comments_bp
from homebase.routes.epics import bp as epics_bp
from homebase.routes.reminders import bp as reminders_bp
from homebase.routes.status import bp as status_bp
from homebase.routes.users import bp as users_bp
from homebase.routes.watchers import bp as watchers_bp
from homebase.system import certificates, status


def create_app(database_path: Path | None = None) -> Flask:
    """Application factory (also used by the Flask CLI and the test suite)."""
    db_path = Path(database_path) if database_path else config.DATABASE_PATH

    app = Flask(__name__)
    if len(config.SECRET_KEY) < 32 or config.SECRET_KEY.startswith('replace-with-'):
        raise RuntimeError('Set SECRET_KEY to a random secret of at least 32 characters.')
    app.config.update(SECRET_KEY=config.SECRET_KEY, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=config.SESSION_COOKIE_SECURE,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=12), MAX_CONTENT_LENGTH=64 * 1024)
    if config.HTTPS:
        # Browsers don't let an http:// page replace a Secure cookie, so with one
        # name, turning HTTPS off again would block sign-in until it expired.
        app.config['SESSION_COOKIE_NAME'] = 'session_https'
    app.config["DATABASE_PATH"] = db_path
    app.config["ACTIVITY_LOG_PATH"] = (
        Path(config.ACTIVITY_LOG_PATH) if config.ACTIVITY_LOG_PATH
        else db_path.parent / "activity.log"
    )
    # Purge exports (see archive.py) live on the data volume, next to the database.
    app.config["ARCHIVE_EXPORT_DIR"] = db_path.parent / "archive-exports"

    # Read once at startup: the code that is running, not what's on disk later.
    app.config["INSTALLED_COMMIT"] = status.installed_commit(config.BASE_DIR)
    app.config["HTTPS_CERTIFICATE"] = certificates.active(config.HTTPS_DIR) if config.HTTPS else None

    _configure_logging(config.DEBUG)

    # One database connection per request, closed when the request ends.
    @app.before_request
    def open_connection():
        g.conn = database.connect(db_path)
        auth.load_user_and_authorize()

    @app.teardown_appcontext
    def close_connection(_exc=None):
        conn = g.pop("conn", None)
        if conn is not None:
            conn.close()

    app.register_blueprint(cards_bp, url_prefix="/api")
    app.register_blueprint(categories_bp, url_prefix="/api")
    app.register_blueprint(auth_bp, url_prefix="/api")
    app.register_blueprint(users_bp, url_prefix="/api")
    app.register_blueprint(activity_bp, url_prefix="/api")
    app.register_blueprint(comments_bp, url_prefix="/api")
    app.register_blueprint(epics_bp, url_prefix="/api")
    app.register_blueprint(automation_bp, url_prefix="/api")
    app.register_blueprint(archive_bp, url_prefix="/api")
    app.register_blueprint(reminders_bp, url_prefix="/api")
    app.register_blueprint(status_bp, url_prefix="/api")
    app.register_blueprint(watchers_bp, url_prefix="/api")
    cli.register_cli(app)

    @app.get("/")
    def index():
        if not g.user:
            return redirect(url_for('login_page'))
        return render_template("index.html")

    @app.get('/login')
    def login_page():
        if g.user:
            return redirect(url_for('index'))
        return render_template('login.html')

    @app.after_request
    def security_headers(response):
        # Browsers may not save a no-store icon, so bookmarks would never show it.
        # "private" because a static response can also refresh the session cookie.
        is_icon = request.endpoint == 'static' and request.path.endswith('.png')
        if is_icon and response.status_code in (200, 304):
            response.headers['Cache-Control'] = 'private, max-age=86400'
        else:
            response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    _register_error_handlers(app)

    database.initialize(db_path)
    logging.getLogger("homebase").info("Database initialized: %s", db_path)
    return app


def _configure_logging(debug: bool) -> None:
    logger = logging.getLogger("homebase")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        logger.addHandler(handler)


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ValidationError)
    def handle_validation_error(error: ValidationError):
        return jsonify(error=str(error)), 400

    @app.errorhandler(ConflictError)
    def handle_conflict(error: ConflictError):
        return jsonify(error=str(error)), 409

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        if isinstance(error, HTTPException):
            # 404 / 405 / ... -> clean JSON, never a stack trace.
            return jsonify(error=error.description or error.name), error.code
        logging.getLogger("homebase").exception("Unexpected API error")
        return jsonify(error="Something went wrong. Please try again."), 500


def main() -> None:
    _configure_logging(config.DEBUG)
    logger = logging.getLogger("homebase")
    ssl_context, port = None, config.PORT
    if config.HTTPS:
        port = config.HTTPS_PORT
        ssl_context = tuple(map(str, certificates.prepare(config.HTTPS_DIR, config.HTTPS_HOSTS)))
    app = create_app()   # after the certificate exists, so it can be offered for download
    logger.info("Application started: %s://%s:%s", "https" if ssl_context else "http",
                config.HOST, port)
    app.run(host=config.HOST, port=port, debug=config.DEBUG, ssl_context=ssl_context)


if __name__ == "__main__":
    main()
