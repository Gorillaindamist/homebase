/* API client: thin fetch wrappers around the /api endpoints. */
window.Homebase = window.Homebase || {};

/* Reloading after an update (see system/version.py). A Home Screen app keeps
   running the code it loaded, so every answer from the server says which
   version it runs, and a page that sees a newer one reloads: right away if
   nothing is being typed, otherwise after a banner and once the dialog is
   closed. The server refuses changes from an old page (409), so nothing is
   saved by the wrong version in between. */
Homebase.version = (function () {
  const HEADER = 'X-Homebase-Version';
  const meta = document.querySelector('meta[name="homebase-version"]');
  const loaded = meta ? meta.content : '';
  let stale = false;
  let timer = null;

  function busy() {
    const open = ['modal-root', 'confirm-root'].some(function (id) {
      const root = document.getElementById(id);
      return root && root.children.length > 0;
    });
    const field = document.activeElement;
    const typing = field && (field.tagName === 'TEXTAREA' || (field.tagName === 'INPUT'
      && !/^(checkbox|radio|button|submit)$/.test(field.type))) && field.value;
    return open || !!typing;
  }

  function banner() {
    if (document.getElementById('update-banner')) return;
    const bar = document.createElement('div');
    bar.id = 'update-banner';
    bar.className = 'update-banner';
    bar.setAttribute('role', 'alert');
    const text = document.createElement('span');
    text.textContent = 'Homebase was updated. Finish or copy what you’re typing, then reload.';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-small btn-primary';
    button.textContent = 'Reload';
    button.addEventListener('click', function () { location.reload(); });
    bar.append(text, button);
    document.body.appendChild(bar);
  }

  function reloadWhenIdle() {
    // Never twice for the same version: if a reload didn't bring it, ask instead.
    let tried = '';
    try { tried = sessionStorage.getItem('homebase.reloaded-from') || ''; } catch (_e) { /* private mode */ }
    if (tried === loaded) { banner(); return; }
    if (document.visibilityState === 'visible' && !busy()) {
      try { sessionStorage.setItem('homebase.reloaded-from', loaded); } catch (_e) { /* private mode */ }
      location.reload();
      return;
    }
    banner();
    if (!timer) timer = setInterval(reloadWhenIdle, 2000);
  }

  /* Called with each answer's version. */
  function notice(served) {
    if (stale || !loaded || !served || served === loaded) return;
    stale = true;
    reloadWhenIdle();
  }

  /* Coming back to the app (iOS resumes the old page): ask the server once. */
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState !== 'visible' || !loaded) return;
    fetch('/manifest.webmanifest', { method: 'HEAD', cache: 'no-store' })
      .then(function (response) { notice(response.headers.get(HEADER)); }, function () {});
  });

  return { header: HEADER, loaded: loaded, notice: notice, isStale: function () { return stale; } };
})();

