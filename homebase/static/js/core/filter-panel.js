/* Phone filter panel. On wide screens the owner, category and epic filters sit
   in the header row; on phones (see controls.css) they move into a panel that
   slides up from the bottom, opened by the "Filters" button, which counts the
   filters that are on. The same <select> elements are used either way, so the
   filtering itself (app.js) doesn't know the difference. */
window.Homebase = window.Homebase || {};

Homebase.filterPanel = (function () {
  const SELECTS = ['owner-filter', 'category-filter', 'epic-filter'];

  function $(id) { return document.getElementById(id); }
  function isOpen() { return $('filter-panel').classList.contains('is-open'); }

  function updateCount() {
    const on = SELECTS.filter(function (id) { return $(id) && $(id).value; }).length;
    const badge = $('filters-count');
    const button = $('filters-button');
    if (!badge || !button) return;
    badge.hidden = on === 0;
    badge.textContent = String(on);
    button.classList.toggle('is-active', on > 0);
    button.setAttribute('aria-label', on ? 'Filters, ' + on + ' on' : 'Filters');
    const clear = $('filters-clear');
    if (clear) clear.disabled = on === 0;
  }

  function open() {
    $('filter-panel').classList.add('is-open');
    $('filter-panel').setAttribute('role', 'dialog');   // only while it is one (a header row otherwise)
    $('filter-backdrop').hidden = false;
    $('filters-button').setAttribute('aria-expanded', 'true');
    document.body.classList.add('filter-panel-open');   // stop the page scrolling behind it
    $('filters-done').focus();
  }

  // restoreFocus false: something else (a dialog) is taking focus.
  function close(restoreFocus) {
    if (!isOpen()) return;
    $('filter-panel').classList.remove('is-open');
    $('filter-panel').removeAttribute('role');
    $('filter-backdrop').hidden = true;
    $('filters-button').setAttribute('aria-expanded', 'false');
    document.body.classList.remove('filter-panel-open');
    if (restoreFocus !== false) $('filters-button').focus();
  }

  function clearAll() {
    SELECTS.forEach(function (id) {
      const select = $(id);
      if (select && select.value) {
        select.value = '';
        select.dispatchEvent(new Event('change'));   // app.js re-filters every view
      }
    });
    updateCount();
  }

  function wire() {
    const button = $('filters-button');
    if (!button || button.dataset.wired === 'true') return;
    button.dataset.wired = 'true';
    button.addEventListener('click', function () { if (isOpen()) close(); else open(); });
    $('filters-done').addEventListener('click', function () { close(); });
    $('filter-backdrop').addEventListener('click', function () { close(); });
    $('filters-clear').addEventListener('click', clearAll);
    // Managing epics or categories opens a dialog: get the panel out of its way.
    ['epics-button', 'categories-button'].forEach(function (id) {
      if ($(id)) $(id).addEventListener('click', function () { close(false); });
    });
    SELECTS.forEach(function (id) { if ($(id)) $(id).addEventListener('change', updateCount); });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && isOpen()) close();
    });
    // Rotating a phone to a wide screen puts the filters back in the header.
    window.addEventListener('resize', function () {
      if (isOpen() && getComputedStyle($('filters-button')).display === 'none') close(false);
    });
    updateCount();
  }

  return { wire: wire, updateCount: updateCount, close: close };
})();
