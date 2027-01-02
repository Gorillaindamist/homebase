/* Open-Meteo's weather codes (WMO), for Home and the dashboard: Homebase.sky(code) → [code, icon, words]. */
window.Homebase = window.Homebase || {};
Homebase.sky = (function () {
  const SKIES = [[0, '☀️', 'Clear'], [1, '🌤️', 'Mostly clear'], [2, '⛅', 'Partly cloudy'], [3, '☁️', 'Cloudy'],
    [45, '🌫️', 'Fog'], [51, '🌦️', 'Drizzle'], [61, '🌧️', 'Rain'], [71, '🌨️', 'Snow'], [80, '🌦️', 'Showers'],
    [85, '🌨️', 'Snow showers'], [95, '⛈️', 'Thunderstorms']];
  return function (code) {
    let found = SKIES[0];
    for (const s of SKIES) if (code >= s[0]) found = s;
    return found;
  };
})();

// Beside the due date of an outdoor task due on a rainy day (features/outdoor.py), else nothing.
Homebase.rainFlag = function (card) {
  if (!card.rain) return '';
  const sky = Homebase.sky(card.rain.code);
  const wet = sky[0] >= 51;
  const flag = document.createElement('span');
  flag.className = 'rain-flag';
  flag.textContent = (wet ? sky[1] : '🌧️') + ' ' + (wet ? sky[2] : 'Rain') + ' ' + card.rain.chance + '%';
  flag.title = 'Outdoor task, and rain is likely that day';
  return flag;
};
