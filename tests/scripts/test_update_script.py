"""update.sh, run against throwaway git repos with a fake `docker` on PATH."""
import fcntl
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Logs each call. The "running" commit and failures come from files in $FAKE.
FAKE_DOCKER = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case "$*" in
  exec*) cat "$FAKE/running" ;;
  "compose config --images homebase") echo homebase-homebase ;;
  inspect*) echo sha256:old ;;
  "compose build") [ ! -e "$FAKE/fail-build" ] ;;
  *--no-build*) [ ! -e "$FAKE/fail-rollback" ] ;;
  "compose up"*) [ ! -e "$FAKE/fail-up" ] && git rev-parse HEAD > "$FAKE/running" ;;
esac
'''


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class Server:
    def __init__(self, tmp_path):
        self.origin, self.clone, self.fake = (tmp_path / n for n in ('origin', 'clone', 'fake'))
        self.fake.mkdir()
        (self.fake / 'docker').write_text(FAKE_DOCKER)
        (self.fake / 'docker').chmod(0o755)
        self.origin.mkdir()
        git(self.origin, 'init', '-q', '-b', 'main')
        git(self.origin, 'config', 'user.name', 'test')
        git(self.origin, 'config', 'user.email', 'test@example.com')
        shutil.copy2(ROOT / 'update.sh', self.origin)
        shutil.copy2(ROOT / '.gitignore', self.origin)
        self.write_backup('echo "now backup ok: backups/homebase-auto-1.db (9 bytes)"')
        self.old = self.publish('first')
        git(tmp_path, 'clone', '-q', str(self.origin), str(self.clone))
        (self.fake / 'running').write_text(self.old + '\n')

    def write_backup(self, line):
        path = self.origin / 'backup.sh'
        path.write_text('#!/usr/bin/env bash\n' + line + '\n')
        path.chmod(0o755)

    def publish(self, text):
        (self.origin / 'version').write_text(text)
        git(self.origin, 'add', '-A')
        git(self.origin, 'commit', '-q', '-m', text)
        return git(self.origin, 'rev-parse', 'HEAD')

    def fail(self, what):
        (self.fake / f'fail-{what}').touch()

    def run(self):
        env = {**os.environ, 'PATH': f'{self.fake}:{os.environ["PATH"]}', 'FAKE': str(self.fake)}
        env.pop('CONTAINER', None)
        self.result = subprocess.run([str(self.clone / 'update.sh')], env=env,
                                     capture_output=True, text=True, timeout=60)
        return self.status()

    def status(self):
        return json.loads((self.clone / 'update/status/status.json').read_text())

    def head(self):
        return git(self.clone, 'rev-parse', 'HEAD')

    def calls(self):
        path = self.fake / 'calls'
        return path.read_text().splitlines() if path.exists() else []

    def untouched(self):
        return self.head() == self.old and not any(
            c.startswith(('compose build', 'compose up', 'tag')) for c in self.calls())


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def test_updates_and_removes_the_request(server):
    new = server.publish('second')
    request = server.clone / 'update/request/requested'
    request.parent.mkdir(parents=True)
    request.write_text('$(touch pwned); --help')
    status = server.run()
    assert server.result.returncode == 0, server.result.stderr
    assert (status['state'], status['from'], status['to']) == ('succeeded', server.old, new)
    assert status['backup'] == 'backups/homebase-auto-1.db'
    assert status['started_at'] and status['finished_at']
    assert server.head() == new
    assert 'tag sha256:old homebase-homebase:rollback' in server.calls()
    assert not request.exists() and not (server.clone / 'pwned').exists()


def test_already_up_to_date(server):
    assert server.run()['state'] == 'current'
    assert server.result.returncode == 0 and server.untouched()


def test_finishes_an_update_that_was_cut_off(server):
    """git already moved, but the container still runs the old commit."""
    new = server.publish('second')
    git(server.clone, 'pull', '-q')
    assert server.run()['state'] == 'succeeded'
    assert (server.fake / 'running').read_text().strip() == new


def test_refuses_another_branch(server):
    server.publish('second')
    git(server.clone, 'switch', '-q', '-c', 'f/test')
    assert 'not on the main branch' in server.run()['message']
    assert server.untouched()


@pytest.mark.parametrize('name, said', [
    ('version', 'uncommitted changes: version. '),
    ('stray-file', 'not part of Homebase: stray-file. Move'),
    ('a "bad\\name', 'not part of Homebase: a bad'),
])
def test_refuses_uncommitted_changes_and_names_them(server, name, said):
    server.publish('second')
    (server.clone / name).write_text('mine')
    message = server.run()['message']
    assert said in message and message.endswith('Nothing was changed.')
    assert server.untouched() and (server.clone / name).read_text() == 'mine'


def test_names_an_extra_clone_and_shortens_a_long_list(server):
    git(server.clone, 'clone', '-q', str(server.origin), 'homebase')
    assert 'not part of Homebase: homebase/. Move' in server.run()['message']
    for n in range(4):
        (server.clone / f'x{n}').touch()
    (server.clone / 'version').write_text('mine')
    message = server.run()['message']
    assert 'homebase/, x0, x1 and 2 more. Move' in message and 'uncommitted changes: version.' in message


def test_refuses_local_commits(server):
    server.publish('second')
    git(server.clone, '-c', 'user.name=t', '-c', 'user.email=t@example.com',
        'commit', '-q', '--allow-empty', '-m', 'local')
    local = server.head()
    assert 'not on GitHub' in server.run()['message']
    assert server.head() == local


def test_unreachable_remote(server):
    git(server.clone, 'remote', 'set-url', 'origin', str(server.origin) + '-gone')
    status = server.run()
    assert status['state'] == 'failed' and 'Could not download' in status['message']
    assert server.untouched()


def test_failed_backup_stops_the_update(server):
    server.write_backup('exit 1')
    server.old = server.publish('broken backup')
    git(server.clone, 'pull', '-q')
    (server.fake / 'running').write_text(server.old)
    server.publish('second')
    assert 'backup failed' in server.run()['message']
    assert server.untouched()


def test_failed_build_keeps_the_old_version(server):
    server.publish('second')
    server.fail('build')
    status = server.run()
    assert status['state'] == 'failed' and 'could not be built' in status['message']
    assert server.head() == server.old
    assert not any(c.startswith('compose up') for c in server.calls())


def test_unhealthy_version_rolls_back(server):
    server.publish('second')
    server.fail('up')
    status = server.run()
    assert status['state'] == 'rolled_back' and 'backups/homebase-auto-1.db' in status['message']
    assert server.head() == server.old
    assert 'tag homebase-homebase:rollback homebase-homebase:latest' in server.calls()


def test_failed_rollback_says_so(server):
    server.publish('second')
    server.fail('up')
    server.fail('rollback')
    assert server.run()['state'] == 'rollback_failed'
    assert server.result.returncode == 1


def test_only_one_update_at_a_time(server):
    server.publish('second')
    (server.clone / 'update').mkdir()
    with open(server.clone / 'update/lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(FileNotFoundError):     # the running update owns the status
            server.run()
    assert server.result.returncode == 1 and server.untouched()
