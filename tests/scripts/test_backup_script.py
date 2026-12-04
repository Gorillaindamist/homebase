"""backup.sh: how many backups it keeps, with a fake docker on PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OLD = [f'homebase-auto-2026010{day}-031500.db' for day in range(1, 6)]


@pytest.fixture
def backup(tmp_path):
    folder, fake = tmp_path / 'homebase', tmp_path / 'fake'
    (folder / 'backups').mkdir(parents=True)
    fake.mkdir()
    shutil.copy2(ROOT / 'backup.sh', folder)
    # "docker exec homebase test -f KEY" succeeds only with FAKE_KEY set (an install with a push key).
    (fake / 'docker').write_text('#!/bin/sh\nif [ "$1 $3" = "exec test" ]; then [ -n "$FAKE_KEY" ]; exit $?; fi\n'
                                 '[ "$1" != cp ] || echo data > "$3"\n')
    (fake / 'docker').chmod(0o755)
    for age, name in enumerate(reversed(OLD), start=1):
        (folder / 'backups' / name).write_text('old')
        os.utime(folder / 'backups' / name, (1_700_000_000 - age * 86400,) * 2)
    (folder / 'backups' / 'before-the-move.db').write_text('mine')

    def run(env_file=None, **env):
        if env_file is not None:
            (folder / '.env').write_text(env_file)
        clean = {k: v for k, v in os.environ.items() if k not in ('KEEP', 'CONTAINER', 'FAKE_KEY')}
        result = subprocess.run(['bash', str(folder / 'backup.sh')], check=True, capture_output=True, text=True,
                                env={**clean, 'PATH': f'{fake}:{os.environ["PATH"]}', **env})
        assert 'backup ok' in result.stdout
        names = {p.name for p in (folder / 'backups').iterdir() if not p.name.endswith('.vapid.pem')}
        assert 'before-the-move.db' in names   # never pruned
        kept = sorted(names & set(OLD))
        assert len(names) == len(kept) + 2     # plus the new one
        return kept, result.stderr
    return run


@pytest.mark.parametrize('setting, old_ones_kept', [
    (None, 5), ('SECRET_KEY=x\n', 5), ('BACKUP_KEEP=3\n', 2), ('BACKUP_KEEP="3"  # small disk\r\n', 2),
    ('BACKUP_KEEP=9\nBACKUP_KEEP=1\n', 0), ('# BACKUP_KEEP=1\n', 5), ('BACKUP_KEEP=\n', 5)])
def test_keeps_the_newest(backup, setting, old_ones_kept):
    kept, warning = backup(setting)
    assert kept == OLD[len(OLD) - old_ones_kept:] and warning == ''


def test_the_command_line_wins(backup):
    assert backup('BACKUP_KEEP=9\n', KEEP='2')[0] == OLD[-1:]


@pytest.mark.parametrize('typo', ['0', '-1', 'all', '08', '3 weeks', '99999'])
def test_a_typo_deletes_nothing(backup, typo):
    kept, warning = backup(f'BACKUP_KEEP={typo}\n')
    assert kept == OLD and 'BACKUP_KEEP must be a number' in warning


def test_copies_the_push_key_and_prunes_it_with_its_database(backup, tmp_path):
    folder = tmp_path / 'homebase' / 'backups'
    for name in OLD:   # keys from earlier backups
        (folder / name.replace('.db', '.vapid.pem')).write_text('old key')
    (folder / 'homebase-auto-19990101-000000.vapid.pem').write_text('orphan')
    kept, _ = backup('BACKUP_KEEP=3\n', FAKE_KEY='1')
    keys = sorted(p.name for p in folder.iterdir() if p.name.endswith('.vapid.pem'))
    new_db = sorted(p.name for p in folder.iterdir() if p.name.endswith('.db') and p.name not in OLD
                    and p.name != 'before-the-move.db')
    assert keys == sorted([n.replace('.db', '.vapid.pem') for n in kept + new_db])
    new_key = folder / new_db[0].replace('.db', '.vapid.pem')
    assert new_key.read_text() == 'data\n' and oct(new_key.stat().st_mode & 0o777) == '0o600'


def test_no_key_without_phone_notifications(backup, tmp_path):
    backup()
    assert not list((tmp_path / 'homebase' / 'backups').glob('*.vapid.pem'))
