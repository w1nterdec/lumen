/* Lumen web shell — Phase 0 auth guard (the ONLY addition to the prototype).
 * The four prototype pages are visually unchanged. This script only:
 *  - redirects to login.html when no access token is stored, and
 *  - refreshes the token once when the API answers 401.
 * Business data still comes from the API in Phase 1+; the chat input in
 * index.html now calls the real SSE chat endpoint (see doSend there).
 */
(function () {
  var API = localStorage.getItem('lumen_api_base') ||
    ((location.hostname === 'localhost' || location.hostname === '127.0.0.1') ? 'http://localhost:8000' : '');
  window.LUMEN_API_BASE = API;

  if (!localStorage.getItem('lumen_access_token')) {
    if (!location.pathname.endsWith('login.html')) location.href = 'login.html';
    return;
  }

  var origFetch = window.fetch.bind(window);
  window.lumenFetch = function (url, opts) {
    opts = opts || {};
    opts.headers = Object.assign({}, opts.headers, {
      Authorization: 'Bearer ' + localStorage.getItem('lumen_access_token'),
    });
    return origFetch(API + url, opts).then(function (r) {
      if (r.status !== 401) return r;
      // One refresh attempt, then give up and go to login.
      return origFetch(API + '/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: localStorage.getItem('lumen_refresh_token') }),
      }).then(function (rr) {
        if (!rr.ok) { localStorage.clear(); location.href = 'login.html'; return r; }
        return rr.json().then(function (d) {
          localStorage.setItem('lumen_access_token', d.access_token);
          localStorage.setItem('lumen_refresh_token', d.refresh_token);
          opts.headers.Authorization = 'Bearer ' + d.access_token;
          return origFetch(API + url, opts);
        });
      });
    });
  };
})();
