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
    const { dialog, close } = Homebase.openDialog({
      label: 'Profile',
      onClose: function () { document.removeEventListener('homebase:background', refreshWall); },
    });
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

    // Avatar: letters (1 to 3) and a colour, previewed as you go. Empty letters
    // or "Theme colour" put that part back to its default.
    const prefs = Homebase.state.preferences || {};
    let color = prefs.avatar_color || null;
    const avatarField = document.createElement('div');
    avatarField.className = 'form-field';
    const avatarLabel = document.createElement('label');
    avatarLabel.textContent = 'Avatar';
    avatarLabel.htmlFor = 'profile-avatar-text';
    const avatarRow = document.createElement('div');
    avatarRow.className = 'avatar-row';
    const preview = document.createElement('span');
    preview.className = 'avatar';
    preview.setAttribute('aria-hidden', 'true');
    const letters = document.createElement('input');
    letters.id = 'profile-avatar-text';
    letters.maxLength = 3;
    letters.value = prefs.avatar_text || '';
    letters.setAttribute('aria-describedby', 'profile-avatar-hint');
    const picker = document.createElement('input');
    picker.type = 'color';
    picker.setAttribute('aria-label', 'Avatar colour');
    picker.value = color || '#6352ad';
    const themeColor = document.createElement('button');
    themeColor.type = 'button';
    themeColor.className = 'btn btn-small';
    themeColor.textContent = 'Theme colour';
    const hint = document.createElement('p');
    hint.id = 'profile-avatar-hint';
    hint.className = 'status-note';
    hint.textContent = 'A letter or your initials (up to 3). Empty: the first letter of your name.';
    avatarRow.append(preview, letters, picker, themeColor);
    avatarField.append(avatarLabel, avatarRow, hint);

    function avatarPrefs() {
      return { avatar_text: letters.value.trim().toUpperCase() || null, avatar_color: color };
    }
    // Photo: picked, cropped round, and saved straight away (not with Save).
    const photoInput = document.createElement('input');
    photoInput.type = 'file';
    photoInput.accept = 'image/*';
    photoInput.hidden = true;
    const photoButton = smallButton('Upload photo');
    const removePhoto = smallButton('Remove photo');
    photoButton.addEventListener('click', function () { photoInput.click(); });
    photoInput.addEventListener('change', async function () {
      const file = photoInput.files[0];
      photoInput.value = '';
      if (!file) return;
      const blob = await Homebase.photoPickers.crop(file);
      if (!blob) return;
      const form = new FormData();
      form.append('photo', blob, 'avatar.jpg');
      try {
        photoSaved((await Homebase.api.upload('/api/auth/me/photo', form, 'PUT')).avatar_photo);
      } catch (err) { error.textContent = err.message; }
    });
    removePhoto.addEventListener('click', async function () {
      try {
        await Homebase.api.request('DELETE', '/api/auth/me/photo');
        photoSaved(null);
      } catch (err) { error.textContent = err.message; }
    });
    function photoSaved(version) {
      prefs.avatar_photo = version;
      Homebase.state.preferences.avatar_photo = version;
      Homebase.renderAvatar(document.getElementById('user-avatar'));
      Homebase.renderAvatar(document.getElementById('profile-avatar'));
      refreshPreview();
    }
    const photoRow = document.createElement('div');
    photoRow.className = 'avatar-row';
    photoRow.append(photoButton, removePhoto, photoInput);
    avatarField.append(photoRow);

    // Wallpaper: a photo from Collections behind your Homebase.
    const wallField = document.createElement('div');
    wallField.className = 'form-field';
    const wallLabel = document.createElement('label');
    wallLabel.textContent = 'Wallpaper';
    const wallRow = document.createElement('div');
    wallRow.className = 'avatar-row';
    const wallPreview = document.createElement('span');
    wallPreview.className = 'wall-preview';
    wallPreview.setAttribute('aria-hidden', 'true');
    const chooseWall = smallButton('Choose photo');
    const removeWall = smallButton('Remove');
    function refreshWall() {
      const id = Homebase.state.preferences.background;
      wallPreview.style.backgroundImage = id ? 'url("/api/photos/' + id + '/thumb")' : '';
      wallPreview.classList.toggle('is-empty', !id);
      removeWall.hidden = !id;
      chooseWall.textContent = id ? 'Change' : 'Choose photo';
    }
    chooseWall.addEventListener('click', async function () {
      await Homebase.photoPickers.chooseBackground();
    });
    document.addEventListener('homebase:background', refreshWall);
    removeWall.addEventListener('click', async function () {
      try { await Homebase.collections.setBackground(null); } catch (err) { error.textContent = err.message; }
    });
    wallRow.append(wallPreview, chooseWall, removeWall);
    wallField.append(wallLabel, wallRow);
    refreshWall();
    function refreshPreview() {
      const first = (name.input.value.trim() || user.username).charAt(0).toUpperCase();
      letters.placeholder = first;
      Homebase.renderAvatar(preview, Object.assign(avatarPrefs(), { avatar_photo: prefs.avatar_photo }), name.input.value.trim());
      themeColor.disabled = !color;
      removePhoto.hidden = !prefs.avatar_photo;
      photoButton.textContent = prefs.avatar_photo ? 'Change photo' : 'Upload photo';
    }
    letters.addEventListener('input', refreshPreview);
    name.input.addEventListener('input', refreshPreview);
    picker.addEventListener('input', function () { color = picker.value; refreshPreview(); });
    themeColor.addEventListener('click', function () { color = null; refreshPreview(); });
    refreshPreview();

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
    actions.append(cancel, save);

    dialog.append(heading, username.wrap, name.wrap, email.wrap, avatarField, wallField, error, pushSection(), actions);
    Homebase.focusField(dialog, name.input);

    cancel.addEventListener('click', close);
    save.addEventListener('click', async function () {
      save.disabled = true;
      error.textContent = '';
      try {
        const wanted = avatarPrefs();
        if (wanted.avatar_text !== (prefs.avatar_text || null) || wanted.avatar_color !== (prefs.avatar_color || null)) {
          Homebase.state.preferences = await Homebase.api.updatePreferences(wanted);
        }
        const updated = await Homebase.api.request('PATCH', '/api/auth/me', {
          name: name.input.value.trim(),
          email: email.input.value.trim(),
        });
        Homebase.state.user = updated;
        const label = document.getElementById('user-menu-label');
        if (label) label.textContent = Homebase.displayName(updated);
        Homebase.renderAvatar(document.getElementById('user-avatar'));
        if (!document.getElementById('view-hall').hidden) Homebase.hall.show();   // the Profile page behind it
        close();
        Homebase.toast('Profile updated.');
      } catch (err) {
        error.textContent = err.message;
        save.disabled = false;
      }
    });
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function smallButton(text, danger) {
    const b = el('button', 'btn btn-small' + (danger ? ' btn-danger' : ''), text);
    b.type = 'button';
    return b;
  }

  /* Phone notifications: this device's switch, a test, and every device you have (see push.js). */
  function pushSection() {
    const section = el('section', 'status-section push-section');
    section.append(el('h3', '', 'Phone notifications'));
    const body = el('div');
    section.append(body);
    render();
    return section;

    async function render(message) {
      body.innerHTML = '';
      const result = el('p', 'status-result', message || '');
      result.setAttribute('role', 'status');
      let devices = [];
      let types = [];
      try {
        await Homebase.push.loadConfig();
        devices = (await Homebase.api.request('GET', '/api/push/devices')).devices;
        if (Homebase.push.config().enabled) {
          types = (await Homebase.api.request('GET', '/api/push/preferences')).types;
        }
      } catch (err) {
        body.append(el('p', 'status-note', 'Could not load notification settings: ' + err.message));
        return;
      }
      const current = Homebase.push.thisDevice();
      const mine = devices.find(function (d) { return d.id === current; });

      if (mine) {
        body.append(el('p', 'status-note', 'On for this device. Alerts reach it even when Homebase is closed.'));
        const buttons = el('div', 'status-buttons');
        const test = smallButton('Send test');
        const off = smallButton('Turn off', true);
        buttons.append(test, off);
        body.append(buttons, hideToggle(mine.hide_content, async function (hide) {
          await Homebase.api.request('PATCH', '/api/push/devices/' + mine.id, { hide_content: hide });
        }), result);
        test.addEventListener('click', async function () {
          test.disabled = true;
          result.textContent = 'Sending…';
          try {
            await Homebase.api.request('POST', '/api/push/test');
            result.textContent = 'Sent. It should appear in a few seconds.';
          } catch (err) {
            result.textContent = err.message;
          }
          test.disabled = false;
        });
        off.addEventListener('click', async function () {
          off.disabled = true;
          await Homebase.push.disable();
          render('Turned off for this device.');
        });
      } else {
        const blocker = Homebase.push.blocker();
        if (blocker) {
          body.append(el('p', 'status-note', blocker));
        } else {
          body.append(el('p', 'status-note',
            'Get comments, changes to tasks you watch, and reminders on this device, even when Homebase is closed.'));
          const buttons = el('div', 'status-buttons');
          const on = smallButton('Turn on for this device');
          on.classList.add('btn-primary');
          buttons.append(on);
          let hide = false;
          body.append(buttons, hideToggle(false, function (value) { hide = value; }), result);
          on.addEventListener('click', function () {
            on.disabled = true;
            result.textContent = '';
            // enable() asks for permission first, still inside this tap (iOS requires it).
            Homebase.push.enable(hide).then(function () {
              render('On. Try “Send test”.');
            }, function (err) {
              result.textContent = err.message;
              on.disabled = false;
            });
          });
        }
      }

      if (types.length) body.append(typeChoices(types));

      if (devices.length) {
        body.append(el('h3', '', 'Your devices'));
        const list = el('ul', 'category-list push-devices');
        devices.forEach(function (device) { list.append(deviceRow(device, device.id === current)); });
        body.append(list);
      }
    }

    /* Which kinds reach the phone: one set for all of this person's devices. */
    function typeChoices(types) {
      const wrap = el('div', 'push-types');
      wrap.append(el('h3', '', 'Send to my phone'),
        el('p', 'status-note', 'For all your devices. The bell still shows everything.'));
      types.forEach(function (type) {
        const label = el('label', 'push-hide');
        const box = el('input');
        box.type = 'checkbox';
        box.checked = type.enabled;
        label.append(box, ' ' + type.label);
        box.addEventListener('change', async function () {
          box.disabled = true;
          const change = {};
          change[type.key] = box.checked;
          try {
            await Homebase.api.request('PUT', '/api/push/preferences', change);
          } catch (err) {
            box.checked = !box.checked;
            Homebase.toast(err.message, 'error');
          }
          box.disabled = false;
        });
        wrap.append(label);
      });
      return wrap;
    }

    function hideToggle(checked, onChange) {
      const label = el('label', 'push-hide');
      const box = el('input');
      box.type = 'checkbox';
      box.checked = !!checked;
      label.append(box, ' Hide what alerts say (the lock screen shows only “You have a new notification”)');
      box.addEventListener('change', async function () {
        box.disabled = true;
        try { await onChange(box.checked); } catch (err) { box.checked = !box.checked; Homebase.toast(err.message, 'error'); }
        box.disabled = false;
      });
      return label;
    }

    function deviceRow(device, isThis) {
      const row = el('li', 'category-item user-item');
      const info = el('div', 'user-info');
      info.append(el('span', 'category-name', device.label + (isThis ? ' (this device)' : '')));
      const relative = Homebase.notifications.relative;
      let details = 'Added ' + relative(device.created_at);
      if (device.last_success_at) details += ' · last alert ' + relative(device.last_success_at);
      if (device.last_failure_at && (!device.last_success_at || device.last_failure_at > device.last_success_at)) {
        details += ' · last alert failed';
      }
      if (device.hide_content) details += ' · text hidden';
      info.append(el('span', 'user-details', details));
      const actions = el('div', 'category-actions');
      const rename = smallButton('Rename');
      const remove = smallButton('Remove', true);
      actions.append(rename, remove);
      row.append(info, actions);
      rename.addEventListener('click', async function () {
        const label = window.prompt('Name this device', device.label);
        if (label === null || !label.trim()) return;
        try {
          await Homebase.api.request('PATCH', '/api/push/devices/' + device.id, { label: label.trim() });
          render();
        } catch (err) { Homebase.toast(err.message, 'error'); }
      });
      remove.addEventListener('click', async function () {
        remove.disabled = true;
        try {
          if (isThis) await Homebase.push.disable();
          else await Homebase.api.request('DELETE', '/api/push/devices/' + device.id);
          render(isThis ? 'Turned off for this device.' : 'Removed. That device gets no more alerts.');
        } catch (err) {
          Homebase.toast(err.message, 'error');
          remove.disabled = false;
        }
      });
      return row;
    }
  }

  return { wire: wire, open: open };
})();
