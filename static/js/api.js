/* API client: thin fetch wrappers around the /api endpoints. */
window.Kanban = window.Kanban || {};

Kanban.api = (function () {
  async function request(method, path, body) {
    const options = { method: method, headers: {} };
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
      const message = (payload && payload.error) || 'Request failed (' + response.status + ')';
      throw new Error(message);
    }
    return payload;
  }

  return {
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
    deleteCategory: function (id) { return request('DELETE', '/api/categories/' + id); },
  };
})();
