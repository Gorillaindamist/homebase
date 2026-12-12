/* Local calendar dates as YYYY-MM-DD keys: arithmetic, friendly labels, and
   parsing what people type for a reminder ("tomorrow", "fri", "in 2 weeks",
   "dec 20", "12/20", "2026-12-20"). Also works under Node for quick checks. */
(function (root) {
  // Accepted spellings: full names and the usual abbreviations.
  const WEEKDAYS = {};
  ['sunday sun', 'monday mon', 'tuesday tue tues', 'wednesday wed', 'thursday thu thur thurs',
    'friday fri', 'saturday sat'].forEach(function (names, i) {
    names.split(' ').forEach(function (name) { WEEKDAYS[name] = i; });
  });
  const MONTH_WORDS = {};
  ['january jan', 'february feb', 'march mar', 'april apr', 'may', 'june jun', 'july jul',
    'august aug', 'september sep sept', 'october oct', 'november nov', 'december dec'].forEach(function (names, i) {
    names.split(' ').forEach(function (name) { MONTH_WORDS[name] = i + 1; });
  });
  const UNITS = { d: 'day', day: 'day', days: 'day', w: 'week', wk: 'week', wks: 'week', week: 'week', weeks: 'week',
    m: 'month', mo: 'month', mos: 'month', month: 'month', months: 'month',
    y: 'year', yr: 'year', yrs: 'year', year: 'year', years: 'year' };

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

  function add(k, n, unit) {
    if (unit === 'day') return addDays(k, n);
    if (unit === 'week') return addDays(k, 7 * n);
    if (unit === 'month') return addMonths(k, n);
    return addMonths(k, 12 * n);
  }

  function valid(y, m, d) {
    const date = new Date(y, m - 1, d);
    return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d;
  }

  // Month and day without a year: this year, or next year once it has passed.
  function upcoming(base, m, d) {
    let y = Number(base.slice(0, 4));
    if (!valid(2000, m, d)) return null;   // 2000 was a leap year, so Feb 29 passes
    let k = y + '-' + pad(m) + '-' + pad(d);
    if (!valid(y, m, d) || k < base) {
      y += 1;
      while (!valid(y, m, d)) y += 1;   // Feb 29
      k = y + '-' + pad(m) + '-' + pad(d);
    }
    return k;
  }

  function monthIndex(word) { return MONTH_WORDS[word] || 0; }

  /* The date a phrase means, or null. `base` (YYYY-MM-DD) is "today". */
  function parse(text, base) {
    base = base || today();
    const s = String(text || '').trim().toLowerCase().replace(/[.,]/g, ' ').replace(/\s+/g, ' ');
    if (!s) return null;
    let m;
    if ((m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/))) {
      return valid(+m[1], +m[2], +m[3]) ? m[1] + '-' + pad(m[2]) + '-' + pad(m[3]) : null;
    }
    if (s === 'today' || s === 'tod' || s === 'now') return base;
    if (s === 'tomorrow' || s === 'tmr' || s === 'tmrw' || s === 'tom') return addDays(base, 1);
    if ((m = s.match(/^next (week|month|year)$/))) return add(base, 1, m[1]);
    // "in 3 days", "in a week", "2w", "3 months"
    if ((m = s.match(/^(?:in )?(\d+|a|an|one) ?([a-z]+)$/)) && UNITS[m[2]]) {
      const n = /^\d+$/.test(m[1]) ? Number(m[1]) : 1;
      return n > 0 && n <= 3660 ? add(base, n, UNITS[m[2]]) : null;
    }
    // "fri", "friday", "next fri": the next one, never today
    if ((m = s.match(/^(?:next |this |on )?([a-z]+)$/)) && WEEKDAYS[m[1]] !== undefined) {
      return addDays(base, (WEEKDAYS[m[1]] - fromKey(base).getDay() + 7) % 7 || 7);
    }
    // "12/20", "12/20/2027", "12/20/27" (month first)
    if ((m = s.match(/^(\d{1,2})\/(\d{1,2})(?:\/(\d{2}|\d{4}))?$/))) {
      if (!m[3]) return upcoming(base, +m[1], +m[2]);
      const y = m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3]);
      return valid(y, +m[1], +m[2]) ? y + '-' + pad(m[1]) + '-' + pad(m[2]) : null;
    }
    // "dec 20", "december 20 2027", "20 dec"
    if ((m = s.match(/^([a-z]+) (\d{1,2})(?: (\d{4}))?$/)) || (m = s.match(/^(\d{1,2}) ([a-z]+)(?: (\d{4}))?$/))) {
      const monthWord = /^\d/.test(m[1]) ? m[2] : m[1];
      const dayNum = Number(/^\d/.test(m[1]) ? m[1] : m[2]);
      const month = monthIndex(monthWord);
      if (!month) return null;
      if (!m[3]) return upcoming(base, month, dayNum);
      return valid(+m[3], month, dayNum) ? m[3] + '-' + pad(month) + '-' + pad(dayNum) : null;
    }
    return null;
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

  const api = { key: key, today: today, addDays: addDays, addMonths: addMonths, parse: parse, label: label };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else { root.Homebase = root.Homebase || {}; root.Homebase.dates = api; }
})(typeof window !== 'undefined' ? window : globalThis);
