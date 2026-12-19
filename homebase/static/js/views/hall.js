/* Finished epics and achievements. When you move an epic's last card to Done,
   a trophy card celebrates it (celebrate). An epic is finished when it has
   cards and all are Done (finished_at in GET /api/epics). The Hall of
   Accomplishments (#hall, from the account menu and More) shows how many epics,
   cards and ideas you've completed (gold, silver, bronze), then your hidden achievements, all from
   GET /api/achievements; a toast announces each achievement as it's found. */
window.Homebase = window.Homebase || {};

Homebase.hall = (function () {
  const TROPHY = '<svg viewBox="0 0 96 104" aria-hidden="true" class="hall-trophy">' +
    '<path d="M48 4 88 26v52L48 100 8 78V26z" class="hall-shield"/>' +
    '<path d="M48 14 79 31v42L48 90 17 73V31z" class="hall-shield-inner"/>' +
    '<path d="M34 34h28v12a14 14 0 0 1-28 0zM34 38h-6a6 6 0 0 0 6 10M62 38h6a6 6 0 0 1-6 10M48 60v10M38 72h20" class="hall-cup"/>' +
    '</svg>';

  // The epic's progress, filling up to 100% around the trophy; then the confetti.
  const RING = '<svg viewBox="0 0 100 100" aria-hidden="true" class="hall-ring">' +
    '<circle cx="50" cy="50" r="47"/><circle cx="50" cy="50" r="47" pathLength="1" class="hall-ring-fill"/></svg>';

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function days(n) { return n + (n === 1 ? ' day' : ' days'); }

  function stats(epic) {
    const row = el('div', 'hall-stats');
    [[epic.done_count + '/' + epic.card_count, 'Tasks'], [days(epic.duration_days), 'Duration'], ['100%', 'Complete']]
      .forEach(function (pair) {
        const stat = el('div', 'hall-stat');
        stat.append(el('strong', '', pair[0]), el('span', '', pair[1]));
        row.append(stat);
      });
    return row;
  }

  // The trophy card. Confetti only without reduced motion (hall.css). Opening
  // a dialog closes the one open, so it waits for that one (a card being edited).
  function celebrate(epic) {
    const root = document.getElementById('modal-root');
    if (root.closeDialog) {
      const watch = new MutationObserver(function () {
        if (root.closeDialog) return;
        watch.disconnect();
        celebrate(epic);
      });
      watch.observe(root, { childList: true });
      return;
    }
    const { dialog, close } = Homebase.openDialog({ label: 'Project complete: ' + epic.title });
    dialog.classList.add('hall-celebrate');
    const badge = el('div', 'hall-badge');
    badge.innerHTML = TROPHY + RING;
    const confetti = el('div', 'hall-confetti');
    confetti.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < 18; i += 1) {
      const bit = el('i');
      bit.style.left = (8 + Math.random() * 84) + '%';
      bit.style.animationDelay = (0.9 + Math.random() * 0.6).toFixed(2) + 's';
      bit.style.transform = 'rotate(' + Math.round(Math.random() * 360) + 'deg)';
      confetti.append(bit);
    }
    badge.append(confetti);
    const victory = el('button', 'btn hall-victory', 'Victory secured');
    victory.type = 'button';
    victory.addEventListener('click', function () { close(); });
    const toHall = el('button', 'btn btn-small hall-to-hall', 'See the Hall of Accomplishments');
    toHall.type = 'button';
    toHall.addEventListener('click', function () { close(); location.hash = 'hall'; });
    dialog.append(badge, el('p', 'hall-eyebrow', 'Project complete'), el('h2', 'hall-title', epic.title),
      el('p', 'hall-tagline', 'Every task. Every milestone. Done.'), stats(epic), victory, toHall);
    victory.focus();
  }

  // After a refresh: an epic you just finished (it wasn't before, and you moved its last card).
  function check(before, after) {
    const me = Homebase.state.user && Homebase.state.user.id;
    const was = {};
    (before || []).forEach(function (epic) { was[epic.id] = !!epic.finished_at; });
    const done = (after || []).find(function (epic) {
      return epic.finished_at && was[epic.id] === false && epic.finished_by === me;
    });
    if (done) celebrate(done);
  }

  // ---- Hidden achievements (achievements.py): found ones in full, the rest "???" ----

  const MEDAL = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 2h8l-2 6h-4z"/><circle cx="12" cy="15" r="6"/><path d="m12 12 1 2 2 .3-1.5 1.4.4 2.1-1.9-1-1.9 1 .4-2.1L9 14.3l2-.3z"/></svg>';
  let checking = null;

  // Ask the server what's newly found (it records it) and announce it once.
  function checkAchievements() {
    if (checking) return checking;
    checking = Homebase.api.getAchievements().then(function (result) {
      if (!result.new.length) return;
      if (result.new.length === 1) {
        const one = result.achievements.find(function (a) { return a.key === result.new[0]; });
        Homebase.toast('Achievement unlocked: ' + one.name + ' · ' + one.description);
      } else {
        Homebase.toast(result.new.length + ' achievements unlocked. See them in the Hall of Accomplishments.');
      }
      if (location.hash.replace(/^#\/?/, '') === 'hall') renderAchievements(result);
    }, function () { /* nothing to announce; the Hall shows any error */ })
      .finally(function () { checking = null; });
    return checking;
  }

  // The medals' numbers roll up from 0 (straight to the number with reduced motion).
  const STILL = window.matchMedia('(prefers-reduced-motion: reduce)');
  function countUp(node, target) {
    if (STILL.matches || !target || node.textContent === String(target)) { node.textContent = target; return; }
    const start = performance.now();
    (function step(now) {
      const t = Math.min(1, (now - start) / 700);
      node.textContent = Math.round(target * (1 - Math.pow(1 - t, 3)));
      if (t < 1) requestAnimationFrame(step);
    })(start);
  }

  function renderAchievements(result) {
    document.querySelectorAll('.hall-emblem:empty').forEach(function (emblem) { emblem.innerHTML = TROPHY; });
    countUp(document.getElementById('hall-epics-count'), result.completed.epics);
    countUp(document.getElementById('hall-cards-count'), result.completed.cards);
    countUp(document.getElementById('hall-ideas-count'), result.completed.ideas);
    const list = document.getElementById('achievements-list');
    document.getElementById('achievements-count').textContent = result.found + ' of ' + result.total + ' found';
    list.innerHTML = '';
    result.achievements.forEach(function (a) {
      const item = el('div', 'hall-achievement' + (a.hidden ? ' is-hidden' : ''));
      const medal = el('span', 'hall-medal');
      medal.innerHTML = MEDAL;
      const words = el('div');
      if (a.hidden) {
        words.append(el('strong', '', '???'), el('span', '', 'Keep going to find this one.'));
      } else {
        const when = new Date(a.unlocked_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
        words.append(el('strong', '', a.name), el('span', '', a.description), el('small', '', 'Found ' + when));
      }
      item.append(medal, words);
      list.append(item);
    });
  }

  async function showAchievements() {
    try {
      renderAchievements(await Homebase.api.getAchievements());
    } catch (error) {
      document.getElementById('achievements-list').textContent = 'Could not load your achievements: ' + error.message;
    }
  }

  // The profile page around the Hall: your avatar and name, and Edit profile.
  function show() {
    const user = Homebase.state.user;
    if (user) {
      Homebase.renderAvatar(document.getElementById('profile-avatar'));
      document.getElementById('profile-name').textContent = Homebase.displayName(user) + ' · ' + user.username;
    }
    showAchievements();
  }

  function wire() {
    const item = document.getElementById('menu-hall');
    if (item && !item.dataset.wired) {
      item.dataset.wired = 'true';
      item.addEventListener('click', function () {
        if (location.hash.replace(/^#\/?/, '') === 'hall') show();
        else location.hash = 'hall';
      });
      document.getElementById('profile-edit').addEventListener('click', function () { Homebase.profile.open(); });
    }
  }

  return { celebrate: celebrate, check: check, checkAchievements: checkAchievements, show: show, wire: wire };
})();
