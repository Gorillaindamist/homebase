/* Ideas tab: things you might do, before they're on the board (see ideas.py).
   A quick-add box, then open ideas as tiles on a free canvas, with "Someday"
   (parked) and "Started" folded below. Mine / All switches between your own
   ideas and yours plus everyone's public ones. Loaded when the tab is opened.

   The canvas: drag a tile anywhere and it stays there (saved per person: x as
   a fraction of the width a tile can move in, y in pixels). A tile with no
   saved spot yet is put in the first free slot from the top-left, and that
   spot is saved. On a phone (PHONE_MAX) there's no canvas: the tiles are a
   plain list in the canvas's reading order, top to bottom then left to right,
   so clusters made on a big screen stay together. */
window.Homebase = window.Homebase || {};

Homebase.ideas = (function () {
  let addWho = null;   // the page's Just me | Everyone switch
  // A pushpin, leaning, in the note's category color (--pin, see ideas.css): needle, base, neck, head,
  // then shading and shine on top so one color makes the whole pin.
  const PIN = '<svg viewBox="0 0 40 48">'
    + '<line class="pin-needle" x1="20" y1="32" x2="20" y2="46"/>'
    + '<ellipse class="pin-body" cx="20" cy="30" rx="13" ry="5"/>'
    + '<path class="pin-shade" d="M7 30a13 5 0 0 0 26 0a13 3.2 0 0 1-26 0z"/>'
    + '<path class="pin-body" d="M14 12c1 7 3 11 3 18h6c0-7 2-11 3-18z"/>'
    + '<path class="pin-shade" d="M22.5 12c-.6 7-1.5 11-1.5 18h2c0-7 2-11 3-18z"/>'
    + '<path class="pin-shine" d="M15.6 13c.8 6 2.2 9.5 2.4 15h1c-.4-5.5-1.4-9-1.8-15z"/>'
    + '<ellipse class="pin-body" cx="20" cy="10" rx="10" ry="7.5"/>'
    + '<path class="pin-shade" d="M10 10a10 7.5 0 0 0 20 0a10 5 0 0 1-20 0z"/>'
    + '<ellipse class="pin-shine" cx="16" cy="6.5" rx="4" ry="2.2" transform="rotate(-18 16 6.5)"/>'
    + '<ellipse class="pin-shine" cx="12" cy="29" rx="3" ry="1.2"/>'
    + '</svg>';
  const SIZES = { afternoon: 'An afternoon', weekend: 'A weekend', project: 'A project' };
  const SCOPE_KEY = 'homebase.ideas.scope';
  const TILE_W = 240;      // px; matches --idea-tile-w in ideas.css
  const GAP = 16;          // px between auto-placed tiles
  const ROW = 40;          // px: auto-placement tries spots this far apart going down
  const BAND = 60;         // px: tiles this close in height read as one row on a phone
  const DRAG_START = 5;    // px the pointer must move before a press becomes a drag
  const PHONE_MAX = '(max-width: 860px)';
  let items = [];
  let scope = 'all';
  let loading = 0;
  let landed = null; // { id, at }: the note just put down, so a re-render doesn't restart its landing   // request counter, so a slow old answer can't overwrite a newer one

  try { scope = localStorage.getItem(SCOPE_KEY) === 'mine' ? 'mine' : 'all'; } catch (_e) { /* private mode */ }

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, className, onClick) {
    const b = el('button', className || 'btn btn-small', label);
    b.type = 'button';
    b.addEventListener('click', onClick);
    return b;
  }

  function me() { return Homebase.state.user || {}; }
  // Yours to change, start or delete: your own, or a note left on a shared screen (it's everyone's).
  function mine(idea) { return idea.created_by === me().id || idea.everyones; }

  async function act(work, message) {
    try {
      await work();
      if (message) Homebase.toast(message);
      await load();
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
  }

  // ------------------------------------------------------------------ tiles

  function tile(idea) {
    const li = el('li', 'idea-tile');
    li.dataset.id = idea.id;
    Homebase.accentTop(li, idea.category);
    // Like a Kanban card: click (or Enter) anywhere on the tile opens it.
    li.tabIndex = 0;
    li.setAttribute('role', 'button');
    li.setAttribute('aria-label', 'Note: ' + idea.title + '. Press Enter to open.');
    li.addEventListener('click', function (event) {
      if (event.target.closest('button, a')) return;   // its own buttons do their own thing
      if (li.dataset.dragged) return;                   // the end of a drag, not a click
      Homebase.morph(li, function () { open(idea); });
    });
    li.addEventListener('keydown', function (event) {
      if (event.target !== li || (event.key !== 'Enter' && event.key !== ' ')) return;
      event.preventDefault();
      Homebase.morph(li, function () { open(idea); });
    });
    // Shared notes are pinned to the household's board; private ones carry a lock instead.
    let mark;
    if (idea.private) {
      mark = el('span', 'idea-lock', '🔒');
    } else {
      mark = document.createElement('span');
      mark.className = 'idea-pin';
      mark.innerHTML = PIN;
    }
    mark.setAttribute('aria-hidden', 'true');
    li.append(mark, el('h3', 'idea-title', idea.title));
    if (idea.notes) li.append(el('p', 'idea-notes', idea.notes));

    const meta = el('div', 'idea-meta');
    if (idea.category) meta.append(Homebase.categoryBadge(idea.category));
    if (idea.size) meta.append(el('span', 'idea-size', SIZES[idea.size]));
    meta.append(el('span', 'idea-vis', idea.private ? 'Private' : 'Shared'));
    if (idea.created_by !== me().id) meta.append(el('span', '', (idea.everyones ? 'from ' : 'by ') + Homebase.displayName({ name: idea.creator_display, username: idea.creator_name })));
    if (idea.added_by && idea.added_by !== idea.created_by) {
      meta.append(el('span', '', 'added by ' + (idea.added_by_name ? Homebase.displayName({ username: idea.added_by_name }) : 'someone')));
    }
    li.append(meta);

    const actions = el('div', 'idea-actions');
    if (mine(idea)) {
      if (idea.status === 'started') {
        if (idea.card_title) {
          actions.append(button('Open task', 'btn btn-small', function () { openCard(idea.card_id); }));
        } else if (idea.epic_title) {
          actions.append(button('Open project', 'btn btn-small', function () { openEpic(idea.epic_id); }));
        } else {
          actions.append(el('span', 'idea-gone', 'What it became was deleted.'),
            button('Start again', 'btn btn-small', function () { start(idea); }));
        }
      } else {
        if (idea.status === 'open') {
          const later = button('Not now', 'btn btn-small', function () {
            act(function () { return Homebase.api.updateIdea(idea.id, { status: 'parked' }); }, 'Moved to Someday.');
          });
          later.title = 'Set it aside in Someday, below your notes. Bring it back any time.';
          actions.append(later);
        } else {
          actions.append(button('Bring back', 'btn btn-small', function () {
            act(function () { return Homebase.api.updateIdea(idea.id, { status: 'open' }); });
          }));
        }
        actions.append(button('Start it', 'btn btn-small btn-primary', function () { start(idea); }));
      }
    }
    if (mine(idea) || (!idea.private && me().role === 'admin')) {
      // Left, away from the buttons that move the idea on (those sit right, like Save).
      actions.prepend(button('Delete', 'btn btn-small idea-delete', function () { drop(idea); }));
    }
    if (actions.children.length) li.append(actions);
    return li;
  }

  // ------------------------------------------------------------------ start and delete, animated

  function noteFor(idea) { return document.querySelector('#view-ideas .idea-tile[data-id="' + idea.id + '"]'); }

  // Play a one-off animation on a note (see ideas.css); resolves when it's done.
  function play(li, className) {
    if (!li || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return Promise.resolve();
    return new Promise(function (done) {
      li.addEventListener('animationend', done, { once: true });
      setTimeout(done, 900);   // in case it never runs (a background tab)
      li.classList.remove('is-landing');
      li.classList.add(className);
    });
  }

  // The note flies to the Tasks tab, or just up and away if that's hidden (phones).
  function flyToBoard(li) {
    const tab = $('tab-tasks');
    if (li && tab && tab.offsetWidth) {
      const from = li.getBoundingClientRect(), to = tab.getBoundingClientRect();
      li.style.setProperty('--fly-x', (to.left + to.width / 2 - from.left - from.width / 2) + 'px');
      li.style.setProperty('--fly-y', (to.top + to.height / 2 - from.top - from.height / 2) + 'px');
    }
    return play(li, 'is-starting');
  }

  // Your own idea opens for editing; a started one opens its card; someone
  // else's public one opens to read.
  function open(idea) {
    if (idea.status === 'started' && idea.card_title) { openCard(idea.card_id); return; }
    if (idea.status === 'started' && idea.epic_title) { openEpic(idea.epic_id); return; }
    if (mine(idea) && idea.status !== 'started') { edit(idea); return; }
    show(idea);
  }

  function show(idea) {
    const { dialog, close } = Homebase.openDialog({ labelledBy: 'idea-heading' });
    const heading = el('h2', '', idea.title);
    heading.id = 'idea-heading';
    dialog.append(heading);
    dialog.append(idea.notes ? el('p', 'idea-read-notes', idea.notes) : el('p', '', 'No details.'));
    const meta = el('div', 'idea-meta');
    if (idea.category) meta.append(Homebase.categoryBadge(idea.category));
    if (idea.size) meta.append(el('span', 'idea-size', SIZES[idea.size]));
    meta.append(el('span', '', 'by ' + (idea.creator_display || idea.creator_name)));
    const actions = el('div', 'form-actions');
    const done = button('Close', 'btn', close);
    actions.append(done);
    dialog.append(meta, actions);
    done.focus();
  }

  function openCard(cardId) {
    const card = (Homebase.state.cards || []).find(function (c) { return c.id === cardId; });
    if (card) { Homebase.modal.openEdit(card); return; }
    Homebase.api.getCard(cardId).then(Homebase.modal.openEdit, function () {
      Homebase.toast('That task no longer exists.', 'error');
    });
  }

  function openEpic(epicId) {
    if (Homebase.epicFor(epicId)) Homebase.epics.open(epicId, { edit: false });
    else Homebase.toast('That project was archived or deleted.', 'error');
  }

  // Start it: as one card, or as an epic for an idea too big for one card.
  function start(idea) {
    const { dialog, close } = Homebase.openDialog({ labelledBy: 'start-heading' });
    const heading = el('h2', '', 'Start “' + idea.title + '”');
    heading.id = 'start-heading';
    const intro = el('p', '', 'What should it become? Either way it’s yours, with the note’s title and details.' +
      (idea.private ? ' It goes on the shared board, so everyone can see it.' : ''));

    function choice(kind, title, text) {
      const b = el('button', 'idea-start-choice');
      b.type = 'button';
      Homebase.accentTop(b, idea.category);
      b.append(el('strong', '', title), el('span', '', text));
      b.addEventListener('click', async function () {
        for (const other of dialog.querySelectorAll('button')) other.disabled = true;
        try {
          const result = await Homebase.api.startIdea(idea.id, kind);
          close();
          await flyToBoard(noteFor(idea));
          Homebase.toast(kind === 'epic' ? 'Started as a project: add its tasks next.' : 'Started: it’s in Tasks now.');
          await Homebase.refresh();
          await load();
          if (kind === 'epic') openEpic(result.epic.id);
          else openCard(result.card.id);
        } catch (error) {
          Homebase.toast(error.message, 'error');
          for (const other of dialog.querySelectorAll('button')) other.disabled = false;
        }
      });
      return b;
    }

    const choices = el('div', 'idea-start-choices');
    const asCard = choice('card', 'A task', 'One task. For something you can just do.');
    choices.append(asCard,
      choice('epic', 'A project', 'A bigger goal to fill with tasks, with a progress bar. For something with several steps.'));
    const actions = el('div', 'form-actions');
    actions.append(button('Cancel', 'btn', close));
    dialog.append(heading, intro, choices, actions);
    asCard.focus();
  }

  function drop(idea) {
    Homebase.confirm({
      title: 'Delete note',
      message: 'Delete “' + idea.title + '”? This can’t be undone.' +
        (idea.card_id ? ' Its task stays in Tasks.' : idea.epic_id ? ' Its project stays in Tasks.' : ''),
      confirmLabel: 'Delete',
      onConfirm: async function () {
        await Homebase.api.deleteIdea(idea.id);
        await play(noteFor(idea), 'is-crumpling');
        Homebase.toast('Note deleted.');
        await load();
      },
    });
  }

  // ------------------------------------------------------------------ edit dialog

  function field(label, input) {
    const wrap = el('div', 'form-field');
    const id = 'idea-' + label.toLowerCase().replace(/\W+/g, '-');
    input.id = id;
    const text = el('label', '', label);
    text.htmlFor = id;
    wrap.append(text, input);
    return wrap;
  }

  function select(options, value) {
    const s = document.createElement('select');
    for (const [key, label] of options) {
      const o = el('option', '', label);
      o.value = key;
      s.append(o);
    }
    s.value = value || '';
    return s;
  }

  function edit(idea) {
    const { dialog, close } = Homebase.openDialog({ labelledBy: 'idea-heading' });
    const heading = el('h2', '', 'Edit note');
    heading.id = 'idea-heading';
    const form = document.createElement('form');

    const title = document.createElement('input');
    title.value = idea.title;
    title.maxLength = 200;
    title.required = true;
    const notes = document.createElement('textarea');
    notes.rows = 5;
    notes.value = idea.notes || '';
    notes.placeholder = 'Links, rough plans, what you’d need…';
    const categories = (Homebase.state.categories || []).map(function (c) { return [c.name, c.name]; });
    const category = select([['', 'None']].concat(categories), idea.category);
    const size = select([['', 'Not sure']].concat(Object.entries(SIZES)), idea.size);
    const visibility = select([['private', 'Private: just me'], ['public', 'Shared: everyone, AIs included']],
      idea.private ? 'private' : 'public');

    const actions = el('div', 'form-actions');
    const save = el('button', 'btn btn-primary', 'Save');
    save.type = 'submit';
    // Saves what you changed here, then asks card or epic.
    const startIt = button('Start it', 'btn', async function () {
      if (!form.reportValidity()) return;
      startIt.disabled = save.disabled = true;
      try {
        const saved = await persist();
        close();
        start(saved);
        load();
      } catch (error) {
        Homebase.toast(error.message, 'error');
        startIt.disabled = save.disabled = false;
      }
    });
    actions.append(button('Cancel', 'btn', close), startIt, save);
    function persist() {
      return Homebase.api.updateIdea(idea.id, {
        title: title.value, notes: notes.value, category: category.value || null,
        size: size.value || null, private: visibility.value === 'private',
      });
    }
    form.append(field('Title', title), field('Details', notes), field('Category', category),
      field('Size', size), field('Who can see it', visibility), actions);
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      save.disabled = true;
      try {
        await persist();
        close({});
        await load();
      } catch (error) {
        Homebase.toast(error.message, 'error');
        save.disabled = false;
      }
    });
    dialog.append(heading, form);
    Homebase.focusField(dialog, title);
  }

  // ------------------------------------------------------------------ the canvas

  function phone() { return window.matchMedia(PHONE_MAX).matches; }

  // How far a tile can move sideways: the canvas width less a tile.
  function room(canvas) { return Math.max(canvas.clientWidth - TILE_W, 0); }

  // Placed tiles in reading order (top to bottom, then left to right), then
  // the unplaced ones. This is the DOM order: the phone list and Tab follow it.
  function readingOrder(list) {
    return list.slice().sort(function (a, b) {
      const placedA = a.pos_x !== null, placedB = b.pos_x !== null;
      if (placedA !== placedB) return placedA ? -1 : 1;
      if (!placedA) return 0;
      const bandA = Math.floor(a.pos_y / BAND), bandB = Math.floor(b.pos_y / BAND);
      return bandA - bandB || a.pos_x - b.pos_x || a.pos_y - b.pos_y;
    });
  }

  // Each note rests at its own slight angle, the same every time (from its id).
  function tilt(id) {
    let h = 0;
    for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) | 0;
    return ((Math.abs(h) % 50) - 25) / 10;   // -2.5 .. 2.4 degrees
  }

  function put(li, idea) {
    li.style.left = 'calc(' + idea.pos_x + ' * (100% - ' + TILE_W + 'px))';
    li.style.top = idea.pos_y + 'px';
    li.style.zIndex = String(idea.pos_z || 0);
  }

  function rect(li) {
    return { x: li.offsetLeft, y: li.offsetTop, w: li.offsetWidth, h: li.offsetHeight };
  }

  function overlaps(a, b) {
    return a.x < b.x + b.w + GAP && b.x < a.x + a.w + GAP && a.y < b.y + b.h + GAP && b.y < a.y + a.h + GAP;
  }

  // Give unplaced tiles the first free spot from the top-left, and save it.
  function placeNew(canvas, tiles) {
    const width = room(canvas);
    const taken = tiles.filter(function (t) { return t.idea.pos_x !== null; }).map(function (t) { return rect(t.li); });
    const columns = Math.max(1, Math.floor((canvas.clientWidth + GAP) / (TILE_W + GAP)));
    for (const t of tiles) {
      if (t.idea.pos_x !== null) continue;
      const h = t.li.offsetHeight;
      let spot = null;
      for (let y = 0; !spot; y += ROW) {
        for (let col = 0; col < columns && !spot; col++) {
          const candidate = { x: Math.min(col * (TILE_W + GAP), width), y: y, w: TILE_W, h: h };
          if (!taken.some(function (r) { return overlaps(candidate, r); })) spot = candidate;
        }
      }
      taken.push(spot);
      t.idea.pos_x = width ? spot.x / width : 0;
      t.idea.pos_y = spot.y;
      put(t.li, t.idea);
      save(t.idea, false);
    }
  }

  function fitHeight(canvas) {
    let bottom = 0;
    for (const li of canvas.children) bottom = Math.max(bottom, li.offsetTop + li.offsetHeight);
    // The board reaches the bottom of the window, so there's room to spread out.
    const toBottom = window.innerHeight - canvas.getBoundingClientRect().top - window.scrollY - 24;
    canvas.style.height = Math.max(bottom + 40, toBottom, 320) + 'px';
  }

  async function save(idea, onTop) {
    try {
      const saved = await Homebase.api.moveIdea(idea.id, idea.pos_x, idea.pos_y);
      idea.pos_z = saved.pos_z;
      if (onTop) render();
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
  }

  // Press, move at least DRAG_START px, and the tile follows the pointer;
  // a press that doesn't move stays a click.
  function draggable(li, idea, canvas) {
    li.addEventListener('pointerdown', function (down) {
      if (down.button !== 0 || phone() || down.target.closest('button, a')) return;
      const startX = down.clientX, startY = down.clientY;
      const left = li.offsetLeft, top = li.offsetTop;
      let dragging = false;
      let lastX = startX, swing = 0;

      function move(event) {
        const dx = event.clientX - startX, dy = event.clientY - startY;
        if (!dragging) {
          if (Math.abs(dx) < DRAG_START && Math.abs(dy) < DRAG_START) return;
          dragging = true;
          li.setPointerCapture(down.pointerId);
          li.classList.remove('is-landing');
          li.classList.add('is-dragging');
        }
        // The note swings the way it's pulled, like paper held by one corner.
        swing = Math.max(-12, Math.min(12, swing * 0.6 + (event.clientX - lastX) * 0.5));
        lastX = event.clientX;
        li.style.setProperty('--swing', swing.toFixed(1) + 'deg');
        const x = Math.min(Math.max(left + dx, 0), room(canvas));
        const y = Math.max(top + dy, 0);
        li.style.left = x + 'px';
        li.style.top = y + 'px';
        if (y + li.offsetHeight + 40 > canvas.offsetHeight) canvas.style.height = (y + li.offsetHeight + 40) + 'px';
      }
      function up() {
        li.removeEventListener('pointermove', move);
        li.removeEventListener('pointerup', up);
        li.removeEventListener('pointercancel', up);
        if (!dragging) return;
        li.classList.remove('is-dragging');
        li.style.removeProperty('--swing');
        landed = { id: idea.id, at: performance.now() };
        landing(li, 0);                               // pressed back down onto the board
        li.dataset.dragged = 'true';                  // swallow the click that follows
        setTimeout(function () { delete li.dataset.dragged; }, 0);
        const width = room(canvas);
        idea.pos_x = width ? Math.min(li.offsetLeft / width, 1) : 0;
        idea.pos_y = li.offsetTop;
        idea.pos_z = Number.MAX_SAFE_INTEGER;          // on top until the server says where
        put(li, idea);
        save(idea, true);
      }
      li.addEventListener('pointermove', move);
      li.addEventListener('pointerup', up);
      li.addEventListener('pointercancel', up);
    });
  }

  // A Someday note can be dragged up onto the board: a copy follows the pointer,
  // and letting go over the board brings the idea back right where it was dropped.
  function draggableToBoard(li, idea) {
    li.classList.add('can-lift');
    li.addEventListener('pointerdown', function (down) {
      if (down.button !== 0 || phone() || down.target.closest('button, a')) return;
      const canvas = $('ideas-open');
      const box = li.getBoundingClientRect();
      const offX = down.clientX - box.left, offY = down.clientY - box.top;
      let ghost = null;

      function over(event) {
        const r = canvas.getBoundingClientRect();
        return !canvas.hidden && event.clientX >= r.left && event.clientX <= r.right &&
          event.clientY >= r.top && event.clientY <= r.bottom;
      }
      function move(event) {
        if (!ghost) {
          if (Math.abs(event.clientX - down.clientX) < DRAG_START && Math.abs(event.clientY - down.clientY) < DRAG_START) return;
          li.setPointerCapture(down.pointerId);
          ghost = li.cloneNode(true);
          ghost.classList.add('idea-ghost');
          ghost.setAttribute('aria-hidden', 'true');
          document.body.append(ghost);
          li.classList.add('is-lifted');
        }
        ghost.style.left = (event.clientX - offX) + 'px';
        ghost.style.top = (event.clientY - offY) + 'px';
        canvas.classList.toggle('is-drop-target', over(event));
      }
      function up(event) {
        li.removeEventListener('pointermove', move);
        li.removeEventListener('pointerup', up);
        li.removeEventListener('pointercancel', up);
        if (!ghost) return;
        ghost.remove();
        li.classList.remove('is-lifted');
        canvas.classList.remove('is-drop-target');
        li.dataset.dragged = 'true';                  // swallow the click that follows
        setTimeout(function () { delete li.dataset.dragged; }, 0);
        if (event.type !== 'pointerup' || !over(event)) return;
        const r = canvas.getBoundingClientRect(), width = room(canvas);
        const x = Math.min(Math.max(event.clientX - offX - r.left, 0), width);
        const y = Math.max(event.clientY - offY - r.top, 0);
        landed = { id: idea.id, at: performance.now() };
        act(async function () {
          await Homebase.api.updateIdea(idea.id, { status: 'open' });
          await Homebase.api.moveIdea(idea.id, width ? x / width : 0, y);
        });
      }
      li.addEventListener('pointermove', move);
      li.addEventListener('pointerup', up);
      li.addEventListener('pointercancel', up);
    });
  }

  function landing(li, elapsed) {
    li.style.animationDelay = -elapsed + 'ms';
    li.classList.add('is-landing');
    li.addEventListener('animationend', function () { li.classList.remove('is-landing'); }, { once: true });
  }

  function renderCanvas(open, dropZone) {
    const canvas = $('ideas-open');
    const tiles = readingOrder(open).map(function (idea) {
      const li = tile(idea);
      li.style.setProperty('--tilt', tilt(idea.id) + 'deg');
      if (landed && landed.id === idea.id && performance.now() - landed.at < 500) landing(li, performance.now() - landed.at);
      if (idea.pos_x !== null) put(li, idea);
      draggable(li, idea, canvas);
      return { li: li, idea: idea };
    });
    canvas.replaceChildren.apply(canvas, tiles.map(function (t) { return t.li; }));
    canvas.hidden = !open.length && !dropZone;   // kept as a place to drag Someday notes to
    if (phone() || !canvas.clientWidth) { canvas.style.height = ''; return; }
    placeNew(canvas, tiles);
    fitHeight(canvas);
  }

  // ------------------------------------------------------------------ search and filter

  // The header search box and the Filters panel's category filter work here
  // too (owner and epic don't apply to ideas). Tiles that don't match vanish;
  // on the canvas the others stay exactly where they are.
  function query() {
    const input = $('card-search');
    return input ? input.value.trim().toLowerCase() : '';
  }

  function matches(idea, needle) {
    if (!Homebase.filters.matchesCategory(idea)) return false;
    if (!needle) return true;
    const text = [idea.title, idea.notes, idea.category, idea.creator_name, idea.creator_display,
      idea.added_by_name, SIZES[idea.size]].join(' ').toLowerCase();
    return text.indexOf(needle) >= 0;
  }

  function applyFilter() {
    if (!$('ideas-open')) return;
    const needle = query();
    const category = Homebase.filters.categoryName();
    const filtering = Boolean(needle || category);
    const byId = {};
    for (const idea of items) byId[idea.id] = idea;
    const shown = { open: 0, parked: 0, started: 0 };
    const total = { open: 0, parked: 0, started: 0 };
    for (const li of document.querySelectorAll('#view-ideas .idea-tile')) {
      const idea = byId[li.dataset.id];
      if (!idea) continue;
      const visible = matches(idea, needle);
      li.classList.toggle('is-filtered-out', !visible);
      li.setAttribute('aria-hidden', visible ? 'false' : 'true');
      li.tabIndex = visible ? 0 : -1;
      total[idea.status] += 1;
      if (visible) shown[idea.status] += 1;
    }
    function count(n, of) { return ' (' + (filtering ? n + ' of ' + of : of) + ')'; }
    $('ideas-parked-wrap').hidden = !shown.parked;
    $('ideas-parked-count').textContent = count(shown.parked, total.parked);
    $('ideas-started-wrap').hidden = !shown.started;
    $('ideas-started-count').textContent = count(shown.started, total.started);
    const empty = $('ideas-empty');
    if (filtering && total.open && !shown.open) {
      empty.textContent = 'No open notes match' + (needle ? ' “' + query() + '”' : '') +
        (category ? ' in “' + category + '”' : '') + '.';
      empty.hidden = false;
    } else {
      empty.hidden = total.open > 0;
      empty.textContent = items.length
        ? 'Nothing open right now. Notes you set aside are under Someday.'
        : 'No notes yet. Jot one down above: a title is enough.';
    }
  }

  // ------------------------------------------------------------------ the page

  function section(id, list) {
    const ul = $(id);
    ul.replaceChildren.apply(ul, list.map(tile));
  }

  function render() {
    if (!$('ideas-open')) return;
    const open = items.filter(function (i) { return i.status === 'open'; });
    const parked = items.filter(function (i) { return i.status === 'parked'; });
    const started = items.filter(function (i) { return i.status === 'started'; });
    renderCanvas(open, parked.some(mine));
    section('ideas-parked', parked);
    for (const li of $('ideas-parked').children) {
      const idea = parked.find(function (i) { return String(i.id) === li.dataset.id; });
      if (idea && mine(idea)) draggableToBoard(li, idea);
    }
    section('ideas-started', started);
    applyFilter();   // also fills the counts and the empty message
    for (const b of document.querySelectorAll('#ideas-scope button')) {
      b.setAttribute('aria-pressed', b.dataset.scope === scope ? 'true' : 'false');
    }
  }

  async function load() {
    const ticket = ++loading;
    try {
      const answer = await Homebase.api.getIdeas(scope);
      if (ticket !== loading) return;
      items = answer;
      render();
    } catch (error) {
      if (ticket === loading) Homebase.toast(error.message, 'error');
    }
  }

  function wire() {
    const form = $('ideas-add');
    if (!form || form.dataset.wired === 'true') return;
    form.dataset.wired = 'true';
    addWho = whoSwitch($('ideas-add-who'));
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const input = $('ideas-add-title');
      const text = input.value.trim();
      if (!text) return;
      try {
        await Homebase.api.createIdea({ title: text, private: addWho.isPrivate() });
        input.value = '';
        await load();
      } catch (error) {
        Homebase.toast(error.message, 'error');
      }
    });
    // Back from a phone-sized window (or a resize): the canvas needs its sizes again.
    let resized = null;
    window.addEventListener('resize', function () {
      clearTimeout(resized);
      resized = setTimeout(function () { if (!$('view-ideas').hidden) render(); }, 150);
    });
    for (const b of document.querySelectorAll('#ideas-scope button')) {
      b.addEventListener('click', function () {
        scope = b.dataset.scope;
        try { localStorage.setItem(SCOPE_KEY, scope); } catch (_e) { /* private mode */ }
        load();
      });
    }
  }

  // Who sees a new note: "Just me | Everyone" (the house's two-way switch, like Mine | All).
  // Given the group from the page, or makes one. Starts on Just me.
  function whoSwitch(group) {
    if (!group) {
      group = el('div', 'cal-modes ideas-who');
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', 'Who sees it');
      [['true', 'Just me'], ['false', 'Everyone']].forEach(function (choice) {
        const b = el('button', 'cal-mode', choice[1]);
        b.type = 'button';
        b.dataset.private = choice[0];
        group.append(b);
      });
    }
    const buttons = Array.from(group.querySelectorAll('button'));
    function pick(value) { for (const b of buttons) b.setAttribute('aria-pressed', String(b.dataset.private === value)); }
    for (const b of buttons) b.addEventListener('click', function () { pick(b.dataset.private); });
    pick('true');
    return { node: group, isPrivate: function () { return group.querySelector('[aria-pressed="true"]').dataset.private === 'true'; },
      reset: function () { pick('true'); } };
  }

  return { load: function () { wire(); return load(); }, applyFilter: applyFilter, whoSwitch: whoSwitch };
})();
