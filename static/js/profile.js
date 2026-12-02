/* Profile dialog: view the account and edit the signed-in user's name/email.
   Server-side rules (see auth.update_me) allow only name and email. */
window.Homebase = window.Homebase || {};
Homebase.profile = (function () {
  function wire() {
    const trigger = document.getElementById('menu-profile');
    if (trigger && trigger.dataset.wired !== 'true') {
      trigger.dataset.wired = 'true';
      trigger.addEventListener('click', open);
    }
  }

  async function open() {
    const user = Homebase.state.user;
    const root = document.getElementById('modal-root');
    const previous = document.activeElement;
    root.innerHTML = '';

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    const dialog = document.createElement('div');
    dialog.className = 'modal';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', 'Profile');
    const heading = document.createElement('h2');
    heading.textContent = 'Profile';

    function field(labelText, value, inputAttrs) {
      const wrap = document.createElement('div');
      wrap.className = 'form-field';
      const label = document.createElement('label');
      label.textContent = labelText;
      const input = document.createElement('input');
      input.value = value || '';
      for (const key in inputAttrs) input[key] = inputAttrs[key];
      wrap.append(label, input);
      return { wrap, input };
    }

    const username = field('Username', user.username, { readonly: true });
    username.input.disabled = true;
    const name = field('Name', user.name, { autocomplete: 'name', maxLength: 100 });
    name.input.placeholder = 'Your name';
    const email = field('Email', user.email, { type: 'email', autocomplete: 'email', maxLength: 254 });
    email.input.placeholder = 'you@example.com';

    const error = document.createElement('p');
    error.className = 'category-error';
    error.setAttribute('role', 'alert');

    const actions = document.createElement('div');
    actions.className = 'form-actions';
    const save = document.createElement('button');
    save.type = 'button';
    save.className = 'btn btn-primary';
    save.textContent = 'Save';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'btn';
    cancel.textContent = 'Cancel';
    actions.append(save, cancel);

    function close() {
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') close(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) close(); });

    dialog.append(heading, username.wrap, name.wrap, email.wrap, error, actions);
    overlay.appendChild(dialog);
    root.appendChild(overlay);
    name.input.focus();

    cancel.addEventListener('click', close);
    save.addEventListener('click', async function () {
      save.disabled = true;
      error.textContent = '';
      try {
        const updated = await Homebase.api.request('PATCH', '/api/auth/me', {
          name: name.input.value.trim(),
          email: email.input.value.trim(),
        });
        Homebase.state.user = updated;
        const label = document.getElementById('user-menu-label');
        if (label) label.textContent = updated.name || updated.username;
        close();
        Homebase.toast('Profile updated.');
      } catch (err) {
        error.textContent = err.message;
        save.disabled = false;
      }
    });
  }

  return { wire: wire, open: open };
})();
