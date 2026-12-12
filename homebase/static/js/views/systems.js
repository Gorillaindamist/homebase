/* Systems: the tools your scanners watch and whether they're healthy
   (GET /api/systems, admins only). Home's Systems widget shows one line each;
   clicking it opens the page (#systems) with the open alerts and the facts from
   the latest reports. Both are redrawn every minute while on screen. */
window.Homebase = window.Homebase || {};

Homebase.systems = (function () {
  const REFRESH_MS = 60 * 1000;
  const STATES = { ok: 'Healthy', warning: 'Needs attention', critical: 'Critical', silent: 'Not reporting' };

  let systems = null;   // null until the first answer
  let failed = '';      // why the last fetch failed

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function admin() { return Boolean(Homebase.state.user && Homebase.state.user.role === 'admin'); }
  function shown(name) { return !document.getElementById('view-' + name).hidden; }
  function ago(ts) { return Homebase.notifications.relative(ts); }

  function light(system) {
    const icon = el('span', 'sys-icon is-' + system.state);
    icon.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-systems"></use></svg>';
    return icon;
  }

  // What Home says under the name: healthy, or the worst of what's wrong.
  function summary(system) {
    if (system.state === 'ok') return 'Healthy · no alerts';
    if (system.state === 'silent') return STATES.silent + ': its health is unknown';
    const more = system.findings.length - 1;
    return STATES[system.state] + ': ' + system.findings[0].title + (more ? ' and ' + more + ' more' : '');
  }

  // ---- Home's widget ----

  function fill(box) {
    box.innerHTML = '';
    if (failed) box.append(el('p', 'home-empty', 'Could not check your systems: ' + failed));
    for (const system of failed ? [] : systems || []) {
      const row = el('button', 'sys-row');
      row.type = 'button';
      const body = el('span', 'home-item-body');
      body.append(el('strong', '', system.system), el('span', 'home-note', summary(system)));
      row.append(light(system), body, el('span', 'home-time', ago(system.reported_at)));
      row.addEventListener('click', function () { location.hash = 'systems'; });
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

  function drawPage() {
    const root = document.getElementById('systems-root');
    root.innerHTML = '';
    if (!admin()) { root.append(el('p', 'auto-empty', 'Only admins can see the systems.')); return; }
    if (failed) { root.append(el('p', 'auto-empty', 'Could not check your systems: ' + failed)); return; }
    if (!systems.length) {
      root.append(el('p', 'auto-empty', 'No system reports here yet. To watch a Pi-hole, see scanners/README.md.'));
      return;
    }
    for (const system of systems) {
      const box = el('section', 'sys-system');
      const head = el('header', 'sys-head');
      const title = el('div', 'home-item-body');
      title.append(el('h3', '', system.system), el('span', 'home-note', STATES[system.state] + ' · last report ' + ago(system.reported_at)));
      head.append(light(system), title);
      box.append(head, el('h4', 'auto-section-title', 'Alerts (' + system.findings.length + ')'));
      box.append(system.findings.length ? alerts(system) : el('p', 'auto-empty',
        system.state === 'silent' ? 'Nothing open, but nobody is checking right now.' : 'No alerts.'));
      system.checks.filter(function (c) { return c.facts.length; }).forEach(function (c) { box.append(check(c)); });
      root.append(box);
    }
  }

  // ---- Loading ----

  async function load() {
    if (!admin()) return;
    try {
      systems = await Homebase.api.getSystems();
      failed = '';
    } catch (error) {
      failed = error.message;   // never keep showing an old green light
    }
  }

  // The page, with fresh cards too: its alerts have the Automation tab's buttons.
  async function show() {
    if (!Homebase.state.user) return;   // boot calls again once it knows who is signed in
    await load();
    drawPage();
  }

  async function tick() {
    if (document.visibilityState !== 'visible' || !admin() || !(shown('home') || shown('systems'))) return;
    await load();
    // Not under someone's keyboard focus: redrawing would lose their place.
    const widget = document.querySelector('.sys-rows');
    if (widget && !widget.contains(document.activeElement)) fill(widget);
    if (shown('systems') && !document.getElementById('systems-root').contains(document.activeElement)) drawPage();
  }

  function wire() {
    setInterval(tick, REFRESH_MS);
    document.addEventListener('visibilitychange', tick);
  }

  return { wire: wire, load: load, show: show, rows: rows };
})();
