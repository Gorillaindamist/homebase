/* Customize (account menu): your own settings for how Homebase looks, saved
   to your account (PATCH /api/preferences, see preferences.py) so they follow
   you to every device. Each setting is a section of this dialog; for now
   there's one, the order of the main tabs. The first tab is where Homebase
   opens. */
window.Homebase = window.Homebase || {};

Homebase.customize = (function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // A tab's name as its button shows it (without the Automation count).
  function label(name) {
    const tab = document.getElementById('tab-' + name);
    return tab ? tab.firstChild.textContent.trim() : name;
  }

  function current() {
    return (Homebase.state.preferences && Homebase.state.preferences.tab_order) || Homebase.TABS.slice();
  }

  // ------------------------------------------------------------------ tab order

  function tabOrderSection() {
    const section = el('section', 'customize-section');
    section.append(el('h3', 'customize-title', 'Tab order'),
      el('p', 'customize-hint', 'Drag the tabs, or use the arrows. The first one is where Homebase opens.'));
    const list = el('ol', 'customize-tabs');
    section.append(list);

    function row(name) {
      const li = el('li', 'customize-tab');
      li.dataset.tab = name;
      const handle = el('span', 'customize-handle', '⠿');
      handle.setAttribute('aria-hidden', 'true');
      const up = el('button', 'btn btn-small', '↑');
      up.type = 'button';
      up.setAttribute('aria-label', 'Move ' + label(name) + ' up');
      const down = el('button', 'btn btn-small', '↓');
      down.type = 'button';
      down.setAttribute('aria-label', 'Move ' + label(name) + ' down');
      up.addEventListener('click', function () {
        if (li.previousElementSibling) { list.insertBefore(li, li.previousElementSibling); changed(up); }
      });
      down.addEventListener('click', function () {
        if (li.nextElementSibling) { list.insertBefore(li.nextElementSibling, li); changed(down); }
      });
      li.append(handle, el('span', 'customize-name', label(name)), up, down);
      return li;
    }

    // Arrows at the ends do nothing, so they're switched off; focus stays on
    // the arrow that was pressed so it can be pressed again.
    function changed(keep) {
      const rows = Array.from(list.children);
      rows.forEach(function (li, index) {
        const [up, down] = li.querySelectorAll('button');
        up.disabled = index === 0;
        down.disabled = index === rows.length - 1;
        li.querySelector('.customize-name').dataset.first = index === 0 ? 'true' : '';
      });
      if (keep && keep.disabled) {
        const other = keep.parentElement.querySelector('button:not(:disabled)');
        if (other) other.focus();
      } else if (keep) {
        keep.focus();
      }
    }

    function fill(order) {
      list.replaceChildren.apply(list, order.map(row));
      changed();
    }

    fill(current());
    Sortable.create(list, {
      animation: 150,
      handle: '.customize-tab',
      ghostClass: 'sortable-ghost',
      delay: 200,               // touch: hold briefly first, so a swipe still scrolls
      delayOnTouchOnly: true,
      onEnd: function () { changed(); },
    });

    return {
      element: section,
      value: function () { return Array.from(list.children).map(function (li) { return li.dataset.tab; }); },
      reset: function () { fill(Homebase.TABS.slice()); },
    };
  }

  // ------------------------------------------------------------------ the dialog

  function open() {
    const { dialog, close } = Homebase.openDialog({ labelledBy: 'customize-heading' });
    const heading = el('h2', '', 'Customize');
    heading.id = 'customize-heading';
    const intro = el('p', '', 'Arrange Homebase your way. These settings are yours alone and follow you to every device.');
    const tabs = tabOrderSection();

    const actions = el('div', 'form-actions');
    const reset = el('button', 'btn customize-reset', 'Reset to default');
    reset.type = 'button';
    reset.addEventListener('click', function () { tabs.reset(); });
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', close);
    const save = el('button', 'btn btn-primary', 'Save');
    save.type = 'button';
    save.addEventListener('click', async function () {
      save.disabled = true;
      try {
        const saved = await Homebase.api.updatePreferences({ tab_order: tabs.value() });
        Homebase.state.preferences = saved;
        Homebase.applyTabOrder(saved.tab_order);
        close();
        Homebase.toast('Saved.');
      } catch (error) {
        Homebase.toast(error.message, 'error');
        save.disabled = false;
      }
    });
    actions.append(reset, cancel, save);
    dialog.append(heading, intro, tabs.element, actions);
    save.focus();
  }

  function wire() {
    const item = document.getElementById('menu-customize');
    if (item && item.dataset.wired !== 'true') {
      item.dataset.wired = 'true';
      item.addEventListener('click', open);
    }
  }

  return { wire: wire, open: open };
})();
