/* Small animations that show what just changed: a card that is new, moved, done
   or gone, a reminder that is done, and a change of page. Nothing moves with
   reduced motion.

   The board is redrawn after every change, whoever made it, so there is one place
   to look: before() notes where the cards are, after() compares. */
window.Homebase = window.Homebase || {};

Homebase.motion = (function () {
  const STILL = window.matchMedia('(prefers-reduced-motion: reduce)');
  const MOVE = { duration: 280, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' };
  const DONE_MS = 800;    // the whole effect (motion.css)
  const CHECK_MS = 400;   // until the check is drawn
  const SHADOW = '-40px'; // room around a card for its shadow

  // A check draws itself on `element`, which glows. `at`: something inside it to put the
  // check on, instead of the middle. Resolves once the check is drawn.
  function complete(element, at) {
    if (STILL.matches) return Promise.resolve();
    const mark = document.createElement('span');
    mark.className = 'done-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 12.5l4 4 8-9" pathLength="1"/></svg>';
    element.classList.add('is-completed');
    if (at) {
      mark.classList.add('is-small');
      mark.style.left = at.offsetLeft + at.offsetWidth / 2 + 'px';
      mark.style.top = at.offsetTop + at.offsetHeight / 2 + 'px';
    }
    element.append(mark);
    setTimeout(function () { mark.remove(); element.classList.remove('is-completed'); }, DONE_MS);
    return new Promise(function (resolve) { setTimeout(resolve, CHECK_MS); });
  }

  // ---- The board ----

  let known = null;         // card id -> its column at the last after(); null before the first
  let places = new Map();   // card id -> { card, box } for the visible cards, at the last before()

  function visible(board) {
    const found = new Map();
    board.querySelectorAll('.card').forEach(function (card) {
      const box = card.getBoundingClientRect();
      if (box.width) found.set(card.dataset.id, { card: card, box: box });
    });
    return found;
  }

  function onScreen(box) { return box.bottom > 0 && box.top < window.innerHeight; }

  // The old element folds up where it was, while the cards below move into its place.
  function leave(old) {
    const ghost = old.card;
    ghost.removeAttribute('data-id');
    ghost.inert = true;
    ghost.classList.add('card-leaving');
    ['left', 'top', 'width', 'height'].forEach(function (side) { ghost.style[side] = old.box[side] + 'px'; });
    document.body.append(ghost);
    ghost.animate([
      { opacity: 1, clipPath: 'inset(' + SHADOW + ')' },
      { opacity: 0, clipPath: 'inset(' + SHADOW + ' ' + SHADOW + ' 100% ' + SHADOW + ')' },
    ], { duration: MOVE.duration, easing: MOVE.easing, fill: 'forwards' }).finished
      .finally(function () { ghost.remove(); });
  }

  function before(board) { places = visible(board); }

  // Once the board is drawn and filtered. `done` is the last column's status.
  function after(board, done) {
    const was = known;
    const old = places;
    places = new Map();   // don't keep the old elements
    known = new Map();
    board.querySelectorAll('.card').forEach(function (card) {
      known.set(card.dataset.id, card.closest('.card-list').dataset.status);
    });
    if (!was || STILL.matches || !board.clientWidth) return;   // the first time, or another view is showing
    visible(board).forEach(function (now, id) {
      const from = old.get(id);
      if (!was.has(id)) {
        now.card.animate([{ opacity: 0, transform: 'translateY(16px)' }, { opacity: 1, transform: 'none' }], MOVE);
      } else if (from && (onScreen(from.box) || onScreen(now.box))) {
        const x = from.box.left - now.box.left;
        const y = from.box.top - now.box.top;
        // More than the 2px a card under the pointer is raised.
        if (Math.abs(x) + Math.abs(y) > 3) {
          const front = x ? 1 : 0;   // changing column: over the cards it passes
          now.card.animate([{ transform: 'translate(' + x + 'px, ' + y + 'px)', zIndex: front },
            { transform: 'none', zIndex: front }], MOVE);
        }
      }
      if (was.has(id) && was.get(id) !== done && known.get(id) === done) complete(now.card);
    });
    old.forEach(function (from, id) { if (!known.has(id) && onScreen(from.box)) leave(from); });
  }

  // ---- Changing page ----

  const PAGE = { duration: 250, easing: MOVE.easing };
  const BACK = 'scale(0.96)';
  let unfade = null;   // ends the fade of the page left last

  // The middle of the window, seen from a page at `top`: a long page shrinks around what you see.
  function middle(top) { return '50% ' + (window.innerHeight / 2 - top) + 'px'; }

  // The old page sinks back and fades while the new one comes forward, and the sidebar's
  // highlight glides to the new tab. Returns what to run once the page is switched.
  function page(from, to) {
    if (unfade) unfade();
    if (!known || STILL.matches || !from || from === to) return function () {};   // not while the app opens
    const box = from.getBoundingClientRect();
    const oldTab = document.querySelector('.sidebar .tab.is-active');
    return function () {
      // Already [hidden] to the rest of the app; the class keeps it in sight (motion.css).
      ['left', 'top', 'width', 'height'].forEach(function (side) { from.style[side] = box[side] + 'px'; });
      from.classList.add('page-leaving');
      from.inert = true;
      const fade = from.animate([
        { opacity: 1, transform: 'none', transformOrigin: middle(box.top) },
        { opacity: 0, transform: BACK, transformOrigin: middle(box.top) },
      ], { duration: PAGE.duration * 0.6, fill: 'forwards' });
      unfade = function () {
        unfade = null;
        fade.cancel();
        from.classList.remove('page-leaving');
        from.inert = false;
        ['left', 'top', 'width', 'height'].forEach(function (side) { from.style[side] = ''; });
      };
      fade.onfinish = unfade;
      arrived = { view: to, at: null };
      cascade(to);
      const origin = middle(to.getBoundingClientRect().top);
      to.animate([
        { opacity: 0, transform: BACK, transformOrigin: origin },
        { opacity: 1, transform: 'none', transformOrigin: origin },
      ], PAGE);

      const tab = document.querySelector('.sidebar .tab.is-active');
      if (!tab) return;   // Attic, Hall and Settings have none
      tab.animate(oldTab
        ? [{ transform: 'translateY(' + (oldTab.offsetTop - tab.offsetTop) + 'px)' }, { transform: 'none' }]
        : [{ opacity: 0 }, { opacity: 1 }], Object.assign({ pseudoElement: '::before' }, PAGE));
    };
  }

  // ---- Home and Systems: the boxes rise into place one after another ----

  const RISE = { duration: 250, easing: MOVE.easing, fill: 'backwards' };
  const BOXES = '.home-tile, .home-section, .sys-window';
  const STEP = 25;        // between two boxes
  const SPREAD = 200;     // between the first and the last, however many there are
  let arrived = null;     // the page opened last, and when its boxes began to rise

  // Both pages draw again when fresh data arrives, often while the boxes still rise, so
  // they call this after drawing: the new boxes carry on where the old ones were.
  function cascade(view) {
    if (!arrived || arrived.view !== view) return;
    const now = performance.now();
    if (arrived.at !== null && now - arrived.at > SPREAD + RISE.duration) return;
    const boxes = Array.from(view.querySelectorAll(BOXES), function (box) {
      box.getAnimations().forEach(function (a) { if (a.id === 'rise') a.cancel(); });   // left and back within a moment
      const at = box.getBoundingClientRect();
      return { box: box, top: at.top, left: at.left, seen: at.width > 0 && onScreen(at) };
    }).filter(function (b) { return b.seen; })
      .sort(function (a, b) { return a.top - b.top || a.left - b.left; });
    if (!boxes.length) return;   // still loading
    if (arrived.at === null) arrived.at = now;
    const step = Math.min(STEP, SPREAD / boxes.length);
    boxes.forEach(function (b, i) {
      b.box.animate([{ opacity: 0, transform: 'translateY(16px)' }, { opacity: 1, transform: 'none' }],
        Object.assign({ delay: i * step, id: 'rise' }, RISE)).currentTime = now - arrived.at;
    });
  }

  return { complete: complete, before: before, after: after, page: page, cascade: cascade };
})();
