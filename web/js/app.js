// Shell: one login page for everyone. After login you only see the screens for your own role.
const Roles = { student: Student, captain: Captain, admin: Admin };
const RoleLabel = { student: 'Student', captain: 'Captain', admin: 'Admin' };

const Login = {
  mode: 'login', hostels: [],
  async render() {
    const su = this.mode === 'signup';
    $('#app').innerHTML = `<div class="login stack-lg"><div class="hero"><div class="logo">CN</div><h1>Campus Nights</h1>
      <p class="mut">Late-night food from up to 3 kitchens, one rider loop to your hostel gate.</p></div>
      <div class="seg"><button data-act="l-mode" data-mode="login" class="${su ? '' : 'on'}">Log in</button><button data-act="l-mode" data-mode="signup" class="${su ? 'on' : ''}">New student</button></div>
      <form data-form="${su ? 'signup' : 'login'}" class="card stack" autocomplete="on">
        ${su ? '<div><label>Your name</label><input name="name" maxlength="60" autocomplete="name" required></div>' : ''}
        <div><label>${su ? 'Student ID / roll number' : 'Student ID or username'}</label><input name="username" maxlength="40" autocomplete="username" autocapitalize="none" spellcheck="false" required></div>
        ${su ? `<div><label>Hostel</label><input name="hostel" list="hl" maxlength="60" required placeholder="e.g. H1"><datalist id="hl">${this.hostels.map(h => `<option value="${esc(h)}">`).join('')}</datalist></div>` : ''}
        <div><label>Password${su ? ' (8+ characters)' : ''}</label><div class="pw"><input name="password" type="password" ${su ? 'minlength="8"' : ''} maxlength="72" autocomplete="${su ? 'new-password' : 'current-password'}" required>
          <button type="button" class="link" data-act="l-show">Show</button></div></div>
        <div id="lmsg"></div><button class="btn p block" style="min-height:50px;font-size:16px">${su ? 'Create account' : 'Log in'}</button>
        <p class="xs mut center">${su ? 'Already have an account? Use “Log in” above.' : 'Captains and admins log in here too. Use the account your admin gave you.'}</p></form></div>`;
    if (su && !this.hostels.length) api('GET', '/hostels').then(d => { this.hostels = d.hostels; const l = $('#hl'); if (l) l.innerHTML = d.hostels.map(h => `<option value="${esc(h)}">`).join(''); }).catch(() => {});
  },
  async submit(f, path, body) {
    const box = $('#lmsg'); box.innerHTML = '';
    await busy($('button.p', f), async () => {
      try { const d = await api('POST', path, body); Auth.set(d.token, d.user); App.render(); }
      catch (e) { box.innerHTML = errBox(e.message); }
    });
  }
};
Act['l-mode'] = el => { Login.mode = el.dataset.mode; Login.render(); };
Act['l-show'] = el => { const i = el.previousElementSibling; i.type = i.type === 'password' ? 'text' : 'password'; el.textContent = i.type === 'password' ? 'Show' : 'Hide'; };
Forms.login = f => Login.submit(f, '/auth/login', { username: f.elements.username.value.trim(), password: f.elements.password.value });
Forms.signup = f => Login.submit(f, '/auth/signup', { name: f.elements.name.value.trim(), username: f.elements.username.value.trim(), hostel: f.elements.hostel.value.trim(), password: f.elements.password.value });

const App = {
  current: null,
  render() {
    if (this.current) this.current.unmount();
    this.current = null;
    $('#toasts').innerHTML = '';                       // a toast from the previous account must not follow you into the next one
    const u = Auth.user;
    $('#mcpbtn').hidden = !u;
    if (McpLog.open && !u) McpLog.toggle();
    McpLog.calls = [];
    if (!u || !Roles[u.role]) { Auth.clear(); Login.mode = 'login'; return Login.render(); }
    $('#app').innerHTML = `<header class="top"><div class="brand"><span class="logo">CN</span><span>Campus Nights</span></div>
      <div class="who"><span class="nm">${esc(u.name)}</span><span class="badge br">${RoleLabel[u.role]}</span><button class="btn sm" data-act="logout">Log out</button></div></header>
      <main id="view" class="${u.role === 'admin' ? 'wide' : ''}"></main>`;
    this.current = Roles[u.role];
    this.current.mount($('#view'));
  }
};
Act.logout = async () => {
  try { await api('POST', '/auth/logout'); } catch {}
  Auth.clear(); App.render();
};

App.render();
if (Auth.token) api('GET', '/me').then(d => { if (d.user.role !== Auth.user?.role) { Auth.set(Auth.token, d.user); App.render(); } }).catch(() => {});

// keep labels + tab roles correct after every screen change (cheap and idempotent)
new MutationObserver(() => a11y()).observe($('#app'), { childList: true, subtree: true });
a11y();
