(async function () {
  // Where to go after signing in: a local path from ?next= (see app.safe_next), else the board.
  function nextPath() {
    const target = new URLSearchParams(location.search).get('next') || '/';
    if (target.charAt(0) !== '/' || target.charAt(1) === '/' || target.indexOf('\\') !== -1
        || /[\u0000-\u001f]/.test(target) || target.length > 300) return '/';
    return target;
  }
  const form = document.getElementById('login-form');
  const error = document.getElementById('login-error');
  try {
    const data = await Homebase.api.request('GET', '/api/auth/csrf');
    Homebase.csrfToken = data.csrf_token;
  } catch (_error) {
    error.textContent = 'Unable to connect. Reload the page to try again.';
    form.querySelector('button').disabled = true;
    return;
  }
  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      await Homebase.api.request('POST', '/api/auth/login', {
        username: document.getElementById('username').value,
        password: document.getElementById('password').value,
      });
      window.location.assign(nextPath());
    } catch (err) {
      error.textContent = err.message;
      button.disabled = false;
    }
  });
})();