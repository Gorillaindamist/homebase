"""The application factory. The app.py in the repo folder starts it.

The SQLite database file is created and initialized automatically on first
start (see config.DATABASE_PATH).
"""

import json
import logging
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from homebase import api_names, cli, config, database
from homebase.common.errors import ConflictError, ValidationError
from homebase.features import auth
from homebase.routes.activity import bp as activity_bp
from homebase.routes.archive import bp as archive_bp
from homebase.routes.assistant import bp as assistant_bp
from homebase.routes.auth import bp as auth_bp
from homebase.routes.automation import bp as automation_bp
from homebase.routes.cards import bp as cards_bp
from homebase.routes.categories import bp as categories_bp
from homebase.routes.collections import bp as collections_bp
from homebase.routes.comments import bp as comments_bp
from homebase.routes.epics import bp as epics_bp
from homebase.routes.ideas import bp as ideas_bp
from homebase.routes.integrations import bp as integrations_bp
from homebase.routes.weather import bp as weather_bp
from homebase.routes.dashboard import bp as dashboard_bp
from homebase.routes.push import bp as push_bp
from homebase.routes.reminders import bp as reminders_bp
from homebase.routes.status import bp as status_bp
from homebase.routes.users import bp as users_bp
from homebase.routes.watchers import bp as watchers_bp
from homebase.system import certificates, status, version
from homebase.system import scheduler as background


# The Home Screen app's manifest. The same for every install: no names in it.
ICON = '/static/Bold_Blue_HB_App_Icon_{0}x{0}.png?v=3'
MANIFEST = {
    "id": "/",
    "name": "Homebase",
    "short_name": "Homebase",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#ffffff",
    "theme_color": "#6352ad",
    "icons": [
        {"src": ICON.format(192), "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": ICON.format(512), "sizes": "512x512", "type": "image/png", "purpose": "any"},
    ],
}


