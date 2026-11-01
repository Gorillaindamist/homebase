/* Administrator account management; authorization is enforced by the API. */
window.Kanban = window.Kanban || {};
Kanban.users = (function () {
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
    form.append(username, password, role, submit);
    const error = document.createElement('p');
    error.className = 'category-error';
    error.setAttribute('role', 'alert');
    const list = document.createElement('div');
    list.className = 'category-list';
    function close() {
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') close(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) close(); });
    dialog.append(heading, form, error, list, button('Close', close));
    overlay.appendChild(dialog);
    root.appendChild(overlay);

    async function update(user, changes) {
      error.textContent = '';
      try {
        await Kanban.api.request('PATCH', '/api/users/' + user.id, changes);
        if (user.id === Kanban.state.user.id) {
          window.location.assign('/login');
          return;
        }
        await render();
      } catch (err) { error.textContent = err.message; }
    }
    async function render() {
      const users = await Kanban.api.request('GET', '/api/users');
      list.innerHTML = '';
      for (const user of users) {
        const row = document.createElement('div');
        row.className = 'category-item';
        const label = document.createElement('span');
        label.className = 'category-name';
        label.textContent = user.username + ' (' + user.role + ', ' + (user.active ? 'active' : 'inactive') + ')';
        const actions = document.createElement('span');
        actions.className = 'category-actions';
        actions.append(
          button(user.role === 'admin' ? 'Make User' : 'Make Admin', function () {
            update(user, { role: user.role === 'admin' ? 'user' : 'admin' });
          }),
          button(user.active ? 'Deactivate' : 'Activate', function () { update(user, { active: !user.active }); }),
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
        row.append(label, actions);
        list.appendChild(row);
      }
    }
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = '';
      try {
        await Kanban.api.request('POST', '/api/users', { username: username.value, password: password.value, role: role.value });
        username.value = '';
        password.value = '';
        await render();
      } catch (err) { error.textContent = err.message; }
      finally { submit.disabled = false; }
    });
    try { await render(); username.focus(); } catch (err) { error.textContent = err.message; }
  }

  function wire() {
    const users = document.getElementById('users-button');
    if (!users.dataset.wired) {
      users.dataset.wired = 'true';
      users.addEventListener('click', open);
      document.getElementById('logout-button').addEventListener('click', async function () {
        try { await Kanban.api.request('POST', '/api/auth/logout'); window.location.assign('/login'); }
        catch (err) { Kanban.toast(err.message, 'error'); }
      });
    }
  }
  return { wire: wire };
})();