/* "Watchers" in the card dialog: who hears about this card's comments, moves,
   owner and due date changes besides its owner. Watch or stop watching
   yourself, add someone else, or remove a watcher you may remove (yourself,
   anyone if you created the card or are an admin, or someone you added). */
window.Homebase = window.Homebase || {};

Homebase.watchers = (function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function nameOf(user) { return user.name || user.username; }

  function mount(dialog, card) {
    const me = Homebase.state.user;
    const section = el('section', 'card-watchers');
    section.setAttribute('aria-label', 'Watchers');
    const heading = el('h3', 'comments-heading', 'Watchers');
    const hint = el('p', 'watch-hint', 'Watchers hear about comments, moves, owner and due date changes.');
    const chips = el('ul', 'watch-chips');
    const controls = el('div', 'watch-controls');
    section.append(heading, hint, chips, controls);
    dialog.appendChild(section);

    let watchers = [];

    function canRemove(w) {
      return w.id === me.id || card.created_by === me.id || w.added_by === me.id || me.role === 'admin';
    }

    async function change(promise, message) {
      try {
        watchers = await promise;
        if (message) Homebase.toast(message);
        draw();
        Homebase.refresh().catch(function () {});   // Home's "Cards I'm watching" and the board
      } catch (error) {
        Homebase.toast(error.message, 'error');
      }
    }

    function draw() {
      chips.innerHTML = '';
      if (!watchers.length) chips.append(el('li', 'watch-empty', 'No one is watching this card.'));
      watchers.forEach(function (w) {
        const chip = el('li', 'watch-chip');
        chip.append(el('span', '', w.id === me.id ? nameOf(w) + ' (you)' : nameOf(w)));
        if (canRemove(w)) {
          const remove = el('button', 'watch-remove', '×');
          remove.type = 'button';
          remove.title = w.id === me.id ? 'Stop watching' : 'Remove ' + nameOf(w);
          remove.setAttribute('aria-label', remove.title);
          remove.addEventListener('click', function () {
            change(Homebase.api.removeWatcher(card.id, w.id),
              w.id === me.id ? 'You stopped watching this card.' : nameOf(w) + ' removed.');
          });
          chip.append(remove);
        }
        chips.append(chip);
      });

      controls.innerHTML = '';
      const watching = watchers.some(function (w) { return w.id === me.id; });
      const toggle = el('button', 'btn btn-small', watching ? 'Stop watching' : 'Watch');
      toggle.type = 'button';
      toggle.addEventListener('click', function () {
        toggle.disabled = true;
        change(watching ? Homebase.api.removeWatcher(card.id, me.id) : Homebase.api.addWatcher(card.id),
          watching ? 'You stopped watching this card.' : 'You’re watching this card.');
      });
      controls.append(toggle);

      const others = (Homebase.state.users || []).filter(function (u) {
        return u.id !== me.id && !watchers.some(function (w) { return w.id === u.id; });
      });
      if (others.length) {
        const pick = document.createElement('select');
        pick.className = 'watch-add';
        pick.setAttribute('aria-label', 'Add a watcher');
        const first = el('option', '', 'Add someone…');
        first.value = '';
        pick.append(first);
        others.forEach(function (u) {
          const option = el('option', '', nameOf(u));
          option.value = String(u.id);
          pick.append(option);
        });
        pick.addEventListener('change', function () {
          if (!pick.value) return;
          const user = others.find(function (u) { return String(u.id) === pick.value; });
          pick.disabled = true;
          change(Homebase.api.addWatcher(card.id, user.id), nameOf(user) + ' is watching now.');
        });
        controls.append(pick);
      }
    }

    Homebase.api.getWatchers(card.id).then(function (list) { watchers = list; draw(); },
      function () { section.hidden = true; });
    return section;
  }

  return { mount: mount };
})();
