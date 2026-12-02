/* Card create/edit modal (plain DOM, no framework). */
window.Homebase = window.Homebase || {};

Homebase.modal = (function () {
  let lastFocused = null;

  function open(options) {
    const rootEl = document.getElementById('modal-root');
    rootEl.innerHTML = '';

    lastFocused = document.activeElement;
    const value = options.value || {};

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';

    const dialog = document.createElement('div');
    dialog.className = 'modal';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'modal-heading');

    const onKeydown = function (event) {
      if (event.key === 'Escape') close();
    };

    function close() {
      document.removeEventListener('keydown', onKeydown);
      rootEl.innerHTML = '';
      if (lastFocused && typeof lastFocused.focus === 'function') {
        lastFocused.focus();
      }
      lastFocused = null;
    }

    const heading = document.createElement('h2');
    heading.id = 'modal-heading';
    heading.textContent = options.title;

    const form = document.createElement('form');
    form.className = 'card-form';

    form.appendChild(makeField('text', 'title', 'Title *', value.title || '', {
      required: true,
      maxlength: 200,
      placeholder: 'What needs to be done?',
    }));
    form.appendChild(makeField('textarea', 'description', 'Description', value.description || '', {
      rows: 4,
    }));
    form.appendChild(makeField('select', 'status', 'Status', value.status || 'todo', {
      options: (Homebase.state.workflows || []).map(function (w) { return [w.status, w.label]; }),
    }));
    // New cards default to the creator (preselected below); only the edit
    // modal offers "Unassigned", since clearing ownership only makes sense
    // on cards that already exist.
    const editing = value.id != null;
    form.appendChild(makeField('select', 'owner', 'Owner',
      editing ? (value.owner_id != null ? String(value.owner_id) : '')
              : String((Homebase.state.user && Homebase.state.user.id) || ''),
      { options: ownerOptions(editing, editing ? value.owner_id : undefined) }));
    form.appendChild(makeField('select', 'epic', 'Epic',
      value.epic_id != null ? String(value.epic_id) : '',
      { options: epicOptions(value.epic_id) }));
    form.appendChild(makeField('select', 'priority', 'Priority', value.priority || '', {
      options: [['', 'None'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']],
    }));
    form.appendChild(makeCategoryField(value.category || ''));
    form.appendChild(makeField('date', 'start_date', 'Start Date', value.start_date || ''));
    form.appendChild(makeField('date', 'due_date', 'Due Date', value.due_date || ''));

    const conflict = document.createElement('p');
    conflict.className = 'category-error';
    conflict.setAttribute('role', 'alert');
    conflict.hidden = true;
    form.appendChild(conflict);

    const actions = document.createElement('div');
    actions.className = 'form-actions';

    // Extra buttons (e.g. Archive / Restore): [{label, onClick}]; each closes the dialog first.
    for (const extra of options.extraActions || []) {
      const extraButton = document.createElement('button');
      extraButton.type = 'button';
      extraButton.className = 'btn';
      extraButton.textContent = extra.label;
      if (extra.title) extraButton.title = extra.title;
      extraButton.addEventListener('click', function () {
        close();
        Promise.resolve(extra.onClick()).catch(function (error) {
          Homebase.toast(error.message, 'error');
        });
      });
      actions.appendChild(extraButton);
    }

    if (typeof options.onDelete === 'function') {
      const deleteButton = document.createElement('button');
      deleteButton.type = 'button';
      deleteButton.className = 'btn btn-danger';
      deleteButton.textContent = 'Delete';
      deleteButton.addEventListener('click', function () {
        close();
        Homebase.confirm({
          title: 'Delete card',
          message: 'Move this card to the trash? An admin can restore it from Trash.',
          confirmLabel: 'Delete',
          onConfirm: options.onDelete,
        });
      });
      actions.appendChild(deleteButton);
    }

    const cancelButton = document.createElement('button');
    cancelButton.type = 'button';
    cancelButton.className = 'btn';
    cancelButton.textContent = 'Cancel';
    cancelButton.addEventListener('click', close);

    const saveButton = document.createElement('button');
    saveButton.type = 'submit';
    saveButton.className = 'btn btn-primary';
    saveButton.textContent = options.saveLabel || 'Save';

    actions.append(cancelButton, saveButton);
    form.appendChild(actions);

    function readForm() {
      return {
        title: form.title.value.trim(),
        description: form.description.value.trim(),
        status: form.status.value,
        owner: form.owner.value ? Number(form.owner.value) : null,
        epic: form.epic.value ? Number(form.epic.value) : null,
        priority: form.priority.value || null,
        category: form.category.value || null,
        start_date: form.start_date.value || null,
        due_date: form.due_date.value || null,
      };
    }
    const opened = readForm();

    // Only the fields edited here, so a change someone else made to the others
    // since this page loaded stays. `expected` has the old values of the edited
    // ones: the server refuses the save if those were changed too.
    function editedFields(data) {
      const edited = {};
      const expected = {};
      for (const field of Object.keys(data)) {
        if (data[field] === opened[field]) continue;
        edited[field] = data[field];
        const seen = value[{ owner: 'owner_id', epic: 'epic_id' }[field] || field];
        expected[field] = seen === undefined ? null : seen;
      }
      if (!Object.keys(edited).length) return null;
      edited.expected = expected;
      return edited;
    }

    form.addEventListener('submit', function (event) {
      event.preventDefault();

      const data = readForm();

      if (!data.title) {
        Homebase.toast('Title is required.', 'error');
        form.title.focus();
        return;
      }

      if (form.category.value === NEW_CATEGORY) {
        Homebase.toast('Add the new category first.', 'error');
        return;
      }

      const changes = editing ? editedFields(data) : data;
      if (!changes) { close(); return; }

      saveButton.disabled = true;
      conflict.hidden = true;
      Promise.resolve(options.onSubmit(changes))
        .then(function () {
          close();
          if (typeof options.onSaved === 'function') options.onSaved();
        })
        .catch(function (error) {
          if (error.status === 409) {
            conflict.textContent = error.message + ' Copy your text, then close and reopen the card.';
            conflict.hidden = false;
          } else {
            Homebase.toast(error.message, 'error');
          }
          saveButton.disabled = false;
        });
    });

    overlay.addEventListener('mousedown', function (event) {
      if (event.target === overlay) close();
    });

    document.addEventListener('keydown', onKeydown);

    dialog.append(heading, form);
    // Existing cards get a comments section under the form.
    if (editing && Homebase.comments) Homebase.comments.mount(dialog, value);
    overlay.appendChild(dialog);
    rootEl.appendChild(overlay);

    // On touch devices, focusing a text field pops up the on-screen keyboard;
    // focus the dialog itself there and let a tap on a field bring it up.
    if (window.matchMedia('(pointer: coarse)').matches) {
      dialog.tabIndex = -1;
      dialog.focus({ preventScroll: true });
    } else {
      const firstField = dialog.querySelector('input, textarea, select');
      if (firstField) firstField.focus();
    }
  }

  function makeField(type, name, label, value, opts) {
    opts = opts || {};

    const wrap = document.createElement('div');
    wrap.className = 'form-field';

    const labelEl = document.createElement('label');
    labelEl.htmlFor = 'field-' + name;
    labelEl.textContent = label;

    let input;
    if (type === 'select') {
      input = document.createElement('select');
      (opts.options || []).forEach(function (pair) {
        const option = document.createElement('option');
        option.value = pair[0];
        option.textContent = pair[1];
        if (String(pair[0]) === String(value === undefined || value === null ? '' : value)) {
          option.selected = true;
        }
        input.appendChild(option);
      });
    } else if (type === 'textarea') {
      input = document.createElement('textarea');
      input.rows = opts.rows || 4;
      if (value) input.value = value;
    } else {
      input = document.createElement('input');
      input.type = type;
      if (value) input.value = value;
      if (opts.placeholder) input.placeholder = opts.placeholder;
      if (opts.required) input.required = true;
      if (opts.maxlength) input.maxLength = opts.maxlength;
    }

    input.id = 'field-' + name;
    input.name = name;

    wrap.append(labelEl, input);
    return wrap;
  }

  const NEW_CATEGORY = '__new__';

  function ownerOptions(includeUnassigned, currentOwnerId) {
    const options = [];
    if (includeUnassigned) options.push(['', 'Unassigned']);
    ((Homebase.state && Homebase.state.users) || []).forEach(function (u) {
      options.push([String(u.id), u.name || u.username]);
    });
    // A deactivated user may still own cards; keep a placeholder option for
    // them so saving the card cannot silently drop that ownership.
    if (currentOwnerId != null && String(currentOwnerId) !== '') {
      const id = String(currentOwnerId);
      if (!options.some(function (p) { return String(p[0]) === id; })) {
        options.push([id, 'Former user #' + id]);
      }
    }
    return options;
  }

  // Open epics, plus the card's current epic even if it's done.
  function epicOptions(currentId) {
    const options = [['', 'No epic']];
    (Homebase.state.epics || []).forEach(function (e) {
      if (e.status === 'open' || e.id === currentId) {
        options.push([String(e.id), e.status === 'done' ? e.title + ' (done)' : e.title]);
      }
    });
    return options;
  }

  function categoryOptions() {
    const options = [['', 'No category']];
    (Homebase.state.categories || []).forEach(function (c) { options.push([c.name, c.name]); });
    if (Homebase.state.user && Homebase.state.user.role === 'admin') options.push([NEW_CATEGORY, '+ New category\u2026']);
    return options;
  }

  function rebuildCategorySelect(selectEl, selectedValue) {
    selectEl.innerHTML = '';
    categoryOptions().forEach(function (pair) {
      const option = document.createElement('option');
      option.value = pair[0];
      option.textContent = pair[1];
      selectEl.appendChild(option);
    });
    if (selectedValue) selectEl.value = selectedValue;
  }

  function makeCategoryField(selected) {
    const wrap = makeField('select', 'category', 'Category', selected, {
      options: categoryOptions(),
    });

    // Inline "new category" row: revealed when the user picks
    // "+ New category\u2026" in the select above.
    const row = document.createElement('div');
    row.className = 'new-category-row';
    row.hidden = true;

    const input = document.createElement('input');
    input.type = 'text';
    input.maxLength = 50;
    input.placeholder = 'New category name';

    const addButton = document.createElement('button');
    addButton.type = 'button';
    addButton.className = 'btn btn-small';
    addButton.textContent = 'Add';

    row.append(input, addButton);

    const select = wrap.querySelector('select');

    select.addEventListener('change', function () {
      row.hidden = select.value !== NEW_CATEGORY;
      if (!row.hidden) {
        input.value = '';
        input.focus();
      }
    });

    const add = function () {
      const name = input.value.trim();
      if (!name) {
        Homebase.toast('Enter a name for the new category.', 'error');
        return;
      }
      addButton.disabled = true;
      Homebase.api.createCategory(name)
        .then(function (created) {
          // Keep local state in sync and refresh the select in place.
          Homebase.state.categories = (Homebase.state.categories || []).concat([created]);
          rebuildCategorySelect(select, created.name);
          row.hidden = true;
          input.value = '';
          Homebase.toast('Category \u201C' + created.name + '\u201D created.');
        })
        .catch(function (error) {
          Homebase.toast(error.message, 'error');
        })
        .then(function () { addButton.disabled = false; });
    };

    addButton.addEventListener('click', add);
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        add();
      }
    });

    wrap.appendChild(row);
    return wrap;
  }

  return { open: open };
})();
