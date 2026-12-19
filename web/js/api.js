// API layer: Bearer token from the login, friendly errors, auto-logout on expired session.
const Auth = {
  get token() { return localStorage.getItem('cn_token') || ''; },
  get user() { try { return JSON.parse(localStorage.getItem('cn_user')); } catch { return null; } },
  set(token, user) { localStorage.setItem('cn_token', token); localStorage.setItem('cn_user', JSON.stringify(user)); },
  clear() { localStorage.removeItem('cn_token'); localStorage.removeItem('cn_user'); }
};

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (Auth.token) opts.headers.Authorization = 'Bearer ' + Auth.token;
  if (method === 'POST') { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body || {}); }
  let res, data;
  try {
    res = await fetch(path, opts);
    data = await res.json().catch(() => ({}));
  } catch {
    throw { status: 0, code: 'network', message: "Can't reach the server. Check your connection and try again." };
  }
  if (!res.ok) {
    const er = data.error || {};
    if (res.status === 401 && Auth.token && !path.startsWith('/auth/')) {
      Auth.clear(); App.render(); toast('Your session expired. Please log in again.', 'warn');
    }
    throw { status: res.status, code: er.code || 'error', message: er.message || 'Something went wrong. Please try again.' };
  }
  data._status = res.status;
  if (method === 'POST' && typeof McpLog !== 'undefined') McpLog.bump();
  return data;
}
