/* Epics dialog: list epics with progress, create, edit, and (admins) delete.
   Any signed-in user can create and edit epics; the API enforces delete. */
window.Homebase = window.Homebase || {};

Homebase.epics = (function () {
  let listEl = null;        // set while the dialog is open
  let closeDialog = null;   // likewise
  let showDone = false;
  let editingId = null;     // epic whose edit form is expanded
  let newId = null;         // epic just added here: listed first, so nobody scrolls to find it

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, className, handler) {
    const b = el('button', 'btn btn-small' + (className ? ' ' + className : ''), label);
    b.type = 'button';
    b.addEventListener('click', handler);
    return b;
  }

  async function reload() {
    Homebase.state.epics = await Homebase.api.getEpics();
    Homebase.filters.populateEpics();
  }

  function isAdmin() { return Homebase.state.user && Homebase.state.user.role === 'admin'; }

  function progress(epic) {
    const wrap = el('div', 'epic-progress');
    const bar = el('div', 'epic-bar');
    const fill = el('div', 'epic-fill cat-' + epic.color);
    const pct = epic.card_count ? Math.round((epic.done_count / epic.card_count) * 100) : 0;
    fill.style.width = pct + '%';
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', String(epic.card_count));
    bar.setAttribute('aria-valuenow', String(epic.done_count));
    bar.setAttribute('aria-label', epic.title + ' progress');
    bar.appendChild(fill);
    wrap.append(bar, el('span', 'epic-count',
      epic.card_count ? epic.done_count + ' of ' + epic.card_count + ' done' : 'No cards yet'));
    return wrap;
  }

  function ownerOptions(select, currentId) {
    const none = el('option', '', 'No owner');
    none.value = '';
    select.appendChild(none);
    for (const u of Homebase.state.users || []) {
      const option = el('option', '', u.name || u.username);
      option.value = String(u.id);
      select.appendChild(option);
    }
    select.value = currentId != null ? String(currentId) : '';
  }

  function field(label, control) {
    const wrap = el('label', 'epic-field');
    wrap.append(el('span', 'epic-field-label', label), control);
    return wrap;
  }

  function editForm(epic) {
    const form = el('form', 'epic-edit');
    const title = el('input');
    title.value = epic.title;
    title.maxLength = 200;
    title.required = true;
    const description = el('textarea');
    description.value = epic.description || '';
    description.rows = 3;
    description.maxLength = 5000;
    const owner = el('select');
    ownerOptions(owner, epic.owner_id);
    const status = el('select');
    for (const [val, label] of [['open', 'Open'], ['done', 'Done']]) {
      const option = el('option', '', label);
      option.value = val;
      status.appendChild(option);
    }
    status.value = epic.status;
    const start = el('input');
    start.type = 'date';
    start.value = epic.start_date || '';
    const due = el('input');
    due.type = 'date';
    due.value = epic.due_date || '';

    let color = epic.color;
    const palette = el('div', 'epic-palette');
    palette.setAttribute('role', 'group');
    palette.setAttribute('aria-label', 'Epic color');
    for (const c of Homebase.CATEGORY_COLORS) {
      const swatch = el('button', 'category-swatch' + (c === color ? ' is-current' : ''));
      swatch.type = 'button';
      swatch.title = c;
      swatch.setAttribute('aria-label', c);
      swatch.setAttribute('aria-pressed', c === color ? 'true' : 'false');
      const mark = el('span', 'epic-mark cat-' + c);
      mark.setAttribute('aria-hidden', 'true');
      swatch.appendChild(mark);
      swatch.addEventListener('click', function () {
        color = c;
        palette.querySelectorAll('.category-swatch').forEach(function (s) {
          const on = s === swatch;
          s.classList.toggle('is-current', on);
          s.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
      });
      palette.appendChild(swatch);
    }

    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    const save = el('button', 'btn btn-primary btn-small', 'Save epic');
    save.type = 'submit';
    const cancel = button('Cancel', '', function () { editingId = null; render(); });
    const actions = el('div', 'epic-edit-actions');
    actions.append(cancel, save);

    const grid = el('div', 'epic-edit-grid');
    grid.append(field('Owner', owner), field('Status', status), field('Start', start), field('Due', due));
    form.append(field('Title', title), field('Description', description), grid,
      field('Color', palette), error, actions);

    function readForm() {
      return {
        title: title.value.trim(),
        description: description.value.trim(),
        owner: owner.value ? Number(owner.value) : null,
        status: status.value,
        start_date: start.value || null,
        due_date: due.value || null,
        color: color,
      };
    }
    const opened = readForm();

    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const changes = Homebase.editedFields(epic, opened, readForm());
      if (!changes) { editingId = null; render(); return; }
      save.disabled = true;
      error.textContent = '';
      try {
        await Homebase.api.updateEpic(epic.id, changes);
        editingId = null;
        await Homebase.refresh();   // badges, filters and progress all follow
      } catch (err) {
        error.textContent = err.message;
        save.disabled = false;
        if (err.status === 409) {
          error.textContent += ' Copy your text, then click Cancel and Edit again.';
          // Load the other change for that, without redrawing: it would clear this form.
          reload().catch(function () {});
        }
      }
    });
    // No autofocus on touch devices: it would pop up the on-screen keyboard.
    if (!window.matchMedia('(pointer: coarse)').matches) setTimeout(function () { title.focus(); }, 0);
    return form;
  }

  function epicRow(epic) {
    const item = el('li', 'epic-item' + (epic.status === 'done' ? ' is-done' : ''));
    item.dataset.epicId = epic.id;
    const head = el('div', 'epic-head');
    const mark = el('span', 'epic-mark cat-' + epic.color);
    mark.setAttribute('aria-hidden', 'true');
    head.append(mark, el('span', 'epic-title', epic.title));
    if (epic.status === 'done') head.append(el('span', 'epic-status', 'Done'));

    const meta = el('div', 'epic-meta');
    const parts = [];
    if (epic.owner_name) parts.push('Owner: ' + epic.owner_name);
    if (epic.start_date || epic.due_date) {
      parts.push((epic.start_date || '…') + ' → ' + (epic.due_date || '…'));
    }
    meta.textContent = parts.join(' · ');
    if (epic.due_date && epic.status !== 'done' && epic.due_date < Homebase.todayKey()) {
      meta.append(el('span', 'epic-overdue', ' · overdue'));
    }

    const actions = el('div', 'category-actions epic-actions');
    actions.append(
      button('+ Add card', 'btn-primary', function () { addCard(epic); }),
      // The epic filter set to this epic, on the Kanban board.
      button('Show cards', '', function () {
        Homebase.filters.showEpic(epic.id);
        closeDialog();
        location.hash = 'kanban';
      }),
      button('Edit', '', function () {
        editingId = editingId === epic.id ? null : epic.id;
        render();
      }),
      button('Archive', '', function () {
        const left = epic.card_count - epic.done_count;
        if (left) {
          Homebase.toast('Move all of its cards to Done first. ' + left + (left === 1 ? ' isn’t' : ' aren’t') + ' there yet.', 'error');
          return;
        }
        Homebase.confirm({
          title: 'Archive epic',
          message: 'Archive “' + epic.title + '”' + (epic.card_count ? ' and its cards' : '') +
            '? You can restore it from the Attic.',
          confirmLabel: 'Archive',
          onConfirm: async function () {
            await Homebase.api.archiveEpic(epic.id);
            Homebase.toast('Epic archived.');
            await Homebase.refresh();
          },
        });
      })
    );
    if (isAdmin()) {
      actions.append(button('Delete', 'btn-danger', function () {
        Homebase.confirm({
          title: 'Delete epic',
          message: 'Delete “' + epic.title + '”? ' + (epic.card_count
            ? epic.card_count + (epic.card_count === 1 ? ' card stays' : ' cards stay') + ' on the board without an epic.'
            : 'It has no cards.'),
          confirmLabel: 'Delete',
          onConfirm: async function () {
            await Homebase.api.deleteEpic(epic.id);
            Homebase.toast('Epic deleted.');
            await Homebase.refresh();
          },
        });
      }));
    }

    item.append(head);
    if (epic.description) item.append(el('p', 'epic-description', epic.description));
    if (parts.length || meta.childNodes.length) item.append(meta);
    item.append(progress(epic), actions);
    if (editingId === epic.id) item.append(editForm(epic));
    return item;
  }

  function render() {
    if (!listEl) return;
    const all = Homebase.state.epics || [];
    const shown = all.filter(function (e) { return showDone || e.status === 'open'; });
    listEl.innerHTML = '';
    if (!shown.length) {
      listEl.append(el('li', 'category-empty',
        all.length ? 'No open epics. Tick "Show done" to see finished ones.' : 'No epics yet. Add one above.'));
      return;
    }
    // The rest keep the server's order (open by due date, undated last).
    shown.sort(function (a, b) { return (b.id === newId) - (a.id === newId); });
    for (const epic of shown) listEl.appendChild(epicRow(epic));
  }

  // A new card already in this epic (the usual new-card dialog, which takes
  // this dialog's place); saving brings you back here for the next one.
  function addCard(epic) {
    Homebase.modal.open({
      title: 'New card in “' + epic.title + '”',
      saveLabel: 'Create card',
      value: { epic_id: epic.id, epic_title: epic.title },
      onSubmit: function (data) { return Homebase.api.createCard(data); },
      onSaved: async function () {
        Homebase.toast('Card added to “' + epic.title + '”.');
        await Homebase.refresh();
        open(epic.id, { edit: false });
      },
    });
  }

  // focusId (optional): open with that epic's edit form expanded, or with
  // { edit: false } just scrolled into view (back from + Add card).
  // { title }: start the new epic's title (New card → Epic).
  async function open(focusId, options) {
    const editIt = !options || options.edit !== false;
    // Back from + Add card keeps a new epic on top; opening afresh puts it in its place.
    if (!focusId) newId = null;
    const { dialog, close } = Homebase.openDialog({
      label: 'Epics',
      wide: true,
      returnFocus: document.getElementById('epics-button'),
      onClose: function () { listEl = null; editingId = null; },
    });
    closeDialog = close;

    const header = el('div', 'activity-header');
    header.append(el('h2', '', 'Epics'));
    const doneToggle = el('label', 'epic-done-toggle');
    const doneBox = el('input');
    doneBox.type = 'checkbox';
    doneBox.checked = showDone;
    doneBox.addEventListener('change', function () { showDone = doneBox.checked; render(); });
    doneToggle.append(doneBox, ' Show done');
    header.append(doneToggle);

    const form = el('form', 'category-add-form');
    const input = el('input');
    input.type = 'text';
    input.maxLength = 200;
    input.placeholder = 'New epic, e.g. "Garage remodel"';
    input.setAttribute('aria-label', 'New epic title');
    input.required = true;
    if (options && options.title) input.value = options.title;
    const add = el('button', 'btn btn-primary btn-small', 'Add epic');
    add.type = 'submit';
    form.append(input, add);
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');

    listEl = el('ul', 'category-list epic-list');
    const closeButton = button('Close', '', close);
    closeButton.className = 'btn';
    const footer = el('div', 'form-actions');
    footer.append(closeButton);

    dialog.append(header, form, error, listEl, footer);

    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const title = input.value.trim();
      if (!title) return;
      add.disabled = true;
      error.textContent = '';
      try {
        const epic = await Homebase.api.createEpic({ title: title });
        input.value = '';
        Homebase.toast('Epic created. Use + Add card to fill it.');
        editingId = epic.id;     // open its details right away
        newId = epic.id;
        await Homebase.refresh();
      } catch (err) {
        error.textContent = err.message;
      } finally {
        add.disabled = false;
      }
    });

    if (focusId) {
      if (editIt) editingId = focusId;
      const epic = Homebase.epicFor(focusId);
      if (epic && epic.status === 'done') showDone = doneBox.checked = true;
    }
    render();
    if (!focusId) Homebase.focusField(dialog, input);
    try { await reload(); render(); } catch (err) { error.textContent = err.message; }
    if (focusId && !editIt && listEl) {
      const row = listEl.querySelector('[data-epic-id="' + focusId + '"]');
      if (row) {
        row.scrollIntoView({ block: 'nearest' });
        const again = row.querySelector('.epic-actions button');
        if (again) again.focus();   // + Add card, ready for the next one
      }
    }
  }

  return {
    open: open,
    rerender: render,   // called by Homebase.refresh while the dialog is open
  };
})();
