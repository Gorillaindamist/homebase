/* Category manager: create, rename, and delete user-defined categories.
   Categories live in their own table and cards reference them by name, so
   renames and deletes keep the cards in sync server-side; after every
   change we refresh the list and re-render the views (Homebase.refresh). */
window.Homebase = window.Homebase || {};

Homebase.categories = (function () {
  let lastFocused = null;

  function close() {
    document.removeEventListener('keydown', onKeydown);
    document.getElementById('modal-root').innerHTML = '';
    if (lastFocused && typeof lastFocused.focus === 'function') lastFocused.focus();
    lastFocused = null;
  }

  function onKeydown(event) {
    if (event.key === 'Escape') close();
  }

  async function afterChange() {
    // Refresh the category list, then re-render every view so card badges,
    // table cells, and column counts follow the change.
    Homebase.state.categories = await Homebase.api.getCategories();
    renderList();
    await Homebase.refresh();
  }

  function renderList() {
    const listEl = document.getElementById('category-list');
    const emptyEl = document.getElementById('category-empty');
    listEl.innerHTML = '';

    const items = (Homebase.state.categories || []).slice().sort(function (a, b) {
      return a.name.localeCompare(b.name);
    });

    if (items.length === 0) {
      emptyEl.hidden = false;
      return;
    }
    emptyEl.hidden = true;

    for (const item of items) {
      const row = document.createElement('li');
      row.className = 'category-item';
      row.dataset.id = String(item.id);

      const color = Homebase.CATEGORY_COLORS.indexOf(item.color) >= 0 ? item.color : 'indigo';
      const swatch = document.createElement('button');
      swatch.type = 'button';
      swatch.className = 'category-swatch';
      swatch.title = 'Change color (' + color + ')';
      swatch.setAttribute('aria-label', 'Color of ' + item.name + ': ' + color + '. Change color');
      swatch.setAttribute('aria-expanded', 'false');
      swatch.appendChild(Homebase.categoryDot(color));

      const name = document.createElement('span');
      name.className = 'category-name';
      name.textContent = item.name;

      const count = document.createElement('span');
      count.className = 'category-count';
      count.textContent = item.card_count + (item.card_count === 1 ? ' card' : ' cards');

      const actions = document.createElement('span');
      actions.className = 'category-actions';

      const renameButton = document.createElement('button');
      renameButton.type = 'button';
      renameButton.className = 'btn btn-small';
      renameButton.textContent = 'Rename';

      const deleteButton = document.createElement('button');
      deleteButton.type = 'button';
      deleteButton.className = 'btn btn-small btn-danger';
      deleteButton.textContent = 'Delete';

      actions.append(renameButton, deleteButton);
      row.append(swatch, name, count, actions);
      listEl.appendChild(row);

      swatch.addEventListener('click', function () { togglePalette(row, item, swatch, color); });

      renameButton.addEventListener('click', function () { startRename(row, item, name); });
      deleteButton.addEventListener('click', function () {
        const message = item.card_count > 0
          ? 'Delete \u201C' + item.name + '\u201D? ' + item.card_count +
            (item.card_count === 1 ? ' card will have this category removed.' : ' cards will have this category removed.')
          : 'Delete \u201C' + item.name + '\u201D?';
        Homebase.confirm({
          title: 'Delete category',
          message: message,
          confirmLabel: 'Delete',
          onConfirm: async function () {
            try {
              await Homebase.api.deleteCategory(item.id);
              Homebase.toast('Category deleted.');
              await afterChange();
            } catch (error) {
              Homebase.toast(error.message, 'error');
            }
          },
        });
      });
    }
  }

  // Row of color choices under a category; picking one saves it.
  function togglePalette(row, item, swatch, current) {
    const next = row.nextElementSibling;
    if (next && next.classList.contains('category-palette')) {
      next.remove();
      swatch.setAttribute('aria-expanded', 'false');
      return;
    }
    const palette = document.createElement('li');
    palette.className = 'category-palette';
    palette.setAttribute('role', 'group');
    palette.setAttribute('aria-label', 'Colors for ' + item.name);
    for (const color of Homebase.CATEGORY_COLORS) {
      const choice = document.createElement('button');
      choice.type = 'button';
      choice.className = 'category-swatch' + (color === current ? ' is-current' : '');
      choice.title = color;
      choice.setAttribute('aria-label', color);
      choice.setAttribute('aria-pressed', color === current ? 'true' : 'false');
      choice.appendChild(Homebase.categoryDot(color));
      choice.addEventListener('click', async function () {
        if (color === current) { palette.remove(); swatch.setAttribute('aria-expanded', 'false'); swatch.focus(); return; }
        try {
          await Homebase.api.recolorCategory(item.id, color);
          await afterChange();
        } catch (error) {
          Homebase.toast(error.message, 'error');
        }
      });
      palette.appendChild(choice);
    }
    row.after(palette);
    swatch.setAttribute('aria-expanded', 'true');
    const focusTarget = palette.querySelector('.is-current') || palette.firstChild;
    focusTarget.focus();
  }

  function startRename(row, item, nameEl) {
    if (row.querySelector('input')) return; // already renaming

    const input = document.createElement('input');
    input.type = 'text';
    input.maxLength = 50;
    input.className = 'category-input';
    input.value = item.name;

    nameEl.replaceWith(input);
    input.focus();
    input.select();

    let settled = false;
    const restore = function () {
      if (!settled) {
        settled = true;
        renderList();
      }
    };
    const commit = async function () {
      if (settled) return;
      settled = true;
      const value = input.value.trim();
      if (!value || value === item.name) {
        renderList();
        return;
      }
      try {
        await Homebase.api.renameCategory(item.id, value);
        Homebase.toast('Category renamed.');
        await afterChange();
      } catch (error) {
        Homebase.toast(error.message, 'error');
        renderList();
      }
    };

    input.addEventListener('blur', function () { commit(); });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        input.blur();
      }
      if (event.key === 'Escape') {
        event.preventDefault();
        restore();
      }
    });
  }

  function open() {
    const rootEl = document.getElementById('modal-root');
    rootEl.innerHTML = '';
    lastFocused = document.activeElement;

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';

    const dialog = document.createElement('div');
    dialog.className = 'modal';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'modal-heading');

    document.addEventListener('keydown', onKeydown);

    const heading = document.createElement('h2');
    heading.id = 'modal-heading';
    heading.textContent = 'Categories';

    const form = document.createElement('form');
    form.className = 'category-add-form';

    const input = document.createElement('input');
    input.type = 'text';
    input.maxLength = 50;
    input.placeholder = 'New category name';
    input.required = true;

    const addButton = document.createElement('button');
    addButton.type = 'submit';
    addButton.className = 'btn btn-primary btn-small';
    addButton.textContent = 'Add';

    form.append(input, addButton);

    const errorEl = document.createElement('p');
    errorEl.id = 'category-error';
    errorEl.className = 'category-error';

    const emptyEl = document.createElement('p');
    emptyEl.id = 'category-empty';
    emptyEl.className = 'category-empty';
    emptyEl.textContent = 'No categories yet. Add one above.';

    const listEl = document.createElement('ul');
    listEl.id = 'category-list';
    listEl.className = 'category-list';

    const actions = document.createElement('div');
    actions.className = 'form-actions';
    const closeButton = document.createElement('button');
    closeButton.type = 'button';
    closeButton.className = 'btn';
    closeButton.textContent = 'Close';
    closeButton.addEventListener('click', close);
    actions.appendChild(closeButton);

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) {
        errorEl.textContent = 'Enter a category name.';
        return;
      }
      addButton.disabled = true;
      Homebase.api.createCategory(name)
        .then(async function () {
          input.value = '';
          errorEl.textContent = '';
          Homebase.toast('Category created.');
          await afterChange();
          input.focus();
        })
        .catch(function (error) {
          errorEl.textContent = error.message;
        })
        .then(function () { addButton.disabled = false; });
    });

    overlay.addEventListener('mousedown', function (event) {
      if (event.target === overlay) close();
    });

    dialog.append(heading, form, errorEl, emptyEl, listEl, actions);
    overlay.appendChild(dialog);
    rootEl.appendChild(overlay);

    renderList();
    // On touch devices, focusing the text field pops up the on-screen
    // keyboard; focus the dialog itself there and let a tap bring it up.
    if (window.matchMedia('(pointer: coarse)').matches) {
      dialog.tabIndex = -1;
      dialog.focus({ preventScroll: true });
    } else {
      input.focus();
    }
  }

  return { open: open, close: close };
})();
