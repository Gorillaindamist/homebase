/* First-run tours: a few pop-ups pointing at things in place, with Next / Skip.
   - The main tour, once per person (tour_done): the left column tab by tab, then the top row.
   - The account tour, for admins, the first time they open their avatar menu
     (account_tour_done): where people are managed.
   Settings → "Show the tour again" replays both. Each step points at the first of its
   targets on screen (the sidebar on a PC, the bottom bar on a phone); a step with
   nothing on screen is skipped. */
Homebase.tour = (function () {
  function tab(name, title, text, extra) {
    return Object.assign({ targets: ['#tab-' + name, '.mobile-item[data-view="' + name + '"]'], title: title, text: text }, extra);
  }
  const MAIN = [
    tab('home', 'Home', 'Your day at a glance: today’s tasks, reminders, notes and what needs a decision.'),
    tab('ideas', 'Notes', 'Sticky notes for ideas and things you might do. Keep them to yourself or share them.'),
    tab('tasks', 'Tasks', 'Everything to do, grouped by project. Tap a circle to move a task along.'),
    tab('collections', 'Collections', 'Your photos, in folders. Shared folders can play on the family screens.'),
    tab('calendar', 'Calendar', 'Tasks by the day they’re due.'),
    tab('systems', 'Systems', 'How your servers and Homebase itself are doing. Only admins see it.', { admin: true }),
    { targets: ['#mobile-more'], title: 'More', text: 'The tabs that aren’t in the bottom bar are here, with Search.' },
    { targets: ['.header-search .search-input'], title: 'Search', text: 'Find a task by its title, description, status or category.' },
    { targets: ['#filters-button'], title: 'Filters', text: 'Show only some tasks: by person, category, project or date.' },
    { targets: ['#epics-button'], title: 'Projects', text: 'A project groups tasks toward one goal, like “Redo the shed”.' },
    { targets: ['#categories-button'], admin: true, title: 'Categories', text: 'The coloured labels tasks can have. Admins add and rename them.' },
    { targets: ['#capture-button', '#mobile-create'], title: 'Add something', text: 'Tap + to add a task, a note or a reminder.' },
    { targets: ['#notif-button'], title: 'Notifications', text: 'The bell rings when someone mentions you, gives you a task or a reminder comes due.' },
    { targets: ['#user-menu-button'], title: 'You', text: 'Your settings, profile, themes and signing out.' },
    { targets: ['#view-home .home-myday .task-circle', '#view-home .home-myday'], title: 'Your day',
      text: 'Tap a task’s circle to start it (On it, half full). Tap it again when it’s done (full).', home: true, later: true },
  ];
  const ACCOUNT = [
    { targets: ['#menu-settings'], title: 'Settings', text: 'For admins, Settings is where you look after people and the server.',
      then: function () { document.getElementById('user-menu').hidden = true; switchView('settings'); } },
    { targets: ['#menu-users'], later: true, title: 'User Mgmt', text: 'Add people and pick their role: user, admin, or Dashboard for a shared screen like the kitchen. Reset passwords and make API keys for AIs here.' },
    { targets: ['#menu-activity'], later: true, title: 'Activity Log', text: 'Who changed what, and when, with a way to undo a change.' },
  ];
  let box = null, ring = null, current = null, doneKey = null;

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
    const key = doneKey;
    close();
    try {
      Homebase.state.preferences = await Homebase.api.updatePreferences({ [key]: true });
    } catch (error) { /* shown again next time; nothing lost */ }
  }

  function onKey(event) { if (event.key === 'Escape') finish(); }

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

  function button(text, className, onClick) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = className;
    node.textContent = text;
    node.addEventListener('click', function (event) { event.stopPropagation(); onClick(); });
    return node;
  }

  function show(steps, index) {
    current = steps[index];
    if (current.home && typeof switchView === 'function') switchView('home');
    box.innerHTML = '';
    const heading = document.createElement('h2');
    heading.id = 'tour-heading';
    heading.textContent = current.title;
    const text = document.createElement('p');
    text.textContent = current.text;
    const count = document.createElement('span');
    count.className = 'tour-count';
    count.textContent = (index + 1) + ' of ' + steps.length;
    const last = index === steps.length - 1;
    const next = button(last ? 'Done' : 'Next', 'btn btn-primary', function () {
      if (current.then) current.then();
      if (last) finish(); else show(steps, index + 1);
    });
    const actions = document.createElement('div');
    actions.className = 'tour-actions';
    actions.append(count);
    if (!last) actions.append(button('Skip', 'btn', finish));
    actions.append(next);
    box.append(heading, text, actions);
    place();
    setTimeout(place, 300);   // again once a view that just opened has finished sliding in
    next.focus();
  }

  function run(all, key) {
    close();
    const admin = Homebase.state.user && Homebase.state.user.role === 'admin';
    // Steps for admins only, and steps with nothing on this screen (a phone has no search box), drop out.
    const steps = all.filter(function (step) { return (admin || !step.admin) && (step.later || find(step)); });
    if (!steps.length) return;
    doneKey = key;
    ring = document.createElement('div');
    ring.className = 'tour-ring';
    box = document.createElement('div');
    box.className = 'tour-box';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-labelledby', 'tour-heading');
    box.addEventListener('click', function (event) { event.stopPropagation(); });   // keeps the avatar menu open
    document.body.append(ring, box);
    window.addEventListener('resize', place);
    document.addEventListener('keydown', onKey);
    show(steps, 0);
  }

  function start() {
    if (typeof switchView === 'function') switchView('home');
    run(MAIN, 'tour_done');
  }

  // After sign-in: once per person.
  function maybeStart() {
    const prefs = Homebase.state.preferences;
    if (prefs && !prefs.tour_done) start();
  }

  function wire() {
    const again = document.getElementById('menu-tour');
    if (again) again.addEventListener('click', async function () {
      // The account tour comes back too, at the next click on the avatar.
      try { Homebase.state.preferences = await Homebase.api.updatePreferences({ account_tour_done: false }); } catch (error) { /* only that part */ }
      start();
    });
    const avatar = document.getElementById('user-menu-button');
    if (avatar) avatar.addEventListener('click', function () {
      const prefs = Homebase.state.preferences;
      const admin = Homebase.state.user && Homebase.state.user.role === 'admin';
      // After the menu opens (this click opens it); not over the main tour.
      if (admin && prefs && !prefs.account_tour_done && !box) setTimeout(function () { run(ACCOUNT, 'account_tour_done'); });
    });
  }

  return { start: start, maybeStart: maybeStart, wire: wire };
})();
