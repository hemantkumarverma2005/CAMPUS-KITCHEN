// Wave Captain: choose a slot, type the student's pickup code, see who is still waiting. No IDs to remember.
const Captain = {
  waves: [], wid: null, data: null, tab: 'handover', q: '', last: '', trips: null, poller: null, active: false,

  mount(root) {
    this.active = true; this.data = null; this.last = '';
    root.innerHTML = '<div id="cv"><div class="empty">Loading…</div></div>';
    this.loadWaves();
  },
  unmount() { this.active = false; clearInterval(this.poller); },

  async loadWaves() {
    try {
      this.waves = (await api('GET', '/waves')).waves;
    } catch (e) { return $('#cv').innerHTML = errBox(e.message) + '<button class="btn block" style="margin-top:10px" data-act="c-reload">Try again</button>'; }
    if (!this.active) return;
    if (!this.waves.length) return $('#cv').innerHTML = '<div class="empty"><b>No delivery slots yet</b>Ask the admin to create one.</div>';
    const saved = +sessionStorage.getItem('cn_wave');
    this.wid = (this.waves.find(w => w.id === saved) || this.waves.find(w => w.status === 'locked' && w.handed_out < w.orders)
      || this.waves.find(w => w.status === 'locked') || this.waves[0]).id;
    $('#cv').innerHTML = `<div class="stack-lg"><div><h1>Gate handover</h1>
      <p class="mut">Pick the slot you're handing out, then enter each student's pickup code.</p></div>
      <div><label>Delivery slot</label><select data-input="c-wave">${this.waves.map(w => `<option value="${w.id}" ${w.id === this.wid ? 'selected' : ''}>${esc(w.hostel)} · ${fmtDay(w.drop_at)} ${fmtTime(w.drop_at)} · ${w.status === 'open' ? 'still open' : w.status === 'cancelled' ? 'cancelled' : 'ready'} (${plural(w.orders, 'order')})${w.kind === 'birthday' ? ' 🎂' : ''}</option>`).join('')}</select></div>
      <div id="cbody"></div></div>`;
    this.loadWave();
    clearInterval(this.poller); this.poller = setInterval(() => this.loadWave(true), 20000);
  },
  async loadWave(quiet) {
    try {
      this.data = await api('GET', `/waves/${this.wid}/orders`);
      if (!this.active) return;
      quiet ? this.refreshParts() : this.renderBody();
    } catch (e) { if (!quiet) $('#cbody').innerHTML = errBox(e.message); }
  },
  progress() {
    const d = this.data, t = d.orders.length, h = d.handed_out;
    return `<div class="card"><div class="row between sm" style="margin-bottom:6px"><b>${h} of ${t} handed over</b><span class="mut">${t - h} waiting</span></div>
      <div class="bar"><i style="width:${t ? Math.round(h / t * 100) : 0}%"></i></div></div>`;
  },
  refreshParts() {
    const p = $('#cprog'); if (p) p.innerHTML = this.progress();
    const t = $('#ctab-orders'); if (t) t.textContent = `Orders (${this.data.orders.length - this.data.handed_out})`;   // the tab count follows each handover
    if (this.tab === 'orders') this.renderList();
  },
  renderBody() {
    const d = this.data, open = d.wave.status !== 'locked', pend = d.orders.length - d.handed_out;
    $('#cbody').innerHTML = `<div class="stack-lg">
      ${d.wave.status === 'cancelled' ? '<div class="note">This slot was cancelled: it did not reach the minimum number of orders. Nobody is charged and no rider goes.</div>' : ''}
      ${d.wave.status === 'open' ? `<div class="note">⏳ This slot is still taking orders (closes in ${cd(d.wave.cutoff)}). Handover starts once it locks.</div>` : ''}
      <div id="cprog">${this.progress()}</div>
      <div class="seg">${[['handover', 'Handover'], ['orders', `Orders (${pend})`], ['run', 'Pickup run']].map(([k, l]) => `<button ${k === 'orders' ? 'id="ctab-orders"' : ''} class="${this.tab === k ? 'on' : ''}" data-act="c-tab" data-tab="${k}">${l}</button>`).join('')}</div>
      <div id="ctab"></div></div>`;
    this.renderTab();
  },
  renderTab() {
    const box = $('#ctab'), open = this.data.wave.status !== 'locked';
    if (this.tab === 'handover') {
      box.innerHTML = `<form data-form="c-handover" class="card stack"><div><label>Student's pickup code</label>
        <input id="hCode" class="big-code" data-input="c-code" maxlength="6" placeholder="A1B2C3" autocomplete="off" autocapitalize="characters" spellcheck="false" ${open ? 'disabled' : ''}></div>
        <label class="row" style="font-weight:500"><input type="checkbox" id="hLate" style="width:auto;min-height:0" ${open ? 'disabled' : ''}> Food arrived late or cold: give the student a ${inr(2000)} credit</label>
        <button class="btn go block" style="min-height:52px;font-size:16px" ${open ? 'disabled' : ''}>Hand over</button>
        <p class="xs mut center">It submits by itself after 6 characters. Wrong code? Don't hand anything over.</p></form>
        <div id="hres" style="margin-top:14px">${this.last}</div>`;
      if (!open) $('#hCode').focus();
    } else if (this.tab === 'orders') {
      box.innerHTML = `<div class="card stack"><input data-input="c-search" placeholder="Search name or student ID" value="${esc(this.q)}"><div id="olist" class="olist"></div></div>`;
      this.renderList();
    } else this.renderRun();
  },
  renderList() {
    const q = this.q.toLowerCase(), box = $('#olist'); if (!box) return;
    const os = this.data.orders.filter(o => !q || o.name.toLowerCase().includes(q) || o.student_id.includes(q))
      .sort((a, b) => (a.status === 'handed_out') - (b.status === 'handed_out') || a.order_id - b.order_id);
    box.innerHTML = os.length ? os.map(o => `<div class="o"><div class="grow"><div class="b">${esc(o.name)}</div>
      <div class="xs mut">${esc(o.student_id)} · ${plural(o.items, 'item')} · ${plural(o.kitchens, 'kitchen')}${o.birthday_for ? ' · 🎂 ' + esc(o.birthday_for) : ''}</div></div>
      <span class="badge ${o.status === 'handed_out' ? 'go' : 'am'}">${o.status === 'handed_out' ? 'HANDED OVER' : 'WAITING'}</span></div>`).join('')
      : `<div class="empty">${this.data.orders.length ? 'No match.' : 'No orders in this slot.'}</div>`;
  },
  async renderRun() {
    const box = $('#ctab'); box.innerHTML = '<div class="empty">Loading…</div>';
    try {
      const d = await api('GET', `/waves/${this.wid}/trips`);
      if (this.tab !== 'run') return;
      box.innerHTML = d.trips.length ? d.trips.map(t => `<div class="stack">
        <div class="card"><div class="row between"><b>One rider loop</b><span class="badge am">${plural(t.rider_count, 'rider')}</span></div>
          <div class="sm" style="margin:6px 0">${t.route.map(esc).join(' → ')} → Hostel gate</div>
          <div class="sm"><b>${fmtKm(t.km.bundled)}</b> bundled vs <b>${fmtKm(t.km.status_quo)}</b> if each of ${plural(t.orders, 'order')} went alone: <b>${t.km.saved_pct}% less riding</b>.
          Rider cost ${inr(t.rider_cost_paise)} vs ${inr(t.status_quo_rider_cost_paise)}.</div>
          <div class="xs mut" style="margin-top:4px">Distances and costs are PLACEHOLDER assumptions.</div></div>
        <div class="card"><b>Prep-time sync</b><div class="sm mut" style="margin:4px 0 6px">Start each kitchen at its time below so every bag is ready at <b>${fmtTime(t.ready_at)}</b>.</div>
        ${t.stops.map((s, i) => `<div class="row between sm" style="padding:8px 0;border-top:1px solid var(--line)"><span><span class="mono mut">${i + 1}.</span> ${esc(s.name)} <span class="mut">· ${esc(s.market)}</span><br>
          <span class="xs mut">${plural(s.item_count, 'item')} · ${s.prep_minutes} min prep${s.guarantee_topup_paise ? ' · volume top-up ' + inr(s.guarantee_topup_paise) : ''}</span></span>
          <span class="badge ${s.fire_at <= Date.now() / 1000 ? 'go' : 'am'}">Start ${fmtTime(s.fire_at)}</span></div>`).join('')}</div></div>`).join('')
        : `<div class="empty"><b>No pickup run</b>${this.data.wave.status === 'cancelled' ? 'This slot was cancelled, so no rider goes.' : 'It appears once the slot is locked and has orders.'}</div>`;
    } catch (e) { box.innerHTML = errBox(e.message); }
  },
  async handover(form) {
    const inp = $('#hCode'), code = inp.value.trim().toLowerCase(), btn = $('button', form);
    if (code.length !== 6) { this.last = errBox('The pickup code has 6 characters.'); return $('#hres').innerHTML = this.last; }
    await busy(btn, async () => {
      try {
        const d = await api('POST', `/waves/${this.wid}/handover`, { code, late: !!$('#hLate')?.checked });
        this.last = `<div class="result ${d.already ? '' : 'good'}" ${d.already ? 'style="background:#d977061f;border:2px solid var(--amber)"' : ''}>
          <div class="big">${d.already ? 'Already handed over earlier' : '✓ Handed over'}</div>
          <div style="margin-top:4px"><b>${esc(d.name)}</b> <span class="mut">(${esc(d.student_id)})</span></div>
          ${d.birthday ? `<div class="sm" style="margin-top:8px">🎂 Birthday Drop for <b>${esc(d.birthday.celebrant)}</b>: hand over the cake and candles too.</div>` : ''}
          ${d.credit_paise ? `<div class="sm" style="margin-top:6px;color:var(--go)">Quality credit ${inr(d.credit_paise)} applied</div>` : ''}
          <div class="sm mut" style="margin-top:6px">${d.handed_out} of ${d.total} done</div></div>`;
        toast(d.already ? 'This order was already handed over.' : `Handed over to ${d.name}`, d.already ? 'warn' : 'ok');
      } catch (e) {
        this.last = `<div class="result bad"><div class="big" style="color:var(--brick)">✗ ${esc(e.code === 'bad_code' ? 'Wrong code' : 'Cannot hand over')}</div><div class="sm" style="margin-top:4px">${esc(e.message)}</div></div>`;
        toast(e.message, 'err');
      }
      await this.loadWave(true);
      if (this.tab === 'handover' && $('#hres')) { $('#hres').innerHTML = this.last; inp.value = ''; inp.focus(); const lt = $('#hLate'); if (lt) lt.checked = false; }
    });
  }
};
Act['c-reload'] = () => Captain.loadWaves();
Act['c-tab'] = el => { Captain.tab = el.dataset.tab; $$('.seg button').forEach(b => b.classList.toggle('on', b.dataset.tab === Captain.tab)); Captain.renderTab(); };
Inputs['c-wave'] = el => { Captain.wid = +el.value; sessionStorage.setItem('cn_wave', el.value); Captain.last = ''; Captain.loadWave(); };
Inputs['c-search'] = el => { Captain.q = el.value; Captain.renderList(); };
Inputs['c-code'] = el => {
  el.value = el.value.replace(/\s/g, '').toUpperCase();
  if (el.value.length === 6) Forms['c-handover'](el.closest('form'));
};
Forms['c-handover'] = f => Captain.handover(f);
