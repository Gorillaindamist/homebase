/* Systems: Homebase itself first (GET /api/status, #systems/homebase), then the tools
   your scanners watch and whether they're healthy (GET /api/systems; Automation alone gets only the Ansible servers' jobs). Home's Systems widget shows one line each and
   the Systems tab (#systems) one window each. Clicking either opens that system's
   own page (#systems/<name>): its open alerts and the facts from the latest
   reports. All are redrawn every minute while on screen. */
window.Homebase = window.Homebase || {};

Homebase.systems = (function () {
  const REFRESH_MS = 60 * 1000;
  const WAITING_MS = 5 * 1000;
  const RECENT = 3;        // requests shown before the rest folds away
  const QUICK_FACTS = 2;   // in a window
  const STATES = { ok: 'Healthy', warning: 'Needs attention', critical: 'Critical', silent: 'Not reporting',
    waiting: 'Waiting for its first report', paused: 'Paused' };

  let systems = null;   // null until the first answer
  let server = null;    // GET /api/status: Homebase itself, the first tile
  let drawn = '';       // the page now in #systems-root: "systems" or "systems/<name>"
  let failed = '';      // why the last fetch failed

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function admin() { return Boolean(Homebase.state.user && Homebase.state.user.role === 'admin'); }
  function allowed() { return admin() || Boolean(Homebase.state.user && Homebase.state.user.automation); }
  function shown(name) { return !document.getElementById('view-' + name).hidden; }
  function ago(ts) { return Homebase.notifications.relative(ts); }

  // A script has no address: Homebase only keeps its first name there.
  function address(system) { return system.integration && system.integration.reports ? '' : system.address; }
  function title(system) { return address(system) ? system.system + ' ' + address(system) : system.system; }
  function link(system) { return 'systems/' + encodeURIComponent(title(system)); }

  // Redraw without losing the keyboard's place: the same button or select, by position.
  function redraw(box, draw, samePage) {
    const at = Array.from(box.querySelectorAll('button, select')).indexOf(document.activeElement);
    box.innerHTML = '';
    draw(box);
    const button = box.querySelectorAll('button, select')[samePage ? at : 0];
    if (at !== -1 && button) button.focus({ preventScroll: true });
  }

  function light(system) {
    const icon = el('span', 'sys-icon is-' + system.state);
    icon.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-systems"></use></svg>';
    return icon;
  }

  // What Home says under the name: healthy, or the worst of what's wrong.
  function summary(system) {
    if (system.state === 'ok') return 'Healthy · no alerts';
    if (system.state === 'waiting' || system.state === 'paused') return STATES[system.state];
    if (system.state === 'silent') return STATES.silent + ': its health is unknown';
    const more = system.findings.length - 1;
    return STATES[system.state] + ': ' + system.findings[0].title + (more ? ' and ' + more + ' more' : '');
  }

  // ---- The order of the tiles, for each person (preferences.systems_order) ----

  // An integration's own id: its name and address can change.
  function nameOf(system) { return system.integration ? 'integration ' + system.integration.id : system.system + ' ' + system.address; }
  const OWN = 'homebase';   // Homebase's own tile, first until moved

  function place(name) {
    const at = ((Homebase.state.preferences && Homebase.state.preferences.systems_order) || []).indexOf(name);
    return at >= 0 ? at : name === OWN ? -1 : Infinity;   // a new one goes last
  }
  // The rest keep the order they came in. Not a subtraction: Infinity - Infinity is NaN.
  function inOrder(list, name) {
    return list.slice().sort(function (a, b) {
      const x = place(name(a)), y = place(name(b));
      return x === y ? 0 : x < y ? -1 : 1;
    });
  }

  let arranging = null;   // { grid, sortable } while the tiles are being moved

  function tiles() { return Array.from(arranging.grid.querySelectorAll('.sys-window')); }

  // While arranging, a tile is something to move, not a link.
  function hold(event) {
    event.preventDefault();
    event.stopPropagation();
  }

  function onKey(event) {
    if (event.key === 'Escape') { stopArranging(); return; }
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
    const tile = event.target.closest('.sys-window');
    if (!event.altKey || !step || !tile) return;
    event.preventDefault();   // Alt+← is the browser's Back
    const other = tiles()[tiles().indexOf(tile) + step];
    if (!other) return;
    if (step < 0) other.before(tile);
    else other.after(tile);
    tile.focus();
  }

  function startArranging() {
    const root = document.getElementById('systems-root');
    const grid = root.querySelector('.sys-windows');
    if (arranging || !grid) return;
    root.classList.add('is-arranging');
    document.getElementById('systems-arrange').setAttribute('aria-pressed', 'true');
    const bar = el('div', 'home-arrange-bar');
    bar.setAttribute('role', 'region');
    bar.setAttribute('aria-label', 'Arranging systems');
    const actions = el('div', 'home-arrange-actions');
    const button = function (label, act, kind) {
      const b = el('button', 'btn' + (kind || ''), label);
      b.type = 'button';
      b.addEventListener('click', act);
      actions.append(b);
      return b;
    };
    button('Reset', function () { saveOrder(null); }).title = 'Go back to the default order';
    button('Cancel', stopArranging);
    const done = button('Done', function () { saveOrder(tiles().map(function (tile) { return tile.dataset.name; })); }, ' btn-primary');
    bar.append(el('p', '', 'Drag the systems into the order you want (or Alt+arrow keys). It’s kept for your account, also for the list on Home.'), actions);
    root.prepend(bar);
    grid.addEventListener('click', hold, true);
    document.addEventListener('keydown', onKey);
    arranging = { grid: grid, sortable: Sortable.create(grid, {
      draggable: '.sys-window',
      forceFallback: true,      // Firefox can't drag a button by itself
      animation: 150,
      ghostClass: 'sortable-ghost',
      chosenClass: 'sortable-chosen',
      delay: 200,               // touch: hold briefly first, so a swipe still scrolls
      delayOnTouchOnly: true,
      touchStartThreshold: 8,
    }) };
    done.focus();
  }

  function endArranging() {
    if (!arranging) return;
    arranging.sortable.destroy();
    arranging = null;
    document.removeEventListener('keydown', onKey);
    document.getElementById('systems-root').classList.remove('is-arranging');
    document.getElementById('systems-arrange').setAttribute('aria-pressed', 'false');
  }

  function stopArranging() {
    endArranging();
    drawPage();
    document.getElementById('systems-arrange').focus();
  }

  async function saveOrder(order) {
    try {
      Homebase.state.preferences = await Homebase.api.updatePreferences({ systems_order: order });
      stopArranging();
    } catch (error) {
      Homebase.toast(error.message, 'error');   // still arranging: nothing is lost
    }
  }

  // ---- Home's widget ----

  function fill(box) {
    if (failed) box.append(el('p', 'home-empty', 'Could not check your systems: ' + failed));
    for (const system of failed ? [] : inOrder(systems || [], nameOf)) {
      const row = el('button', 'sys-row');
      row.type = 'button';
      const body = el('span', 'home-item-body');
      body.append(el('strong', '', title(system)), el('span', 'home-note', summary(system)));
      row.append(light(system), body, el('span', 'home-time', ago(system.reported_at)));
      row.addEventListener('click', function () { location.hash = link(system); });
      box.append(row);
    }
  }

  // Home's rows, or null when there's nothing to show (not an admin, or no system reports).
  function rows() {
    if (!admin() || !(failed || (systems && systems.length))) return null;
    const box = el('div', 'sys-rows');
    fill(box);
    return box;
  }

  // ---- The page ----

  function alerts(system) {
    const list = el('ul', 'auto-list');
    for (const finding of system.findings) {
      const card = (Homebase.state.cards || []).find(function (c) { return c.id === finding.card_id; });
      if (card) { list.append(Homebase.automation.findingItem(card)); continue; }
      const row = el('li', 'auto-item');   // in the trash, or newer than the cards this page has
      const head = el('div', 'auto-head');
      head.append(el('span', 'badge auto-sev auto-sev-' + finding.severity, finding.severity), el('strong', '', finding.title));
      row.append(head);
      list.append(row);
    }
    return list;
  }

  function check(entry) {
    const box = el('section', 'sys-check');
    box.append(el('h4', 'home-group', entry.source + ' · checked ' + ago(entry.reported_at)));
    const facts = el('dl', 'sys-facts');
    for (const fact of entry.facts) {
      const pair = el('div', 'sys-fact');
      pair.append(el('dt', '', fact[0]), el('dd', '', fact[1]));
      facts.append(pair);
    }
    box.append(facts);
    return box;
  }

  // The first facts of a check from the latest run. A Pi-hole that is down gets only
  // its DNS check, so "Blocking: On" from before doesn't show.
  function quickFacts(system) {
    const checks = system.checks.filter(function (c) { return c.facts.length; });
    const latest = Math.max.apply(null, checks.map(function (c) { return Date.parse(c.reported_at); }));
    const fresh = checks.find(function (c) {
      return latest - Date.parse(c.reported_at) < REFRESH_MS;
    });
    return fresh ? fresh.facts.slice(0, QUICK_FACTS) : [];
  }

  function line(label, value) {
    const row = el('span', 'sys-line');
    row.append(el('span', '', label), el('b', '', value));
    return row;
  }

  // ---- Playbook results, sent by an Ansible server ----

  function bad(run) { return Object.keys(run.hosts).filter(function (host) { return run.hosts[host].result !== 'ok'; }); }

  function playbookSummary(it) {
    if (!it.connected) return 'Not set up';
    const runs = it.runs.filter(function (run) { return !run.check; });
    if (!runs.length) return 'Waiting for the first';
    const failing = runs.filter(function (run) { return bad(run).length; }).length;
    const late = runs.filter(function (run) { return run.late; }).length;
    return [failing ? failing + ' of ' + runs.length + ' failing' : '', late ? late + ' overdue' : ''].filter(Boolean).join(', ')
      || 'All ' + runs.length + ' worked';
  }

  function hostResult(entry, check) {
    if (entry.result === 'unreachable') return 'Couldn’t be reached';
    if (entry.result === 'failed') return 'Failed' + (entry.task ? ' at “' + entry.task + '”' : '');
    if (!entry.changed) return check ? 'No differences' : 'Worked';
    return check ? entry.changed + ' would change' : 'Worked, ' + entry.changed + ' changed';
  }

  function duration(seconds) { return seconds < 90 ? seconds + ' s' : Math.round(seconds / 60) + ' min'; }

  // How often a playbook should run. Homebase adds a card when it doesn't.
  function expectation(system, run) {
    const label = el('label', 'sys-expected', 'Alert if it doesn’t run');
    const select = el('select');
    [['', 'Never alert'], ['day', 'Every day'], ['week', 'Every week'], ['month', 'Every month']].forEach(function (option) {
      select.add(new Option(option[1], option[0], false, option[0] === run.expected));
    });
    select.addEventListener('change', function () {
      change(Homebase.api.request('PATCH', '/api/integrations/' + system.integration.id + '/playbooks',
        { playbook: run.playbook, expected: select.value }), 'Saved.');
    });
    label.append(select);
    return label;
  }

  let opened = {};   // playbooks and lists opened or closed by hand, so a redraw keeps them that way

  function playbooks(system) {
    const it = system.integration;
    const box = el('section', 'sys-check sys-panel');
    box.append(el('h3', 'auto-section-title', 'Playbooks'));
    if (!it.runs.length) {
      box.append(el('p', 'auto-empty', it.connected ? 'Connected. The next playbook it runs shows up here.'
        : 'The server doesn’t send its results yet. Press the cog above, then “Set up results”.'));
    }
    it.runs.forEach(function (run) {
      const wrong = bad(run);
      const hosts = Object.keys(run.hosts).sort();
      const row = el('details', 'sys-run' + (wrong.length || run.late ? ' is-bad' : ''));
      const key = it.id + run.playbook + run.check;
      row.open = key in opened ? opened[key] : (wrong.length > 0 || run.late) && !run.check;
      const head = el('summary');
      head.addEventListener('click', function () { opened[key] = !row.open; });
      head.append(el('strong', '', run.playbook + (run.check ? ' (--check)' : '')),
        el('span', 'home-note', (run.late ? 'Overdue · ' : '') + (wrong.length ? wrong.length + ' of ' + hosts.length + ' failed' :
          'Worked on ' + hosts.length + (hosts.length === 1 ? ' host' : ' hosts')) + ' · ' + ago(run.ran_at) + ' · took ' + duration(run.seconds)));
      const list = el('dl', 'sys-hosts');
      wrong.concat(hosts.filter(function (host) { return wrong.indexOf(host) < 0; })).forEach(function (host) {
        const pair = el('div', wrong.indexOf(host) < 0 ? '' : 'is-bad');
        pair.append(el('dt', '', host), el('dd', '', hostResult(run.hosts[host], run.check)));
        list.append(pair);
      });
      row.append(head, list);
      if (!run.check) row.append(expectation(system, run));
      box.append(row);
    });
    return box;
  }

  // ---- Jobs an admin or Automation asks the Ansible server for (features/jobs.py) ----

  const STATUS = { waiting: 'Waiting for the Ansible server', running: 'Running', done: 'Done', cancelled: 'Cancelled' };

  function status(request) {
    if (request.status === 'running' && request.steps.length) return 'Running: ' + request.steps[request.steps.length - 1].step;
    if (request.status !== 'failed') return STATUS[request.status];
    if (request.preview_id && request.exit_code === -1) {
      return request.taken_at ? 'No result: check the server before trying again' : 'Never started';
    }
    return request.exit_code === -1 ? 'Didn’t run' : 'Failed (exit ' + request.exit_code + ')';
  }

  // A guest ID with the name Proxmox reported for it; any other value as it is.
  function shownValue(system, input, value) {
    const name = input === 'vmid' ? system.integration.guests[value] : '';
    return name ? name + ' (' + value + ')' : value;
  }

  function askForm(system, job) {
    const form = el('form', 'sys-job');
    form.append(el('strong', '', job.label));
    const selects = job.inputs.map(function (input) {
      const label = el('label', '', input.label + ' ');
      const select = el('select');
      select.name = input.name;
      input.values.forEach(function (value) { const option = el('option', '', shownValue(system, input.name, value)); option.value = value; select.append(option); });
      label.append(select);
      form.append(label);
      return select;
    });
    const button = el('button', 'btn btn-primary', 'Ask for a preview');
    button.type = 'submit';
    form.append(button);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      const inputs = {};
      selects.forEach(function (select) { inputs[select.name] = select.value; });
      change(Homebase.api.request('POST', '/api/integrations/' + system.integration.id + '/requests', { job: job.name, inputs: inputs }),
        'Asked. The Ansible server takes it on its next check.');
    });
    return form;
  }

  function requestRow(system, request) {
    const row = el('details', 'sys-run' + (request.status === 'failed' ? ' is-bad' : ''));
    const key = 'request' + request.id;
    row.id = key;
    row.open = key in opened ? opened[key] : false;
    const head = el('summary');
    head.addEventListener('click', function () { opened[key] = !row.open; });
    const values = Object.keys(request.inputs).map(function (name) { return shownValue(system, name, request.inputs[name]); }).join(', ');
    head.append(el('strong', '', request.label + (values ? ' · ' + values : '')),
      el('span', 'home-note', (request.preview_id ? 'Real run · ' : '') + status(request) + (request.preview_id ? ' · approved by ' : ' · asked by ') + request.asked_by + ' ' + ago(request.asked_at)));
    row.append(head);
    if (request.status === 'waiting') {
      const cancel = el('button', 'btn', 'Cancel');
      cancel.type = 'button';
      cancel.addEventListener('click', function () {
        change(Homebase.api.request('DELETE', '/api/integrations/' + system.integration.id + '/requests/' + request.id), 'Cancelled.');
      });
      row.append(cancel);
    }
    if (request.steps.length) {
      const steps = el('ol', 'sys-steps');
      request.steps.forEach(function (s, i) {
        const last = i === request.steps.length - 1;
        const state = !last || request.status === 'done' ? 'Done' : request.status === 'running' ? 'Now' : 'Stopped here';
        const item = el('li', state === 'Stopped here' ? 'is-bad' : '');
        item.append(el('span', '', s.step), el('span', 'home-note', state));
        steps.append(item);
      });
      row.append(steps);
    }
    const hosts = Object.keys(request.hosts).sort();
    if (hosts.length) {
      const list = el('dl', 'sys-hosts');
      hosts.forEach(function (host) {
        const pair = el('div', request.hosts[host].result === 'ok' ? '' : 'is-bad');
        pair.append(el('dt', '', host), el('dd', '', hostResult(request.hosts[host], !request.preview_id)));
        list.append(pair);
      });
      row.append(list);
    }
    request.messages.forEach(function (m) { row.append(el('p', 'home-note', m.task), el('pre', 'sys-message', m.message)); });
    if (request.can_approve) {
      const approve = el('button', 'btn btn-primary', 'Approve & run');
      approve.type = 'button';
      approve.addEventListener('click', function () {
        Homebase.confirm({
          title: 'Run ' + request.label + (values ? ' · ' + values : '') + ' for real?',
          message: 'Not a preview: the Ansible server makes the change on its next check. You can cancel until then.',
          confirmLabel: 'Approve & run',
          onConfirm: function () {
            return change(Homebase.api.request('POST', '/api/integrations/' + system.integration.id + '/requests/' + request.id + '/approve'),
              'Approved. The Ansible server takes it on its next check.');
          },
        });
      });
      row.append(approve);
    }
    if (!hosts.length && !request.messages.length && ['done', 'failed'].indexOf(request.status) >= 0) {
      row.append(el('p', 'auto-empty', 'No result came back. Is the homebase plugin installed on the Ansible server?'));
    }
    return row;
  }

  function jobs(system) {
    const it = system.integration;
    const box = el('section', 'sys-check sys-jobs sys-panel');
    box.append(el('h3', 'auto-section-title', 'Jobs'));
    if (!it.asked_at) {
      box.append(el('p', 'auto-empty', 'The Ansible server hasn’t asked for jobs yet. To offer some, list them in ' +
        '~/.config/homebase/jobs.json there and run ~/.config/homebase/homebase-jobs.py on a timer (see docs/integrations.md).'));
      return box;
    }
    box.append(el('p', 'home-note', (it.jobs.some(function (job) { return job.runs; })
      ? 'Every job starts as a preview. Read it, then approve it within an hour to run it for real, if the server allows that.'
      : 'Previews only: every job runs with --check.') + ' The Ansible server last asked ' + ago(it.asked_at) + '.'));
    if (!it.jobs.length) box.append(el('p', 'auto-empty', 'Its jobs.json lists no jobs.'));
    it.jobs.forEach(function (job) { box.append(askForm(system, job)); });
    const older = el('details', 'sys-earlier');
    it.requests.forEach(function (request, i) {
      (i < RECENT || request.status === 'waiting' || request.status === 'running' ? box : older).append(requestRow(system, request));
    });
    if (older.childElementCount) {
      const key = it.id + ' earlier';
      const head = el('summary', '', 'Earlier (' + older.childElementCount + ')');
      head.addEventListener('click', function () { opened[key] = !older.open; });
      older.open = Boolean(opened[key]);
      older.prepend(head);
      box.append(older);
    }
    return box;
  }

  // ---- Pending updates, from a playbook that looks for them ----

  function updatesSummary(it) {
    const all = Object.values(it.updates);
    const count = function (kind) { return all.reduce(function (sum, u) { return sum + u[kind].length; }, 0); };
    const security = count('security');
    return security + count('other') + ' waiting' + (security ? ', ' + security + ' security' : '');
  }

  function updates(it) {
    const box = el('section', 'sys-check sys-panel');
    box.append(el('h3', 'auto-section-title', 'Updates'));
    const need = function (host) { const u = it.updates[host]; return u.security.length ? 2 : u.reboot ? 1 : 0; };
    Object.keys(it.updates).sort(function (a, b) { return need(b) - need(a) || a.localeCompare(b); }).forEach(function (host) {
      const u = it.updates[host];
      const total = u.security.length + u.other.length;
      const row = el('details', 'sys-run' + (need(host) ? ' is-bad' : ''));
      const key = it.id + ' updates ' + host;
      row.open = Boolean(opened[key]);
      const head = el('summary');
      head.addEventListener('click', function () { opened[key] = !row.open; });
      head.append(el('strong', '', host), el('span', 'home-note', [
        u.security.length ? u.security.length + ' security' : '', u.other.length ? u.other.length + ' other' : '',
        total ? '' : 'Up to date', u.reboot ? 'needs a restart' : '', 'checked ' + ago(u.seen_at)].filter(Boolean).join(' · ')));
      const list = el('dl', 'sys-hosts sys-packages');
      [['Security', u.security], ['Other', u.other]].forEach(function (kind) {
        if (!kind[1].length) return;
        const pair = el('div');
        pair.append(el('dt', '', kind[0]), el('dd', '', kind[1].join(', ')));
        list.append(pair);
      });
      if (!total) list.append(el('p', 'auto-empty', 'No updates waiting.'));
      row.append(head, list);
      box.append(row);
    });
    return box;
  }

  function hasUpdates(system) {
    return Boolean(system.integration && system.integration.updates && Object.keys(system.integration.updates).length);
  }

  // ---- Servers at a glance: every server an Ansible playbook checked for updates ----

  // What the newest run that sent it says about a host: its address (ansible_host) or vmid (proxmox_vmid).
  function hostSays(it, host, field) {
    const run = it.runs.find(function (r) { return r.hosts[host] && r.hosts[host][field] !== undefined; });
    return run ? run.hosts[host][field] : '';
  }

  // A table that scrolls by itself on a phone. A row's cells are text or nodes; `className` per row is optional.
  function grid(titles, rows, extra) {
    const scroll = el('div', 'sys-devices' + (extra ? ' ' + extra : ''));
    const table = el('table');
    const head = el('tr');
    titles.forEach(function (text) {
      const cell = el('th', '', text);
      cell.scope = 'col';
      head.append(cell);
    });
    table.createTHead().append(head);
    const body = table.createTBody();
    rows.forEach(function (cells) {
      const row = el('tr', cells.className || '');
      cells.forEach(function (cell) {
        const td = el('td');
        if (cell instanceof Node) td.append(cell); else td.textContent = String(cell);
        row.append(td);
      });
      body.append(row);
    });
    scroll.append(table);
    return scroll;
  }

  // Proxmox gives seconds since 1970.
  function since(seconds) { return seconds ? ago(new Date(seconds * 1000).toISOString()) : '–'; }
  function newest(snapshots) { return Math.max.apply(null, [0].concat(Object.values(snapshots))); }

  // The first managed snapshot the cleanup playbook may take (expires: from the controller's snapshot policy).
  function nextExpiry(guest) {
    const at = Object.values(guest.expires || {});
    if (!at.length) return '–';
    const days = (Math.min.apply(null, at) - Date.now() / 1000) / 86400;
    return days <= 0 ? 'Cleanup can take one' : days < 1 ? 'In ' + Math.ceil(days * 24) + ' h' : 'In ' + Math.ceil(days) + ' days';
  }

  // ---- Proxmox, from a playbook that sends a report (playbooks/proxmox/proxmox-report.yml) ----

  function proxmoxOf(it) {
    const run = (it && it.runs || []).find(function (r) { return r.proxmox; });
    return run ? run.proxmox : null;
  }

  // Each pool once: shared storage is listed by every node. As playbooks._proxmox_findings.
  function pools(report) {
    const seen = {};
    return report.storage.filter(function (p) {
      const where = p.shared ? p.storage : p.storage + ' on ' + p.node;
      if (seen[where] || !p.active || !p.total) return false;
      seen[where] = p.where = where;
      return true;
    });
  }

  function free(pool) { return Math.round(100 * (pool.total - pool.used) / pool.total); }

  // Storage, under the guests. A failed backup job is a card, so it needs no table here.
  function storage(report) {
    return grid(['Storage', 'Free'], pools(report).map(function (p) {
      const row = [p.where, free(p) + '%'];
      if (free(p) < 20) row.className = 'is-bad';
      return row;
    }), 'sys-run sys-proxmox');
  }

  // shortcut: health comes from a system with the host's name or address; add a chosen link if neither matches.
  function watching(host, address) {
    const names = [host.toLowerCase(), address.toLowerCase()].filter(Boolean);
    const following = systems.find(function (s) { return s.integration && s.integration.follows === host; });
    // One that follows another host says nothing about this one, even at an address that was this one's.
    return following || systems.find(function (s) { return !(s.integration && (s.integration.runs || s.integration.follows))
      && (names.indexOf(s.system.toLowerCase()) >= 0 || names.indexOf((s.address || '').toLowerCase()) >= 0); });
  }

  // Whether to offer to watch it: Ansible knows its address, and nothing here watches it.
  function canWatch(system, host) {
    const address = system.integration.hosts[host];
    return Boolean(address) && !watching(host, address);
  }

  function watchButton(text, system, hosts) {
    const button = el('button', 'btn', text);
    button.type = 'button';
    button.addEventListener('click', function () {
      button.disabled = true;
      change(Homebase.api.request('POST', '/api/integrations/' + system.integration.id + '/watch', { hosts: hosts }),
        hosts.length === 1 ? 'Watching ' + hosts[0] + '.' : 'Watching ' + hosts.length + ' more servers.');
    });
    return button;
  }

  // The guest a server is: by its proxmox_vmid, else the one guest with its name (two with that name: neither).
  function guestOf(report, it, host) {
    if (!report) return null;
    const vmid = hostSays(it, host, 'vmid');
    const found = report.guests.filter(function (g) { return vmid !== '' ? g.vmid === vmid : g.name.toLowerCase() === host.toLowerCase(); });
    return found.length === 1 ? found[0] : null;
  }

  // The inputs that make the job named "maintain" work on this host, if the Ansible server offers it: one input
  // lists the host, and the others leave no choice.
  function maintainInputs(system, host) {
    const job = (system.integration.jobs || []).find(function (j) { return j.name === 'maintain'; });
    const target = job && job.inputs.find(function (i) { return i.values.indexOf(host) >= 0; });
    if (!target || job.inputs.some(function (i) { return i !== target && i.values.length > 1; })) return null;
    return Object.fromEntries(job.inputs.map(function (i) { return [i.name, i === target ? host : i.values[0]]; }));
  }

  // Its latest maintenance (newest first), while that goes on and for an hour after: as long as a preview can be approved.
  function maintenance(system, host) {
    const latest = system.integration.requests.find(function (r) {
      return r.job === 'maintain' && r.status !== 'cancelled' && Object.values(r.inputs).indexOf(host) >= 0;
    });
    return latest && (!latest.finished_at || Date.now() - Date.parse(latest.finished_at) < 60 * REFRESH_MS) ? latest : null;
  }

  // Whether to offer Maintain: something waits, the server allows it, and no request for it is still open.
  function canMaintain(system, host, updates) {
    const request = maintenance(system, host);
    return Boolean(maintainInputs(system, host)) && (updates.security.length + updates.other.length > 0 || updates.reboot)
      && !(request && (!request.finished_at || request.can_approve));
  }

  // Several servers at once, above the table: ask for their previews, approve them together, follow the runs.
  // The server takes them one at a time and starts no more after one that fails (features/jobs.py).
  function maintainAll(system, found) {
    const servers = function (n) { return n + (n === 1 ? ' server' : ' servers'); };
    const it = system.integration;
    const url = '/api/integrations/' + it.id + '/batches';
    const box = el('div', 'sys-all');
    const button = function (text, kind, action) {
      const b = el('button', 'btn' + kind, text);
      b.type = 'button';
      b.addEventListener('click', function () { action(b); });
      box.append(b);
    };
    const newest = it.requests.find(function (r) { return r.job === 'maintain' && r.batch; });
    const batch = newest ? it.requests.filter(function (r) { return r.batch === newest.batch; }).reverse() : [];
    const target = function (r) {
      return Object.values(r.inputs).find(function (value) { return value in found; }) || Object.values(r.inputs)[0];
    };
    const names = function (all) { return all.map(target).join(', '); };
    const having = function (status) { return batch.filter(function (r) { return r.status === status; }); };
    const waiting = having('waiting'), running = having('running'), failed = having('failed'), done = having('done');
    const real = Boolean(newest && newest.preview_id);
    if (waiting.length || running.length) {
      box.append(el('span', '', real
        ? 'Maintaining ' + servers(batch.length) + ', one at a time: ' + done.length + ' done' + (running.length ? ', now ' + names(running) : '') + '.'
        : 'Previewing ' + servers(batch.length) + ': ' + (done.length + failed.length) + ' ready. Nothing changes until you approve.'));
      if (waiting.length) {
        button('Cancel the rest', '', function (b) {
          b.disabled = true;
          change(Homebase.api.request('DELETE', url + '/' + newest.batch), 'Cancelled those that hadn’t started.');
        });
      }
      return box;
    }
    const recent = batch.some(function (r) { return r.finished_at && Date.now() - Date.parse(r.finished_at) < 60 * REFRESH_MS; });
    if (recent && real) {
      const left = having('cancelled');
      box.append(el('span', failed.length ? 'sys-bad' : '', failed.length
        ? 'Stopped: ' + names(failed) + ' failed.' + (left.length ? ' Not started: ' + names(left) + '.' : '')
        : done.length + ' of ' + servers(batch.length) + ' maintained.' + (left.length ? ' Cancelled: ' + names(left) + '.' : '')));
    }
    // The previews these came from: after a stop, those that didn't start can be approved again.
    const first = real ? it.requests.find(function (r) { return r.id === newest.preview_id; }) : newest;
    const previews = first ? it.requests.filter(function (r) { return r.batch && r.batch === first.batch && !r.preview_id; }).reverse() : [];
    const ready = previews.filter(function (r) { return r.can_approve; });
    if (ready.length) {
      const bad = previews.filter(function (r) { return r.status === 'failed'; });
      if (!real) {
        box.append(el('span', '', 'Read the previews under the table, then approve them together.'
          + (bad.length ? ' Left out, as the preview failed: ' + names(bad) + '.' : '')));
      }
      button('Approve & run ' + (real ? 'the rest' : 'all') + ' (' + ready.length + ')', ' btn-primary', function () {
        Homebase.confirm({
          title: 'Maintain ' + servers(ready.length) + ' for real?',
          message: 'One at a time, in this order: ' + names(ready) + '. If one fails, the rest doesn’t start.',
          confirmLabel: 'Approve & run',
          onConfirm: function () {
            return change(Homebase.api.request('POST', url + '/' + first.batch + '/approve'), 'Approved. The Ansible server takes the first on its next check.');
          },
        });
      });
    }
    // In the Ansible server's own order, but a Pi-hole last: the others may need its DNS.
    const isPihole = function (host) {
      const seen = watching(host, it.hosts[host] || '');
      return Boolean(seen && seen.integration && seen.integration.tool === 'pihole') || /pi-?hole/i.test(host + ' ' + (seen ? seen.system : ''));
    };
    const order = it.jobs.filter(function (j) { return j.name === 'maintain'; })
      .flatMap(function (j) { return j.inputs.flatMap(function (i) { return i.values; }); });
    const hosts = Object.keys(found).filter(function (h) { return found[h].from === system && canMaintain(system, h, found[h].updates); })
      .sort(function (a, b) { return isPihole(a) - isPihole(b) || order.indexOf(a) - order.indexOf(b); });
    if (hosts.length > 1) {
      button('Maintain all (' + hosts.length + ')', '', function (b) {
        b.disabled = true;
        change(Homebase.api.request('POST', url, { job: 'maintain', inputs: hosts.map(function (h) { return maintainInputs(system, h); }) }),
          'Asked for ' + hosts.length + ' previews. Nothing changes until you approve them.');
      });
    }
    return box.childNodes.length ? box : null;
  }

  function maintainCell(system, host, updates) {
    const request = maintenance(system, host);
    const cell = el('span', 'sys-maintain');
    if (request) {   // opens it under the table
      const see = el('button', 'btn' + (request.can_approve ? ' btn-primary' : ''), request.can_approve ? 'Review' : status(request));
      see.type = 'button';
      see.setAttribute('aria-label', see.textContent + ', ' + host);
      see.addEventListener('click', function () {
        opened['request' + request.id] = true;
        drawPage();
        document.getElementById('request' + request.id).scrollIntoView({ block: 'nearest' });
      });
      cell.append(see);
    }
    if (canMaintain(system, host, updates)) {
      const button = el('button', 'btn', 'Maintain');
      button.type = 'button';
      button.setAttribute('aria-label', 'Maintain ' + host);
      button.addEventListener('click', function () {
        button.disabled = true;
        change(Homebase.api.request('POST', '/api/integrations/' + system.integration.id + '/requests', { job: 'maintain', inputs: maintainInputs(system, host) }),
          'Asked for a preview. Nothing changes until you approve it.');
      });
      cell.append(button);
    }
    return cell.childNodes.length ? cell : '–';
  }

  // Servers under the windows. With a Proxmox report, one row per guest (and per Ansible host that isn't one),
  // with its updates beside it, then storage; without one, Ansible's hosts alone.
  function servers() {
    const found = {};   // host → { updates, from: the Ansible system }; the newest look wins, as in playbooks.updates
    systems.filter(hasUpdates).forEach(function (system) {
      Object.entries(system.integration.updates).forEach(function (pair) {
        if (!found[pair[0]] || pair[1].seen_at > found[pair[0]].updates.seen_at) found[pair[0]] = { updates: pair[1], from: system };
      });
    });
    const report = systems.map(function (s) { return proxmoxOf(s.integration); }).find(Boolean);
    const hosts = Object.keys(found);
    if (!hosts.length && !report) return null;
    const security = function (host) { return host ? found[host].updates.security.length : 0; };
    const total = function (host) { return host ? security(host) + found[host].updates.other.length : 0; };
    // Each line: a guest, its Ansible host, or both. A guest goes to one host, those with its proxmox_vmid first;
    // a second host for it gets a line of its own, so no host is ever left out.
    const claimed = new Map();
    hosts.slice().sort(function (a, b) {
      return (hostSays(found[a].from.integration, a, 'vmid') === '') - (hostSays(found[b].from.integration, b, 'vmid') === '') || a.localeCompare(b);
    }).forEach(function (h) {
      const guest = guestOf(report, found[h].from.integration, h);
      if (guest && !claimed.has(guest)) claimed.set(guest, h);
    });
    const taken = Array.from(claimed.values());
    const lines = (report ? report.guests : []).map(function (guest) { return { guest: guest, host: claimed.get(guest) || '' }; })
      .concat(hosts.filter(function (h) { return taken.indexOf(h) < 0; }).map(function (h) { return { guest: null, host: h }; }));
    lines.sort(function (a, b) {
      return security(b.host) - security(a.host) || total(b.host) - total(a.host)
        || (a.guest ? a.guest.vmid : Infinity) - (b.guest ? b.guest.vmid : Infinity) || a.host.localeCompare(b.host);
    });
    // A host named like a Proxmox node is that node. No column for backups when no guest has one.
    const nodeOf = function (host) {
      const all = report ? report.guests.concat(report.storage).map(function (x) { return x.node; }) : [];
      return all.find(function (node) { return node.toLowerCase() === host.toLowerCase(); });
    };
    const backups = Boolean(report) && report.guests.some(function (g) { return g.last_backup; });
    const maintained = hosts.some(function (h) { return maintainInputs(found[h].from, h) || maintenance(found[h].from, h); });
    const box = el('section', 'sys-check sys-jobs');
    box.append(el('h3', 'auto-section-title', report ? 'Proxmox' : 'Servers'));
    new Set(hosts.map(function (h) { return found[h].from; })).forEach(function (system) {
      const all = maintainAll(system, found);
      if (all) box.append(all);
      const unwatched = hosts.filter(function (h) { return found[h].from === system && canWatch(system, h); });
      if (unwatched.length > 1) {
        const bar = all || el('div', 'sys-all');
        bar.append(watchButton('Watch all (' + unwatched.length + ')', system, unwatched));
        box.append(bar);
      }
    });
    const titles = (report ? ['VM', 'Name', 'Node', 'Status'] : ['Server']).concat(['Updates', 'Security', 'Restart'], maintained ? ['Maintenance'] : [],
      report ? ['Snapshots', 'Newest snapshot', 'Next expiry'].concat(backups ? ['Last backup'] : []) : [], ['Health', 'Checked']);
    box.append(grid(titles, lines.map(function (line) {
      const g = line.guest, host = line.host, u = host ? found[host].updates : null;
      // The guest's name, and the host's beside it when they differ (joined by proxmox_vmid).
      let name = g ? (g.name || host || '–') + (host && host.toLowerCase() !== g.name.toLowerCase() ? ' (' + host + ')' : '') : host;
      if (host) {   // its packages are on the Ansible server's page
        name = el('a', '', name);
        name.href = '#' + link(found[host].from);
      }
      const watched = watching(host || (g && g.name) || '', host ? found[host].from.integration.hosts[host] || '' : '');
      let health = watched ? STATES[watched.state] : '–';
      if (host && canWatch(found[host].from, host)) {
        health = el('span', 'sys-maintain');
        health.append(watchButton('Watch', found[host].from, [host]));
        health.firstChild.setAttribute('aria-label', 'Watch ' + host);
      }
      const node = g ? '' : nodeOf(host);
      const row = (report ? [g ? String(g.vmid) : '–', name, g ? g.node : node || '–', g ? g.status : node ? 'Proxmox host' : '–'] : [name]).concat(
        u ? [String(total(host)), security(host) ? el('strong', 'sys-bad', String(security(host))) : '0', u.reboot ? 'Needed' : '–'] : ['–', '–', '–'],
        maintained ? [u ? maintainCell(found[host].from, host, u) : '–'] : [],
        report ? (g ? [String(Object.keys(g.snapshots).length), since(newest(g.snapshots)), nextExpiry(g)] : ['–', '–', '–']).concat(backups ? [g ? since(g.last_backup) : '–'] : []) : [],
        [health, u ? ago(u.seen_at) : '–']);
      if (security(host)) row.className = 'is-bad';
      return row;
    }), 'sys-servers sys-run'));
    lines.forEach(function (line) {
      const request = line.host && maintenance(found[line.host].from, line.host);
      if (request) box.append(requestRow(found[line.host].from, request));
    });
    if (report) box.append(storage(report));
    box.append(el('p', 'auto-empty', 'Updates come from Ansible, matched to a guest by the host\u2019s proxmox_vmid or else the same name '
      + '(two guests with one name: set proxmox_vmid). Next expiry follows the snapshot policy on the Ansible server. '
      + 'Health comes from a system here with the same name, or the host\u2019s address (ansible_host); Watch adds one that follows the server when its address changes.'));
    return box;
  }

  // ---- Devices on the network, read from a Pi-hole ----

  // By address, so 192.168.1.9 comes before 192.168.1.10.
  function byAddress(a, b) { return a.ip.localeCompare(b.ip, undefined, { numeric: true }); }

  function deviceTable(heading, devices, key, startOpen) {
    const box = el('details', 'sys-run');
    box.open = key in opened ? opened[key] : startOpen;
    const head = el('summary');
    head.append(el('strong', '', heading + ' (' + devices.length + ')'));
    head.addEventListener('click', function () { opened[key] = !box.open; });
    const scroll = el('div', 'sys-devices');
    const table = el('table');
    const titles = el('tr');
    ['Address', 'Name', 'Manufacturer', 'MAC address'].forEach(function (text) {
      const cell = el('th', '', text);
      cell.scope = 'col';
      titles.append(cell);
    });
    table.createTHead().append(titles);
    const body = table.createTBody();
    devices.sort(byAddress).forEach(function (device) {
      const row = el('tr');
      row.append(el('td', '', device.ip + (device.reserved ? ' (reserved)' : '')), el('td', '', device.name || '–'),
        el('td', '', device.vendor || '–'), el('td', '', device.mac));
      body.append(row);
    });
    scroll.append(table);
    box.append(head, scroll);
    return box;
  }

  function devices(it) {
    const box = el('section', 'sys-check');
    const leased = it.devices.filter(function (d) { return d.dhcp; });
    const others = it.devices.filter(function (d) { return !d.dhcp; });
    box.append(el('h3', 'auto-section-title', 'Devices'));
    if (leased.length) box.append(deviceTable('Address from Pi-hole’s DHCP', leased, it.id + ' dhcp', true));
    if (others.length) box.append(deviceTable('Other devices Pi-hole has seen', others, it.id + ' others', !leased.length));
    return box;
  }

  // ---- Homebase itself (GET /api/status) ----

  const HOMEBASE = 'systems/homebase';

  function homebaseState() { return server.warnings.length ? 'warning' : 'ok'; }

  function diskLine(disk) {
    if (!disk) return 'Not available';
    const f = Homebase.status.formatBytes;
    return f(disk.total_bytes) + ' · ' + f(disk.free_bytes) + ' free';
  }

  // One stacked bar: Photos | Homebase | Everything else | Free, with a legend that names the sizes.
  function diskBar(d) {
    const f = Homebase.status.formatBytes;
    const other = Math.max(0, d.total_bytes - d.free_bytes - d.photos_bytes - d.homebase_bytes);
    const parts = [['photos', 'Photos', d.photos_bytes], ['homebase', 'Homebase', d.homebase_bytes],
      ['other', 'Everything else', other], ['free', 'Free', d.free_bytes]];
    const wrap = el('span', 'sys-diskbar-wrap');
    const bar = el('span', 'sys-diskbar');
    bar.setAttribute('role', 'img');
    bar.setAttribute('aria-label', parts.map(function (p) { return p[1] + ' ' + f(p[2]); }).join(', '));
    const legend = el('span', 'sys-disklegend');
    legend.setAttribute('aria-hidden', 'true');
    parts.forEach(function (p) {
      const piece = el('span', 'is-' + p[0]);
      piece.style.flexGrow = String(p[2]);
      piece.title = p[1] + ': ' + f(p[2]);
      bar.append(piece);
      const key = el('span', 'sys-diskkey is-' + p[0]);
      key.append(el('i'), p[1] + ' ' + f(p[2]));
      legend.append(key);
    });
    wrap.append(bar, legend);
    return wrap;
  }

  function backupLine() { return Homebase.status.formatWhen(server.services.last_backup); }

  function homebaseWindow() {
    const box = el('button', 'sys-window');
    box.type = 'button';
    const head = el('span', 'sys-head');
    const name = el('span', 'home-item-body');
    name.append(el('strong', '', 'Homebase'), el('span', 'home-note', STATES[homebaseState()]));
    head.append(light({ state: homebaseState() }), name);
    box.append(head, line('Version', server.version || 'Unknown'), line('Disk', diskLine(server.disk)),
      line('Last backup', backupLine()));
    if (server.warnings.length) box.append(el('span', 'sys-alert', server.warnings[0]
      + (server.warnings.length > 1 ? ' and ' + (server.warnings.length - 1) + ' more' : '')));
    box.addEventListener('click', function () { location.hash = HOMEBASE; });
    return box;
  }

  // A section of label/value rows; a row's third item, if any, is [link text, action] into Settings.
  function factSection(heading, rows) {
    const box = el('section', 'sys-check');
    box.append(el('h3', 'auto-section-title', heading));
    const facts = el('dl', 'sys-facts');
    rows.forEach(function (row) {
      const pair = el('div', 'sys-fact');
      const value = el('dd');
      value.append(row[1]);
      if (row[2]) {
        const change = el('button', 'btn btn-small sys-change', row[2][0]);
        change.type = 'button';
        change.addEventListener('click', row[2][1]);
        value.append(change);
      }
      pair.append(el('dt', '', row[0]), value);
      facts.append(pair);
    });
    box.append(facts);
    return box;
  }

  function homebaseDetails() {
    const short = Homebase.status.formatShort;
    const box = el('section');
    const head = el('header', 'sys-head');
    const name = el('div', 'home-item-body');
    name.append(el('h2', '', 'Homebase'), el('span', 'home-note', STATES[homebaseState()] + ' · up '
      + short(server.app_uptime_seconds) + ' · machine up ' + short(server.host_uptime_seconds)));
    head.append(light({ state: homebaseState() }), name);
    box.append(head);
    if (server.warnings.length) {
      const list = el('ul', 'sys-warnings');
      server.warnings.forEach(function (text) { list.append(el('li', 'sys-alert', text)); });
      box.append(list);
    }

    const disk = el('span', 'sys-disk');
    disk.append(diskLine(server.disk));
    if (server.disk) disk.append(diskBar(server.disk));
    const https = server.https;
    const push = server.services;
    box.append(factSection('Server', [
      ['Version', (server.version || 'Unknown') + (server.commit ? ' · ' + server.commit.sha.slice(0, 7) : ''),
        ['Updates', Homebase.status.openUpdates]],
      ['Disk', disk],
      ['Database', Homebase.status.formatBytes(server.database_bytes)],
      ['Last backup', backupLine()],
      ['HTTPS', https ? (https.own ? 'Own certificate' : https.ca ? 'Homebase’s CA' : 'Self-signed')
        + ' · expires ' + https.expires : 'Off', https && ['Change', Homebase.status.openHttps]],
      ['Push', push.push_enabled ? 'On · ' + push.devices + (push.devices === 1 ? ' device' : ' devices') + ' · '
        + push.pending + ' waiting' + (push.failed_24h ? ' · ' + push.failed_24h + ' failed today' : '')
        : 'Off'],
    ]));
    const counts = server.cards.by_status;
    box.append(factSection('Tasks', (Homebase.state.workflows || []).map(function (flow) {
      return [flow.label, String(counts[flow.status] || 0)];
    }).concat([['Archived', String(server.cards.archived)], ['Created, all time', String(server.cards.created)]])));
    return box;
  }

  function lastReport(system) {
    return system.reported_at ? 'Last report ' + ago(system.reported_at) : 'No report yet';
  }

  async function change(promise, message) {
    try {
      await promise;
      Homebase.toast(message);
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
    show();
  }

  function deleteButton(system, close) {
    const it = system.integration;
    const button = el('button', 'btn btn-danger sys-delete', 'Delete');
    button.type = 'button';
    button.setAttribute('aria-label', 'Delete ' + title(system));
    button.addEventListener('click', function () {
      close();
      Homebase.confirm({
        title: 'Delete ' + title(system) + '?',
        message: (it ? 'Homebase stops watching it and deletes its key and results.'
          : 'A script of yours reports this one. It comes back with the next report, so turn that script off too.')
          + ' Tasks it made stay.' + (it && it.runs && it.connected ? ' Its server keeps two small files: see docs/integrations.md.' : '')
          + (it && it.reports && it.connected ? ' Take Homebase’s command out from in front of yours too.' : ''),
        confirmLabel: 'Delete',
        onConfirm: function () {
          location.hash = 'systems';
          return change(Homebase.api.request('DELETE', it ? '/api/integrations/' + it.id
            : '/api/systems?' + new URLSearchParams({ system: system.system, address: system.address })), 'Deleted.');
        },
      });
    });
    return button;
  }

  // Behind the cog: how Homebase is connected to it, and Delete. A script's own reports have only that.
  function settings(system, cog) {
    const it = system.integration;
    const frame = Homebase.openDialog({ labelledBy: 'sys-settings-heading', onClose: function () {
      const now = document.querySelector('.sys-cog');   // the page may have been redrawn behind it
      if (!cog.isConnected && now) now.focus();
    } });
    const heading = el('h2', '', title(system));
    heading.id = 'sys-settings-heading';
    const actions = el('div', 'auto-actions');
    const action = function (label, act) {
      const button = el('button', 'btn', label);
      button.type = 'button';
      button.addEventListener('click', act);
      actions.append(button);
    };
    frame.dialog.append(heading, el('p', 'home-note', !it ? 'A script of yours reports this one.' : (it.paused ? 'Paused: nobody is checking it.'
      : it.reports ? 'It reports by itself' + (it.every
        ? ', at least every ' + (Homebase.integration.REPORT_EVERY.find(function (e) { return e[0] === it.every; }) || [0, it.every + ' minutes'])[1] + '.' : ', and may be quiet for as long as it likes.')
        : 'Checked every ' + (it.every === 1 ? 'minute' : it.every + ' minutes') + '.') + ' Alerts go to ' + it.owner + '.'));
    if (it) {
      // Those that open another dialog leave this one to be replaced by it.
      if (it.runs || it.reports) {
        action(it.connected ? 'New key' : 'Set up results', function () {
          if (!it.connected || it.runs) { Homebase.integration.setup(system); return; }   // Ansible's asks first
          Homebase.confirm({
            title: 'Make a new key?',
            message: 'The one on the server stops working. No results arrive until you run the new script there.',
            confirmLabel: 'Make a new key',
            onConfirm: function () { return Homebase.integration.setup(system); },
          });
        });
      }
      action('Change', function () { Homebase.integration.open(system); });
      action(it.paused ? 'Resume' : 'Pause', function () {
        frame.close();
        change(Homebase.api.request('PATCH', '/api/integrations/' + it.id, { paused: !it.paused }), it.paused ? 'Checking again.' : 'Paused.');
      });
    }
    actions.append(deleteButton(system, frame.close));
    frame.dialog.append(actions);
    actions.querySelector('button').focus();
  }

  function systemWindow(system) {
    const box = el('button', 'sys-window');
    box.type = 'button';
    const head = el('span', 'sys-head');
    const name = el('span', 'home-item-body');
    name.append(el('strong', '', system.system), el('span', 'home-note', STATES[system.state]));
    head.append(light(system), name);
    box.append(head);
    if (address(system)) box.append(line('Address', address(system)));
    quickFacts(system).forEach(function (fact) { box.append(line(fact[0], fact[1])); });
    if (system.integration && system.integration.runs) box.append(line('Playbooks', playbookSummary(system.integration)));
    if (hasUpdates(system)) box.append(line('Updates', updatesSummary(system.integration)));
    if (system.integration && system.integration.scripts_old) box.append(el('span', 'sys-alert', 'Its scripts need updating'));
    if (system.findings.length) box.append(el('span', 'sys-alert', system.findings[0].title
      + (system.findings.length > 1 ? ' and ' + (system.findings.length - 1) + ' more' : '')));
    box.append(el('span', 'home-note sys-checked', lastReport(system)));
    box.addEventListener('click', function () { location.hash = link(system); });
    return box;
  }

  function details(system) {
    const it = system.integration;
    const box = el('section');
    const head = el('header', 'sys-head');
    const name = el('div', 'home-item-body');
    const count = system.findings.length;
    name.append(el('h2', '', title(system)), el('span', 'home-note', [STATES[system.state],
      admin() && !count && system.state === 'ok' ? 'No alerts' : '',
      system.reported_at ? lastReport(system) : ''].filter(Boolean).join(' · ')));
    head.append(light(system), name);
    box.append(head);
    if (!admin()) { box.append(jobs(system)); return box; }
    const cog = el('button', 'btn sys-cog');
    cog.type = 'button';
    cog.title = 'Connection and Delete';
    cog.setAttribute('aria-label', 'Settings of ' + title(system));
    cog.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-settings"></use></svg>';
    cog.addEventListener('click', function () { settings(system, cog); });
    if (Homebase.assistant.ready()) {
      const ask = el('button', 'btn sys-ask', 'Ask AI');
      ask.type = 'button';
      ask.addEventListener('click', function () { Homebase.assistant.open({ kind: 'system', id: title(system), title: title(system) }); });
      head.append(ask);
    }
    head.append(cog);
    if (count) {   // closed for Ansible, whose page has more to show
      const key = title(system) + ' alerts';
      const open = el('details', 'sys-alerts');
      open.open = key in opened ? opened[key] : !(it && it.runs);
      const line_ = el('summary', '', 'Alerts (' + count + ')');
      line_.addEventListener('click', function () { opened[key] = !open.open; });
      open.append(line_, alerts(system));
      box.append(open);
    }
    if (it && it.error) box.append(el('p', 'sys-alert', it.error));
    if (it && it.scripts_old) {
      box.append(el('p', 'sys-alert', 'The scripts on this server are from an older Homebase, so jobs may miss newer features. ' +
        'Press the cog, then New key, and run the script there. This goes away the next time the server asks for jobs.'));
    }
    if (it && it.runs) {   // Ansible: its only fact, up or down, is in the header already
      const pair = el('div', 'sys-pair');
      if (hasUpdates(system)) pair.append(updates(it));
      pair.append(playbooks(system));
      box.append(pair, jobs(system));
      return box;
    }
    system.checks.filter(function (c) { return c.facts.length; }).forEach(function (c) { box.append(check(c)); });
    if (it && it.devices.length) box.append(devices(it));
    return box;
  }

  function drawPage() {
    const wanted = location.hash.replace(/^#\/?/, '');
    const one = wanted.indexOf('systems/') === 0;
    if (arranging && !one && allowed()) return;   // don't pull the tiles out from under a drag; Done draws again
    endArranging();
    document.getElementById('systems-arrange').hidden = true;   // shown below, with something to arrange
    document.getElementById('systems-intro').hidden = one;
    document.getElementById('systems-add').hidden = !admin();
    const root = document.getElementById('systems-root');
    redraw(root, function () {
      if (!allowed()) { root.append(el('p', 'auto-empty', 'Only admins can see the systems.')); return; }
      if (one) {
        const back = el('button', 'btn sys-back', '← All systems');
        back.type = 'button';
        back.addEventListener('click', function () { location.hash = 'systems'; });
        root.append(back);
      }
      if (wanted === HOMEBASE) {
        root.append(server ? homebaseDetails() : el('p', 'auto-empty', 'Could not get Homebase’s status.'));
        return;
      }
      if (failed) { root.append(el('p', 'auto-empty', 'Could not check your systems: ' + failed)); return; }
      if (one) {
        const system = systems.find(function (s) { return link(s) === wanted; });
        root.append(system ? details(system) : el('p', 'auto-empty', 'This system isn’t reporting to Homebase any more.'));
        return;
      }
      const grid = el('div', 'sys-windows');
      root.append(grid);
      const all = systems.map(function (system) { return [nameOf(system), systemWindow(system)]; });
      if (server) all.unshift([OWN, homebaseWindow()]);
      inOrder(all, function (tile) { return tile[0]; }).forEach(function (tile) { tile[1].dataset.name = tile[0]; grid.append(tile[1]); });
      document.getElementById('systems-arrange').hidden = all.length < 2;
      if (!systems.length) {
        root.append(el('p', 'auto-empty', admin() ? 'Nothing else connected yet. Add your first tool with the + above.'
          : 'No Ansible server is connected yet. An admin can add one.'));
        return;
      }
      const table = servers();
      if (table) root.append(table);
    }, drawn === wanted);
    drawn = wanted;
    Homebase.motion.cascade(document.getElementById('view-systems'));
  }

  // ---- Loading ----

  async function load() {
    if (!allowed()) return;
    const answers = await Promise.allSettled([Homebase.api.getSystems(),
      admin() && shown('systems') ? Homebase.api.getStatus() : Promise.resolve(server)]);
    systems = answers[0].value || systems;
    failed = answers[0].status === 'rejected' ? answers[0].reason.message : '';   // never keep showing an old green light
    server = answers[1].value || null;
  }

  // The page, with fresh cards too: its alerts have the Automation tab's buttons.
  async function show() {
    if (!Homebase.state.user) return;   // boot calls again once it knows who is signed in
    if (systems) drawPage();   // what we know now; then the latest
    await load();
    drawPage();
  }

  function waiting() {
    return (systems || []).some(function (s) {
      return s.state === 'waiting' || ((s.integration && s.integration.requests) || []).some(function (r) { return r.status === 'waiting' || r.status === 'running'; });
    });
  }

  // Every REFRESH_MS, and every WAITING_MS while a new tool's first report, or a job's result, is on its way.
  let lastTick = 0;
  async function tick(event) {
    if (!event && !waiting() && Date.now() - lastTick < REFRESH_MS) return;
    lastTick = Date.now();
    if (document.visibilityState !== 'visible' || !allowed() || !(shown('home') || shown('systems'))) return;
    await load();
    const widget = document.querySelector('.sys-rows');
    if (widget) redraw(widget, fill, true);
    if (shown('systems')) drawPage();
  }

  function wire() {
    document.getElementById('systems-add').addEventListener('click', function () { Homebase.integration.open(); });
    document.getElementById('systems-arrange').addEventListener('click', startArranging);
    setInterval(tick, WAITING_MS);
    document.addEventListener('visibilitychange', tick);
  }

  return { wire: wire, load: load, show: show, rows: rows };
})();
