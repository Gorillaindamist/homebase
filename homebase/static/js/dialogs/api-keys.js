/* One account's API keys (User Mgmt → API keys): add, change what each may do, revoke.
   Administrators only; the server enforces it. */
window.Homebase = window.Homebase || {};

Homebase.apiKeys = (function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, className, handler) {
    const node = el('button', className, label);
    node.type = 'button';
    node.addEventListener('click', handler);
    return node;
  }

  const SHORT = { read: 'Read', cards: 'Tasks', epics: 'Projects', ideas: 'Notes', reminders: 'Reminders', reports: 'Automation reports',
    runs: 'Results of its integration (see Systems)' };

  async function open(user) {
    const { dialog } = Homebase.openDialog({ label: 'API keys for ' + user.username });
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    const list = el('div', 'category-list');
    const addButton = button('Add key', 'btn btn-primary', function () { showForm(null); });
    const footer = el('div', 'form-actions');
    footer.append(button('Back to users', 'btn', Homebase.users.open), addButton);
    dialog.append(el('h2', '', 'API keys for ' + user.username),
      el('p', 'status-note', 'Programs and AIs use a key to act as this account. Give each one its own key, ' +
        'with only what it needs. Keys never have administrator rights.'),
      error, list, footer);

    let permissions = [];

    // Run a change, then show the list again. Returns what the server said, or null.
    async function change(method, url, body) {
      error.textContent = '';
      try {
        const result = await Homebase.api.request(method, url, body);
        await render();
        return result || {};
      } catch (err) {
        error.textContent = err.message;
        return null;
      }
    }

    async function render() {
      const data = await Homebase.api.request('GET', '/api/users/' + user.id + '/api-keys');
      permissions = data.permissions;
      list.innerHTML = '';
      addButton.hidden = false;
      if (!data.keys.length) list.append(el('p', 'category-empty', 'No keys yet.'));
      data.keys.forEach(function (key) { list.append(keyRow(key)); });
    }

    function keyRow(key) {
      const row = el('div', 'category-item user-item');
      const info = el('div', 'user-info');
      const used = key.last_used_at ? 'last change ' + new Date(key.last_used_at).toLocaleString()
        : 'no changes made with it yet';
      const can = el('span', 'user-details api-key-can', key.permissions
        ? key.permissions.map(function (name) { return SHORT[name] || name; }).join(', ')
        : 'Everything (no limits chosen yet)');
      info.append(el('span', 'category-name', key.name), can, el('span', 'user-details', key.prefix + '… · ' + used));
      const actions = el('span', 'category-actions');
      const change_ = button('Change', 'btn btn-small', function () { showForm(key, row); });
      change_.setAttribute('aria-label', 'Change ' + key.name);
      const revoke = button('Revoke', 'btn btn-small btn-danger', function () {
        Homebase.confirm({
          title: 'Revoke ' + key.name + '?',
          message: 'It stops working immediately and can’t be brought back. Anything using it needs a new key.',
          confirmLabel: 'Revoke',
          onConfirm: function () { return change('DELETE', '/api/api-keys/' + key.id); },
        });
      });
      revoke.setAttribute('aria-label', 'Revoke ' + key.name);
      actions.append(change_, revoke);
      row.append(info, actions);
      return row;
    }

    /* Add a key, or change `key` in place of its row. */
    function showForm(key, row) {
      const before = list.querySelector('form');
      if (before) before.querySelector('.js-cancel').click();   // one form at a time
      error.textContent = '';
      const form = el('form', 'form-field api-key-form');
      const name = el('input');
      name.placeholder = 'Name, such as pihole';
      name.setAttribute('aria-label', 'Key name');
      name.autocomplete = 'off';
      name.required = true;
      name.maxLength = 50;
      name.value = key ? key.name : '';
      const choices = el('fieldset', 'api-key-choices');
      choices.append(el('legend', '', 'This key can'));
      const boxes = permissions.map(function (permission) {
        const label = el('label', 'push-hide');
        const box = el('input');
        box.type = 'checkbox';
        box.value = permission.key;
        box.checked = Boolean(key) && (!key.permissions || key.permissions.indexOf(permission.key) >= 0);
        label.append(box, ' ' + permission.label);
        choices.append(label);
        return box;
      });
      const save = el('button', 'btn btn-primary', key ? 'Save' : 'Create key');
      save.type = 'submit';
      const cancel = button('Cancel', 'btn js-cancel', function () {
        if (row) form.replaceWith(row); else form.remove();
        addButton.hidden = false;
      });
      const buttons = el('div', 'form-actions');
      buttons.append(cancel, save);
      form.append(name, choices, buttons);

      let ticksChanged = false;
      choices.addEventListener('change', function () { ticksChanged = true; });
      form.addEventListener('submit', async function (event) {
        event.preventDefault();
        const body = { name: name.value };
        // Only renaming a key without limits leaves it without limits.
        if (!key || ticksChanged) {
          body.permissions = boxes.filter(function (box) { return box.checked; }).map(function (box) { return box.value; });
          if (!body.permissions.length) {
            error.textContent = 'Tick at least one thing this key can do.';
            return;
          }
        }
        save.disabled = true;
        const made = await change(key ? 'PATCH' : 'POST',
          key ? '/api/api-keys/' + key.id : '/api/users/' + user.id + '/api-keys', body);
        save.disabled = false;
        if (made && made.token) showNewKey(made);
      });
      if (row) row.replaceWith(form); else list.prepend(form);
      addButton.hidden = true;
      name.focus();
    }

    // Shown once, at the top of the list, until the dialog closes or the list changes.
    function showNewKey(made) {
      const panel = el('div', 'api-key-panel');
      const field = el('input', 'api-key-value');
      field.readOnly = true;
      field.value = made.token;
      field.setAttribute('aria-label', 'New API key ' + made.name);
      field.addEventListener('focus', function () { field.select(); });
      const copy = button('Copy', 'btn btn-small', async function () {
        let copied = false;
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(made.token);
            copied = true;
          }
        } catch (_err) { /* fall back below */ }
        if (!copied) {
          // Plain-HTTP pages can't use the clipboard API; this older call still works.
          field.focus();
          field.select();
          try { copied = document.execCommand('copy'); } catch (_err) { copied = false; }
        }
        copy.textContent = copied ? 'Copied' : 'Select and copy manually';
      });
      const valueRow = el('div', 'api-key-row');
      valueRow.append(field, copy);
      panel.append(el('strong', '', 'New key: ' + made.name),
        el('span', 'status-note', 'Copy it now. It will not be shown again. Put it in the settings file of the ' +
          'program that uses it.'), valueRow);
      list.prepend(panel);
      field.focus();
    }

    try { await render(); } catch (err) { error.textContent = err.message; }
  }

  return { open: open };
})();
