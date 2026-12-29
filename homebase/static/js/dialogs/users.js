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
    const { dialog, close } = Homebase.openDialog({ label: 'User management' });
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
    // A dashboard is a shared screen such as the kitchen tablet: it shows the household, read-only.
    const ROLE_NAMES = { user: 'User', admin: 'Admin', dashboard: 'Dashboard (shared screen)' };
    for (const value of ['user', 'admin', 'dashboard']) {
      const opt = document.createElement('option');
      opt.value = value;
      opt.textContent = ROLE_NAMES[value];
      role.appendChild(opt);
    }
    // On top of the User role. Admins can already, and a dashboard isn't a person.
    const automation = document.createElement('input');
    automation.type = 'checkbox';
    const automationLabel = document.createElement('label');
    automationLabel.className = 'user-automation';
    automationLabel.append(automation, ' Automation: may also use the Ansible server’s jobs');
    function offerAutomation() { automationLabel.hidden = role.value !== 'user'; }
    role.addEventListener('change', offerAutomation);
    const submit = document.createElement('button');
    submit.className = 'btn btn-primary';
    submit.type = 'submit';
    submit.textContent = 'Create user';
    // Only the button shows at first: it opens the fields above it, and then
    // creates the user.
    const fields = document.createElement('div');
    fields.className = 'form-field';
    fields.id = 'create-user-fields';
    fields.append(username, name, email, password, role, automationLabel);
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
        offerAutomation();
        error.textContent = '';
      }
    }
    submit.addEventListener('click', function (event) {
      if (!fields.hidden) return;
      // Also skips the browser's check of the required fields while hidden.
      event.preventDefault();
      showFields(true);
    });
    const formActions = document.createElement('div');
    formActions.className = 'form-actions';
    formActions.append(cancel, submit);
    form.append(fields, formActions);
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

    // Who to show, by role.
    const KINDS = [
      ['all', 'All', function () { return true; }],
      ['admin', 'Admins', function (u) { return u.role === 'admin'; }],
      ['user', 'Users', function (u) { return u.role === 'user'; }],
      ['automation', 'Automation', function (u) { return u.automation; }],
      ['dashboard', 'Dashboards', function (u) { return u.role === 'dashboard'; }],
    ];
    let kind = KINDS[0];
    const kinds = document.createElement('div');
    kinds.className = 'cal-modes user-kinds';
    kinds.setAttribute('role', 'group');
    kinds.setAttribute('aria-label', 'Show');
    const kindButtons = KINDS.map(function (k) {
      const choice = button(k[1], function () { kind = k; draw(); });
      choice.className = 'cal-mode';
      choice.dataset.kind = k[0];
      kinds.append(choice);
      return choice;
    });
    function drawTabs() {
      kindButtons.forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.kind === kind[0])); });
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
    const closeButton = button('Close', close);
    closeButton.className = 'btn';
    const footer = document.createElement('div');
    footer.className = 'form-actions';
    footer.append(closeButton);
    dialog.append(heading, tabs, kinds, form, error, list, footer);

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
          if (label) label.textContent = Homebase.displayName(updated);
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
      const shown = users.filter(function (user) { return !!user.active === showActive && kind[2](user); });
      if (!shown.length) {
        const empty = document.createElement('p');
        empty.className = 'category-empty';
        const which = kind[0] === 'all' ? 'users' : kind[1].toLowerCase();
        empty.textContent = showActive ? 'No active ' + which + '.' : 'No deactivated ' + which + '.';
        list.appendChild(empty);
      }
      for (const user of shown) {
        const row = document.createElement('div');
        row.className = 'category-item user-item';
        const info = document.createElement('div');
        info.className = 'user-info';
        const label = document.createElement('span');
        label.className = 'category-name';
        label.textContent = user.username + ' (' + user.role + (user.automation ? ', automation' : '') + ')';
        const details = document.createElement('span');
        details.className = 'user-details';
        const parts = [user.name, user.email].filter(Boolean);
        details.textContent = parts.length ? parts.join(' · ') : 'No name or email';
        const keyLine = document.createElement('span');
        keyLine.className = 'user-details';
        if (user.api_key) {
          const used = user.api_key.last_used_at
            ? 'last change ' + new Date(user.api_key.last_used_at).toLocaleString()
            : 'no changes made yet';
          keyLine.textContent = (user.api_key.count === 1 ? '1 API key' : user.api_key.count + ' API keys') + ' · ' + used;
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
          // A dashboard stays one (it's signed in on a shared screen); a person switches between user and admin.
          user.role === 'dashboard' ? '' : button(user.role === 'admin' ? 'Make User' : 'Make Admin', function () {
            update(user, { role: user.role === 'admin' ? 'user' : 'admin' });
          }),
          // On top of the role; an admin can do all of it anyway. Never an AI's: not with API keys (the server refuses it too).
          user.automation || (user.role === 'user' && !user.api_key)
            ? button(user.automation ? 'Remove Automation' : 'Give Automation', function () {
              update(user, { automation: !user.automation });
            }) : '',
          button(user.active ? 'Deactivate' : 'Activate', function () {
            if (!user.active || !user.api_key) {
              update(user, { active: !user.active });
              return;
            }
            Homebase.confirm({
              title: 'Deactivate ' + user.username + '?',
              message: 'Their API keys are deleted too, and activating the account again does not bring them ' +
                'back. Anything using one (such as an AI) will need a new key.',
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
        // A shared screen's theme: set here, since nobody uses Themes on it.
        if (user.role === 'dashboard') {
          const theme = document.createElement('select');
          theme.className = 'btn btn-small';
          theme.setAttribute('aria-label', 'Theme for ' + user.username);
          theme.append(new Option('Screen theme: the tablet’s own', ''));
          Homebase.theme.THEMES.forEach(function (t) { theme.append(new Option('Theme: ' + t[1], t[0])); });
          theme.value = user.theme || '';
          theme.addEventListener('change', function () { update(user, { theme: theme.value || null }); });
          actions.append(theme);
        }
        // A deactivated user can't have a key, nor can a dashboard or someone with Automation.
        if (user.active && user.role !== 'dashboard' && !user.automation) actions.append(
          button('API keys', function () {
            Homebase.apiKeys.open(user);   // in this dialog's place; its Back button returns here
          })
        );
        row.append(info, actions);
        list.appendChild(row);
      }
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
          automation: role.value === 'user' && automation.checked,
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
        try {
          await Homebase.api.request('POST', '/api/auth/logout');   // the server drops this device
          await Homebase.push.forget();
          window.location.assign('/login');
        }
        catch (err) { Homebase.toast(err.message, 'error'); }
      });
    }
  }
  return { wire: wire, open: open };
})();