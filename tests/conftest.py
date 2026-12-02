"""Fixtures shared by the tests. This file also makes helpers.py importable."""

import pytest

from homebase import config
from homebase.app import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The app with a fresh database and one administrator."""
    monkeypatch.setattr(config, 'SECRET_KEY', 'test-secret-' * 5)
    app = create_app(tmp_path / 'test.db')
    app.config['TESTING'] = True
    result = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
    assert result.exit_code == 0, result.output
    return app
