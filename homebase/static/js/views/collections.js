/* Collections (#collections): folders of family photos, and one folder's photos
   (#collections/<id>). Add photos, look through them, save them to a phone (the
   share sheet's "Save Images") or download a folder as a zip. Settings → Storage
   (admins) sets how much room photos get. API: routes/collections.py. */
window.Homebase = window.Homebase || {};

Homebase.collections = (function () {
  const BATCH = 20;   // photos per share sheet: big sets of full-size originals can stall it

  let data = null;    // GET /api/collections: { folders, storage, dashboards }
  let open = null;    // GET /api/collections/<id>: { folder, photos } while a folder is shown
  let selected = new Set();
  let selecting = false;
  let uploading = false;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(className, text, action) {
    const b = el('button', className, text);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function bytes(n) { return Homebase.status.formatBytes(n); }
  function root() { return document.getElementById('collections-root'); }
  function folderId() {
    const part = location.hash.replace(/^#\/?/, '').split('/')[1];
    return part ? Number(part) : null;
  }

  // ---- storage ----

  function storageBar(storage) {
    const box = el('div', 'col-storage');
    const left = Math.max(0, storage.limit_bytes - storage.used_bytes);
    const near = storage.used_bytes >= 0.9 * storage.limit_bytes;
    box.classList.toggle('is-near', near);
    const bar = el('meter');
    bar.max = storage.limit_bytes;
    bar.value = Math.min(storage.used_bytes, storage.limit_bytes);
    bar.high = storage.limit_bytes * 0.9;
    bar.setAttribute('aria-label', 'Photo storage used');
    box.append(el('span', '', bytes(storage.used_bytes) + ' of ' + bytes(storage.limit_bytes) + ' used · '
      + bytes(left) + ' left'), bar);
    return box;
  }

  async function openStorage() {
    const { dialog, close } = Homebase.openDialog({ label: 'Storage' });
    const body = el('div');
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    dialog.append(el('h2', '', 'Storage'), body, error);
    let storage;
    try { storage = (await Homebase.api.request('GET', '/api/collections')).storage; } catch (err) {
      error.textContent = err.message;
      return;
    }
    const field = el('div', 'form-field');
    const label = el('label', '', 'Photo limit (GB)');
    label.htmlFor = 'photo-limit';
    const input = el('input');
    input.id = 'photo-limit';
    input.type = 'number';
    input.min = '0.1';
    input.step = '0.1';
    input.value = storage.limit_gb || '';
    input.placeholder = (storage.total_bytes * 0.4 / 1024 ** 3).toFixed(1);
    field.append(label, input, el('span', 'status-note', 'Empty uses the default: 40% of the disk ('
      + bytes(storage.total_bytes) + '), which leaves room for backups. Whatever the limit, Homebase keeps 1 GB free.'));
    async function save(value) {
      error.textContent = '';
      try {
        await Homebase.api.request('PUT', '/api/collections/limit', { limit_gb: value });
        Homebase.toast('Photo limit saved');
        close();
        if (!document.getElementById('view-collections').hidden) show();
      } catch (err) { error.textContent = err.message; }
    }
    const actions = el('div', 'form-actions');
    actions.append(button('btn', 'Cancel', close), button('btn btn-primary', 'Save', function () {
      save(input.value === '' ? null : Number(input.value));
    }));
    body.append(storageBar(storage), field, actions);
    input.focus();
  }

  // ---- folders ----

  function privacy(folder) {
    return folder.visibility === 'private' ? '🔒 Just me' : 'Shared' + (folder.mine ? '' : ' by ' + folder.owner);
  }

  function folderCard(folder) {
    const card = button('col-folder', '', function () { location.hash = 'collections/' + folder.id; });
    const cover = el('span', 'col-cover');
    if (folder.cover_id) {
      const img = el('img');
      img.src = '/api/photos/' + folder.cover_id + '/thumb';
      img.alt = '';
      img.loading = 'lazy';
      cover.append(img);
    }
    const text = el('span', 'col-folder-text');
    text.append(el('strong', '', folder.name), el('span', 'home-note', plural(folder.photo_count, 'photo') + ' · ' + privacy(folder)));
    card.append(cover, text);
    return card;
  }

  function drawFolders() {
    const box = root();
    box.innerHTML = '';
    box.append(storageBar(data.storage));
    if (!data.folders.length) {
      box.append(el('p', 'auto-empty', 'No folders yet. Make one with “+ New folder” and drop some photos in.'));
      return;
    }
    const grid = el('div', 'col-folders');
    data.folders.forEach(function (folder) { grid.append(folderCard(folder)); });
    box.append(grid);
  }

  // Name, who sees it and which dashboards show it; for a new folder or an existing one.
  function folderDialog(folder) {
    const { dialog, close } = Homebase.openDialog({ label: folder ? 'Folder settings' : 'New folder' });
    const form = el('form');
    const field = el('div', 'form-field');
    const label = el('label', '', 'Name');
    label.htmlFor = 'folder-name';
    const name = el('input');
    name.id = 'folder-name';
    name.maxLength = 120;
    name.required = true;
    name.value = folder ? folder.name : '';
    name.placeholder = 'Christmas 2026';
    field.append(label, name);
    const who = Homebase.ideas.whoSwitch();
    if (!folder || folder.visibility === 'public') who.node.querySelector('[data-private="false"]').click();
    const screens = el('fieldset', 'col-screens');
    screens.append(el('legend', '', 'Show on the screensaver of'));
    data.dashboards.forEach(function (d) {
      const row = el('label', 'col-screen');
      const box = el('input');
      box.type = 'checkbox';
      box.value = d.id;
      box.checked = Boolean(folder && folder.screens.indexOf(d.id) !== -1);
      row.append(box, ' ' + d.name);
      screens.append(row);
    });
    const note = el('p', 'status-note', 'Only shared folders can go on a screen.');
    function sync() {
      const off = who.isPrivate();
      screens.querySelectorAll('input').forEach(function (b) { b.disabled = off; });
      note.hidden = !off;
    }
    who.node.addEventListener('click', sync);
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    const actions = el('div', 'form-actions');
    if (folder) {
      actions.append(button('btn btn-danger', 'Delete folder', function () {
        Homebase.confirm({
          title: 'Delete “' + folder.name + '”?',
          message: 'Its ' + plural(folder.photo_count, 'photo') + ' are deleted for good, for everyone.',
          confirmLabel: 'Delete',
          onConfirm: async function () {
            await Homebase.api.request('DELETE', '/api/collections/' + folder.id);
            close();
            location.hash = 'collections';
          },
        });
      }));
    }
    const save = el('button', 'btn btn-primary', folder ? 'Save' : 'Make folder');
    save.type = 'submit';
    actions.append(button('btn', 'Cancel', close), save);
    form.append(field, who.node);
    if (data.dashboards.length) form.append(screens, note);
    form.append(error, actions);
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      error.textContent = '';
      const body = {
        name: name.value,
        visibility: who.isPrivate() ? 'private' : 'public',
        screens: Array.from(screens.querySelectorAll('input:checked')).map(function (b) { return Number(b.value); }),
      };
      try {
        const saved = folder ? await Homebase.api.request('PATCH', '/api/collections/' + folder.id, body)
          : await Homebase.api.request('POST', '/api/collections', body);
        close();
        if (folder) show();
        else location.hash = 'collections/' + saved.id;
      } catch (err) { error.textContent = err.message; }
    });
    dialog.append(el('h2', '', folder ? 'Folder settings' : 'New folder'), form);
    sync();
    name.focus();
  }

  // ---- one folder ----

  function photoTile(photo, index) {
    const tile = button('col-photo', '', function () {
      if (!selecting) { viewer(index); return; }
      if (selected.has(photo.id)) selected.delete(photo.id); else selected.add(photo.id);
      tile.setAttribute('aria-pressed', String(selected.has(photo.id)));
      drawActions();
    });
    tile.setAttribute('aria-label', photo.name);
    if (selecting) tile.setAttribute('aria-pressed', String(selected.has(photo.id)));
    const img = el('img');
    img.src = '/api/photos/' + photo.id + '/thumb';
    img.alt = '';
    img.loading = 'lazy';
    tile.append(img);
    return tile;
  }

  function chosen() {
    return selecting ? open.photos.filter(function (p) { return selected.has(p.id); }) : open.photos;
  }

  // "Save to phone": fetch a batch of originals, then a second tap opens the share
  // sheet (it needs a fresh tap; the downloads take too long to count as one).
  function canSaveToPhone() {
    const probe = typeof File === 'function' && new File([''], 'x.jpg', { type: 'image/jpeg' });
    return Boolean(navigator.canShare && navigator.canShare({ files: [probe] }));
  }

  async function saveToPhone(photos, status) {
    async function batch(start) {
      const part = photos.slice(start, start + BATCH);
      const range = photos.length > BATCH ? ' (' + (start + 1) + '–' + (start + part.length) + ' of ' + photos.length + ')' : '';
      status.textContent = 'Getting ' + plural(part.length, 'photo') + ' ready' + range + '…';
      let files;
      try {
        files = await Promise.all(part.map(async function (p) {
          const response = await fetch('/api/photos/' + p.id + '/original');
          if (!response.ok) throw new Error('Couldn’t get ' + p.name + '.');
          return new File([await response.blob()], p.name, { type: p.mime });
        }));
      } catch (err) { status.textContent = err.message; return; }
      status.textContent = '';
      status.append(button('btn btn-primary', 'Save ' + plural(part.length, 'photo') + range, async function () {
        try {
          await navigator.share({ files: files });
        } catch (err) {
          if (err.name !== 'AbortError') { status.textContent = 'Couldn’t open the share sheet: ' + err.message; return; }
        }
        if (start + BATCH < photos.length) batch(start + BATCH);
        else status.textContent = 'Done. Look for them in your Photos app.';
      }));
    }
    batch(0);
  }

  // Download all (or the selected ones): to a phone's photos, or as one zip.
  function downloadDialog(photos) {
    const { dialog, close } = Homebase.openDialog({ label: 'Download' });
    const status = el('div', 'col-status');
    status.setAttribute('aria-live', 'polite');
    const choices = el('div', 'col-choices');
    const phone = button('btn btn-primary', 'Save to phone', function () {
      choices.hidden = true;
      saveToPhone(photos, status);
    });
    if (!canSaveToPhone()) {
      phone.disabled = true;
      phone.title = 'This browser can’t save to a phone’s photos.';
    }
    const zip = el('a', 'btn', 'Download zip');
    zip.href = '/api/collections/' + open.folder.id + '/zip'
      + (photos.length < open.photos.length ? '?ids=' + photos.map(function (p) { return p.id; }).join(',') : '');
    zip.download = '';
    zip.addEventListener('click', function () { setTimeout(close, 300); });
    choices.append(phone, zip);
    const actions = el('div', 'form-actions');
    actions.append(button('btn', 'Close', close));
    dialog.append(el('h2', '', 'Download ' + (photos.length === open.photos.length ? 'all ' : '') + plural(photos.length, 'photo')),
      el('p', 'status-note', 'Save to phone puts them in your Photos app. Download zip is one file, for a computer.'),
      choices, status, actions);
    (phone.disabled ? zip : phone).focus();
  }

  async function addPhotos(files, status) {
    if (uploading || !files.length) return;
    uploading = true;
    const problems = [];
    for (let i = 0; i < files.length; i += 1) {
      status.textContent = 'Adding ' + (i + 1) + ' of ' + files.length + '…';
      const form = new FormData();
      form.append('photo', files[i]);
      try {
        await Homebase.api.upload('/api/collections/' + open.folder.id + '/photos', form);
      } catch (err) {
        problems.push(files[i].name + ': ' + err.message);
        if (/full/.test(err.message)) break;   // the rest won't fit either
      }
    }
    uploading = false;
    await show();
    const after = document.getElementById('col-status');
    if (after) after.textContent = problems.length ? problems.join(' ') : 'Added ' + plural(files.length, 'photo') + '.';
  }

  function drawActions() {
    const bar = document.getElementById('col-actions');
    if (!bar) return;
    bar.innerHTML = '';
    const status = document.getElementById('col-status');
    const picker = el('input');
    picker.type = 'file';
    picker.multiple = true;
    picker.accept = 'image/*,.heic,.heif';
    picker.hidden = true;
    picker.addEventListener('change', function () { addPhotos(Array.from(picker.files), status); });
    bar.append(picker, button('btn btn-primary', '+ Add photos', function () { picker.click(); }));
    if (open.photos.length) {
      const download = button('btn', selecting ? 'Download (' + selected.size + ')' : 'Download all', function () {
        downloadDialog(chosen());
      });
      download.disabled = selecting && !selected.size;
      bar.append(download, button('btn', selecting ? 'Done selecting' : 'Select', function () {
        selecting = !selecting;
        selected = new Set();
        drawFolder();
      }));
    }
    if (open.folder.can_change) bar.append(button('btn', 'Settings', function () { folderDialog(open.folder); }));
  }

  function drawFolder() {
    const box = root();
    const folder = open.folder;
    box.innerHTML = '';
    const head = el('header', 'col-head');
    const title = el('div', 'home-item-body');
    title.append(el('h2', '', folder.name), el('span', 'home-note', plural(open.photos.length, 'photo') + ' · ' + privacy(folder)));
    head.append(button('btn sys-back', '← All folders', function () { location.hash = 'collections'; }), title);
    const actions = el('div', 'col-actions');
    actions.id = 'col-actions';
    const status = el('p', 'col-status');
    status.id = 'col-status';
    status.setAttribute('aria-live', 'polite');
    box.append(head, actions, status);
    if (!open.photos.length) {
      box.append(el('p', 'auto-empty', 'No photos yet. Add some with “+ Add photos”.'));
    } else {
      const grid = el('div', 'col-photos' + (selecting ? ' is-selecting' : ''));
      open.photos.forEach(function (photo, i) { grid.append(photoTile(photo, i)); });
      box.append(grid);
    }
    drawActions();
    // Drop photos anywhere on the folder (computers).
    box.ondragover = function (event) { event.preventDefault(); };
    box.ondrop = function (event) {
      event.preventDefault();
      addPhotos(Array.from(event.dataTransfer.files), status);
    };
  }

  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', '#i-' + name);
    svg.append(use);
    return svg;
  }
  function iconButton(name, label, action) {
    const b = button('col-icon', '', action);
    b.setAttribute('aria-label', label);
    b.title = label;
    b.append(icon(name));
    return b;
  }

  // The viewer's share icon. On a phone it opens the share sheet with this photo ("Save
  // Image" puts it in Photos). The original is fetched as soon as the photo is shown,
  // because the share sheet only opens straight from a tap, not after a download.
  // Elsewhere it downloads the original.
  function shareButton(photo) {
    if (!canSaveToPhone()) {
      const save = el('a', 'col-icon');
      save.href = '/api/photos/' + photo.id + '/original?download';
      save.download = photo.name;
      save.setAttribute('aria-label', 'Download');
      save.title = 'Download';
      save.append(icon('share'));
      return save;
    }
    let file = null;
    const share = iconButton('share', 'Save or share', async function () {
      if (!file) { Homebase.toast('Getting the photo ready… tap again in a moment.'); return; }
      try {
        await navigator.share({ files: [file] });
      } catch (err) {
        if (err.name !== 'AbortError') Homebase.toast('Couldn’t open the share sheet: ' + err.message, 'error');
      }
    });
    share.classList.add('is-loading');
    fetch('/api/photos/' + photo.id + '/original').then(function (response) {
      if (!response.ok) throw new Error(response.status);
      return response.blob();
    }).then(function (blob) {
      file = new File([blob], photo.name, { type: photo.mime });
      share.classList.remove('is-loading');
    }).catch(function () {
      share.classList.remove('is-loading');
      share.disabled = true;
      share.title = 'Couldn’t get the photo';
    });
    return share;
  }

  // Your own background photo, behind every page of Homebase.
  function applyBackground(id) {
    document.body.classList.toggle('has-photo', Boolean(id));
    if (id) document.body.style.setProperty('--photo', 'url("/api/photos/' + id + '/view")');
    else document.body.style.removeProperty('--photo');
  }

  async function setBackground(photoId, userId) {
    const body = { photo_id: photoId };
    if (userId) body.user_id = userId;
    await Homebase.api.request('PUT', '/api/collections/background', body);
    if (!userId) {
      Homebase.state.preferences.background = photoId;
      applyBackground(photoId);
      document.dispatchEvent(new Event('homebase:background'));
    }
    data = await Homebase.api.request('GET', '/api/collections');
  }

  // "Use as background": for your own Homebase and (admins, shared folders) each dashboard.
  // Tapping one that already shows this photo takes it off.
  function backgroundDialog(photo) {
    const { dialog, close } = Homebase.openDialog({ label: 'Use as background', rootId: 'confirm-root' });
    const list = el('div', 'col-choices col-bg-choices');
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    function draw() {
      list.innerHTML = '';
      const targets = [{ id: null, name: 'My Homebase', background: data.background }];
      const admin = Homebase.state.user && Homebase.state.user.role === 'admin';
      if (admin && open.folder.visibility === 'public') targets.push.apply(targets, data.dashboards);
      targets.forEach(function (t) {
        const on = t.background === photo.id;
        const b = button('btn' + (on ? ' btn-primary' : ''), (on ? '✓ ' : '') + t.name, async function () {
          error.textContent = '';
          try { await setBackground(on ? null : photo.id, t.id); draw(); } catch (err) { error.textContent = err.message; }
        });
        b.setAttribute('aria-pressed', String(on));
        list.append(b);
      });
    }
    const note = Homebase.state.user && Homebase.state.user.role === 'admin' && open.folder.visibility !== 'public'
      ? 'Dashboards can only use photos from shared folders.' : 'Tap again to take it off.';
    const actions = el('div', 'form-actions');
    actions.append(button('btn', 'Done', close));
    dialog.append(el('h2', '', 'Use as background'), el('p', 'status-note', note), list, error, actions);
    draw();
    list.querySelector('button').focus();
  }

  // One photo, full screen on black, like the phone's own Photos app: ‹ and the date on
  // top, Save and Delete below. Tap the photo to hide the bars; swipe sideways for the
  // next one, down to close. Arrow keys and the side arrows work on a computer.
  function viewer(index) {
    const { dialog, close } = Homebase.openDialog({ label: 'Photo', wide: true });
    dialog.classList.add('col-viewer');
    dialog.parentElement.classList.add('col-viewer-overlay');

    function draw() {
      const photo = open.photos[index];
      dialog.innerHTML = '';
      const when = new Date(photo.taken_at || photo.created_at);
      const top = el('header', 'col-bar col-top');
      const title = el('div', 'col-title');
      title.append(el('strong', '', when.toLocaleDateString([], { year: 'numeric', month: 'long', day: 'numeric' })),
        el('span', '', when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) + ' · ' + photo.uploader));
      top.append(iconButton('back', 'Close', close), title, el('span', 'col-count', (index + 1) + ' of ' + open.photos.length));

      const stage = el('div', 'col-stage');
      const img = el('img', 'col-big');
      img.src = '/api/photos/' + photo.id + '/view';
      img.alt = photo.name;
      stage.append(img);
      stage.addEventListener('click', function (event) {
        if (event.target.closest('button')) return;
        dialog.classList.toggle('is-bare');   // the Photos app's tap: just the photo
      });
      if (index > 0) stage.append(iconButton('back', 'Previous photo', function () { index -= 1; draw(); }));
      if (index < open.photos.length - 1) {
        const next = iconButton('back', 'Next photo', function () { index += 1; draw(); });
        next.classList.add('is-next');
        stage.append(next);
      }
      stage.querySelectorAll('.col-icon').forEach(function (b) { b.classList.add('col-side'); });

      const bottom = el('footer', 'col-bar col-bottom');
      const name = el('span', 'col-name');
      name.append(photo.name);
      bottom.append(shareButton(photo), name);
      bottom.classList.add('has-four');
      bottom.append(iconButton('collections', 'Use as background', function () { backgroundDialog(photo); }));
      if (photo.can_delete) {
        bottom.append(iconButton('trash', 'Delete', function () {
          Homebase.confirm({
            title: 'Delete this photo?',
            message: photo.name + ' is deleted for good, for everyone.',
            confirmLabel: 'Delete',
            onConfirm: async function () {
              await Homebase.api.request('DELETE', '/api/photos/' + photo.id);
              close();
              show();
            },
          });
        }));
      } else {
        bottom.append(el('span', 'col-icon'));   // keeps the name centred
      }
      dialog.append(top, stage, bottom);
    }

    let startX = null, startY = null;
    dialog.addEventListener('touchstart', function (event) {
      startX = event.touches[0].clientX;
      startY = event.touches[0].clientY;
    }, { passive: true });
    dialog.addEventListener('touchend', function (event) {
      if (startX === null || event.target.closest('button, a')) return;
      const dx = event.changedTouches[0].clientX - startX;
      const dy = event.changedTouches[0].clientY - startY;
      startX = null;
      if (dy > 80 && dy > Math.abs(dx)) { close(); return; }        // swipe down: back to the folder
      if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy)) return;  // a tap, or scrolling
      if (dx < 0 && index < open.photos.length - 1) { index += 1; draw(); }
      if (dx > 0 && index > 0) { index -= 1; draw(); }
    });
    dialog.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowLeft' && index > 0) { index -= 1; draw(); }
      if (event.key === 'ArrowRight' && index < open.photos.length - 1) { index += 1; draw(); }
    });
    draw();
    dialog.tabIndex = -1;
    dialog.focus();
  }

  // ---- loading ----

  let shownId = undefined;

  async function show() {
    if (!Homebase.state.user) return;
    const id = folderId();
    if (id !== shownId) { selecting = false; selected = new Set(); }
    shownId = id;
    document.getElementById('collections-intro').hidden = Boolean(id);
    try {
      data = await Homebase.api.request('GET', '/api/collections');
      if (id) {
        open = await Homebase.api.request('GET', '/api/collections/' + id);
        drawFolder();
      } else {
        open = null;
        drawFolders();
      }
    } catch (err) {
      root().innerHTML = '';
      root().append(el('p', 'auto-empty', err.message));
    }
  }

  // Runs once the signed-in user is known (again on boot's "Try again").
  function wire() {
    const add = document.getElementById('collections-new');
    if (!add.dataset.wired) {
      add.dataset.wired = 'true';
      add.addEventListener('click', function () { folderDialog(null); });
      document.getElementById('menu-storage').addEventListener('click', openStorage);
    }
    applyBackground(Homebase.state.preferences && Homebase.state.preferences.background);
    if (!document.getElementById('view-collections').hidden) show();   // opened straight on #collections
  }

  return { wire: wire, show: show, openStorage: openStorage, setBackground: setBackground };
})();
