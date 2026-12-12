"""Seed a throwaway Homebase database with the sample data check.js expects.
Usage: .venv/bin/python tests/browser/seed.py <db path> (serve.sh runs it)."""
import sys, datetime as dt
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from homebase import config
config.SECRET_KEY = 'sandbox-secret-' * 4
from homebase.app import create_app
from helpers import sign_in, key_for

db = sys.argv[1]
app = create_app(db)
r = app.test_cli_runner().invoke(args=['create-admin', 'admin'], input='password-12345\npassword-12345\n')
assert r.exit_code == 0, r.output
c = sign_in(app, 'admin', 'password-12345')
def ok(resp):
    assert resp.status_code in (200, 201), (resp.status_code, resp.json)
    return resp.json
jamie = ok(c.post('/api/users', json={'username': 'jamie', 'password': 'a-secure-password', 'role': 'user'}))
c.patch('/api/users/1', json={'name': 'Spencer'})
today = dt.date.today()
d = lambda n: (today + dt.timedelta(days=n)).isoformat()
for name in ['Homelab', 'Development', 'Infrastructure', 'Home projects']:
    ok(c.post('/api/categories', json={'name': name}))
e1 = ok(c.post('/api/epics', json={'title': 'Homebase 1.1'}))['id']
e2 = ok(c.post('/api/epics', json={'title': 'Homelab rebuild'}))['id']
cards = [
    ('Renew lab TLS certificate', 'todo', 'high', 'Infrastructure', d(-1), e2),
    ('Review Homebase release notes', 'todo', 'medium', 'Development', d(0), e1),
    ('Replace server boot drives', 'todo', 'high', 'Homelab', d(2), e2),
    ('Build GPU mounting bracket', 'in_progress', 'high', 'Homelab', d(4), e2),
    ('Improve Homebase front page', 'in_progress', 'medium', 'Development', None, e1),
    ('Test push notifications', 'in_progress', 'medium', 'Development', d(7), e1),
    ('Document Pi-hole recovery', 'todo', 'low', 'Infrastructure', None, None),
    ('Organize workshop storage', 'todo', 'low', 'Home projects', None, None),
    ('Write backup runbook', 'todo', None, 'Infrastructure', d(10), e2),
    ('Migrate DNS to new host', 'done', 'medium', 'Homelab', None, e2),
    ('Ship 1.0', 'done', 'high', 'Development', None, e1),
    ('Fix login redirect', 'done', 'low', 'Development', None, e1),
]
ids = []
for t, s, p, cat, due, epic in cards:
    ids.append(ok(c.post('/api/cards', json={'title': t, 'status': s, 'priority': p, 'category': cat,
                                              'due_date': due, 'epic': epic,
                                              'description': 'Sample card for the UI refresh.'}))['id'])
ok(c.post('/api/cards', json={'title': 'December maintenance', 'status': 'todo', 'owner': jamie['id'], 'due_date': d(5)}))
ok(c.post(f'/api/cards/{ids[2]}/watchers', json={}))
ok(c.post('/api/reminders', json={'title': 'Review backup report', 'remind_on': d(0), 'repeat': 'weekly'}))
ok(c.post('/api/reminders', json={'title': 'Order printer filament', 'remind_on': d(3)}))
ok(c.post('/api/ideas', json={'title': 'Dedicated monitoring dashboard'}))
ok(c.post('/api/ideas', json={'title': 'Print modular cable organizers', 'private': True}))
j = sign_in(app, 'jamie', 'a-secure-password')
ok(j.post(f'/api/cards/{ids[1]}/comments', json={'body': '@admin can you look at the release notes?'}))
key = key_for(app, 'admin', 'scanner')
ok(app.test_client(use_cookies=False).post('/api/automation/report', headers={'Authorization': f'Bearer {key}'},
   json={'source': 'patch-scanner', 'findings': [
       {'fingerprint': 'upd-1', 'title': '2 servers have pending updates', 'severity': 'medium'},
       {'fingerprint': 'bk-1', 'title': 'Backup verification warning', 'severity': 'high'},
       {'fingerprint': 'tls-1', 'title': 'Certificate expires in 14 days', 'severity': 'low'}]}))
ok(app.test_client(use_cookies=False).post('/api/automation/report', headers={'Authorization': f'Bearer {key}'},
   json={'source': 'pihole 10.0.0.2', 'system': 'Pi-hole', 'address': '10.0.0.2', 'close_fixed': True, 'findings': [],
         'facts': [['Blocking', 'On'], ['Blocklists updated', '2 days ago'], ['Version', 'v6.6'],
                   ['Queries, last 24 hours', '45,210'], ['Queries blocked', '18.2%']]}))
print('seeded', db)
