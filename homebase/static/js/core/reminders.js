/* Reminder pieces shared by the Home tab, the card dialog and the bell: the
   add form (typed dates, repeat), a reminder row (done, snooze, make a card,
   delete) and the snooze menu. Reminders are private to the signed-in user. */
window.Homebase = window.Homebase || {};

Homebase.reminders = (function () {
  const REPEATS = [['', 'Doesn’t repeat'], ['daily', 'Daily'], ['weekly', 'Weekly'],
    ['monthly', 'Monthly'], ['yearly', 'Yearly']];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function dates() { return Homebase.dates; }

  // Everything that shows reminders catches up after a change.
  function changed() {
    document.dispatchEvent(new CustomEvent('homebase:reminders-changed'));
    if (Homebase.home) Homebase.home.render();
    if (Homebase.notifications) Homebase.notifications.poll();
  }

  async function save(promise, message) {
    try {
      const result = await promise;
      if (message) Homebase.toast(typeof message === 'function' ? message(result) : message);
      changed();
      return result;
    } catch (error) {
      Homebase.toast(error.message, 'error');
      throw error;
    }
  }

  function snoozeTo(reminder, key) {
    return save(Homebase.api.updateReminder(reminder.id, { remind_on: key, done: false }),
      'Snoozed to ' + dates().label(key) + '.');
  }

  /* "Snooze" menu: Tomorrow, Next week, or a date. `after` runs once snoozed. */
  function snooze(reminder, after) {
    const box = el('details', 'rem-snooze');
    const summary = el('summary', 'rem-action', 'Snooze');
    summary.title = 'Remind me later';
    const menu = el('div', 'rem-snooze-menu');
    function pick(key) {
      box.open = false;
      snoozeTo(reminder, key).then(after || function () {}, function () {});
    }
    [['Tomorrow', 1], ['Next week', 7]].forEach(function (choice) {
      const button = el('button', 'btn btn-small', choice[0]);
      button.type = 'button';
      button.addEventListener('click', function (event) {
        event.stopPropagation();
        pick(dates().addDays(dates().today(), choice[1]));
      });
      menu.append(button);
    });
    const picker = document.createElement('input');
    picker.type = 'date';
    picker.min = dates().today();
    // iPhone fills an empty date box with today as its picker opens, and reports
    // that as a change: start with a date, and act only when the person picks another.
    const start = dates().addDays(dates().today(), 1);
    picker.value = start;
    picker.setAttribute('aria-label', 'Snooze until');
    picker.addEventListener('click', function (event) {
      event.stopPropagation();
      if (picker.showPicker) { try { picker.showPicker(); } catch (_err) { /* already open */ } }
    });
    picker.addEventListener('change', function () {
      if (picker.value && picker.value !== start) pick(picker.value);
    });
    // A button like the others, with the date input invisible on top: an empty
    // date box draws as a blank square on iPhone.
    const pickerWrap = el('span', 'btn btn-small rem-snooze-date', 'Calendar');
    pickerWrap.append(picker);
    menu.append(pickerWrap);
    box.append(summary, menu);
    return box;
  }

  function openCard(cardId) {
    const card = (Homebase.state.cards || []).find(function (c) { return c.id === cardId; });
    if (card) { Homebase.modal.openEdit(card); return; }
    Homebase.api.getCard(cardId).then(Homebase.modal.openEdit, function () {
      Homebase.toast('That task no longer exists.', 'error');
    });
  }

  /* One open reminder: done box, title, repeat, card link, note, date, actions.
     options.onCard false hides the card link (the card dialog is already on it). */
  function row(reminder, options) {
    options = options || {};
    const today = dates().today();
    const item = el('li', 'home-item rem-row' + (reminder.remind_on < today ? ' is-overdue' : ''));
    const check = document.createElement('input');
    check.type = 'checkbox';
    check.className = 'home-check';
    check.title = reminder.repeat ? 'Done for now: moves to the next date' : 'Mark done';
    check.setAttribute('aria-label', 'Mark “' + reminder.title + '” done');
    check.addEventListener('change', function () {
      check.disabled = true;
      save(Homebase.api.updateReminder(reminder.id, { done: true }).then(async function (updated) {
        await Homebase.motion.complete(item, check);   // before the list is redrawn without it
        return updated;
      }), function (updated) {
        return updated.repeat ? 'Done. Next: ' + dates().label(updated.remind_on) + '.' : 'Done.';
      }).catch(function () { check.checked = false; check.disabled = false; });
    });

    const body = el('div', 'home-item-body');
    const title = el('span', 'home-item-title', reminder.title);
    if (options.lock) {   // My day: among tasks everyone can see, say this one is yours alone
      const lock = el('span', 'rem-lock', '🔒');
      lock.title = 'Private reminder: only you see it';
      lock.setAttribute('aria-label', 'Private reminder');
      title.prepend(lock, ' ');
    }
    if (reminder.repeat) {
      const badge = el('span', 'rem-repeat', '↻ ' + reminder.repeat);
      badge.title = 'Repeats ' + reminder.repeat;
      title.append(' ', badge);
    }
    body.append(title);
    if (reminder.card_id && reminder.card_title && options.onCard !== false) {
      const link = el('button', 'home-link rem-card', '▦ ' + reminder.card_title);
      link.type = 'button';
      link.title = 'Open task';
      link.addEventListener('click', function () { openCard(reminder.card_id); });
      body.append(link);
    }
    if (reminder.note) body.append(el('span', 'home-note', reminder.note));

    const actions = el('div', 'rem-actions');
    actions.append(snooze(reminder));
    if (!reminder.card_id || !reminder.card_title) {
      const makeCard = el('button', 'rem-action', 'Make task');
      makeCard.type = 'button';
      makeCard.title = 'Turn this into a task you own, due on this date';
      // Nothing is made until Create card: Cancel leaves the reminder as it was.
      makeCard.addEventListener('click', function () {
        Homebase.modal.open({
          title: 'New task from reminder',
          saveLabel: 'Create task',
          value: { title: reminder.title, description: reminder.note, due_date: reminder.remind_on },
          onSubmit: function (fields) { return Homebase.api.reminderToCard(reminder.id, fields); },
          onSaved: function () {
            Homebase.toast('Task created.');
            changed();
            Homebase.refresh();
          },
        });
      });
      actions.append(makeCard);
    }
    const remove = el('button', 'home-remove', '×');
    remove.type = 'button';
    remove.title = 'Delete reminder';
    remove.setAttribute('aria-label', 'Delete reminder “' + reminder.title + '”');
    remove.addEventListener('click', function () {
      save(Homebase.api.deleteReminder(reminder.id), 'Reminder deleted.').catch(function () {});
    });
    actions.append(remove);

    item.append(check, body, el('span', 'home-date', dates().label(reminder.remind_on)), actions);
    return item;
  }

  /* A finished reminder, with Undo. */
  // A repeating reminder shows its last tick here (it is still on the list too,
  // at its next date); Undo puts it back on the date it was ticked for.
  function doneRow(reminder) {
    const item = el('li', 'home-item rem-done');
    const body = el('div', 'home-item-body');
    body.append(el('span', 'home-item-title', reminder.title));
    if (!reminder.done_at && reminder.repeat) {
      const next = el('span', 'home-note', '↻ Next: ' + dates().label(reminder.remind_on));
      next.title = 'Repeats ' + reminder.repeat;
      body.append(next);
    }
    const undo = el('button', 'rem-action', 'Undo');
    undo.type = 'button';
    undo.addEventListener('click', function () {
      undo.disabled = true;
      save(Homebase.api.updateReminder(reminder.id, { done: false }), 'Back on your list.')
        .catch(function () { undo.disabled = false; });
    });
    const date = reminder.done_at ? reminder.remind_on : reminder.last_done_on;
    item.append(el('span', 'rem-tick', '✓'), body, el('span', 'home-date', dates().label(date)), undo);
    return item;
  }

  const CALENDAR_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>';

  /* The add form. options: cardId (link to a card; title optional), titlePlaceholder. */
  function form(options) {
    options = options || {};
    const box = el('form', 'home-add rem-form');
    const title = document.createElement('input');
    title.type = 'text';
    title.maxLength = 200;
    title.required = !options.cardId;
    title.placeholder = options.titlePlaceholder || 'Remind me to…';
    title.setAttribute('aria-label', 'Reminder');

    // Only a calendar icon shows: the date input sits invisibly on top of it,
    // so a tap opens the phone's own picker and no date text is drawn in it.
    const pickerWrap = el('span', 'rem-picker');
    pickerWrap.innerHTML = CALENDAR_ICON;
    const picker = document.createElement('input');
    picker.type = 'date';
    picker.value = dates().today();
    picker.setAttribute('aria-label', 'Pick a date');
    picker.addEventListener('click', function () {
      // Desktop browsers open the calendar only from their own indicator.
      if (picker.showPicker) { try { picker.showPicker(); } catch (_err) { /* already open */ } }
    });
    pickerWrap.append(picker);
    const preview = el('span', 'rem-preview');
    preview.setAttribute('aria-live', 'polite');

    const repeat = document.createElement('select');
    repeat.setAttribute('aria-label', 'Repeat');
    REPEATS.forEach(function (pair) {
      const option = el('option', '', pair[1]);
      option.value = pair[0];
      repeat.append(option);
    });

    const note = document.createElement('input');
    note.type = 'text';
    note.maxLength = 2000;
    note.placeholder = 'Note (optional)';
    note.setAttribute('aria-label', 'Note');
    const add = el('button', 'btn btn-primary', 'Add');
    add.type = 'submit';

    function chosen() { return picker.value || null; }
    function showPreview() {
      const key = chosen();
      preview.textContent = key ? '→ ' + dates().label(key) : '';
    }
    picker.addEventListener('change', showPreview);
    showPreview();

    const whenRow = el('div', 'rem-when-row');
    whenRow.append(pickerWrap, preview);
    box.append(title, whenRow, repeat, note, add);
    box.addEventListener('submit', function (event) {
      event.preventDefault();
      const key = chosen();
      if (!key) {
        Homebase.toast('Pick a date for the reminder.', 'error');
        picker.focus();
        return;
      }
      const data = { title: title.value, remind_on: key, note: note.value, repeat: repeat.value || null };
      if (options.cardId) data.card_id = options.cardId;
      add.disabled = true;
      save(Homebase.api.createReminder(data), 'Reminder set for ' + dates().label(key) + '.')
        .then(function (created) { if (options.onSaved) options.onSaved(created); })
        .catch(function () {})
        .finally(function () { add.disabled = false; });
    });
    return box;
  }

  /* "My reminders" on an open card: this card's reminders and a short form. */
  function mountOnCard(dialog, card) {
    const section = el('section', 'card-reminders');
    section.setAttribute('aria-label', 'My reminders for this task');
    const heading = el('h3', 'comments-heading', 'My reminders');
    const list = el('ul', 'home-list');
    section.append(heading, list);

    async function load() {
      try {
        const items = await Homebase.api.getReminders({ card_id: card.id });
        list.innerHTML = '';
        items.forEach(function (r) { list.append(row(r, { onCard: false })); });
        list.hidden = !items.length;
      } catch (_err) { list.hidden = true; }
    }
    const add = form({ cardId: card.id, titlePlaceholder: card.title });
    add.classList.add('is-compact');
    section.append(add);
    // Reload after any reminder change; stop listening once the dialog is gone.
    document.addEventListener('homebase:reminders-changed', function reload() {
      if (section.isConnected) load();
      else document.removeEventListener('homebase:reminders-changed', reload);
    });
    dialog.appendChild(section);
    load();
    return section;
  }

  return { form: form, row: row, doneRow: doneRow, snooze: snooze, mountOnCard: mountOnCard, changed: changed };
})();
