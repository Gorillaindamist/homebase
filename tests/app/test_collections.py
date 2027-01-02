"""Collections: photo folders, uploads and their copies, who sees what, the limit, the zip."""
import io
import zipfile

import pillow_heif
import pytest
from PIL import Image

from helpers import activity_log, add_user, admin_session, bearer, sign_in
from homebase.features import collections

GPS_IFD = 0x8825


def photo(fmt='JPEG', size=(3000, 2000), gps=True):
    image = Image.new('RGB', size, (200, 120, 40))
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = '2026:12:18 14:05:00'
    if gps:
        exif.get_ifd(GPS_IFD)[2] = (40.0, 1.0, 2.0)
    out = io.BytesIO()
    if fmt == 'HEIF':
        pillow_heif.from_pillow(image).save(out, quality=50, exif=exif.tobytes())
    else:
        image.save(out, fmt, exif=exif.tobytes())
    return out.getvalue()


@pytest.fixture
def house(app):
    admin = admin_session(app)
    jamie = add_user(app, admin, 'jamie')
    alex = add_user(app, admin, 'alex')
    return {'admin': admin, 'jamie': bearer(jamie['key']), 'alex': bearer(alex['key'])}


def call(app, who, method, path, **kwargs):
    return app.test_client(use_cookies=False).open(path, method=method, headers=who, **kwargs)


def folder(app, who, name='Christmas', visibility='public'):
    made = call(app, who, 'POST', '/api/collections', json={'name': name, 'visibility': visibility})
    assert made.status_code == 201, made.json
    return made.json


def upload(app, who, folder_id, data, name='IMG_0001.jpg'):
    return call(app, who, 'POST', f'/api/collections/{folder_id}/photos',
                data={'photo': (io.BytesIO(data), name)}, content_type='multipart/form-data')


def test_upload_keeps_the_original_and_makes_copies_without_location(app, house):
    box = folder(app, house['jamie'])
    original = photo()
    made = upload(app, house['jamie'], box['id'], original)
    assert made.status_code == 201, made.json
    p = made.json
    assert (p['extension'], p['mime'], p['width'], p['height'], p['taken_at']) == (
        'jpg', 'image/jpeg', 3000, 2000, '2026-12-18T14:05:00Z')
    got = call(app, house['alex'], 'GET', f"/api/photos/{p['id']}/original")
    assert got.data == original   # exact, location included
    view = Image.open(io.BytesIO(call(app, house['alex'], 'GET', f"/api/photos/{p['id']}/view").data))
    thumb = Image.open(io.BytesIO(call(app, house['alex'], 'GET', f"/api/photos/{p['id']}/thumb").data))
    assert view.size == (2560, 1707) and max(thumb.size) == collections.THUMB_PX
    assert not view.getexif() and not thumb.getexif()
    for kind in ('thumb', 'view', 'original'):
        got = call(app, house['alex'], 'GET', f"/api/photos/{p['id']}/{kind}")
        assert got.headers['Cache-Control'] == 'private, max-age=86400', kind
    assert call(app, house['alex'], 'GET', '/api/photos/999/view').headers['Cache-Control'] == 'no-store'
    assert call(app, house['jamie'], 'GET', '/api/collections').json['storage']['used_bytes'] == p['stored_bytes']
    assert activity_log(app, 'photo.upload')


