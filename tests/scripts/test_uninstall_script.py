"""uninstall.sh and install-backups.sh, with fake docker and systemctl on PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

FAKE_DOCKER = r'''#!/usr/bin/env bash
echo "docker $*" >> "$FAKE/calls"
case "$*" in
  inspect*) [ -e "$FAKE/container" ] || exit 1
    case "$*" in
      *working_dir*) cat "$FAKE/container" ;;
      *compose.project*) echo board ;;
      *Mounts*) echo board_homebase-data ;;
      *Config.Image*) echo board-homebase ;;
      *Running*) [ -e "$FAKE/stopped" ] && echo false || echo true ;;
      *Id*) echo abc ;;
    esac ;;
  "volume inspect "*) [ -e "$FAKE/volume" ] ;;
  "exec homebase test -e /app/data/activity.log") ;;
  "exec homebase test"*) exit 1 ;;
  "info -f"*) cat "$FAKE/security" 2>/dev/null ;;
  "cp "*) [ ! -e "$FAKE/fail-cp" ] ;;
esac
'''


class Machine:
    def __init__(self, tmp_path):
        self.folder, self.fake = tmp_path / 'homebase', tmp_path / 'fake'
        self.units = self.fake / 'home/.config/systemd/user'
        self.folder.mkdir()
        self.units.mkdir(parents=True)
        shutil.copy2(ROOT / 'uninstall.sh', self.folder)
        shutil.copytree(ROOT / 'scripts', self.folder / 'scripts')
        self.command(self.fake / 'docker', FAKE_DOCKER)
        self.command(self.fake / 'systemctl', '#!/bin/sh\necho "systemctl $*" >> "$FAKE/calls"\n'
                     '[ "$2" != is-active ] || cat "$FAKE/active" 2>/dev/null\n')
        for name in ('systemd-run', 'loginctl', 'crontab', 'getent'):
            self.command(self.fake / name, '#!/bin/sh\n')
        self.command(self.folder / 'backup.sh', '#!/bin/sh\necho backup >> "$FAKE/calls"\n[ ! -e "$FAKE/fail-backup" ]\n')
        (self.folder / '.env').write_text('COMPOSE_PROJECT_NAME=board\n')
        (self.fake / 'container').write_text(f'{self.folder}\n')
        (self.fake / 'volume').touch()

    def command(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def run(self, script, *answers, ok=True, arguments=()):
        (self.fake / 'calls').write_text('')
        clean = {k: v for k, v in os.environ.items() if k not in ('SUDO_USER', 'CONTAINER', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME')}
        result = subprocess.run(
            ['bash', str(self.folder / script), *arguments], input=''.join(a + '\n' for a in answers),
            capture_output=True, text=True, timeout=30,
            env={**clean, 'PATH': f'{self.fake}:{os.environ["PATH"]}', 'FAKE': str(self.fake),
                 'HOME': str(self.fake / 'home')})
        assert (result.returncode == 0) == ok, result.stdout + result.stderr
        return result.stdout + result.stderr

    def calls(self):
        return (self.fake / 'calls').read_text()

    def removed(self):
        return [line for line in self.calls().splitlines() if ' rm ' in line or 'stop' in line or 'disable' in line]


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


def test_keeps_the_data_unless_told_otherwise(machine):
    output = machine.run('uninstall.sh', 'y', '')
    assert 'still in the Docker volume board_homebase-data' in output
    assert 'volume rm' not in machine.calls()
    assert machine.removed() == [
        'docker stop homebase', 'docker rm -f homebase', 'docker rm -f homebase-checks',
        'docker network rm board_default board_checks',
        'docker image rm board-homebase', 'docker image rm board-homebase:rollback']
    assert (machine.folder / '.env').exists()


def test_deletes_the_data_after_a_last_backup(machine):
    output = machine.run('uninstall.sh', 'y', 'delete')
    calls = machine.calls()
    assert calls.index('\nbackup\n') < calls.index('docker cp homebase:/app/data/activity.log') < \
        calls.index('docker rm -f homebase') < calls.index('docker volume rm board_homebase-data')
    assert 'last backups are in' in output and (machine.folder / 'backups').exists()


@pytest.mark.parametrize('answers', [(), ('',), ('n',), ('y',), ('y', 'y'), ('y', 'DELETE'), ('y', 'yes')])
def test_unclear_answers_change_nothing(machine, answers):
    assert 'nothing was changed' in machine.run('uninstall.sh', *answers, ok=False).lower()
    assert machine.removed() == []


@pytest.mark.parametrize('problem', ['fail-backup', 'fail-cp'])
def test_a_failed_last_backup_removes_nothing(machine, problem):
    (machine.fake / problem).touch()
    assert 'nothing was removed' in machine.run('uninstall.sh', 'y', 'delete', ok=False)
    assert machine.removed() == []


def test_says_so_when_no_backup_is_possible(machine):
    (machine.fake / 'stopped').touch()
    assert 'NO last backup' in machine.run('uninstall.sh', 'y', 'delete')
    assert '\nbackup\n' not in machine.calls()


def test_another_folders_homebase_is_left_alone(machine):
    (machine.fake / 'container').write_text('/srv/homebase\n')
    assert 'runs from /srv/homebase' in machine.run('uninstall.sh', ok=False)
    (machine.fake / 'container').write_text(f'{machine.folder}\n')
    (machine.units / 'homebase-update.service').write_text('WorkingDirectory=/srv/homebase\n')
    machine.run('uninstall.sh', 'y', '')
    assert (machine.units / 'homebase-update.service').exists()


def test_works_when_half_is_already_gone(machine):
    (machine.fake / 'container').unlink()
    machine.run('uninstall.sh', 'y', '')
    (machine.folder / '.env').unlink()
    (machine.fake / 'volume').unlink()
    machine.run('uninstall.sh', 'y')
    assert 'volume rm' not in machine.calls()


def test_nightly_backups_on_and_off_and_uninstalled(machine):
    machine.run('scripts/install-backups.sh')
    service = (machine.units / 'homebase-backup.service').read_text()
    assert f'ExecStart={machine.folder}/backup.sh' in service
    assert 'Persistent=true' in (machine.units / 'homebase-backup.timer').read_text()
    machine.run('scripts/install-backups.sh', arguments=['--remove'])
    assert not machine.units.exists()   # it was empty

    machine.run('scripts/install-backups.sh')
    (machine.fake / 'active').write_text('activating\n')
    assert 'is running' in machine.run('uninstall.sh', 'y', '', ok=False)
    (machine.fake / 'active').unlink()
    stamp = machine.fake / 'home/.local/share/systemd/timers/stamp-homebase-backup.timer'
    stamp.parent.mkdir(parents=True)
    stamp.touch()
    (machine.units / 'other.service').touch()
    (machine.folder / 'update/request').mkdir(parents=True)
    (machine.folder / 'update/request/requested').touch()
    machine.run('uninstall.sh', 'y', '')
    assert [p.name for p in machine.units.iterdir()] == ['other.service']
    assert not stamp.exists() and not (machine.folder / 'update').exists()


@pytest.mark.parametrize('answers, rootless, expected', [
    ((), False, []), (('', ''), False, []), (('n', 'what'), False, []),
    (('y', 'n'), False, ['loginctl disable-linger me']),
    (('n', 'yes'), False, ['gpasswd -d me docker']),
    (('y', 'y'), True, [])])
def test_system_settings_change_only_on_a_clear_yes(machine, answers, rootless, expected):
    machine.command(machine.fake / 'id', '#!/bin/sh\n[ "$1" = -un ] && echo me || echo 1000\n')
    machine.command(machine.fake / 'loginctl', '#!/bin/sh\necho yes\n')
    machine.command(machine.fake / 'getent', '#!/bin/sh\necho docker:x:999:other,me\n')
    machine.command(machine.fake / 'sudo', '#!/bin/sh\necho "sudo $*" >> "$FAKE/calls"\n')
    if rootless:
        (machine.fake / 'security').write_text('[name=seccomp name=rootless]\n')
    machine.run('uninstall.sh', 'y', '', *answers)
    assert [line[5:] for line in machine.calls().splitlines() if line.startswith('sudo ')] == expected


def test_keeps_the_folder_unless_told_otherwise(machine):
    assert 'This folder is still here' in machine.run('uninstall.sh', 'y', '')
    assert (machine.folder / '.env').exists()


def test_deletes_the_folder_after_moving_out_backups_and_settings(machine):
    (machine.folder / 'backups').mkdir()
    (machine.folder / 'backups/homebase-1.db').write_text('db')
    (machine.folder / 'data').mkdir()   # empty: not worth saving
    output = machine.run('uninstall.sh', 'y', '', 'y')
    assert not machine.folder.exists()
    saved, = (machine.fake / 'home').glob('homebase-saved-*')
    assert sorted(p.name for p in saved.iterdir()) == ['.env', 'backups']
    assert (saved / 'backups/homebase-1.db').read_text() == 'db'
    assert 'git clone' in output and './setup.sh' in output
    # The volume is board_homebase-data, which a clone named homebase wouldn't find.
    assert f'copy {saved}/.env into the new folder' in output


def test_a_folder_that_cannot_be_moved_out_of_is_kept(machine):
    (machine.folder / 'backups').mkdir()
    (machine.folder / 'backups/homebase-1.db').write_text('db')
    (machine.fake / 'home').chmod(0o500)
    try:
        assert 'folder is kept' in machine.run('uninstall.sh', 'y', '', 'y', ok=False)
    finally:
        (machine.fake / 'home').chmod(0o700)
    assert (machine.folder / 'backups/homebase-1.db').exists()


def test_warns_about_changes_that_are_not_in_git(machine):
    subprocess.run(['git', 'init', '-q', str(machine.folder)], check=True)
    (machine.folder / 'mine.txt').write_text('notes')
    output = machine.run('uninstall.sh', 'y', '')
    assert 'would be lost' in output and 'mine.txt' in output
    assert machine.folder.exists()
