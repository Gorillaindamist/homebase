"""setup.sh, run against a throwaway folder with fake system commands on PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Logs each call. Behavior comes from files in $FAKE.
FAKE_DOCKER = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case "$*" in
  info) [ ! -e "$FAKE/denied" ] || { echo "permission denied while trying to connect" >&2; exit 1; } ;;
  "volume inspect "*) grep -qx "$3" "$FAKE/volumes" ;;
  inspect*working_dir*) cat "$FAKE/installed-in" ;;
  inspect*compose.project*) cat "$FAKE/project" ;;
  inspect*Running*) [ -e "$FAKE/running" ] && echo true ;;
  "compose up"*) [ ! -e "$FAKE/fail-up" ] ;;
  *"SELECT COUNT"*) cat "$FAKE/users" ;;
  *create-admin*) IFS= read -r password; echo "password $password" >> "$FAKE/calls"; [ "$password" != short ] ;;
  *fingerprint*) echo "  AB:CD" ;;
esac
'''


class Machine:
    def __init__(self, tmp_path):
        self.folder, self.fake = tmp_path / 'My Board', tmp_path / 'fake'
        for path in (self.folder / 'scripts', self.fake):
            path.mkdir(parents=True)
        for name in ('setup.sh', '.env.example', 'docker-compose.yml'):
            shutil.copy2(ROOT / name, self.folder)
        self.command('docker', FAKE_DOCKER)
        for name in ('systemctl', 'loginctl', 'sudo', 'ip', 'uname', 'crontab'):
            answer = {'loginctl': 'echo yes', 'uname': 'echo server',
                      'ip': 'echo "1.1.1.1 via 10.0.0.1 dev eth0 src 10.0.0.5 uid 1000"'}.get(name, '')
            self.command(name, f'#!/bin/sh\necho "{name} $*" >> "$FAKE/calls"\n{answer}\n')
        self.script('scripts/install-updater.sh', 'echo installer >> "$FAKE/calls"')
        self.script('scripts/install-backups.sh', 'echo "install-backups $*" >> "$FAKE/calls"')
        self.script('backup.sh', 'echo backup >> "$FAKE/calls"')
        (self.fake / 'volumes').write_text('')
        (self.fake / 'users').write_text('0\n')
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.folder)], check=True)

    def command(self, name, text):
        (self.fake / name).write_text(text)
        (self.fake / name).chmod(0o755)

    def script(self, name, body):
        (self.folder / name).write_text(f'#!/usr/bin/env bash\n{body}\n')
        (self.folder / name).chmod(0o755)

    def run(self, *answers, ok=True, **env):
        (self.fake / 'calls').write_text('')
        clean = {k: v for k, v in os.environ.items() if k not in ('SUDO_USER', 'COMPOSE_FILE', 'HTTPS_PORT', 'CONTAINER', 'XDG_CONFIG_HOME')}
        result = subprocess.run(
            ['bash', str(self.folder / 'setup.sh')], input=''.join(a + '\n' for a in answers),
            capture_output=True, text=True, timeout=30,
            env={**clean, 'PATH': f'{self.fake}:{os.environ["PATH"]}', 'FAKE': str(self.fake),
                 'HOME': str(self.fake / 'home'), **env})
        assert (result.returncode == 0) == ok, result.stdout + result.stderr
        # Nothing half-done is left behind.
        assert sorted(p.name for p in self.folder.glob('.env*')) in (['.env', '.env.example'], ['.env.example'])
        return result.stdout + result.stderr

    def env(self):
        lines = (self.folder / '.env').read_text().splitlines()
        pairs = [line.split('=', 1) for line in lines if line and not line.startswith('#')]
        assert len(pairs) == len(dict(pairs)), 'a setting is there twice'
        return dict(pairs)

    def calls(self):
        return (self.fake / 'calls').read_text()


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


def test_a_first_install_with_the_suggestions(machine):
    output = machine.run('', '', '', '', '', '', 'a-long-password')
    env = machine.env()
    assert len(env.pop('SECRET_KEY')) == 48
    assert env == {'COMPOSE_PROJECT_NAME': 'homebase', 'TIMEZONE': 'America/Chicago', 'BACKUP_KEEP': '14'}
    assert (machine.folder / '.env').stat().st_mode & 0o777 == 0o600
    assert 'http://10.0.0.5:8080' in output
    assert 'create-admin admin' in machine.calls() and 'password a-long-password' in machine.calls()
    assert 'first one worked' in output and 'systemctl --user start homebase-backup.service' in machine.calls()
    assert 'installer' not in machine.calls() and 'sudo' not in machine.calls()


@pytest.mark.parametrize('answer, expected', [
    ('', 'America/Chicago'), ('1', 'America/Chicago'), ('2', 'America/New_York'), ('3', 'America/Denver'),
    ('4', 'America/Los_Angeles'), ('5', 'UTC'), ('Europe/London', 'Europe/London')])
def test_time_zones(machine, answer, expected):
    machine.run(answer, '', '', '', '', '', 'a-long-password')
    assert machine.env()['TIMEZONE'] == expected
    (machine.fake / 'users').write_text('1\n')
    machine.run('', '', '', '', '')   # the current one is the suggestion next time
    assert machine.env()['TIMEZONE'] == expected


def test_everything_on(machine):
    output = machine.run('UTC', 'y', '', '', 'y', 'me@myhome.org', 'y', 'y', '', 'owner', 'a-long-password')
    env = machine.env()
    assert (env['HTTPS_PORT'], env['HTTPS_HOSTS']) == ('9443', '10.0.0.5,server')
    assert env['PUSH_CONTACT'] == 'mailto:me@myhome.org' and 'Phone notifications are on' in output
    assert env['UI_UPDATES'] == 'true'
    assert env['COMPOSE_FILE'] == 'docker-compose.yml:docker-compose.updates.yml'
    assert 'https://10.0.0.5:9443' in output and 'https://server:9443' in output and 'AB:CD' in output
    # The container can't start without the folders the installer makes.
    assert machine.calls().index('installer') < machine.calls().index('compose up')


def test_running_it_again_keeps_the_settings_and_the_data(machine):
    machine.run('', 'y', '9444', 'board.lan', '', 'y', '', '30', '', 'a-long-password')
    with (machine.folder / '.env').open('a') as env:
        env.write('ARCHIVE_AFTER_DAYS=90\n')
    before = machine.env()
    (machine.fake / 'users').write_text('3\n')
    (machine.fake / 'running').touch()
    output = machine.run('', '', '', '', '', '', '', '')
    assert machine.env() == before and before['BACKUP_KEEP'] == '30'
    assert 'create-admin' not in machine.calls()
    assert machine.calls().index('\nbackup\n') < machine.calls().index('compose build')
    assert 'board.lan:9444' in output

    machine.run('', 'n', 'n', '', '')   # HTTPS and Update now off again
    env = machine.env()
    assert not {'HTTPS_PORT', 'UI_UPDATES', 'COMPOSE_FILE'} & set(env)
    assert env['SECRET_KEY'] == before['SECRET_KEY'] and env['ARCHIVE_AFTER_DAYS'] == '90'


def test_phone_notifications_are_offered_with_https(machine):
    machine.run('', 'y', '', '', 'y', 'mailto:me@myhome.org', '', '', '', '', 'a-long-password')
    assert machine.env()['PUSH_CONTACT'] == 'mailto:me@myhome.org'
    (machine.fake / 'users').write_text('1\n')
    machine.run('', '', '', '', '', '', '', '', '')   # the current address is the suggestion
    assert machine.env()['PUSH_CONTACT'] == 'mailto:me@myhome.org'
    # Without HTTPS_PORT it may be served through Tailscale or a proxy, so it stays.
    output = machine.run('', 'n', '', '', '')
    assert machine.env()['PUSH_CONTACT'] == 'mailto:me@myhome.org' and 'Phone notifications are on' not in output
    machine.run('', 'y', '', '', 'n', '', '', '')
    assert 'PUSH_CONTACT' not in machine.env()


def test_a_hand_written_env_is_understood(machine):
    (machine.folder / '.env').write_text(
        f'SECRET_KEY="{"s" * 40}"\nTIMEZONE=UTC\nTIMEZONE="Europe/Paris"  # home\nPORT=9443\n'
        'COMPOSE_FILE=docker-compose.yml:mine.yml:docker-compose.updates.yml\nUI_UPDATES=true\n')
    machine.run('', '', 'n', '', '', '', 'a-long-password')
    env = machine.env()
    assert env['TIMEZONE'] == 'Europe/Paris' and env['SECRET_KEY'] == f'"{"s" * 40}"'
    assert env['COMPOSE_FILE'] == 'docker-compose.yml:mine.yml' and 'UI_UPDATES' not in env


@pytest.mark.parametrize('volume, project, expected', [
    ('', '', 'homebase'),
    ('myboard_homebase-data', '', 'myboard'),       # named after the folder, "My Board"
    ('other_homebase-data', 'other', 'other'),      # what the existing container says
])
def test_an_existing_data_volume_is_kept(machine, volume, project, expected):
    (machine.fake / 'volumes').write_text(volume + '\n')
    (machine.fake / 'project').write_text(project)
    output = machine.run('', '', '', '', '', '', 'a-long-password')
    assert machine.env()['COMPOSE_PROJECT_NAME'] == expected
    assert ('Keeping the existing data' in output) == bool(volume)


def test_bad_answers_are_asked_again(machine):
    machine.run('9', 'Mars/Base', '../../etc/passwd', 'UTC', 'maybe', 'y', '80', 'x', '9443', 'https://board', 'board:9443',
                'board, 10.0.0.9',
                'y', 'me', 'me@myhome.example', 'https://myhome.org/path', 'https://myhome.org/', 'n', 'y', '0', 'all', '7', 'admin', 'short', 'y', 'admin', 'a-long-password')
    env = machine.env()
    assert env['TIMEZONE'] == 'UTC' and env['HTTPS_PORT'] == '9443' and env['HTTPS_HOSTS'] == 'board,10.0.0.9'
    assert env['BACKUP_KEEP'] == '7' and env['PUSH_CONTACT'] == 'https://myhome.org'
    assert machine.calls().count('create-admin') == 2


def test_stops_before_changing_anything(machine):
    (machine.fake / 'denied').touch()
    assert 'Give your user access' in machine.run('n', ok=False)
    assert 'usermod' not in machine.calls()
    assert 'Restart this machine' in machine.run('y', ok=False)
    assert 'sudo usermod -aG docker' in machine.calls()
    (machine.fake / 'denied').unlink()

    (machine.fake / 'installed-in').write_text('/srv/homebase\n')
    assert 'already set up on this machine, in /srv/homebase' in machine.run(ok=False)
    (machine.fake / 'installed-in').unlink()

    machine.run('UTC', ok=False)   # closed in the middle of the questions
    assert not (machine.folder / '.env').exists()


def test_sudo_is_refused(machine):
    machine.command('id', '#!/bin/sh\necho 0\n')
    assert 'without sudo' in machine.run(ok=False, SUDO_USER='spencer')
    assert machine.calls() == ''


def test_a_failed_update_helper_leaves_a_working_board(machine):
    machine.script('scripts/install-updater.sh', 'echo "no docker for the helper" >&2; exit 1')
    output = machine.run('', '', 'y', '', '', '', 'a-long-password')
    assert 'no docker for the helper' in output and 'left off' in output
    assert not {'UI_UPDATES', 'COMPOSE_FILE'} & set(machine.env())


def test_update_now_is_not_offered_outside_main(machine):
    subprocess.run(['git', '-C', str(machine.folder), 'symbolic-ref', 'HEAD', 'refs/heads/other'], check=True)
    assert 'Skipping Update now' in machine.run('', '', '', '', '', 'a-long-password')


def test_a_failed_backup_or_start_is_reported(machine):
    (machine.fake / 'fail-up').touch()
    assert "didn't start" in machine.run('', '', '', '', '', ok=False)
    (machine.fake / 'running').touch()
    machine.script('backup.sh', 'exit 1')
    assert 'backup failed' in machine.run('', '', '', '', '', ok=False)
    assert 'compose build' not in machine.calls()


def test_nightly_backups_can_be_declined_and_turned_off(machine):
    machine.run('', '', '', 'n', '', 'a-long-password')
    assert 'install-backups' not in machine.calls() and 'homebase-backup' not in machine.calls()
    units = machine.fake / 'home/.config/systemd/user'
    units.mkdir(parents=True)
    (units / 'homebase-backup.service').write_text(f'WorkingDirectory={machine.folder}\n')
    (machine.fake / 'users').write_text('1\n')
    machine.run('', '', '', 'n')
    assert 'install-backups --remove' in machine.calls()


def test_backups_from_a_crontab_are_left_alone(machine):
    machine.command('crontab', f'#!/bin/sh\necho "15 3 * * * {machine.folder}/backup.sh >> log"\n')
    assert 'already run from your crontab' in machine.run('', '', '', '', '', 'a-long-password')
    assert 'install-backups' not in machine.calls()


def test_a_failing_first_backup_is_reported(machine):
    machine.command('systemctl', '#!/bin/sh\n[ "$2" != start ]\n')
    assert 'first nightly backup FAILED' in machine.run('', '', '', '', '', '', 'a-long-password')


@pytest.mark.parametrize('script', ['scripts/install-updater.sh', 'scripts/install-backups.sh', 'uninstall.sh'])
def test_the_other_scripts_refuse_sudo_before_touching_anything(tmp_path, script):
    (tmp_path / 'scripts').mkdir()
    for name in (script, 'scripts/host-checks.sh'):
        shutil.copy2(ROOT / name, tmp_path / name)
    (tmp_path / 'id').write_text('#!/bin/sh\necho 0\n')
    (tmp_path / 'id').chmod(0o755)
    before = sorted(tmp_path.rglob('*'))
    result = subprocess.run(['bash', str(tmp_path / script)], capture_output=True, text=True,
                            env={**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'SUDO_USER': 'spencer',
                                 'HOME': str(tmp_path / 'home')})
    assert result.returncode == 1 and 'without sudo' in result.stderr
    assert sorted(tmp_path.rglob('*')) == before
