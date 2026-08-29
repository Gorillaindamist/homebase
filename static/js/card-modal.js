/* Card create/edit modal (plain DOM, no framework). */
window.Kanban = window.Kanban || {};

Kanban.modal = (function () {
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
      options: (Kanban.state.workflows || []).map(function (w) { return [w.status, w.label]; }),
    }));
    form.appendChild(makeField('select', 'priority', 'Priority', value.priority || '', {
      options: [['', 'None'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']],
    }));
    form.appendChild(makeField('date', 'start_date', 'Start Date', value.start_date || ''));
    form.appendChild(makeField('date', 'due_date', 'Due Date', value.due_date || ''));

    const actions = document.createElement('div');
    actions.className = 'form-actions';

    if (typeof options.onDelete === 'function') {
      const deleteButton = document.createElement('button');
      deleteButton.type = 'button';
      deleteButton.className = 'btn btn-danger';
      deleteButton.textContent = 'Delete';
      deleteButton.addEventListener('click', function () {
        close();
        Kanban.confirm({
          title: 'Delete card',
          message: 'Are you sure you want to delete this task?',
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

    form.addEventListener('submit', function (event) {
      event.preventDefault();

      const data = {
        title: form.title.value.trim(),
        description: form.description.value.trim(),
        status: form.status.value,
        priority: form.priority.value || null,
        start_date: form.start_date.value || null,
        due_date: form.due_date.value || null,
      };

      if (!data.title) {
        Kanban.toast('Title is required.', 'error');
        form.title.focus();
        return;
      }

      saveButton.disabled = true;
      Promise.resolve(options.onSubmit(data))
        .then(function () {
          close();
          if (typeof options.onSaved === 'function') options.onSaved();
        })
        .catch(function (error) {
          Kanban.toast(error.message, 'error');
          saveButton.disabled = false;
        });
    });

    overlay.addEventListener('mousedown', function (event) {
      if (event.target === overlay) close();
    });

    document.addEventListener('keydown', onKeydown);

    dialog.append(heading, form);
    overlay.appendChild(dialog);
    rootEl.appendChild(overlay);

    const firstField = dialog.querySelector('input, textarea, select');
    if (firstField) firstField.focus();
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

  return { open: open };
})();