Homebase.api = (function () {
  async function request(method, path, body) {
    const options = { method: method, headers: {} };
    if (Homebase.version.loaded) options.headers[Homebase.version.header] = Homebase.version.loaded;
    if (method !== 'GET') options.headers['X-CSRF-Token'] = Homebase.csrfToken || '';
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }

    const response = await fetch(path, options);
    Homebase.version.notice(response.headers.get(Homebase.version.header));

    if (response.status === 204) {
      return null;
    }

    let payload = null;
    try {
      payload = await response.json();
    } catch (_err) {
      /* Non-JSON body; the error branch below produces a generic message. */
    }

    if (!response.ok) {
      if (response.status === 401 && path !== '/api/auth/login') {
        // Back to the same place after signing in (e.g. a tapped notification).
        const here = location.pathname + location.search;
        window.location.assign(here === '/' ? '/login' : '/login?next=' + encodeURIComponent(here));
      }
      const message = (payload && payload.error) || 'Request failed (' + response.status + ')';
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  // Local-time YYYY-MM-DD for "today". Shared by the board, table, and
  // calendar so their overdue highlights always agree.
  function todayKey() {
    const d = new Date();
    const pad = function (v) { return String(v).padStart(2, '0'); };
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  // Exposed at the namespace level (Homebase.todayKey) - the single shared
  // helper the board, table, and calendar call directly.
  Homebase.todayKey = todayKey;

  return {
    request: request,
    getWorkflow: function () { return request('GET', '/api/workflow'); },
    getCards: function () { return request('GET', '/api/cards'); },
    createCard: function (data) { return request('POST', '/api/cards', data); },
    getCard: function (id) { return request('GET', '/api/cards/' + id); },
    updateCard: function (id, data) { return request('PUT', '/api/cards/' + id, data); },
    moveCard: function (id, data) { return request('PATCH', '/api/cards/' + id, data); },
    deleteCard: function (id) { return request('DELETE', '/api/cards/' + id); },

    // Categories: user-defined, managed from the UI (see categories.js).
    getCategories: function () { return request('GET', '/api/categories'); },
    createCategory: function (name) { return request('POST', '/api/categories', { name: name }); },
    renameCategory: function (id, name) { return request('PUT', '/api/categories/' + id, { name: name }); },
    recolorCategory: function (id, color) { return request('PUT', '/api/categories/' + id, { color: color }); },
    // Trash and revert (admins).
    getTrash: function () { return request('GET', '/api/trash'); },
    restoreCard: function (id) { return request('POST', '/api/trash/' + id + '/restore'); },
    purgeCard: function (id) { return request('DELETE', '/api/trash/' + id); },
    emptyTrash: function () { return request('DELETE', '/api/trash'); },
    revertCard: function (id, changes) { return request('POST', '/api/cards/' + id + '/revert', { changes: changes }); },
    // A file as multipart form data (Collections' photos); same headers and errors as request().
    upload: async function (path, form, method) {
      const headers = { 'X-CSRF-Token': Homebase.csrfToken || '' };
      if (Homebase.version.loaded) headers[Homebase.version.header] = Homebase.version.loaded;
      const response = await fetch(path, { method: method || 'POST', headers: headers, body: form });
      let payload = null;
      try { payload = await response.json(); } catch (_err) { /* e.g. a proxy's error page */ }
      if (!response.ok) {
        throw new Error(response.status === 413 ? 'That file is too big.'
          : (payload && payload.error) || 'Upload failed (' + response.status + ')');
      }
      return payload;
    },
    // Server status (admins).
    getStatus: function () { return request('GET', '/api/status'); },
    checkUpdate: function () { return request('POST', '/api/status/check-update'); },
    getUpdate: function () { return request('GET', '/api/status/update'); },
    startUpdate: function () { return request('POST', '/api/status/update'); },
    restartApp: function () { return request('POST', '/api/status/restart'); },
    requestCertificate: function () { return request('POST', '/api/status/certificate/request'); },
    installCertificate: function (data) { return request('PUT', '/api/status/certificate', data); },
    removeCertificate: function () { return request('DELETE', '/api/status/certificate'); },
    makeCa: function () { return request('POST', '/api/status/certificate/ca'); },
    removeCa: function () { return request('DELETE', '/api/status/certificate/ca'); },
    // Epics: any user can create and edit; deleting is admin-only.
    getEpics: function () { return request('GET', '/api/epics'); },
    getAchievements: function () { return request('GET', '/api/achievements'); },
    createEpic: function (data) { return request('POST', '/api/epics', data); },
    updateEpic: function (id, data) { return request('PUT', '/api/epics/' + id, data); },
    deleteEpic: function (id) { return request('DELETE', '/api/epics/' + id); },
    getArchivedEpics: function () { return request('GET', '/api/archive/epics'); },
    archiveEpic: function (id) { return request('POST', '/api/epics/' + id + '/archive'); },
    restoreEpic: function (id) { return request('POST', '/api/epics/' + id + '/restore'); },
    // Comments and the notification bell.
    getComments: function (cardId) { return request('GET', '/api/cards/' + cardId + '/comments'); },
    addComment: function (cardId, body) { return request('POST', '/api/cards/' + cardId + '/comments', { body: body }); },
    deleteComment: function (id) { return request('DELETE', '/api/comments/' + id); },
    getNotifications: function (limit) { return request('GET', '/api/notifications?limit=' + (limit || 20)); },
    markNotificationsRead: function (ids) { return request('POST', '/api/notifications/read', ids ? { ids: ids } : {}); },
    // Reminders are private to the signed-in user; Home shows them.
    // options: { done: true } includes finished ones; { card_id } only that card's.
    getReminders: function (options) {
      options = options || {};
      const query = [];
      if (options.done) query.push('done=1');
      if (options.card_id) query.push('card_id=' + encodeURIComponent(options.card_id));
      return request('GET', '/api/reminders' + (query.length ? '?' + query.join('&') : ''));
    },
    createReminder: function (data) { return request('POST', '/api/reminders', data); },
    updateReminder: function (id, data) { return request('PATCH', '/api/reminders/' + id, data); },
    deleteReminder: function (id) { return request('DELETE', '/api/reminders/' + id); },
    // fields: what the New card dialog holds; the reminder fills in any left out.
    reminderToCard: function (id, fields) { return request('POST', '/api/reminders/' + id + '/card', fields || {}); },
    // Card watchers: addWatcher(cardId) watches it yourself.
    getWatchers: function (cardId) { return request('GET', '/api/cards/' + cardId + '/watchers'); },
    addWatcher: function (cardId, userId) {
      return request('POST', '/api/cards/' + cardId + '/watchers', userId ? { user_id: userId } : {});
    },
    removeWatcher: function (cardId, userId) {
      return request('DELETE', '/api/cards/' + cardId + '/watchers/' + userId);
    },
    getMyDay: function () { return request('GET', '/api/home/my-day'); },
    getMomentum: function () { return request('GET', '/api/home/momentum'); },
    // Weather: the house's place is set by an admin; the checks container fetches the forecast.
    getWeather: function () { return request('GET', '/api/weather'); },
    getDashboard: function () { return request('GET', '/api/dashboard'); },
    findPlaces: function (q) { return request('GET', '/api/weather/places?q=' + encodeURIComponent(q)); },
    setWeatherPlace: function (place) { return request('PUT', '/api/weather/place', place); },
    clearWeatherPlace: function () { return request('DELETE', '/api/weather/place'); },
    getHomeActivity: function (limit) { return request('GET', '/api/home/activity?limit=' + (limit || 20)); },
    // Archive: done cards kept off the board; purge is admin-only.
    getArchive: function (q, limit, offset) {
      return request('GET', '/api/archive?q=' + encodeURIComponent(q || '') +
        '&limit=' + (limit || 50) + '&offset=' + (offset || 0));
    },
    archiveCard: function (id) { return request('POST', '/api/cards/' + id + '/archive'); },
    restoreArchived: function (id) { return request('POST', '/api/archive/' + id + '/restore'); },
    purgePreview: function (before) { return request('GET', '/api/archive/purge-preview?before=' + encodeURIComponent(before)); },
    purgeArchive: function (before) { return request('POST', '/api/archive/purge', { before: before }); },
    getExports: function () { return request('GET', '/api/archive/exports'); },
    // Your own settings (Home's cog, Edit bottom bar).
    getPreferences: function () { return request('GET', '/api/preferences'); },
    updatePreferences: function (data) { return request('PATCH', '/api/preferences', data); },
    // Ideas (Ideas tab). scope: 'all' (yours and everyone's public ones) or 'mine'.
    getIdeas: function (scope) { return request('GET', '/api/ideas?scope=' + encodeURIComponent(scope || 'all')); },
    createIdea: function (data) { return request('POST', '/api/ideas', data); },
    updateIdea: function (id, data) { return request('PUT', '/api/ideas/' + id, data); },
    deleteIdea: function (id) { return request('DELETE', '/api/ideas/' + id); },
    moveIdea: function (id, x, y) { return request('PUT', '/api/ideas/' + id + '/position', { x: x, y: y }); },
    startIdea: function (id, kind) { return request('POST', '/api/ideas/' + id + '/start', { as: kind || 'card' }); },
    // Automated findings (Automation tab).
    getSystems: function () { return request('GET', '/api/systems'); },   // admins; Automation gets only the jobs
    reviewFinding: function (cardId) { return request('POST', '/api/automation/cards/' + cardId + '/review'); },
    dismissFinding: function (cardId, dismissed) { return request('POST', '/api/automation/cards/' + cardId + '/dismiss', { dismissed: dismissed }); },
    deleteCategory: function (id) { return request('DELETE', '/api/categories/' + id); },

    // Active users (id/username/name) for card-owner pickers and filters.
    getUsers: function () { return request('GET', '/api/users/active'); },
  };
})();
