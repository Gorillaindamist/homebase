/* Administrator account management; authorization is enforced by the API. */
window.Homebase = window.Homebase || {};
Homebase.users = (function () {
  function button(label, handler) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'btn btn-small';
    el.textContent = label;
    el.addEventListener('click', handler);
    return el;
  }

  async function open() {
    const root = document.getElementById('modal-root');
    const previous = document.activeElement;
    root.innerHTML = '';
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    const dialog = document.createElement('div');
    dialog.className = 'modal';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', 'User management');
    const heading = document.createElement('h2');
    heading.textContent = 'User management';
    const form = document.createElement('form');
    form.className = 'form-field';
    const username = document.createElement('input');
    username.placeholder = 'Username';
    username.setAttribute('aria-label', 'Username');
    username.autocomplete = 'off';
    username.required = true;
    username.maxLength = 50;
    const password = document.createElement('input');
    password.type = 'password';
    password.placeholder = 'Initial password (12+ characters)';
    password.setAttribute('aria-label', 'Initial password');
    password.autocomplete = 'new-password';
    password.required = true;
    password.minLength = 12;
    password.maxLength = 256;
    const name = document.createElement('input');
    name.placeholder = 'Name (optional)';
    name.setAttribute('aria-label', 'Name');
    name.autocomplete = 'name';
    name.maxLength = 100;
    const email = document.createElement('input');
    email.type = 'email';
    email.placeholder = 'Email (optional)';
    email.setAttribute('aria-label', 'Email');
    email.autocomplete = 'email';
    email.maxLength = 254;
    const role = document.createElement('select');
    role.setAttribute('aria-label', 'Role');
    for (const value of ['user', 'admin']) {
      const opt = document.createElement('option');
      opt.value = value;
      opt.textContent = value === 'admin' ? 'Admin' : 'User';
      role.appendChild(opt);
    }
    const submit = document.createElement('button');
    submit.className = 'btn btn-primary';
    submit.type = 'submit';
    submit.textContent = 'Create user';
    // Only the button shows at first: it opens the fields above it, and then
    // creates the user.
    const fields = document.createElement('div');
    fields.className = 'form-field';
    fields.id = 'create-user-fields';
    fields.append(username, name, email, password, role);
    const cancel = button('Cancel', function () { showFields(false); submit.focus(); });
    cancel.className = 'btn';
    submit.setAttribute('aria-controls', fields.id);
    function showFields(shown) {
      fields.hidden = !shown;
      cancel.hidden = !shown;
      submit.setAttribute('aria-expanded', String(shown));
      if (shown) {
        username.focus();
      } else {
        form.reset();
        error.textContent = '';
      }
    }
    submit.addEventListener('click', function (event) {
      if (!fields.hidden) return;
      // Also skips the browser's check of the required fields while hidden.
      event.preventDefault();
      showFields(true);
    });
    form.append(fields, submit, cancel);
    const error = document.createElement('p');
    error.className = 'category-error';
    error.setAttribute('role', 'alert');
    const list = document.createElement('div');
    list.className = 'category-list';
    list.id = 'users-list';
    list.setAttribute('role', 'tabpanel');

    // Active / Deactivated, like the board's view tabs. Always opens on Active.
    let users = [];
    let showActive = true;
    const tabs = document.createElement('div');
    tabs.className = 'view-tabs user-tabs';
    tabs.setAttribute('role', 'tablist');
    tabs.setAttribute('aria-label', 'User status');
    function makeTab(active) {
      const tab = button('', function () {
        if (showActive === active) return;
        showActive = active;
        error.textContent = '';
        draw();
      });
      tab.className = 'tab';
      tab.id = active ? 'users-tab-active' : 'users-tab-deactivated';
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', list.id);
      tabs.appendChild(tab);
      return tab;
    }
    const activeTab = makeTab(true);
    const deactivatedTab = makeTab(false);
    function drawTabs() {
      const activeCount = users.filter(function (user) { return user.active; }).length;
      activeTab.textContent = 'Active (' + activeCount + ')';
      deactivatedTab.textContent = 'Deactivated (' + (users.length - activeCount) + ')';
      for (const tab of [activeTab, deactivatedTab]) {
        const selected = (tab === activeTab) === showActive;
        tab.classList.toggle('is-active', selected);
        tab.setAttribute('aria-selected', String(selected));
        if (selected) list.setAttribute('aria-labelledby', tab.id);
      }
      // New users are always active, so the form belongs to that tab.
      form.hidden = !showActive;
    }
    function close() {
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') close(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) close(); });
    dialog.append(heading, tabs, form, error, list, button('Close', close));
    overlay.appendChild(dialog);
    root.appendChild(overlay);

    async function update(user, changes) {
      error.textContent = '';
      try {
        const updated = await Homebase.api.request('PATCH', '/api/users/' + user.id, changes);
        if (user.id === Homebase.state.user.id) {
          if (changes.role !== undefined || changes.active !== undefined || changes.password !== undefined) {
            window.location.assign('/login');
            return;
          }
          Homebase.state.user = updated;
          const label = document.getElementById('user-menu-label');
          if (label) label.textContent = updated.name || updated.username;
        }
        await render();
      } catch (err) { error.textContent = err.message; }
    }
    async function render() {
      users = await Homebase.api.request('GET', '/api/users');
      draw();
    }
    function draw() {
      drawTabs();
      list.innerHTML = '';
      const shown = users.filter(function (user) { return !!user.active === showActive; });
      if (!shown.length) {
        const empty = document.createElement('p');
        empty.className = 'category-empty';
        empty.textContent = showActive ? 'No active users.' : 'No deactivated users.';
        list.appendChild(empty);
      }
      for (const user of shown) {
        const row = document.createElement('div');
        row.className = 'category-item user-item';
        const info = document.createElement('div');
        info.className = 'user-info';
        const label = document.createElement('span');
        label.className = 'category-name';
        label.textContent = user.username + ' (' + user.role + ')';
        const details = document.createElement('span');
        details.className = 'user-details';
        const parts = [user.name, user.email].filter(Boolean);
        details.textContent = parts.length ? parts.join(' · ') : 'No name or email';
        const keyLine = document.createElement('span');
        keyLine.className = 'user-details';
        if (user.api_key) {
          const used = user.api_key.last_used_at
            ? 'last change ' + new Date(user.api_key.last_used_at).toLocaleString()
            : 'no changes made with it yet';
          keyLine.textContent = 'API key ' + user.api_key.prefix + '… · ' + used;
        } else {
          keyLine.textContent = 'No API key';
        }
        info.append(label, details, keyLine);
        const actions = document.createElement('span');
        actions.className = 'category-actions';
        actions.append(
          button('Details', function () {
            if (row.nextElementSibling && row.nextElementSibling.classList.contains('edit-details')) return;
            const edit = document.createElement('form');
            edit.className = 'edit-details form-field';
            const nameField = document.createElement('input');
            nameField.value = user.name || '';
            nameField.placeholder = 'Name (blank to clear)';
            nameField.setAttribute('aria-label', 'Name for ' + user.username);
            nameField.maxLength = 100;
            const emailField = document.createElement('input');
            emailField.type = 'email';
            emailField.value = user.email || '';
            emailField.placeholder = 'Email (blank to clear)';
            emailField.setAttribute('aria-label', 'Email for ' + user.username);
            emailField.maxLength = 254;
            const save = document.createElement('button');
            save.type = 'submit';
            save.className = 'btn btn-small';
            save.textContent = 'Save details';
            edit.addEventListener('submit', function (event) {
              event.preventDefault();
              update(user, { name: nameField.value.trim(), email: emailField.value.trim() });
            });
            edit.append(nameField, emailField, save);
            list.insertBefore(edit, row.nextSibling);
            nameField.focus();
          }),
          button(user.role === 'admin' ? 'Make User' : 'Make Admin', function () {
            update(user, { role: user.role === 'admin' ? 'user' : 'admin' });
          }),
          button(user.active ? 'Deactivate' : 'Activate', function () {
            if (!user.active || !user.api_key) {
              update(user, { active: !user.active });
              return;
            }
            Homebase.confirm({
              title: 'Deactivate ' + user.username + '?',
              message: 'Their API key is deleted too, and activating the account again does not bring it ' +
                'back. Anything using it (such as an AI) will need a new key.',
              confirmLabel: 'Deactivate',
              onConfirm: function () { return update(user, { active: false }); },
            });
          }),
          button('Reset password', function () {
            if (row.nextElementSibling && row.nextElementSibling.classList.contains('reset-password')) return;
            const reset = document.createElement('form');
            reset.className = 'reset-password form-field';
            const field = document.createElement('input');
            field.type = 'password';
            field.autocomplete = 'new-password';
            field.placeholder = 'New password (12+ characters)';
            field.setAttribute('aria-label', 'New password for ' + user.username);
            field.minLength = 12;
            field.maxLength = 256;
            field.required = true;
            const save = document.createElement('button');
            save.type = 'submit';
            save.className = 'btn btn-small';
            save.textContent = 'Save password';
            reset.addEventListener('submit', function (event) {
              event.preventDefault();
              update(user, { password: field.value });
              field.value = '';
            });
            reset.append(field, save);
            list.insertBefore(reset, row.nextSibling);
            field.focus();
          })
        );
        // A deactivated user can't have a key.
        if (user.active) actions.append(
          button(user.api_key ? 'Reset API key' : 'Create API key', function () {
            const replacing = !!user.api_key;
            Homebase.confirm({
              title: (replacing ? 'Reset' : 'Create') + ' API key for ' + user.username + '?',
              message: replacing
                ? 'The current key stops working immediately. Anything using it (such as an AI) ' +
                  'needs the new key before it can reach the board again.'
                : 'A new key lets a program or AI act on the board as ' + user.username +
                  '. Keys never have administrator rights.',
              confirmLabel: replacing ? 'Reset key' : 'Create key',
              onConfirm: async function () {
                error.textContent = '';
                try {
                  const result = await Homebase.api.request('POST', '/api/users/' + user.id + '/api-key');
                  await render();
                  showNewKey(user.username, result.token);
                } catch (err) { error.textContent = err.message; }
              },
            });
          })
        );
        row.append(info, actions);
        list.appendChild(row);
      }
    }
    // Shown once, at the top of the list, until the dialog closes or another render.
    function showNewKey(username, token) {
      const panel = document.createElement('div');
      panel.className = 'api-key-panel';
      const title = document.createElement('strong');
      title.textContent = 'New API key for ' + username;
      const note = document.createElement('span');
      note.className = 'user-details';
      note.textContent = 'Copy it now. It will not be shown again. Put it in the AI\'s key file ' +
        '(~/.config/homebase/keys.env) and restart that AI.';
      const field = document.createElement('input');
      field.className = 'api-key-value';
      field.readOnly = true;
      field.value = token;
      field.setAttribute('aria-label', 'New API key for ' + username);
      field.addEventListener('focus', function () { field.select(); });
      const copy = button('Copy', async function () {
        let copied = false;
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(token);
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
      const valueRow = document.createElement('div');
      valueRow.className = 'api-key-row';
      valueRow.append(field, copy);
      panel.append(title, note, valueRow);
      list.insertBefore(panel, list.firstChild);
      field.focus();
    }

    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = '';
      try {
        await Homebase.api.request('POST', '/api/users', {
          username: username.value,
          name: name.value.trim(),
          email: email.value.trim(),
          password: password.value,
          role: role.value,
        });
        showFields(false);
        await render();
      } catch (err) { error.textContent = err.message; }
      finally { submit.disabled = false; }
    });
    showFields(false);
    drawTabs();
    submit.focus();
    try { await render(); } catch (err) { error.textContent = err.message; }
  }

  function wire() {
    const users = document.getElementById('menu-users');
    if (!users.dataset.wired) {
      users.dataset.wired = 'true';
      users.addEventListener('click', open);
      document.getElementById('menu-logout').addEventListener('click', async function () {
        try { await Homebase.api.request('POST', '/api/auth/logout'); window.location.assign('/login'); }
        catch (err) { Homebase.toast(err.message, 'error'); }
      });
    }
  }
  return { wire: wire };
})();