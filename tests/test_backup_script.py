"""backup.sh: how many backups it keeps, with a fake docker on PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD = [f'homebase-auto-2026010{day}-031500.db' for day in range(1, 6)]


@pytest.fixture
def backup(tmp_path):
    folder, fake = tmp_path / 'homebase', tmp_path / 'fake'
    (folder / 'backups').mkdir(parents=True)
    fake.mkdir()
    shutil.copy2(ROOT / 'backup.sh', folder)
    (fake / 'docker').write_text('#!/bin/sh\n[ "$1" != cp ] || echo data > "$3"\n')
    (fake / 'docker').chmod(0o755)
    for age, name in enumerate(reversed(OLD), start=1):
        (folder / 'backups' / name).write_text('old')
        os.utime(folder / 'backups' / name, (1_700_000_000 - age * 86400,) * 2)
    (folder / 'backups' / 'before-the-move.db').write_text('mine')

    def run(env_file=None, **env):
        if env_file is not None:
            (folder / '.env').write_text(env_file)
        clean = {k: v for k, v in os.environ.items() if k not in ('KEEP', 'CONTAINER')}
        result = subprocess.run(['bash', str(folder / 'backup.sh')], check=True, capture_output=True, text=True,
                                env={**clean, 'PATH': f'{fake}:{os.environ["PATH"]}', **env})
        assert 'backup ok' in result.stdout
        names = {p.name for p in (folder / 'backups').iterdir()}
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
