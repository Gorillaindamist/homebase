/* The dashboard screen (templates/dashboard.html): clock, weather, today for everyone, systems.
   Read-only, and left on for weeks: it refreshes itself, and api.js reloads it after an update. */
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
    document.getElementById('dash-time').textContent = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    document.getElementById('dash-date').textContent = now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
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
        const row = el('li', 'dash-task' + (task.started ? ' is-started' : ''));
        const label = when(task.due_date, today.date);
        row.append(el('span', 'dash-dot'), el('span', 'dash-title', task.title));
        if (label) row.append(el('span', 'dash-when' + (label === 'Overdue' ? ' is-late' : ''), label));
        list.append(row);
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
  }

  async function refresh() {
    try {
      const data = await Homebase.api.getDashboard();
      drawToday(data.today);
      drawSystems(data.systems);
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