def create_app(database_path: Path | None = None, scheduler: bool = False) -> Flask:
    """Application factory (also used by the Flask CLI and the test suite).

    scheduler=True also starts the background worker (system/scheduler.py).
    Only serve.py's gunicorn command and main() ask for it, so it starts inside
    each running server process, never in tests or CLI commands.
    """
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
    # The push notification key and the background worker's lock (see push_keys.py).
    app.config["PUSH_DIR"] = db_path.parent / "push"
    # Collections' photo files (see collections.py).
    app.config["PHOTOS_DIR"] = db_path.parent / "photos"

    # Read once at startup: the code that is running, not what's on disk later.
    app.config["INSTALLED_COMMIT"] = status.installed_commit(config.BASE_DIR)
    # What open pages compare with, to reload after an update (see version.py).
    app.config["BUILD_ID"] = version.build_id(Path(__file__).parent, app.config["INSTALLED_COMMIT"])
    # The release people know it by, shown on the Systems tab's Homebase page.
    app.config["RELEASE_VERSION"] = version.release_version(config.BASE_DIR)
    app.config["HTTPS_CERTIFICATE"] = certificates.active(config.HTTPS_DIR) if config.HTTPS else None

    _configure_logging(config.DEBUG)

    # One database connection per request, closed when the request ends.
    @app.before_request
    def open_connection():
        g.conn = database.connect(db_path)
        auth.load_user_and_authorize()

    @app.before_request
    def refuse_changes_from_an_old_page():
        """A page loaded before an update may not change anything until it reloads.

        Only pages send the header; API keys and scripts don't, so they're never
        affected. Signing in and out is exempt, so an old sign-in page still works.
        """
        sent = request.headers.get(version.HEADER)
        if (sent and sent != app.config["BUILD_ID"] and request.method not in ("GET", "HEAD", "OPTIONS")
                and request.path.startswith("/api/") and not request.path.startswith("/api/auth/")):
            return jsonify(error="Homebase was just updated. Reload the page to continue "
                                 "(copy anything you typed first).", reload=True), 409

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
    app.register_blueprint(collections_bp, url_prefix="/api")
    app.register_blueprint(epics_bp, url_prefix="/api")
    app.register_blueprint(automation_bp, url_prefix="/api")
    app.register_blueprint(archive_bp, url_prefix="/api")
    app.register_blueprint(reminders_bp, url_prefix="/api")
    app.register_blueprint(status_bp, url_prefix="/api")
    app.register_blueprint(watchers_bp, url_prefix="/api")
    app.register_blueprint(push_bp, url_prefix="/api")
    app.register_blueprint(ideas_bp, url_prefix="/api")
    app.register_blueprint(integrations_bp, url_prefix="/api")
    app.register_blueprint(weather_bp, url_prefix="/api")
    app.register_blueprint(dashboard_bp, url_prefix="/api")
    app.register_blueprint(assistant_bp, url_prefix="/api")
    cli.register_cli(app)

    @app.get("/")
    def index():
        if not g.user:
            # Keep where they were going (a tapped phone notification is
            # /?notification=ID), so signing in lands there.
            if request.query_string:
                return redirect(url_for('login_page', next=request.full_path))
            return redirect(url_for('login_page'))
        if g.user["role"] == "dashboard":
            return render_template("dashboard.html")   # one full screen, no tabs
        return render_template("index.html")

    @app.get('/login')
    def login_page():
        if g.user:
            return redirect(safe_next(request.args.get('next')))
        return render_template('login.html')

    # The Home Screen app (PWA). Public: browsers fetch them without cookies.
    @app.get('/manifest.webmanifest')
    def manifest():
        response = app.response_class(json.dumps(MANIFEST), mimetype='application/manifest+json')
        return response

    # Homebase's own CA (Settings → HTTPS → Make a certificate phones can trust),
    # for phones and computers to install. Public, because people install it
    # before they can sign in without a warning; it holds no secret. They check
    # its fingerprint against Settings → HTTPS, since a CA fetched over a
    # connection that isn't trusted yet could have been swapped.
    @app.get('/homebase-ca.cer')
    def homebase_ca():
        running = app.config['HTTPS_CERTIFICATE']
        if not (running and running['ca']):
            abort(404)
        return app.response_class(certificates.der(running['trust']), mimetype='application/x-x509-ca-cert',
                                  headers={'Content-Disposition': 'attachment; filename=homebase-ca.cer'})

    @app.get('/sw.js')
    def service_worker():
        # Served from the root so it may handle the whole app (scope "/").
        response = app.send_static_file('js/sw.js')
        response.headers['Service-Worker-Allowed'] = '/'
        return response

    @app.after_request
    def security_headers(response):
        # Browsers may not save a no-store icon, so bookmarks would never show it.
        # "private" because a static response can also refresh the session cookie.
        is_icon = request.endpoint == 'static' and request.path.endswith('.png')
        if is_icon and response.status_code in (200, 304):
            response.headers['Cache-Control'] = 'private, max-age=86400'
        elif request.endpoint == 'service_worker':
            response.headers['Cache-Control'] = 'no-cache'   # always checked for a new version
        elif response.cache_control.max_age is None:   # photos set their own: their address changes with the picture
            response.headers['Cache-Control'] = 'no-store'
        response.headers[version.HEADER] = app.config["BUILD_ID"]
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    app.after_request(lambda response: api_names.rename_response(request, response))
    app.wsgi_app = api_names.Middleware(app.wsgi_app)

    _register_error_handlers(app)

    database.initialize(db_path)
    logging.getLogger("homebase").info("Database initialized: %s", db_path)
    if scheduler:
        background.start(db_path, app)
    return app


def safe_next(target) -> str:
    """A local path to go to after signing in, or "/" (never another site)."""
    if not isinstance(target, str) or not target.startswith('/') or target.startswith('//') \
            or '\\' in target or any(ord(ch) < 32 for ch in target) or len(target) > 300:
        return '/'
    return target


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
    # The debug reloader runs this twice; only its child serves, so only it gets the worker.
    serving = not config.DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    # After the certificate exists, so it can be offered for download.
    app = create_app(scheduler=serving)
    logger.info("Application started: %s://%s:%s", "https" if ssl_context else "http",
                config.HOST, port)
    app.run(host=config.HOST, port=port, debug=config.DEBUG, ssl_context=ssl_context)


if __name__ == "__main__":
    main()