def test_a_big_sideways_photo_keeps_its_real_size_and_its_copies_stand_up():
    image = Image.new('RGB', (6000, 5400), 'red')
    image.paste('blue', (0, 0, 3000, 5400))   # left half blue; turned clockwise, the top half
    exif = Image.Exif()
    exif[0x0112] = 6
    out = io.BytesIO()
    image.save(out, 'JPEG', exif=exif.tobytes())
    got = collections.read_photo(out.getvalue())
    assert (got['width'], got['height']) == (5400, 6000)
    for kind, size in (('view', (2304, 2560)), ('thumb', (432, 480))):
        copy = Image.open(io.BytesIO(got[kind]))
        assert copy.size == size and not copy.getexif()
        assert copy.getpixel((size[0] // 2, 10))[2] > 200 and copy.getpixel((size[0] // 2, size[1] - 10))[0] > 200


def test_a_small_file_that_unpacks_huge_is_refused(app, house):
    out = io.BytesIO()
    Image.new('1', (9000, 9000)).save(out, 'PNG')
    box = folder(app, house['jamie'])
    for refused in (upload(app, house['jamie'], box['id'], out.getvalue(), 'x.png'),
                    call(app, house['jamie'], 'PUT', '/api/auth/me/photo', data={'photo': (io.BytesIO(out.getvalue()), 'x.png')},
                         content_type='multipart/form-data')):
        assert refused.status_code == 400 and 'megapixels' in refused.json['error'], refused.json


def test_heic_gets_a_jpeg_copy(app, house):
    box = folder(app, house['jamie'])
    made = upload(app, house['jamie'], box['id'], photo('HEIF', (800, 600)), 'IMG_0002.HEIC')
    assert made.status_code == 201, made.json
    assert (made.json['extension'], made.json['mime'], made.json['name']) == ('heic', 'image/heic', 'IMG_0002.heic')
    view = call(app, house['jamie'], 'GET', f"/api/photos/{made.json['id']}/view")
    assert Image.open(io.BytesIO(view.data)).format == 'JPEG'


@pytest.mark.parametrize('data', [b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', b'not a photo', photo('BMP')])
def test_only_photos(app, house, tmp_path, data):
    box = folder(app, house['jamie'])
    refused = upload(app, house['jamie'], box['id'], data, 'x.svg')
    assert refused.status_code == 400
    assert not (tmp_path / 'photos').exists() or not any((tmp_path / 'photos').iterdir())


def test_private_folders_stay_private(app, house):
    mine = folder(app, house['jamie'], 'Just me', 'private')
    p = upload(app, house['jamie'], mine['id'], photo(size=(100, 100))).json
    assert [f['name'] for f in call(app, house['alex'], 'GET', '/api/collections').json['folders']] == []
    for path in (f"/api/collections/{mine['id']}", f"/api/photos/{p['id']}/original", f"/api/collections/{mine['id']}/zip"):
        assert call(app, house['alex'], 'GET', path).status_code == 404
    assert upload(app, house['alex'], mine['id'], photo(size=(100, 100))).status_code == 404


def test_who_may_change_and_delete(app, house):
    box = folder(app, house['jamie'])
    jamies = upload(app, house['jamie'], box['id'], photo(size=(100, 100))).json
    alexs = upload(app, house['alex'], box['id'], photo(size=(100, 100))).json   # anyone who sees it adds
    assert call(app, house['alex'], 'PATCH', f"/api/collections/{box['id']}", json={'name': 'Mine now'}).status_code == 403
    assert call(app, house['alex'], 'DELETE', f"/api/photos/{jamies['id']}").status_code == 403
    assert call(app, house['alex'], 'DELETE', f"/api/photos/{alexs['id']}").status_code == 204
    assert call(app, house['admin'], 'DELETE', f"/api/photos/{jamies['id']}").status_code == 204
    assert call(app, house['alex'], 'DELETE', f"/api/collections/{box['id']}").status_code == 403
    assert call(app, house['jamie'], 'DELETE', f"/api/collections/{box['id']}").status_code == 204


def test_deleting_a_folder_deletes_its_files(app, house, tmp_path):
    box = folder(app, house['jamie'])
    upload(app, house['jamie'], box['id'], photo(size=(100, 100)))
    assert len(list((tmp_path / 'photos').iterdir())) == 3
    call(app, house['jamie'], 'DELETE', f"/api/collections/{box['id']}")
    assert list((tmp_path / 'photos').iterdir()) == []


def test_screens_only_for_dashboards_and_public_folders(app, house):
    kitchen = add_user(app, house['admin'], 'kitchen', role='dashboard')
    box = folder(app, house['jamie'])
    path = f"/api/collections/{box['id']}"
    assert call(app, house['jamie'], 'PATCH', path, json={'screens': [kitchen['id']]}).json['screens'] == [kitchen['id']]
    jamie_id = call(app, house['jamie'], 'GET', '/api/auth/me').json['user']['id']
    assert call(app, house['jamie'], 'PATCH', path, json={'screens': [jamie_id]}).status_code == 400
    assert call(app, house['jamie'], 'PATCH', path, json={'visibility': 'private'}).json['screens'] == []
    listed = call(app, house['jamie'], 'GET', '/api/collections').json
    assert listed['dashboards'] == [{'id': kitchen['id'], 'name': 'kitchen', 'background': None}]
    screen = sign_in(app, 'kitchen')
    assert screen.get('/api/collections').status_code == 403


def test_the_limit(app, house):
    box = folder(app, house['jamie'])
    assert call(app, house['jamie'], 'PUT', '/api/collections/limit', json={'limit_gb': 1}).status_code == 403
    small = call(app, house['admin'], 'PUT', '/api/collections/limit', json={'limit_gb': 0.000001})
    assert small.json['limit_gb'] == 0.000001
    refused = upload(app, house['jamie'], box['id'], photo(size=(300, 300)))
    assert refused.status_code == 400 and 'Photos are full' in refused.json['error']
    back = call(app, house['admin'], 'PUT', '/api/collections/limit', json={'limit_gb': None}).json
    assert back['limit_gb'] is None and back['limit_bytes'] == int(back['total_bytes'] * collections.DEFAULT_SHARE)
    assert call(app, house['admin'], 'PUT', '/api/collections/limit', json={'limit_gb': -1}).status_code == 400


def test_admins_hear_when_photos_pass_ninety_percent(app, house):
    box = folder(app, house['jamie'])
    first = upload(app, house['jamie'], box['id'], photo(size=(100, 100))).json['stored_bytes']
    call(app, house['admin'], 'PUT', '/api/collections/limit', json={'limit_gb': first * 2.1 / 1024 ** 3})
    upload(app, house['jamie'], box['id'], photo(size=(100, 100)))
    kinds = [n['kind'] for n in call(app, house['admin'], 'GET', '/api/notifications').json['items']]
    assert kinds.count('photos') == 1


def test_zip_has_every_original_with_unique_names(app, house):
    box = folder(app, house['jamie'])
    one, two = photo(size=(100, 100)), photo(size=(120, 100))
    upload(app, house['jamie'], box['id'], one, 'IMG.jpg')
    upload(app, house['jamie'], box['id'], two, 'img.JPG')
    got = call(app, house['alex'], 'GET', f"/api/collections/{box['id']}/zip")
    assert got.mimetype == 'application/zip' and 'Christmas.zip' in got.headers['Content-Disposition']
    archive = zipfile.ZipFile(io.BytesIO(got.data))
    assert archive.namelist() == ['IMG.jpg', 'img (2).jpg']
    assert [archive.read(n) for n in archive.namelist()] == [one, two]


def test_zip_of_chosen_photos(app, house):
    box = folder(app, house['jamie'])
    first = upload(app, house['jamie'], box['id'], photo(size=(100, 100)), 'a.jpg').json
    upload(app, house['jamie'], box['id'], photo(size=(120, 100)), 'b.jpg')
    other = folder(app, house['jamie'], 'Other')
    elsewhere = upload(app, house['jamie'], other['id'], photo(size=(100, 100)), 'c.jpg').json
    got = call(app, house['alex'], 'GET', f"/api/collections/{box['id']}/zip?ids={first['id']},{elsewhere['id']}")
    assert zipfile.ZipFile(io.BytesIO(got.data)).namelist() == ['a.jpg']   # only this folder's
    assert call(app, house['alex'], 'GET', f"/api/collections/{box['id']}/zip?ids=x").status_code == 400


def test_a_dashboard_rotates_only_its_shared_folders(app, house):
    kitchen = add_user(app, house['admin'], 'kitchen', role='dashboard')
    add_user(app, house['admin'], 'garage', role='dashboard')
    ticked = folder(app, house['jamie'], 'Ticked')
    other = folder(app, house['jamie'], 'Not ticked')
    shown = upload(app, house['jamie'], ticked['id'], photo(size=(100, 100))).json
    hidden = upload(app, house['jamie'], other['id'], photo(size=(100, 100))).json
    call(app, house['jamie'], 'PATCH', f"/api/collections/{ticked['id']}", json={'screens': [kitchen['id']]})
    screen, garage = sign_in(app, 'kitchen'), sign_in(app, 'garage')
    assert screen.get('/api/dashboard/photos').json == {'photos': [shown['id']]}
    assert garage.get('/api/dashboard/photos').json == {'photos': []}
    got = screen.get(f"/api/dashboard/photos/{shown['id']}")
    assert got.status_code == 200 and not Image.open(io.BytesIO(got.data)).getexif()   # the copy, no location
    assert screen.get(f"/api/dashboard/photos/{hidden['id']}").status_code == 404
    assert garage.get(f"/api/dashboard/photos/{shown['id']}").status_code == 404
    call(app, house['jamie'], 'PATCH', f"/api/collections/{ticked['id']}", json={'visibility': 'private'})
    assert screen.get('/api/dashboard/photos').json == {'photos': []}   # private: off every screen


def test_a_photo_as_your_background(app, house):
    mine = folder(app, house['jamie'], 'Mine', 'private')
    p = upload(app, house['jamie'], mine['id'], photo(size=(100, 100))).json
    put = lambda who, body: call(app, who, 'PUT', '/api/collections/background', json=body)
    assert put(house['jamie'], {'photo_id': p['id']}).json == {'photo_id': p['id']}
    assert call(app, house['jamie'], 'GET', '/api/preferences').json['background'] == p['id']
    assert call(app, house['alex'], 'GET', '/api/preferences').json['background'] is None
    assert put(house['alex'], {'photo_id': p['id']}).status_code == 404   # can't see it
    assert put(house['jamie'], {'photo_id': None}).json == {'photo_id': None}
    assert call(app, house['jamie'], 'GET', '/api/preferences').json['background'] is None
    assert put(house['jamie'], {'photo_id': 'x'}).status_code == 400


def test_a_dashboards_background(app, house):
    kitchen = add_user(app, house['admin'], 'kitchen', role='dashboard')
    jamie_id = call(app, house['jamie'], 'GET', '/api/auth/me').json['user']['id']
    shared = folder(app, house['admin'], 'Shared')
    private = folder(app, house['admin'], 'Private', 'private')
    p = upload(app, house['admin'], shared['id'], photo(size=(100, 100))).json
    secret = upload(app, house['admin'], private['id'], photo(size=(100, 100))).json
    put = lambda who, body: call(app, who, 'PUT', '/api/collections/background', json=body)
    screen = sign_in(app, 'kitchen')
    assert screen.get('/api/dashboard/background').status_code == 404
    assert put(house['jamie'], {'photo_id': p['id'], 'user_id': kitchen['id']}).status_code == 403
    assert put(house['admin'], {'photo_id': p['id'], 'user_id': jamie_id}).status_code == 400   # not a screen
    assert put(house['admin'], {'photo_id': secret['id'], 'user_id': kitchen['id']}).status_code == 400
    assert put(house['admin'], {'photo_id': p['id'], 'user_id': kitchen['id']}).status_code == 200
    assert screen.get('/api/dashboard/background').mimetype == 'image/jpeg'
    listed = call(app, house['admin'], 'GET', '/api/collections').json['dashboards']
    assert listed[0]['background'] == p['id']
    call(app, house['admin'], 'PATCH', f"/api/collections/{shared['id']}", json={'visibility': 'private'})
    assert screen.get('/api/dashboard/background').status_code == 404   # private now: off the screen


def test_a_profile_photo(app, house, tmp_path):
    put = lambda data: call(app, house['jamie'], 'PUT', '/api/auth/me/photo',
                            data={'photo': (io.BytesIO(data), 'me.jpg')}, content_type='multipart/form-data')
    made = put(photo(size=(800, 600)))
    assert made.status_code == 200, made.json
    first = made.json['avatar_photo']
    me = call(app, house['jamie'], 'GET', '/api/auth/me').json
    assert me['preferences']['avatar_photo'] == first == 1
    got = call(app, house['alex'], 'GET', f"/api/avatars/{me['user']['id']}/1")   # others see it
    shown = Image.open(io.BytesIO(got.data))
    assert shown.size == (collections.AVATAR_PX,) * 2 and not shown.getexif()
    assert put(photo(size=(300, 300))).json['avatar_photo'] == 2
    assert call(app, house['alex'], 'GET', f"/api/avatars/{me['user']['id']}/1").status_code == 404   # the old one goes
    assert put(b'<svg/>').status_code == 400
    assert call(app, house['jamie'], 'DELETE', '/api/auth/me/photo').json == {'avatar_photo': None}
    assert not list((tmp_path / 'photos').glob('avatar-*'))
