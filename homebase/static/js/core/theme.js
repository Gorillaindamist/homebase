/* Theme picker. The saved theme is applied before first paint by the inline
   <head> script (no flash); this module opens the Themes dialog from the
   account menu, applies a pick at once, and persists it.
   Slate, Forest and Ember are dark palettes: data-theme="dark" plus data-palette. */
window.Homebase = window.Homebase || {};

Homebase.theme = (function () {
  const STORAGE_KEY = 'homebase.theme';
  const INTENSITY_KEY = 'homebase.intensity';
  const rootEl = document.documentElement;
  // Swatches: background, surface, border, primary/accent, secondary (mirrors base.css).
  const THEMES = [
    ['light', 'Workshop Light', ['#f1f0f7', '#ffffff', '#ded9eb', '#6352ad', '#287d79']],
    ['dark', 'Workshop', ['#171622', '#211f30', '#39344c', '#c2b0ff', '#82c9bc']],
    ['slate', 'Deep Ocean', ['#0F172A', '#1E293B', '#334155', '#60A5FA', '#5ECFC1']],
    ['forest', 'Evergreen', ['#111C18', '#1B2B24', '#30463B', '#83C6A0', '#D6B58C']],
    ['ember', 'Ember', ['#191817', '#252321', '#403A34', '#F0B36A', '#83B8BD']],
    ['obsidian', 'Obsidian', ['#121214', '#1E1E22', '#34343A', '#EF5350', '#91ACCE']],
    // After Wessam Lauf's Frosted Glass for Home Assistant (glass.css).
    ['frost', 'Frosted Glass', ['#fef4f2', '#cdd5ff', '#ffd6cb', '#6a74d3', '#2c7f7a']],
    ['frost-dark', 'Frosted Glass Dark', ['#02060b', '#1c3352', '#2b2148', '#7aa2be', '#76d698']],
  ];
  const LIGHT = ['light', 'frost'];   // the rest are dark: data-theme="dark"

  // How strong the gradient on raised boxes is (the percentages are in base.css).
  const INTENSITIES = [
    ['minimal', 'Minimal', 'Flat, professional'],
    ['subtle', 'Subtle', 'Soft, understated'],
    ['balanced', 'Balanced', 'Colorful, comfortable'],
    ['vibrant', 'Vibrant', 'Expressive, bold'],
  ];

  function current() {
    return rootEl.getAttribute('data-palette') ||
      (rootEl.getAttribute('data-theme') === 'dark' ? 'dark' : 'light');
  }

  function store(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (_err) {
      /* Storage unavailable (private mode): the pick still applies this session. */
    }
  }

  function apply(theme) {
    if (LIGHT.indexOf(theme) !== -1) rootEl.removeAttribute('data-theme');
    else rootEl.setAttribute('data-theme', 'dark');
    if (theme === 'light' || theme === 'dark') rootEl.removeAttribute('data-palette');
    else rootEl.setAttribute('data-palette', theme);

    document.querySelectorAll('[data-theme-choice]').forEach(function (card) {
      card.setAttribute('aria-pressed', String(card.dataset.themeChoice === theme));
    });
  }

  function applyIntensity(intensity) {
    rootEl.setAttribute('data-intensity', intensity);
    document.querySelectorAll('[data-intensity-choice]').forEach(function (card) {
      card.setAttribute('aria-pressed', String(card.dataset.intensityChoice === intensity));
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
        store(STORAGE_KEY, t[0]);
      });
      grid.append(card);
    });
    const intensityHeading = document.createElement('h3');
    intensityHeading.textContent = 'Color intensity';
    const intensityGrid = document.createElement('div');
    intensityGrid.className = 'theme-grid is-intensity';
    const intensity = rootEl.getAttribute('data-intensity') || 'balanced';
    INTENSITIES.forEach(function (i) {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'theme-card';
      card.dataset.intensityChoice = i[0];
      card.setAttribute('aria-pressed', String(i[0] === intensity));
      const name = document.createElement('span');
      name.className = 'theme-card-name';
      name.textContent = i[1];
      const note = document.createElement('span');
      note.className = 'theme-card-note';
      note.textContent = i[2];
      card.append(name, note);
      card.addEventListener('click', function () {
        applyIntensity(i[0]);
        store(INTENSITY_KEY, i[0]);
      });
      intensityGrid.append(card);
    });
    opened.dialog.append(heading, grid, intensityHeading, intensityGrid);
    // A background photo is picked from a photo (Collections → Use as background); it's taken off here too.
    const prefs = Homebase.state && Homebase.state.preferences;
    if (prefs && prefs.background && Homebase.collections) {
      const photoHeading = document.createElement('h3');
      photoHeading.textContent = 'Background photo';
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn';
      remove.textContent = 'Remove the background photo';
      remove.addEventListener('click', async function () {
        try {
          await Homebase.collections.setBackground(null);
          photoHeading.remove();
          remove.remove();
        } catch (err) { Homebase.toast(err.message, 'error'); }
      });
      opened.dialog.append(photoHeading, remove);
    }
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

  return { apply: apply, applyIntensity: applyIntensity, current: current, THEMES: THEMES };
})();
