(async function () {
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
      window.location.assign('/');
    } catch (err) {
      error.textContent = err.message;
      button.disabled = false;
    }
  });
})();