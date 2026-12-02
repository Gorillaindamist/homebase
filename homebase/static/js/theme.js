/* Theme (light/dark) toggle. The active theme is applied before first paint
   by the inline <head> script (no flash); this module wires the top-right
   button, keeps its icon/aria state in sync, and persists the choice. */
window.Homebase = window.Homebase || {};

Homebase.theme = (function () {
  const STORAGE_KEY = 'homebase.theme';
  const LEGACY_KEY = 'kanban.theme';   // before the rename; read by the inline <head> script

  const ICONS = {
    // Shown in light mode (click switches to dark).
    moon: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    // Shown in dark mode (click switches to light).
    sun: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>',
  };

  const rootEl = document.documentElement;

  function current() {
    return rootEl.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  }

  function store(theme) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
      localStorage.removeItem(LEGACY_KEY);
    } catch (_err) {
      /* Storage unavailable (private mode): theme still applies this session. */
    }
  }

  function apply(theme) {
    if (theme === 'dark') rootEl.setAttribute('data-theme', 'dark');
    else rootEl.removeAttribute('data-theme');

    const button = document.getElementById('theme-toggle');
    if (!button) return;
    const dark = theme === 'dark';
    button.innerHTML = dark ? ICONS.sun : ICONS.moon;
    button.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
    button.setAttribute('aria-pressed', String(dark));
  }

  function wire() {
    const button = document.getElementById('theme-toggle');
    if (!button || button.dataset.wired === 'true') return;
    button.dataset.wired = 'true';
    button.addEventListener('click', function () {
      const next = current() === 'dark' ? 'light' : 'dark';
      apply(next);
      store(next);
    });
    apply(current()); // sync icon/aria to the pre-paint state
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }

  return { apply: apply, current: current };
})();