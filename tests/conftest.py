"""Fixtures shared by the tests. This file also makes helpers.py importable."""

from functools import partial

import pytest
from werkzeug.security import generate_password_hash

import homebase.cli
import homebase.routes.users
from homebase import config
from homebase.app import create_app


def pytest_configure(config):
    config.addinivalue_line('markers', 'real_password_hashing: hash passwords the way production does')


@pytest.fixture(autouse=True)
def cheap_password_hashing(request, monkeypatch):
    """scrypt costs about 55 ms per hash and per check, most of the suite's time.

    Tests use one round of PBKDF2 instead. test_auth checks the real hashing.
    """
    if request.node.get_closest_marker('real_password_hashing'):
        return
    cheap = partial(generate_password_hash, method='pbkdf2:sha256:1')
    monkeypatch.setattr(homebase.cli, 'generate_password_hash', cheap)
    monkeypatch.setattr(homebase.routes.users, 'generate_password_hash', cheap)


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The app with a fresh database and one administrator."""
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app
