"""The house's weather (mounted at /api by app.py): anyone reads it, admins set the place."""

from flask import Blueprint, g, jsonify, request

from homebase import config
from homebase.common.requests import json_object
from homebase.features import activity, weather
from homebase.features.auth import admin_required

bp = Blueprint("weather", __name__)


@bp.get("/weather")
def show():
    return jsonify(weather.current(g.conn, config.CHECKS_DIR))


@bp.get("/weather/places")
@admin_required
def places():
    """?q=: towns matching a name. Asks Open-Meteo from the server, so the browser never calls out."""
    return jsonify(weather.search(request.args.get("q", "")))


@bp.put("/weather/place")
@admin_required
def set_place():
    place = weather.set_place(g.conn, json_object(), config.CHECKS_DIR)
    activity.record("weather.place", name=place["name"])
    return jsonify(weather.current(g.conn, config.CHECKS_DIR))


@bp.delete("/weather/place")
@admin_required
def clear_place():
    weather.clear_place(g.conn, config.CHECKS_DIR)
    activity.record("weather.off")
    return "", 204
