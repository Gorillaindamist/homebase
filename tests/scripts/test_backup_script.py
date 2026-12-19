"""backup.sh: how many backups it keeps, with a fake docker on PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OLD = [f'homebase-auto-2026010{day}-031500.db' for day in range(1, 6)]
KEYS = ('.vapid.pem', '.ca.key', '.ca.crt')


@pytest.fixture
def backup(tmp_path):
    folder, fake = tmp_path / 'homebase', tmp_path / 'fake'
    (folder / 'backups').mkdir(parents=True)
    fake.mkdir()
    shutil.copy2(ROOT / 'backup.sh', folder)
    # "docker exec homebase test -f PATH" succeeds only with FAKE_KEY set (an install with a push
    # key) for the push key, and with FAKE_CA set (Homebase's own CA made) for the CA's files.
    # FAKE_PHOTOS: a folder standing in for the container's photos (ls and tar read it).
    (fake / 'docker').write_text('#!/bin/sh\nif [ "$1 $3" = "exec test" ]; then\n'
                                 '  case "$5" in *vapid*) [ -n "$FAKE_KEY" ];; *photos) [ -n "$FAKE_PHOTOS" ];;'
                                 ' *) [ -n "$FAKE_CA" ];; esac; exit $?\nfi\n'
                                 'case "$1 $3 $5" in "exec sh "*photos*) sh -c "$(echo "$5" | sed "s#/app/data/photos#$FAKE_PHOTOS#")"; exit;; esac\n'
                                 'if [ "$1 $2" = "exec -i" ]; then tar -cf - -C "$FAKE_PHOTOS" -T -; exit; fi\n'
                                 '[ "$1" != cp ] || echo "data from $2" > "$3"\n')
    (fake / 'docker').chmod(0o755)
    for age, name in enumerate(reversed(OLD), start=1):
        (folder / 'backups' / name).write_text('old')
        os.utime(folder / 'backups' / name, (1_700_000_000 - age * 86400,) * 2)
    (folder / 'backups' / 'before-the-move.db').write_text('mine')

    runs = []

    def run(env_file=None, **env):
        runs.append(1)
        if env_file is not None:
            (folder / '.env').write_text(env_file)
        clean = {k: v for k, v in os.environ.items() if k not in ('KEEP', 'CONTAINER', 'FAKE_KEY', 'FAKE_CA', 'FAKE_PHOTOS')}
        result = subprocess.run(['bash', str(folder / 'backup.sh')], check=True, capture_output=True, text=True,
                                env={**clean, 'PATH': f'{fake}:{os.environ["PATH"]}', **env})
        assert 'backup ok' in result.stdout
        names = {p.name for p in (folder / 'backups').iterdir() if not p.name.endswith(KEYS) and p.name != 'photos'}
        assert 'before-the-move.db' in names   # never pruned
        kept = sorted(names & set(OLD))
        # Plus the new one: one per run, as two runs a second apart get two names (backups are named to the second).
        assert 1 <= len(names) - len(kept) - 1 <= len(runs)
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
    assert new_key.read_text() == 'data from homebase:/app/data/push/vapid_private.pem\n'
    assert oct(new_key.stat().st_mode & 0o777) == '0o600'
    assert not list(folder.glob('*.ca.*'))     # no CA made


def test_copies_homebases_ca_and_prunes_it_with_its_database(backup, tmp_path):
    folder = tmp_path / 'homebase' / 'backups'
    for name in OLD:
        for end in ('.ca.key', '.ca.crt'):
            (folder / name.replace('.db', end)).write_text('old')
    kept, _ = backup('BACKUP_KEEP=3\n', FAKE_CA='1')
    new_db = [p.name for p in folder.glob('homebase-auto-*.db') if p.name not in OLD]
    for end, inside in (('.ca.key', 'ca.key'), ('.ca.crt', 'ca.crt')):
        copies = sorted(p.name for p in folder.iterdir() if p.name.endswith(end))
        assert copies == sorted(n.replace('.db', end) for n in kept + new_db)
        new = folder / new_db[0].replace('.db', end)
        assert new.read_text() == f'data from homebase:/app/data/https/{inside}\n'
        assert oct(new.stat().st_mode & 0o777) == '0o600'
    assert not list(folder.glob('*.vapid.pem'))  # no push key on this install


def test_no_key_without_phone_notifications(backup, tmp_path):
    backup()
    assert not [p for p in (tmp_path / 'homebase' / 'backups').iterdir() if p.name.endswith(KEYS)]


def test_photos_are_copied_once_and_kept(backup, tmp_path):
    app = tmp_path / 'app-photos'
    app.mkdir()
    for name in ('1.heic', '1.view.jpg', '1.thumb.jpg', '2.jpg.part'):
        (app / name).write_text(name)
    backup(FAKE_PHOTOS=str(app))
    copies = tmp_path / 'homebase' / 'backups' / 'photos'
    assert sorted(p.name for p in copies.iterdir()) == ['1.heic', '1.thumb.jpg', '1.view.jpg']   # not half-written ones
    (copies / '1.heic').write_text('already here')   # not copied again
    (app / '1.heic').unlink()                         # deleted in the app: the backup keeps it
    (app / '3.png').write_text('new')
    backup(FAKE_PHOTOS=str(app))
    assert sorted(p.name for p in copies.iterdir()) == ['1.heic', '1.thumb.jpg', '1.view.jpg', '3.png']
    assert (copies / '1.heic').read_text() == 'already here'


def test_no_photos_folder_without_photos(backup, tmp_path):
    backup()
    assert not (tmp_path / 'homebase' / 'backups' / 'photos').exists()
