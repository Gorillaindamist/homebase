"""Open pages and Home Screen apps reloading after an update (system/version.py)."""

import re

from helpers import key_for
from homebase.system import version
from push_helpers import browser

HEADER = version.HEADER


def test_the_version_is_stable_and_follows_the_code(tmp_path):
    for folder in ('static/js', 'templates'):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / 'static/js/app.js').write_text('one')
    (tmp_path / 'templates/index.html').write_text('<html>')
    first = version.build_id(tmp_path, {'sha': 'a' * 40})
    assert first == version.build_id(tmp_path, {'sha': 'a' * 40})      # the same in every worker
    assert first != version.build_id(tmp_path, {'sha': 'b' * 40})      # a new commit
    (tmp_path / 'static/js/app.js').write_text('two')
    assert first != version.build_id(tmp_path, {'sha': 'a' * 40})      # an edit not committed yet
    (tmp_path / 'static/js/app.js:Zone.Identifier').write_text('windows download marker')
    second = version.build_id(tmp_path, {'sha': 'a' * 40})
    (tmp_path / 'static/js/app.js:Zone.Identifier').write_text('changed')
    assert second == version.build_id(tmp_path, {'sha': 'a' * 40})
    assert re.fullmatch(r'[0-9a-f]{16}', version.build_id(tmp_path, None))


def test_every_answer_says_which_version_runs(app):
    build = app.config['BUILD_ID']
    client = app.test_client()
    for path in ('/login', '/manifest.webmanifest', '/sw.js', '/api/auth/csrf', '/static/js/core/api.js', '/nope'):
        assert client.get(path).headers[HEADER] == build, path
    signed_in = browser(app, 'admin', 'password-12345')
    assert signed_in.get('/').headers[HEADER] == build
    assert signed_in.get('/api/cards').headers[HEADER] == build


def test_pages_carry_the_version_they_were_made_with(app):
    build = app.config['BUILD_ID']
    login = app.test_client().get('/login').data.decode()
    board = browser(app, 'admin', 'password-12345').get('/').data.decode()
    for page in (login, board):
        assert f'<meta name="homebase-version" content="{build}">' in page


def test_an_old_page_cant_change_anything(app):
    admin = browser(app, 'admin', 'password-12345')
    old = {HEADER: 'an-older-version'}
    refused = admin.post('/api/cards', json={'title': 'Made on the old version'}, headers=old)
    assert refused.status_code == 409
    assert refused.json['reload'] is True and 'Reload' in refused.json['error']
    assert admin.get('/api/cards').json == []                      # nothing was saved
    assert admin.get('/api/cards', headers=old).status_code == 200  # reading is fine
    current = {HEADER: app.config['BUILD_ID']}
    assert admin.post('/api/cards', json={'title': 'Fine'}, headers=current).status_code == 201
    assert admin.post('/api/cards', json={'title': 'No header, like before'}).status_code == 201


def test_signing_in_and_out_work_from_an_old_page(app):
    client = app.test_client()
    old = {HEADER: 'an-older-version'}
    token = client.get('/api/auth/csrf').json['csrf_token']
    login = client.post('/api/auth/login', json={'username': 'admin', 'password': 'password-12345'},
                        headers={**old, 'X-CSRF-Token': token})
    assert login.status_code == 200
    assert client.post('/api/auth/logout', headers={**old, 'X-CSRF-Token': login.json['csrf_token']}).status_code == 204


def test_api_keys_are_never_affected(app):
    client = app.test_client(use_cookies=False)
    headers = {'Authorization': f"Bearer {key_for(app, 'admin')}"}
    assert client.post('/api/cards', json={'title': 'From an AI'}, headers=headers).status_code == 201
