/* First-run tour: a few pop-ups pointing at things in place, with Next / Skip.
   Shown once per person (the tour_done preference); Settings → "Show the tour again"
   replays it. Each step points at the first of its targets that is on screen
   (the sidebar on a PC, the bottom bar on a phone), or sits in the middle. */
Homebase.tour = (function () {
  const STEPS = [
    { targets: ['.sidebar .view-tabs', '.mobile-bar'], title: 'Where you are',
      text: 'These are your tabs: Home, Notes, Tasks, Collections and Calendar. Tap one to go there (on a phone, More has the rest).' },
    { targets: ['#tab-systems', '#mobile-more'], admin: true, title: 'Systems',
      text: 'Systems shows how your servers and Homebase itself are doing. Only admins see it.' },
    { targets: ['#capture-button', '#mobile-create'], title: 'Add a task',
      text: 'Tap + to add a task, a note or a reminder.' },
    { targets: ['#view-home .home-myday .task-circle', '#view-home .home-myday'], title: 'Your day on Home',
      text: 'Tap a task’s circle to start it (On it, half full). Tap it again when it’s done (full).' },
    { targets: ['#tab-ideas', '.mobile-item[data-view="ideas"]', '#mobile-more'], title: 'Notes',
      text: 'Notes are sticky notes for ideas and things you might do. Keep them to yourself or share them.' },
    { targets: ['#tab-collections', '.mobile-item[data-view="collections"]', '#mobile-more'], title: 'Collections',
      text: 'Collections holds your photos, in folders. Shared folders can play on the family screens.' },
  ];
  let box = null, ring = null;

  function visible(node) { return node && node.getClientRects().length > 0; }

  function find(step) {
    for (const selector of step.targets) {
      const node = document.querySelector(selector);
      if (visible(node)) return node;
    }
    return null;
  }

  function close() {
    if (box) box.remove();
    if (ring) ring.remove();
    box = ring = null;
    window.removeEventListener('resize', place);
    document.removeEventListener('keydown', onKey);
  }

  async function finish() {
    close();
    try {
      Homebase.state.preferences = await Homebase.api.updatePreferences({ tour_done: true });
    } catch (error) { /* shown again next time; nothing lost */ }
  }

  function onKey(event) { if (event.key === 'Escape') finish(); }

  let current = null;
  function place() {
    if (!box) return;
    const target = find(current);
    ring.hidden = !target;
    if (!target) {   // nothing to point at: the middle of the screen
      box.style.left = Math.max(8, (innerWidth - box.offsetWidth) / 2) + 'px';
      box.style.top = Math.max(8, (innerHeight - box.offsetHeight) / 2) + 'px';
      return;
    }
    target.scrollIntoView({ block: 'nearest' });
    const r = target.getBoundingClientRect();
    Object.assign(ring.style, { left: r.left - 4 + 'px', top: r.top - 4 + 'px', width: r.width + 8 + 'px', height: r.height + 8 + 'px' });
    // Beside a tall or left-hand target (the sidebar), else below it, else above it.
    let left, top;
    if (r.height > innerHeight / 3 || (r.right < innerWidth / 3 && r.width < innerWidth / 3)) {
      left = r.right + 12; top = r.top;
    } else {
      left = r.left + r.width / 2 - box.offsetWidth / 2;
      top = r.bottom + 12 + box.offsetHeight < innerHeight ? r.bottom + 12 : r.top - 12 - box.offsetHeight;
    }
    box.style.left = Math.min(Math.max(8, left), innerWidth - box.offsetWidth - 8) + 'px';
    box.style.top = Math.min(Math.max(8, top), innerHeight - box.offsetHeight - 8) + 'px';
  }

  function show(steps, index) {
    current = steps[index];
    box.innerHTML = '';
    const heading = document.createElement('h2');
    heading.id = 'tour-heading';
    heading.textContent = current.title;
    const text = document.createElement('p');
    text.textContent = current.text;
    const count = document.createElement('span');
    count.className = 'tour-count';
    count.textContent = (index + 1) + ' of ' + steps.length;
    const skip = document.createElement('button');
    skip.type = 'button';
    skip.className = 'btn';
    skip.textContent = 'Skip';
    skip.addEventListener('click', finish);
    const last = index === steps.length - 1;
    const next = document.createElement('button');
    next.type = 'button';
    next.className = 'btn btn-primary';
    next.textContent = last ? 'Done' : 'Next';
    next.addEventListener('click', function () { if (last) finish(); else show(steps, index + 1); });
    const actions = document.createElement('div');
    actions.className = 'tour-actions';
    actions.append(count, last ? '' : skip, next);
    box.append(heading, text, actions);
    place();
    next.focus();
  }

  function start() {
    close();
    if (typeof switchView === 'function') switchView('home');   // the circle step is on Home
    const admin = Homebase.state.user && Homebase.state.user.role === 'admin';
    const steps = STEPS.filter(function (step) { return admin || !step.admin; });
    ring = document.createElement('div');
    ring.className = 'tour-ring';
    box = document.createElement('div');
    box.className = 'tour-box';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-labelledby', 'tour-heading');
    document.body.append(ring, box);
    window.addEventListener('resize', place);
    document.addEventListener('keydown', onKey);
    show(steps, 0);
  }

  // After sign-in: once per person.
  function maybeStart() {
    const prefs = Homebase.state.preferences;
    if (prefs && !prefs.tour_done) start();
  }

  function wire() {
    const again = document.getElementById('menu-tour');
    if (again) again.addEventListener('click', start);
  }

  return { start: start, maybeStart: maybeStart, wire: wire };
})();
