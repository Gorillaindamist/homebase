"""Collections: folders of family photos.

Each photo is kept exactly as uploaded (the original, location included) plus two
JPEG copies Homebase makes: `view` (at most VIEW_PX on its long side) for looking
at it and for dashboards, and `thumb` for the grid. The copies carry no metadata,
so never a location. Files are in the photos folder as <id>.<extension>,
<id>.view.jpg and <id>.thumb.jpg; only their details are in the database.

A folder is private (only its owner sees it) or public (everyone with an account).
Anyone who sees a folder may add photos to it. Its owner or an admin renames,
shares or deletes it. A photo is deleted by whoever added it, the folder's owner
or an admin. Dashboards only ever get public folders.

Storage: photos (all three files) may use the admin's limit in GB, or by default
DEFAULT_SHARE of the disk. Whatever the limit, an upload that would leave less
than RESERVE free is refused: a full disk stops SQLite saving anything.
"""

import io
import json
import os
import shutil
import sqlite3
import zipfile
from pathlib import Path, PurePath
from typing import Any, Iterator, Optional

import pillow_heif
from flask import abort
from PIL import Image, ImageOps

from homebase import database
from homebase.common.clock import utcnow_iso
from homebase.common.errors import ValidationError
from homebase.common.validation import validate_title
from homebase.features import comments

pillow_heif.register_heif_opener()

# Pillow format -> (extension, MIME type). Anything else, SVG included, is refused.
FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "HEIF": ("heic", "image/heic"),
    "WEBP": ("webp", "image/webp"),
    "GIF": ("gif", "image/gif"),
}
MAX_UPLOAD_BYTES = 100 * 1024 ** 2   # one photo; iPhone ProRAW is about 75 MB
MAX_PIXELS = 80_000_000              # decoded; above a 48 MP photo or an iPhone panorama
VIEW_PX = 2560
THUMB_PX = 480
JPEG_QUALITY = 85
RESERVE = 1024 ** 3
DEFAULT_SHARE = 0.4
WARN_AT = 0.9                        # admins get a bell when photos pass this much of the limit
LIMIT_KEY = "photo_limit_gb"
NAME_MAX = 120
EXIF_IFD, DATE_TAKEN, ORIENTATION = 0x8769, 36867, 0x0112


# ---- storage ----

def _limit_gb(conn: sqlite3.Connection) -> Optional[float]:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (LIMIT_KEY,)).fetchone()
    return json.loads(row["value"]) if row else None


def used_bytes(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COALESCE(SUM(stored_bytes), 0) FROM photos").fetchone()[0]


def storage(conn: sqlite3.Connection, folder: Path) -> dict:
    """How much the photos use, and may use. limit_gb is None while the default applies."""
    folder.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(folder)
    gb = _limit_gb(conn)
    return {
        "used_bytes": used_bytes(conn),
        "limit_bytes": int(gb * 1024 ** 3) if gb else int(disk.total * DEFAULT_SHARE),
        "limit_gb": gb,
        "free_bytes": disk.free,
        "total_bytes": disk.total,
    }


def set_limit(conn: sqlite3.Connection, value: Any) -> None:
    """A hard limit in GB, or None for the default share of the disk."""
    if value is None:
        conn.execute("DELETE FROM app_settings WHERE key = ?", (LIMIT_KEY,))
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 100_000:
        raise ValidationError("limit_gb must be a number of GB above 0, or null for the default.")
    conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (LIMIT_KEY, json.dumps(value)))


