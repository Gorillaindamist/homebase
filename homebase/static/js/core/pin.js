/* The pushpin on shared notes, for the Notes page and the dashboard. */
window.Homebase = window.Homebase || {};
// A pushpin, leaning, in the note's category color (--pin, see ideas.css): needle, base, neck, head,
// then shading and shine on top so one color makes the whole pin.
Homebase.PIN = '<svg viewBox="0 0 40 48">'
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
