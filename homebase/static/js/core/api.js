/* API client: thin fetch wrappers around the /api endpoints. */
window.Homebase = window.Homebase || {};

Homebase.api = (function () {
  async function request(method, path, body) {
    const options = { method: method, headers: {} };
    if (method !== 'GET') options.headers['X-CSRF-Token'] = Homebase.csrfToken || '';
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }

    const response = await fetch(path, options);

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
    // Server status (admins).
    getStatus: function () { return request('GET', '/api/status'); },
    checkUpdate: function () { return request('POST', '/api/status/check-update'); },
    getUpdate: function () { return request('GET', '/api/status/update'); },
    startUpdate: function () { return request('POST', '/api/status/update'); },
    restartApp: function () { return request('POST', '/api/status/restart'); },
    requestCertificate: function () { return request('POST', '/api/status/certificate/request'); },
    installCertificate: function (data) { return request('PUT', '/api/status/certificate', data); },
    removeCertificate: function () { return request('DELETE', '/api/status/certificate'); },
    // Epics: any user can create and edit; deleting is admin-only.
    getEpics: function () { return request('GET', '/api/epics'); },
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
    reminderToCard: function (id) { return request('POST', '/api/reminders/' + id + '/card'); },
    // Card watchers: addWatcher(cardId) watches it yourself.
    getWatchers: function (cardId) { return request('GET', '/api/cards/' + cardId + '/watchers'); },
    addWatcher: function (cardId, userId) {
      return request('POST', '/api/cards/' + cardId + '/watchers', userId ? { user_id: userId } : {});
    },
    removeWatcher: function (cardId, userId) {
      return request('DELETE', '/api/cards/' + cardId + '/watchers/' + userId);
    },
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
    // Automated findings (Automation tab).
    reviewFinding: function (cardId) { return request('POST', '/api/automation/cards/' + cardId + '/review'); },
    dismissFinding: function (cardId, dismissed) { return request('POST', '/api/automation/cards/' + cardId + '/dismiss', { dismissed: dismissed }); },
    deleteCategory: function (id) { return request('DELETE', '/api/categories/' + id); },

    // Active users (id/username/name) for card-owner pickers and filters.
    getUsers: function () { return request('GET', '/api/users/active'); },
  };
})();
