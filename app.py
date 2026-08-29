"""Personal Kanban application entry point.

Run with either:

    python app.py

or:

    flask --app "app:create_app" run

The SQLite database file is created and initialized automatically on first
start (see config.DATABASE_PATH).
"""

import logging
from pathlib import Path

from flask import Flask, g, jsonify, render_template
from werkzeug.exceptions import HTTPException

import config
import database
from cards import CardValidationError
from routes.cards import bp as cards_bp
from routes.categories import bp as categories_bp


def create_app(database_path: Path | None = None) -> Flask:
    """Application factory (also used by the Flask CLI and the test suite)."""
    db_path = Path(database_path) if database_path else config.DATABASE_PATH

    app = Flask(__name__)
    app.config["DATABASE_PATH"] = db_path

    _configure_logging(config.DEBUG)

    # One database connection per request, closed when the request ends.
    @app.before_request
    def open_connection():
        g.conn = database.connect(db_path)

    @app.teardown_appcontext
    def close_connection(_exc=None):
        conn = g.pop("conn", None)
        if conn is not None:
            conn.close()

    app.register_blueprint(cards_bp, url_prefix="/api")
    app.register_blueprint(categories_bp, url_prefix="/api")

    @app.get("/")
    def index():
        return render_template("index.html")

    _register_error_handlers(app)

    database.initialize(db_path)
    logging.getLogger("kanban").info("Database initialized: %s", db_path)
    return app


def _configure_logging(debug: bool) -> None:
    logger = logging.getLogger("kanban")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        logger.addHandler(handler)


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(CardValidationError)
    def handle_validation_error(error: CardValidationError):
        return jsonify(error=str(error)), 400

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        if isinstance(error, HTTPException):
            # 404 / 405 / ... -> clean JSON, never a stack trace.
            return jsonify(error=error.description or error.name), error.code
        logging.getLogger("kanban").exception("Unexpected API error")
        return jsonify(error="Something went wrong. Please try again."), 500


def main() -> None:
    app = create_app()
    logger = logging.getLogger("kanban")
    logger.info("Application started: http://%s:%s", config.HOST, config.PORT)
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)


if __name__ == "__main__":
    main()