def _gb(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB"


# ---- folders ----

_FOLDER = """
    SELECT f.*, u.username AS owner_username, COALESCE(NULLIF(u.name, ''), u.username) AS owner,
           (SELECT COUNT(*) FROM photos p WHERE p.folder_id = f.id) AS photo_count,
           (SELECT p.id FROM photos p WHERE p.folder_id = f.id ORDER BY p.created_at DESC, p.id DESC LIMIT 1) AS cover_id
    FROM photo_folders f JOIN users u ON u.id = f.created_by
"""


def _folder(row: sqlite3.Row, conn: sqlite3.Connection, user) -> dict:
    folder = dict(row)
    folder["mine"] = folder["created_by"] == user["id"]
    folder["can_change"] = folder["mine"] or user["role"] == "admin"
    folder["screens"] = [r[0] for r in conn.execute(
        "SELECT user_id FROM photo_folder_screens WHERE folder_id = ? ORDER BY user_id", (folder["id"],))]
    return folder


def list_folders(conn: sqlite3.Connection, user) -> list[dict]:
    rows = conn.execute(_FOLDER + " WHERE f.created_by = ? OR f.visibility = 'public' ORDER BY f.name COLLATE NOCASE",
                        (user["id"],))
    return [_folder(row, conn, user) for row in rows]


def get_folder(conn: sqlite3.Connection, folder_id: int, user) -> dict:
    """A folder the user can see, else 404 (never tells a private folder exists)."""
    row = conn.execute(_FOLDER + " WHERE f.id = ? AND (f.created_by = ? OR f.visibility = 'public')",
                       (folder_id, user["id"])).fetchone()
    if row is None:
        abort(404, description="No such folder.")
    return _folder(row, conn, user)


def dashboards(conn: sqlite3.Connection) -> list[dict]:
    """The screens a folder can be shown on, and the photo each has as its background."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, COALESCE(NULLIF(name, ''), username) AS name FROM users "
        "WHERE role = 'dashboard' AND active = 1 ORDER BY name COLLATE NOCASE")]
    for row in rows:
        row["background"] = background(conn, row["id"])
    return rows


def _name(value: Any) -> str:
    try:
        name = validate_title(value)
    except ValidationError:
        raise ValidationError("Give the folder a name.") from None
    if len(name) > NAME_MAX:
        raise ValidationError(f"A folder name can be at most {NAME_MAX} characters.")
    return name


def _visibility(value: Any) -> str:
    if value not in ("private", "public"):
        raise ValidationError("visibility must be private or public.")
    return value


def _set_screens(conn: sqlite3.Connection, folder_id: int, value: Any) -> None:
    if not isinstance(value, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
        raise ValidationError("screens must be a list of dashboard account ids.")
    allowed = {d["id"] for d in dashboards(conn)}
    if not set(value) <= allowed:
        raise ValidationError("screens can only list dashboard accounts.")
    conn.execute("DELETE FROM photo_folder_screens WHERE folder_id = ?", (folder_id,))
    conn.executemany("INSERT INTO photo_folder_screens (folder_id, user_id) VALUES (?, ?)",
                     [(folder_id, v) for v in sorted(set(value))])


def create_folder(conn: sqlite3.Connection, data: dict, user) -> dict:
    name = _name(data.get("name"))
    visibility = _visibility(data.get("visibility", "public"))
    now = utcnow_iso()
    with database.transaction(conn):
        folder_id = conn.execute(
            "INSERT INTO photo_folders (name, visibility, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (name, visibility, user["id"], now, now)).lastrowid
        if visibility == "public" and "screens" in data:
            _set_screens(conn, folder_id, data["screens"])
    return get_folder(conn, folder_id, user)


def _require_change(folder: dict) -> None:
    if not folder["can_change"]:
        abort(403, description="Only the folder’s owner or an admin can change it.")


def update_folder(conn: sqlite3.Connection, folder: dict, data: dict, user) -> dict:
    _require_change(folder)
    with database.transaction(conn):
        if "name" in data:
            conn.execute("UPDATE photo_folders SET name = ? WHERE id = ?", (_name(data["name"]), folder["id"]))
        visibility = folder["visibility"]
        if "visibility" in data:
            visibility = _visibility(data["visibility"])
            conn.execute("UPDATE photo_folders SET visibility = ? WHERE id = ?", (visibility, folder["id"]))
        if "screens" in data:
            _set_screens(conn, folder["id"], data["screens"])
        if visibility == "private":   # dashboards never show private things
            conn.execute("DELETE FROM photo_folder_screens WHERE folder_id = ?", (folder["id"],))
        conn.execute("UPDATE photo_folders SET updated_at = ? WHERE id = ?", (utcnow_iso(), folder["id"]))
    return get_folder(conn, folder["id"], user)


def _files(photo: dict, folder: Path) -> list[Path]:
    return [original_path(photo, folder), folder / f"{photo['id']}.view.jpg", folder / f"{photo['id']}.thumb.jpg"]


def delete_folder(conn: sqlite3.Connection, folder: dict, photos_dir: Path) -> int:
    """Delete the folder and its photos; returns how many photos went with it."""
    _require_change(folder)
    with database.transaction(conn):
        photos = [dict(r) for r in conn.execute("SELECT id, extension FROM photos WHERE folder_id = ?", (folder["id"],))]
        conn.execute("DELETE FROM photo_folders WHERE id = ?", (folder["id"],))
    for photo in photos:   # after the commit: a file left behind is better than a row without one
        for path in _files(photo, photos_dir):
            path.unlink(missing_ok=True)
    return len(photos)


# ---- photos ----

def list_photos(conn: sqlite3.Connection, folder: dict, user) -> list[dict]:
    rows = conn.execute(
        "SELECT p.*, COALESCE(NULLIF(u.name, ''), u.username) AS uploader FROM photos p "
        "JOIN users u ON u.id = p.uploaded_by WHERE p.folder_id = ? "
        "ORDER BY COALESCE(p.taken_at, p.created_at), p.id", (folder["id"],))
    return [_photo(dict(row), folder, user) for row in rows]


def _photo(photo: dict, folder: dict, user) -> dict:
    photo["can_delete"] = photo["uploaded_by"] == user["id"] or folder["can_change"]
    return photo


def get_photo(conn: sqlite3.Connection, photo_id: int, user) -> tuple[dict, dict]:
    """(photo, its folder), if the user can see the folder; else 404."""
    row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    folder = get_folder(conn, row["folder_id"] if row else -1, user)
    return _photo(dict(row), folder, user), folder


def original_path(photo: dict, folder: Path) -> Path:
    return folder / f"{photo['id']}.{photo['extension']}"


def _rgb(image: Image.Image, px: int) -> Image.Image:
    """Decoded, upright and RGB, with both sides at least `px` if they were. Memory is the concern:
    a JPEG is decoded at a fraction of its size, and a small file that unpacks huge is refused."""
    image.draft("RGB", (px, px))
    if image.width * image.height > MAX_PIXELS:
        raise ValidationError(f"That photo is too large: at most {MAX_PIXELS // 1_000_000} megapixels.")
    ImageOps.exif_transpose(image, in_place=True)
    return image if image.mode == "RGB" else image.convert("RGB")


def _jpeg(image: Image.Image, px: int) -> bytes:
    """Shrinks `image` itself to fit `px`."""
    image.thumbnail((px, px), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)   # no exif=..., so no metadata at all
    return out.getvalue()


def _taken_at(image: Image.Image) -> Optional[str]:
    """When the camera says it was taken ("2026:12:18 14:05:00" -> ISO), else None."""
    raw = image.getexif().get_ifd(EXIF_IFD).get(DATE_TAKEN)
    if not isinstance(raw, str) or len(raw) < 19:
        return None
    date, _, time = raw[:19].partition(" ")
    return date.replace(":", "-") + "T" + time + "Z" if len(date) == 10 else None


def _clean_name(filename: Any, extension: str) -> str:
    stem = PurePath(str(filename or "")).name.strip()
    stem = "".join(ch for ch in stem if ch.isprintable() and ch not in '\\/:*?"<>|')[:NAME_MAX]
    stem = os.path.splitext(stem)[0] or "photo"
    return f"{stem}.{extension}"


def read_photo(data: bytes) -> dict:
    """The photo's details and Homebase's two copies, or ValidationError if it isn't a photo."""
    try:
        image = Image.open(io.BytesIO(data))
        fmt = image.format
        if fmt not in FORMATS:
            raise ValidationError("Only photos can go in Collections (JPEG, HEIC, PNG, WebP or GIF).")
        taken = _taken_at(image)
        width, height = image.size
        if image.getexif().get(ORIENTATION) in (5, 6, 7, 8):   # on its side
            width, height = height, width
        image = _rgb(image, VIEW_PX)
        view = _jpeg(image, VIEW_PX)
        thumb = _jpeg(image, THUMB_PX)   # from the view: no second full-size copy
    except ValidationError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("That file isn’t a photo Homebase can read.") from None
    extension, mime = FORMATS[fmt]
    return {"extension": extension, "mime": mime, "width": width, "height": height,
            "taken_at": taken, "view": view, "thumb": thumb}


def _write(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def add_photo(conn: sqlite3.Connection, folder: dict, user, filename: Any, data: bytes, photos_dir: Path) -> dict:
    photo = read_photo(data)
    size = len(data) + len(photo["view"]) + len(photo["thumb"])
    photos_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    try:
        with database.transaction(conn):   # the write lock: two uploads can't both squeeze under the limit
            room = storage(conn, photos_dir)
            if room["used_bytes"] + size > room["limit_bytes"]:
                raise ValidationError(f"Photos are full: {_gb(room['used_bytes'])} of {_gb(room['limit_bytes'])} "
                                      "used. Delete some, or ask an admin to raise the limit.")
            if room["free_bytes"] - size < RESERVE:
                raise ValidationError("The server’s disk is nearly full, so Homebase can’t take more photos. "
                                      "Ask an admin to free some space.")
            photo_id = conn.execute(
                "INSERT INTO photos (folder_id, name, extension, mime, width, height, original_bytes, stored_bytes, "
                "taken_at, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (folder["id"], _clean_name(filename, photo["extension"]), photo["extension"], photo["mime"],
                 photo["width"], photo["height"], len(data), size, photo["taken_at"], user["id"], utcnow_iso()),
            ).lastrowid
            row = {"id": photo_id, "extension": photo["extension"]}
            for path, content in zip(_files(row, photos_dir), (data, photo["view"], photo["thumb"])):
                written.append(path)
                _write(path, content)
            before, after = room["used_bytes"], room["used_bytes"] + size
            if before < WARN_AT * room["limit_bytes"] <= after:
                for admin in conn.execute("SELECT id FROM users WHERE role = 'admin' AND active = 1"):
                    comments.add_system_notification(conn, admin["id"], "photos",
                                                     detail=f"{_gb(after)}|{_gb(room['limit_bytes'])}")
    except BaseException:
        for path in written:   # nothing half-saved
            path.unlink(missing_ok=True)
            path.with_name(path.name + ".part").unlink(missing_ok=True)
        raise
    return get_photo(conn, photo_id, user)[0]


def delete_photo(conn: sqlite3.Connection, photo: dict, photos_dir: Path) -> None:
    if not photo["can_delete"]:
        abort(403, description="Only whoever added this photo, the folder’s owner or an admin can delete it.")
    with database.transaction(conn):
        conn.execute("DELETE FROM photos WHERE id = ?", (photo["id"],))
    for path in _files(photo, photos_dir):
        path.unlink(missing_ok=True)


# ---- a photo as the background: your own Homebase, or a dashboard's screen ----

BACKGROUND_KEY = "background"   # in user_preferences, set only here (it needs the checks below)


def background_like(conn: sqlite3.Connection, user_id: int, key: str) -> Optional[int]:
    row = conn.execute("SELECT value FROM user_preferences WHERE user_id = ? AND key = ?", (user_id, key)).fetchone()
    return json.loads(row["value"]) if row else None


def background(conn: sqlite3.Connection, user_id: int) -> Optional[int]:
    return background_like(conn, user_id, BACKGROUND_KEY)


def set_background(conn: sqlite3.Connection, user, data: dict) -> Optional[int]:
    """{"photo_id": id or null, "user_id": a dashboard's id (admins only), else your own}."""
    photo_id, target = data.get("photo_id"), data.get("user_id", user["id"])
    if photo_id is not None and (isinstance(photo_id, bool) or not isinstance(photo_id, int)):
        raise ValidationError("photo_id must be a photo's id, or null for none.")
    if target != user["id"]:
        if user["role"] != "admin":
            abort(403, description="Only an admin can change a dashboard's background.")
        if target not in {d["id"] for d in dashboards(conn)}:
            raise ValidationError("user_id must be a dashboard account.")
    if photo_id is not None:
        _photo_row, folder = get_photo(conn, photo_id, user)
        if target != user["id"] and folder["visibility"] != "public":
            raise ValidationError("A dashboard can only show photos from a shared folder.")
    with database.transaction(conn):
        if photo_id is None:
            conn.execute("DELETE FROM user_preferences WHERE user_id = ? AND key = ?", (target, BACKGROUND_KEY))
        else:
            conn.execute("INSERT INTO user_preferences (user_id, key, value) VALUES (?, ?, ?) "
                         "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value",
                         (target, BACKGROUND_KEY, json.dumps(photo_id)))
    return photo_id


def dashboard_background(conn: sqlite3.Connection, dashboard_id: int) -> Optional[int]:
    """The dashboard's background photo, while its folder is still shared."""
    photo_id = background(conn, dashboard_id)
    if photo_id is None:
        return None
    row = conn.execute("SELECT 1 FROM photos p JOIN photo_folders f ON f.id = p.folder_id "
                       "WHERE p.id = ? AND f.visibility = 'public'", (photo_id,)).fetchone()
    return photo_id if row else None


# ---- your profile photo ----
# Cropped in the browser (Profile → Avatar), kept here as one AVATAR_PX square JPEG
# with no metadata, in the photos folder (so backup.sh copies it) as
# avatar-<user id>-<version>.jpg. A new photo is a new version, so the old address
# never shows the new face from a cache, and files never change once written.

AVATAR_KEY = "avatar_photo"
AVATAR_PX = 256
MAX_AVATAR_BYTES = 10 * 1024 ** 2


def avatar_path(folder: Path, user_id: int, version: int) -> Path:
    return folder / f"avatar-{user_id}-{version}.jpg"


def set_avatar(conn: sqlite3.Connection, user_id: int, data: Optional[bytes], folder: Path) -> Optional[int]:
    """Save a new profile photo (None removes it); returns its version, or None."""
    old = background_like(conn, user_id, AVATAR_KEY)
    version = None
    if data is not None:
        try:
            image = Image.open(io.BytesIO(data))
            if image.format not in FORMATS:   # before turning it upright: the turned copy has no format
                raise ValueError
            image = ImageOps.fit(_rgb(image, AVATAR_PX), (AVATAR_PX, AVATAR_PX), Image.Resampling.LANCZOS)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise ValidationError("That file isn’t a photo Homebase can read.") from None
        version = (old or 0) + 1
        folder.mkdir(parents=True, exist_ok=True)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=JPEG_QUALITY)
        _write(avatar_path(folder, user_id, version), out.getvalue())
    with database.transaction(conn):
        if version is None:
            conn.execute("DELETE FROM user_preferences WHERE user_id = ? AND key = ?", (user_id, AVATAR_KEY))
        else:
            conn.execute("INSERT INTO user_preferences (user_id, key, value) VALUES (?, ?, ?) "
                         "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value",
                         (user_id, AVATAR_KEY, json.dumps(version)))
    if old:
        avatar_path(folder, user_id, old).unlink(missing_ok=True)
    return version


