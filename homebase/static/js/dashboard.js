/* The dashboard screen (templates/dashboard.html): clock, weather, today for everyone, systems.
   It can open a task to read it and leave a note (a shared idea); it changes nothing else.
   Left on for weeks: it refreshes itself, and api.js reloads it after an update. */
(function () {
  const REFRESH_MS = 60 * 1000;
  const WEATHER_MS = 10 * 60 * 1000;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function tick() {
    const now = new Date();
    const time = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const date = now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
    document.getElementById('dash-time').textContent = time;
    document.getElementById('dash-date').textContent = date;
    document.getElementById('dash-saver-time').textContent = time;
    document.getElementById('dash-saver-date').textContent = date;
  }

  // Names as the rest of Homebase shows them: first letter capitalized.
  function display(name) { return name ? name.charAt(0).toUpperCase() + name.slice(1) : 'Anyone'; }

  function when(due, today) {
    if (!due) return '';
    if (due < today) return 'Overdue';
    if (due === today) return 'Today';
    return new Date(due + 'T12:00:00').toLocaleDateString([], { weekday: 'short' });
  }

  function drawToday(today) {
    const root = document.getElementById('dash-people');
    root.replaceChildren();
    if (!today.people.length) {
      root.append(el('p', 'dash-empty', 'Nothing due this week. Enjoy it.'));
      return;
    }
    for (const person of today.people) {
      const card = el('section', 'dash-person');
      card.append(el('h2', '', display(person.name)));
      const list = el('ul', 'dash-tasks');
      for (const task of person.tasks) {
        const item = el('li');
        const row = el('button', 'dash-task' + (task.started ? ' is-started' : ''));
        row.type = 'button';
        const label = when(task.due_date, today.date);
        row.append(el('span', 'dash-dot'), el('span', 'dash-title', task.title));
        if (label) row.append(el('span', 'dash-when' + (label === 'Overdue' ? ' is-late' : ''), label));
        row.addEventListener('click', function () { openTask(task.id); });
        item.append(row);
        list.append(item);
      }
      card.append(list);
      root.append(card);
    }
  }

  function drawSystems(systems) {
    const line = document.getElementById('dash-systems');
    const total = Object.values(systems.counts).reduce(function (a, b) { return a + b; }, 0);
    line.hidden = !total;
    if (!total) return;
    const trouble = systems.trouble;
    const warnings = systems.counts.warning || 0;
    line.className = 'dash-systems ' + (trouble.length ? 'is-bad' : warnings ? 'is-warn' : 'is-ok');
    line.textContent = trouble.length ? 'Needs a look: ' + trouble.join(', ')
      : warnings ? 'Everything is up; ' + warnings + (warnings === 1 ? ' system has' : ' systems have') + ' a note for the admin'
      : 'Everything is up';
  }

  function drawWeather(weather) {
    const box = document.getElementById('dash-weather');
    const reading = weather && weather.place && weather.reading;
    box.hidden = !reading;
    if (!reading) return;
    const degree = weather.place.units === 'celsius' ? '°C' : '°F';
    const now = Homebase.sky(reading.code);
    const today = reading.days[0];
    box.replaceChildren(el('span', 'dash-sky', now[1]), el('b', 'dash-temp', reading.temperature + degree));
    box.firstChild.setAttribute('aria-hidden', 'true');
    box.append(el('span', 'dash-sky-words', now[2] + (today ? ' · ' + Math.round(today.high) + '° / ' + Math.round(today.low) + '°' : '')));
    document.getElementById('dash-saver-weather').textContent = now[1] + ' ' + reading.temperature + degree + ' · ' + now[2];
  }

  // A photo behind the screen, if an admin picked one (Collections → a photo → Use as background).
  function drawBackground(id) {
    document.body.classList.toggle('has-photo', Boolean(id));
    if (id) document.body.style.setProperty('--photo', 'url("/api/dashboard/background?id=' + id + '")');
    else document.body.style.removeProperty('--photo');
  }

  // ---- The screensaver ----

  const IDLE_MS = 5 * 60 * 1000;   // untouched this long, it starts
  const PHOTO_MS = 20 * 1000;      // each photo shows this long
  const saver = document.getElementById('dash-saver');
  const layers = saver.querySelectorAll('.dash-saver-photo');
  let idleTimer = null, photoTimer = null, queue = [], front = 0;

  function shuffle(list) {
    for (let i = list.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  }

  // The next photo fades in over the last one, once it has loaded. A fresh list each round,
  // so photos added or folders unticked show up without a reload.
  async function nextPhoto() {
    if (!queue.length) {
      try { queue = shuffle((await Homebase.api.request('GET', '/api/dashboard/photos')).photos); } catch (_e) { queue = []; }
    }
    if (saver.hidden) return;
    if (!queue.length) { layers.forEach(function (img) { img.classList.remove('is-shown'); }); return; }   // clock and weather only
    const back = layers[1 - front];
    back.onload = function () {
      back.classList.add('is-shown');
      layers[front].classList.remove('is-shown');
      front = 1 - front;
    };
    back.src = '/api/dashboard/photos/' + queue.pop();
  }

  function startSaver() {
    // Not over an open dialog: someone may be halfway through a note.
    if (document.querySelector('dialog[open]')) { idleTimer = setTimeout(startSaver, IDLE_MS); return; }
    saver.hidden = false;
    nextPhoto();
    photoTimer = setInterval(nextPhoto, PHOTO_MS);
  }

  function stopSaver() {
    saver.hidden = true;
    clearInterval(photoTimer);
    layers.forEach(function (img) { img.classList.remove('is-shown'); });
    queue = [];
  }
  // Any touch or key starts the idle wait again. The screensaver covers everything, so the
  // tap that wakes it lands on it, not on a button underneath.
  function active(event) {
    if (event.type === 'keydown' && !saver.hidden) stopSaver();
    clearTimeout(idleTimer);
    idleTimer = setTimeout(startSaver, IDLE_MS);
  }
  ['pointerdown', 'keydown'].forEach(function (type) { document.addEventListener(type, active, true); });
  saver.addEventListener('click', stopSaver);
  idleTimer = setTimeout(startSaver, IDLE_MS);

  // Keep the screen on (needs HTTPS; on plain HTTP set the tablet itself never to sleep).
  async function stayAwake() {
    if (!navigator.wakeLock || document.visibilityState !== 'visible') return;
    try { await navigator.wakeLock.request('screen'); } catch (_e) { /* not allowed here */ }
  }
  document.addEventListener('visibilitychange', stayAwake);
  stayAwake();

  // ---- Today | Shared notes ----

  let showing = 'today';
  for (const b of document.querySelectorAll('.dash-switch button')) {
    b.addEventListener('click', function () { show(b.dataset.show); });
  }
  function show(what) {
    showing = what;
    for (const b of document.querySelectorAll('.dash-switch button')) b.setAttribute('aria-pressed', String(b.dataset.show === what));
    document.getElementById('dash-people').hidden = what !== 'today';
    document.getElementById('dash-notes').hidden = what !== 'notes';
    if (what === 'notes') refreshNotes();
  }

  // A note's tilt, the same every time for the same note.
  function tilt(id) { return ((id * 37) % 7) - 3; }

  function drawNotes(notes) {
    const board = document.getElementById('dash-notes');
    board.replaceChildren();
    if (!notes.length) {
      board.append(el('li', 'dash-empty', 'No shared notes. Leave one for the house.'));
      return;
    }
    for (const note of notes) {
      // The Notes page's paper (ideas.css): strip, crease, peeled corner; colored by category like there.
      const item = el('li', 'dash-note accent-top' + (note.color ? ' accent-cat cat-' + note.color : ''));
      item.style.setProperty('--tilt', tilt(note.id) + 'deg');
      const pin = el('span', 'idea-pin');
      pin.setAttribute('aria-hidden', 'true');
      pin.innerHTML = Homebase.PIN;
      const open = el('button', 'dash-note-body');
      open.type = 'button';
      open.append(el('span', 'idea-title', note.title));
      if (note.notes) open.append(el('span', 'idea-notes', note.notes));
      open.append(el('span', 'dash-note-by', (note.everyones ? 'From the ' : 'By ') + display(note.author)));
      open.addEventListener('click', function () { openNote(note); });
      item.append(pin, open);
      board.append(item);
    }
  }

  async function refreshNotes() {
    try { drawNotes(await Homebase.api.request('GET', '/api/dashboard/notes')); } catch (_e) { /* keep what's shown */ }
  }

  function readOut(title, facts, text, actions) {
    document.getElementById('dash-read-actions').replaceChildren.apply(document.getElementById('dash-read-actions'), actions || []);
    document.getElementById('dash-task-title').textContent = title;
    document.getElementById('dash-task-meta').textContent = facts.join(' · ');
    const body = document.getElementById('dash-task-text');
    body.textContent = text || 'No details.';
    body.classList.toggle('is-empty', !text);
    document.getElementById('dash-task').showModal();
  }

  // Done or Remove: off the board; whoever wrote it gets a notification (not for the screen's own notes).
  function openNote(note) {
    const done = el('button', 'btn btn-primary', '✓ Done');
    done.type = 'button';
    done.addEventListener('click', function () { closeNote(note, 'done'); });
    const remove = el('button', 'btn', 'Remove');
    remove.type = 'button';
    remove.addEventListener('click', function () {
      if (confirm('Remove “' + note.title + '” from the board?')) closeNote(note, 'removed');
    });
    readOut(note.title, ['Shared note', (note.everyones ? 'from the ' : 'by ') + display(note.author)].concat(note.category ? [note.category] : []),
      note.notes, [done, remove]);
  }

  async function closeNote(note, how) {
    try {
      await Homebase.api.request('POST', '/api/dashboard/notes/' + note.id + '/close', { how: how });
      const told = note.everyones ? '' : ' ' + display(note.author) + ' will be told.';
      toast((how === 'done' ? 'Done: ' : 'Removed: ') + note.title + '.' + told);
    } catch (_e) { /* already gone */ }
    document.getElementById('dash-task').close();
    refreshNotes();
  }

  async function openTask(id) {
    try {
      const task = await Homebase.api.request('GET', '/api/dashboard/tasks/' + id);
      const facts = [task.status, task.owner ? display(task.owner) : 'Anyone'];
      if (task.due_date) facts.push('due ' + new Date(task.due_date + 'T12:00:00').toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }));
      if (task.project) facts.push('for ' + task.project);
      if (task.category) facts.push(task.category);
      readOut(task.title, facts, task.description);
    } catch (_e) { refresh(); }   // gone since the list was drawn
  }

  function fillPeople(people) {
    const select = document.getElementById('dash-note-for');
    const chosen = select.value;
    select.replaceChildren(new Option('Anyone', ''));
    for (const p of people) select.append(new Option(display(p.name), String(p.id)));
    select.value = chosen;
  }

  const noteDialog = document.getElementById('dash-note-dialog');
  document.getElementById('dash-note').addEventListener('click', function () {
    document.getElementById('dash-note-form').reset();
    document.getElementById('dash-note-error').textContent = '';
    noteDialog.showModal();
    document.getElementById('dash-note-title').focus();
  });
  document.getElementById('dash-note-cancel').addEventListener('click', function () { noteDialog.close(); });
  document.getElementById('dash-note-form').addEventListener('submit', async function (event) {
    event.preventDefault();
    const who = document.getElementById('dash-note-for').value;
    try {
      await Homebase.api.request('POST', '/api/dashboard/notes', {
        title: document.getElementById('dash-note-title').value.trim(),
        notes: document.getElementById('dash-note-notes').value.trim(),
        for: who ? Number(who) : null,
      });
      noteDialog.close();
      if (showing === 'notes') refreshNotes();
      toast(who ? 'Note left for ' + document.getElementById('dash-note-for').selectedOptions[0].textContent : 'Note left for everyone');
    } catch (error) {
      document.getElementById('dash-note-error').textContent = error.message;
    }
  });

  function toast(text) {
    const note = el('div', 'dash-toast', text);
    note.setAttribute('role', 'status');
    document.body.append(note);
    setTimeout(function () { note.remove(); }, 3000);
  }

  async function refresh() {
    try {
      const data = await Homebase.api.getDashboard();
      fillPeople(data.people);
      if (showing === 'notes') refreshNotes();
      drawToday(data.today);
      drawSystems(data.systems);
      drawBackground(data.background);
    } catch (error) {
      if (error.status === 401) location.assign('/login');   // signed out from user management
    }
  }

  async function refreshWeather() {
    try { drawWeather(await Homebase.api.getWeather()); } catch (_e) { /* keep what's shown */ }
  }

  document.getElementById('dash-signout').addEventListener('click', async function () {
    if (!confirm('Sign this screen out?')) return;
    try { await Homebase.api.request('POST', '/api/auth/logout'); } finally { location.assign('/login'); }
  });

  (async function boot() {
    tick();
    setInterval(tick, 1000);
    try { Homebase.csrfToken = (await Homebase.api.request('GET', '/api/auth/me')).csrf_token; } catch (_e) { /* refresh() handles 401 */ }
    refresh();
    refreshWeather();
    setInterval(refresh, REFRESH_MS);
    setInterval(refreshWeather, WEATHER_MS);
  })();
})();
