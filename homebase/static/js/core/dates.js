/* Local calendar dates as YYYY-MM-DD keys: arithmetic and friendly labels.
   Also works under Node for quick checks. */
(function (root) {
  function pad(v) { return String(v).padStart(2, '0'); }
  function key(date) { return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()); }
  function fromKey(k) { const [y, m, d] = k.split('-').map(Number); return new Date(y, m - 1, d); }
  function today() { return key(new Date()); }

  function addDays(k, days) {
    const date = fromKey(k);
    date.setDate(date.getDate() + days);
    return key(date);
  }

  // Same day of month, or the month's last day if it is shorter.
  function addMonths(k, months) {
    const [y, m, d] = k.split('-').map(Number);
    const first = new Date(y, m - 1 + months, 1);
    const last = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
    return key(new Date(first.getFullYear(), first.getMonth(), Math.min(d, last)));
  }

  /* "Today", "Tomorrow", "Yesterday", or "Fri, Dec 11" (with the year if it isn't this one). */
  function label(k, base) {
    base = base || today();
    if (k === base) return 'Today';
    if (k === addDays(base, 1)) return 'Tomorrow';
    if (k === addDays(base, -1)) return 'Yesterday';
    const opts = { weekday: 'short', month: 'short', day: 'numeric' };
    if (k.slice(0, 4) !== base.slice(0, 4)) opts.year = 'numeric';
    return fromKey(k).toLocaleDateString(undefined, opts);
  }

  const api = { today: today, addDays: addDays, addMonths: addMonths, label: label };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else { root.Homebase = root.Homebase || {}; root.Homebase.dates = api; }
})(typeof window !== 'undefined' ? window : globalThis);