# ---- a dashboard's screensaver ----

_ON_SCREEN = """
    SELECT p.id FROM photos p
    JOIN photo_folders f ON f.id = p.folder_id AND f.visibility = 'public'
    JOIN photo_folder_screens s ON s.folder_id = f.id AND s.user_id = ?
"""


def screen_photos(conn: sqlite3.Connection, dashboard_id: int) -> list[int]:
    """The photos this dashboard rotates: those in the shared folders ticked for it."""
    return [r[0] for r in conn.execute(_ON_SCREEN + " ORDER BY p.id", (dashboard_id,))]


def on_screen(conn: sqlite3.Connection, dashboard_id: int, photo_id: int) -> bool:
    return conn.execute(_ON_SCREEN + " WHERE p.id = ?", (dashboard_id, photo_id)).fetchone() is not None


# ---- a folder as one zip, streamed so it never sits on disk or in memory ----

class _Pipe:
    """What zipfile writes, handed on in pieces. It can't seek, so zipfile uses data descriptors."""

    def __init__(self):
        self.chunks: list[bytes] = []

    def write(self, data) -> int:
        self.chunks.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = b"".join(self.chunks)
        self.chunks.clear()
        return out


def zip_entries(photos: list[dict], photos_dir: Path) -> list[tuple[Path, str]]:
    """(file, name in the zip) for each original, with repeated names numbered."""
    seen: dict[str, int] = {}
    entries = []
    for photo in photos:
        name = photo["name"]
        count = seen.get(name.lower(), 0)
        seen[name.lower()] = count + 1
        if count:
            stem, ext = os.path.splitext(name)
            name = f"{stem} ({count + 1}){ext}"
        entries.append((original_path(photo, photos_dir), name))
    return entries


def zip_stream(entries: list[tuple[Path, str]]) -> Iterator[bytes]:
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as archive:   # photos are compressed already
        for path, name in entries:
            try:
                source = open(path, "rb")
            except FileNotFoundError:
                continue   # deleted while the zip was being made
            with source, archive.open(name, "w", force_zip64=True) as target:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    yield pipe.take()
    yield pipe.take()
