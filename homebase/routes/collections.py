"""Collections API (mounted at /api by app.py): photo folders, photos, downloads, the photo limit."""

from urllib.parse import quote

from flask import Blueprint, Response, abort, current_app, g, jsonify, request, send_file

from homebase import database
from homebase.common.errors import ValidationError
from homebase.common.requests import json_object
from homebase.features import activity, collections
from homebase.features.auth import admin_required

bp = Blueprint("collections", __name__)

# The files never change under an id, so browsers may keep them a day (only for this account).
CACHE = "private, max-age=86400"


def _dir():
    return current_app.config["PHOTOS_DIR"]


@bp.get("/collections")
def list_folders():
    return jsonify(folders=collections.list_folders(g.conn, g.user),
                   storage=collections.storage(g.conn, _dir()),
                   dashboards=collections.dashboards(g.conn),
                   background=collections.background(g.conn, g.user["id"]))


@bp.post("/collections")
def create_folder():
    folder = collections.create_folder(g.conn, json_object(), g.user)
    activity.record("collection.create", name=folder["name"])
    return jsonify(folder), 201


@bp.get("/collections/<int:folder_id>")
def show_folder(folder_id):
    folder = collections.get_folder(g.conn, folder_id, g.user)
    return jsonify(folder=folder, photos=collections.list_photos(g.conn, folder, g.user))


@bp.patch("/collections/<int:folder_id>")
def update_folder(folder_id):
    folder = collections.get_folder(g.conn, folder_id, g.user)
    changed = collections.update_folder(g.conn, folder, json_object(), g.user)
    activity.record("collection.update", name=changed["name"])
    return jsonify(changed)


@bp.delete("/collections/<int:folder_id>")
def delete_folder(folder_id):
    folder = collections.get_folder(g.conn, folder_id, g.user)
    count = collections.delete_folder(g.conn, folder, _dir())
    activity.record("collection.delete", name=f"{folder['name']} ({count} photos)")
    return "", 204


@bp.post("/collections/<int:folder_id>/photos")
def upload(folder_id):
    """One photo per request, as multipart field `photo`."""
    request.max_content_length = collections.MAX_UPLOAD_BYTES + 64 * 1024
    folder = collections.get_folder(g.conn, folder_id, g.user)
    upload = request.files.get("photo")
    if upload is None:
        raise ValidationError("Send the photo as the multipart field “photo”.")
    photo = collections.add_photo(g.conn, folder, g.user, upload.filename, upload.read(), _dir())
    activity.record("photo.upload", name=f"{photo['name']} → {folder['name']}")
    return jsonify(photo), 201


@bp.get("/collections/<int:folder_id>/zip")
def download_zip(folder_id):
    """Every original, or only ?ids=1,2,3 (photos of this folder)."""
    folder = collections.get_folder(g.conn, folder_id, g.user)
    photos = collections.list_photos(g.conn, folder, g.user)
    if "ids" in request.args:
        try:
            wanted = {int(part) for part in request.args["ids"].split(",")}
        except ValueError:
            raise ValidationError("ids must be photo ids separated by commas.") from None
        photos = [p for p in photos if p["id"] in wanted]
    entries = collections.zip_entries(photos, _dir())
    name = folder["name"] + ".zip"
    return Response(collections.zip_stream(entries), mimetype="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"photos.zip\"; filename*=UTF-8''{quote(name)}"})


@bp.delete("/photos/<int:photo_id>")
def delete_photo(photo_id):
    photo, folder = collections.get_photo(g.conn, photo_id, g.user)
    collections.delete_photo(g.conn, photo, _dir())
    activity.record("photo.delete", name=f"{photo['name']} ← {folder['name']}")
    return "", 204


@bp.get("/photos/<int:photo_id>/<kind>")
def photo_file(photo_id, kind):
    """kind: thumb, view (Homebase's JPEG copies) or original (?download to save it)."""
    if kind not in ("thumb", "view", "original"):
        abort(404)
    photo, _folder = collections.get_photo(g.conn, photo_id, g.user)
    if kind == "original":
        response = send_file(collections.original_path(photo, _dir()), mimetype=photo["mime"],
                             as_attachment="download" in request.args, download_name=photo["name"])
    else:
        response = send_file(_dir() / f"{photo_id}.{kind}.jpg", mimetype="image/jpeg")
    response.headers["Cache-Control"] = CACHE
    return response


@bp.put("/collections/background")
def set_background():
    """Your own background photo, or (admins) a dashboard's: {"photo_id", "user_id"}."""
    data = json_object()
    photo_id = collections.set_background(g.conn, g.user, data)
    activity.record("collection.background", name=str(photo_id or "none"),
                    target_user=str(data.get("user_id", "self")))
    return jsonify(photo_id=photo_id)


@bp.put("/collections/limit")
@admin_required
def set_limit():
    data = json_object()
    with database.transaction(g.conn):
        collections.set_limit(g.conn, data.get("limit_gb"))
    activity.record("collection.limit", name=str(data.get("limit_gb") or "default"))
    return jsonify(collections.storage(g.conn, _dir()))
