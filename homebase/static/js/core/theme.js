/* Theme picker. The saved theme is applied before first paint by the inline
   <head> script (no flash); this module opens the Themes dialog from the
   account menu, applies a pick at once, and persists it.
   Slate, Forest and Ember are dark palettes: data-theme="dark" plus data-palette. */
window.Homebase = window.Homebase || {};

Homebase.theme = (function () {
  const STORAGE_KEY = 'homebase.theme';
  const rootEl = document.documentElement;
  // Swatches: background, surface, border, primary/accent (mirrors base.css).
  const THEMES = [
    ['light', 'Workshop Light', ['#f1f0f7', '#ffffff', '#ded9eb', '#6352ad']],
    ['dark', 'Workshop', ['#171622', '#211f30', '#39344c', '#c2b0ff']],
    ['slate', 'Deep Ocean', ['#0F172A', '#1E293B', '#334155', '#60A5FA']],
    ['forest', 'Evergreen', ['#111C18', '#1B2B24', '#30463B', '#83C6A0']],
    ['ember', 'Ember', ['#191817', '#252321', '#403A34', '#F0B36A']],
    ['obsidian', 'Obsidian', ['#121214', '#1E1E22', '#34343A', '#EF5350']],
  ];

  function current() {
    return rootEl.getAttribute('data-palette') ||
      (rootEl.getAttribute('data-theme') === 'dark' ? 'dark' : 'light');
  }

  function store(theme) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch (_err) {
      /* Storage unavailable (private mode): theme still applies this session. */
    }
  }

  function apply(theme) {
    if (theme === 'light') rootEl.removeAttribute('data-theme');
    else rootEl.setAttribute('data-theme', 'dark');
    if (theme === 'light' || theme === 'dark') rootEl.removeAttribute('data-palette');
    else rootEl.setAttribute('data-palette', theme);

    document.querySelectorAll('[data-theme-choice]').forEach(function (card) {
      card.setAttribute('aria-pressed', String(card.dataset.themeChoice === theme));
    });
  }

  function openPicker() {
    const opened = Homebase.openDialog({
      label: 'Themes', wide: true, returnFocus: document.getElementById('user-menu-button'),
    });
    const heading = document.createElement('h2');
    heading.textContent = 'Themes';
    const grid = document.createElement('div');
    grid.className = 'theme-grid';
    THEMES.forEach(function (t) {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'theme-card';
      card.dataset.themeChoice = t[0];
      card.setAttribute('aria-pressed', String(t[0] === current()));
      const name = document.createElement('span');
      name.className = 'theme-card-name';
      name.textContent = t[1];
      const swatches = document.createElement('span');
      swatches.className = 'theme-swatches';
      swatches.setAttribute('aria-hidden', 'true');
      t[2].forEach(function (color) {
        const sw = document.createElement('span');
        sw.style.background = color;
        swatches.append(sw);
      });
      card.append(name, swatches);
      card.addEventListener('click', function () {
        apply(t[0]);
        store(t[0]);
      });
      grid.append(card);
    });
    opened.dialog.append(heading, grid);
    grid.querySelector('[aria-pressed="true"]').focus();
  }

  function wire() {
    const item = document.getElementById('menu-themes');
    if (!item || item.dataset.wired === 'true') return;
    item.dataset.wired = 'true';
    item.addEventListener('click', openPicker);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }

  return { apply: apply, current: current };
})();
