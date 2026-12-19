// Admin: night slots, economics lab, brand scorecard, kitchens + menus, captain accounts. Everything is picked from lists.
const Admin = {
  tab: 'slots', dropTouched: false, active: false, labTimer: null,
  TABS: [['slots', 'Delivery slots'], ['lab', 'Economics lab'], ['brand', 'Brand scorecard'], ['kitchens', 'Kitchens & menus'], ['team', 'Team']],
  mount(root) {
    this.active = true;
    root.innerHTML = `<div class="stack-lg"><div><h1>Admin</h1><p class="mut">Run the night slots, check the economics, read the brand scorecard.</p></div>
      <div class="tabs">${this.TABS.map(([k, l]) => `<button data-act="a-tab" data-tab="${k}">${l}</button>`).join('')}</div>
      <div id="atab"></div></div>`;
    this.show(this.tab);
  },
  unmount() { this.active = false; },
  show(tab) {
    this.tab = tab; $$('.tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
    $('#atab').innerHTML = '<div class="empty">Loading…</div>';
    ({ slots: () => this.slots(), lab: () => this.lab(), brand: () => this.brand(), kitchens: () => this.kitchens(), team: () => this.team() })[tab]();
  },
  fail(e) { $('#atab').innerHTML = errBox(e.message); },

  // ---------- slots ----------
  async slots() {
    try {
      const [w, h] = await Promise.all([api('GET', '/waves'), api('GET', '/hostels')]);
      if (this.tab !== 'slots') return;
      const cut = new Date(Date.now() + 2 * 36e5), drop = new Date(cut.getTime() + 40 * 6e4);
      this.dropTouched = false;
      $('#atab').innerHTML = `<div class="stack-lg"><form data-form="a-wave" class="card stack"><h3>Create a delivery slot</h3>
        <div class="grid2 sm1"><div><label>Hostel</label><input name="hostel" list="hostelList" maxlength="60" required placeholder="e.g. H1">
          <datalist id="hostelList">${h.hostels.map(x => `<option value="${esc(x)}">`).join('')}</datalist></div>
          <div><label>Seats (max orders)</label><input name="capacity" type="number" min="1" max="500" value="50" required></div></div>
        <div class="grid2 sm1"><div><label>Students can order until</label><input name="cutoff" type="datetime-local" data-input="a-cutoff" value="${toLocalInput(cut)}" required></div>
          <div><label>Food reaches the gate at</label><input name="drop" type="datetime-local" data-input="a-drop" value="${toLocalInput(drop)}" required></div></div>
        <div><label>Slot type</label><select name="kind"><option value="regular">Regular night slot</option><option value="birthday">🎂 Birthday Drop (cake, candles, split bill)</option></select></div>
        <p class="xs mut">Delivery must be at least 10 minutes after the order-by time; 40 minutes is the default so kitchens can cook and the rider can travel. At the order-by time the slot locks by itself. Under ${5} orders it is cancelled and refunded.</p>
        <div id="wmsg"></div><button class="btn p block">Create slot</button></form>
        <div><h3 style="margin-bottom:10px">All slots</h3><div class="stack">${w.waves.length ? w.waves.map(x => this.slotCard(x)).join('') :
          '<div class="empty"><b>No slots yet</b>Create the first one above.</div>'}</div></div></div>`;
      a11y();
    } catch (e) { this.fail(e); }
  },
  slotCard(w) {
    const low = w.status === 'open' && w.orders > 0 && w.orders < w.min_orders;
    return `<div class="card"><div class="row between wrap"><div><b>${esc(w.hostel)}</b> ${waveBadge(w.status)} ${w.kind === 'birthday' ? '<span class="badge br">🎂 BIRTHDAY DROP</span>' : ''}
      <div class="xs mut">Order by ${fmtWhen(w.cutoff)} · gate ${fmtTime(w.drop_at)}</div></div>
      <div class="right"><div class="mono b">${w.orders}/${w.capacity} <span class="xs mut">orders</span></div><div class="xs mut">wave fee now ${inr(w.fee_now_paise)}</div></div></div>
      ${low ? `<div class="note" style="margin-top:10px">Only ${w.orders} of the ${w.min_orders} orders needed. Locking now cancels this slot and refunds everyone.</div>` : ''}
      <div class="row wrap" style="margin-top:12px">${w.status === 'open' ? `<button class="btn sm" data-act="a-lock" data-id="${w.id}" data-low="${low ? 1 : 0}">Lock now</button>` : ''}
      <button class="btn sm" data-act="a-trips" data-id="${w.id}">Trip &amp; prep sync</button><button class="btn sm" data-act="a-eco" data-id="${w.id}">Numbers</button></div>
      <div id="trip-${w.id}" style="margin-top:12px"></div><div id="eco-${w.id}" style="margin-top:12px"></div></div>`;
  },
  async lock(el) {
    const label = 'Lock now';
    if (!el.dataset.armed) {
      el.dataset.armed = 1; el.textContent = el.dataset.low === '1' ? 'Tap again: cancel & refund' : 'Tap again to lock'; el.classList.add('p');
      return setTimeout(() => { if (el.isConnected) { delete el.dataset.armed; el.textContent = label; el.classList.remove('p'); } }, 4000);
    }
    await busy(el, async () => {
      try { const w = await api('POST', `/waves/${el.dataset.id}/lock`); toast(w.status === 'cancelled' ? 'Slot cancelled and refunded (below the minimum).' : 'Slot locked. One rider loop is ready.', w.status === 'cancelled' ? 'warn' : 'ok'); this.slots(); }
      catch (e) { toast(e.message, 'err'); }
    });
  },
  async trips(el) {
    const box = $('#trip-' + el.dataset.id);
    if (box.innerHTML) return box.innerHTML = '';
    box.innerHTML = '<div class="xs mut">Loading…</div>';
    try {
      const d = await api('GET', `/waves/${el.dataset.id}/trips`), t = d.trips[0];
      box.innerHTML = t ? `<div class="card" style="background:#faf7f2"><b>One rider loop</b> <span class="badge am">${plural(t.rider_count, 'rider')}</span>
        <div class="sm" style="margin:4px 0">${t.route.map(esc).join(' → ')} → Gate · ${fmtKm(t.km.bundled)} vs ${fmtKm(t.km.status_quo)} solo (${t.km.saved_pct}% less)</div>
        ${t.stops.map(s => `<div class="row between sm" style="padding:5px 0;border-top:1px solid var(--line)"><span>${esc(s.name)} <span class="mut">· ${s.prep_minutes} min prep</span></span><span>Start ${fmtTime(s.fire_at)}${s.guarantee_topup_paise ? ` · top-up ${inr(s.guarantee_topup_paise)}` : ''}</span></div>`).join('')}
        <div class="xs mut" style="margin-top:4px">All bags ready ${fmtTime(t.ready_at)}.</div></div>`
        : `<div class="xs mut">${d.status === 'open' ? 'The loop is planned when the slot locks.' : d.status === 'cancelled' ? 'Cancelled: no rider goes.' : 'No orders, so no trip.'}</div>`;
    } catch (e) { box.innerHTML = errBox(e.message); }
  },
  async eco(el) {
    const box = $('#eco-' + el.dataset.id);
    if (box.innerHTML) return box.innerHTML = '';
    box.innerHTML = '<div class="xs mut">Loading…</div>';
    try {
      const d = await api('GET', `/waves/${el.dataset.id}/economics`), sq = d.status_quo;
      const st = (l, v, hl) => `<div class="stat ${hl ? 'hl' : ''}"><span>${l}</span><b class="mono" ${hl ? `style="color:var(${d.net_paise < 0 ? '--brick' : '--go'})"` : ''}>${v}</b></div>`;
      box.innerHTML = `<div class="stats">${st('Orders', d.orders)}${st('Food sales', inr(d.gmv_paise))}${st('Revenue', inr(d.revenue_paise))}${st('Rider cost', inr(d.delivery_cost_paise))}
        ${st('Leakage + credits', inr(d.leakage_paise + d.quality_credits_paise))}${st('Kitchen top-up', inr(d.guarantee_topup_paise))}${st('Net profit', inr(d.net_paise), 1)}${st('Per order', inr(d.net_per_order_paise), 1)}</div>
        <div class="card" style="margin-top:10px"><b>Campus Nights wave vs status quo</b><div class="sm mut">Status quo = every order gets its own rider and a flat ${inr(d.assumptions.status_quo_fee_paise)} delivery fee.</div>
        <table style="width:100%;margin-top:6px;font-size:13px;border-collapse:collapse"><tr class="mut"><th align="left"></th><th align="right">Wave</th><th align="right">Status quo</th></tr>
        <tr><td>Profit per order</td><td align="right" class="mono b">${inr(d.net_per_order_paise)}</td><td align="right" class="mono">${inr(sq.net_per_order_paise)}</td></tr>
        <tr><td>Rider distance</td><td align="right" class="mono b">${fmtKm(d.bundled_km)}</td><td align="right" class="mono">${fmtKm(sq.km)}</td></tr>
        <tr><td>Rider cost</td><td align="right" class="mono b">${inr(d.delivery_cost_paise)}</td><td align="right" class="mono">${inr(sq.rider_cost_paise)}</td></tr></table>
        <div class="xs mut" style="margin-top:6px">Wave fee ${inr(d.fee_each_paise)} each · ${plural(d.riders, 'rider')} · ${d.km_saved_pct}% less riding · ${d.rides_avoided} rides avoided${d.below_min ? ' · <b>below the minimum: would be cancelled</b>' : ''}</div></div>
        <p class="xs mut" style="margin-top:8px"><span class="badge am">PLACEHOLDER</span> commission ${d.assumptions.commission_bp / 100}% · leakage ${d.assumptions.leakage_bp / 100}% · ${inr(d.assumptions.rider_base_paise)} + ${inr(d.assumptions.rider_per_km_paise)}/km rider · kitchen guarantee ${inr(d.assumptions.kitchen_guarantee_paise)}. Instamart add-ons are pass-through and not counted.</p>`;
    } catch (e) { box.innerHTML = errBox(e.message); }
  },

  // ---------- economics lab (what-if) ----------
  async lab() {
    $('#atab').innerHTML = `<div class="stack-lg"><div class="card stack"><h3>Economics lab</h3><p class="sm mut">Slide the numbers to see when pooling beats going solo, and what the minimum-wave rule does. <span class="badge am">PLACEHOLDER</span> assumptions: edit <code>econ.py</code>.</p>
      ${[['orders', 'Orders in the slot', 0, 50, 1, 10], ['aov', 'Average order (₹)', 150, 500, 10, 280], ['kpo', 'Kitchens per order', 1, 3, 1, 3], ['markets', 'Markets the kitchens are in', 1, 2, 1, 2], ['minw', 'Minimum wave size (orders)', 0, 10, 1, 5]]
        .map(([k, l, lo, hi, st, v]) => `<div><label>${l}: <b id="lv-${k}">${v}</b></label><input type="range" min="${lo}" max="${hi}" step="${st}" value="${v}" data-input="a-lab" data-k="${k}" name="${k}"></div>`).join('')}</div>
      <div id="labout"></div></div>`;
    a11y(); this.labRun();
  },
  labVals() { const g = k => +($(`input[name=${k}]`)?.value || 0); return { orders: g('orders'), aov_paise: g('aov') * 100, kitchens_per_order: g('kpo'), markets: g('markets'), min_wave: g('minw') }; },
  async labRun() {
    try {
      const r = await api('POST', '/simulate', this.labVals()), box = $('#labout'); if (!box) return;
      if (r.cancelled) return box.innerHTML = `<div class="note"><b>Slot cancelled.</b> ${esc(r.message)}</div>`;
      const sq = r.status_quo, good = r.net_per_order_paise >= sq.net_per_order_paise;
      box.innerHTML = `<div class="stats">
        <div class="stat hl"><span>Wave profit / order</span><b class="mono" style="color:var(${r.net_per_order_paise < 0 ? '--brick' : '--go'})">${inr(r.net_per_order_paise)}</b></div>
        <div class="stat"><span>Status quo / order</span><b class="mono" style="color:var(${sq.net_per_order_paise < 0 ? '--brick' : '--ink'})">${inr(sq.net_per_order_paise)}</b></div>
        <div class="stat"><span>Wave fee each</span><b class="mono">${inr(r.fee_each_paise)}</b></div>
        <div class="stat"><span>Riding saved</span><b class="mono">${r.km_saved_pct}%</b></div></div>
        <p class="sm" style="margin-top:8px">${good ? 'Pooling beats going solo here' : 'Going solo would do better here'}: ${fmtKm(r.bundled_km)} of riding vs ${fmtKm(sq.km)}, ${plural(r.riders, 'rider')} vs ${r.orders}. Kitchen top-up ${inr(r.guarantee_topup_paise)}, leakage ${inr(r.leakage_paise)}.</p>`;
    } catch (e) { const b = $('#labout'); if (b) b.innerHTML = errBox(e.message); }
  },

  // ---------- brand scorecard (Menu Beta) ----------
  async brand() {
    try {
      const d = await api('GET', '/brand/scorecard');
      if (this.tab !== 'brand') return;
      $('#atab').innerHTML = `<div class="stack-lg"><div><h3>Brand scorecard</h3><p class="sm mut">What students rate after delivery, and how the Menu Beta items sell. ${plural(d.total_ratings, 'rating')} so far.</p></div>
        ${d.kitchens.map(k => `<div class="card"><div class="row between"><div><b>${esc(k.name)}</b><div class="xs mut">${esc(k.market)} · ${plural(k.delivered_orders, 'delivered order')}</div></div>
          <div class="right">${k.avg_stars ? `<div class="mono b" style="font-size:20px">${k.avg_stars.toFixed(1)} <span style="color:var(--amber)">★</span></div><div class="xs mut">${plural(k.ratings, 'rating')}</div>` : '<span class="badge">No ratings yet</span>'}</div></div>
          ${k.beta_items.length ? `<div style="margin-top:8px">${k.beta_items.map(b => `<div class="row between sm" style="padding:5px 0;border-top:1px solid var(--line)"><span>${esc(b.name)}<span class="beta">MENU BETA</span></span><span class="mono">${b.sold} sold</span></div>`).join('')}</div>` : ''}
          ${k.comments.length ? `<div class="xs mut" style="margin-top:6px">${k.comments.map(c => '“' + esc(c) + '”').join(' · ')}</div>` : ''}</div>`).join('') || '<div class="empty"><b>No kitchens yet</b></div>'}</div>`;
    } catch (e) { this.fail(e); }
  },

  // ---------- kitchens ----------
  async kitchens() {
    try {
      const m = (await api('GET', '/menu')).kitchens;
      if (this.tab !== 'kitchens') return;
      const markets = [...new Set(m.map(k => k.market))];
      $('#atab').innerHTML = `<div class="stack-lg"><form data-form="a-kitchen" class="card stack"><h3>Register a kitchen</h3>
        <div class="grid2 sm1"><div><label>Kitchen name</label><input name="name" maxlength="80" required placeholder="Sharma Rolls"></div>
        <div><label>Market (riders go here)</label><input name="market" list="marketList" maxlength="60" required placeholder="Gate 2 Market">
        <datalist id="marketList">${markets.map(x => `<option value="${esc(x)}">`).join('')}</datalist></div></div>
        <div><label>Prep time (minutes)</label><input name="prep" type="number" min="1" max="120" value="15" required></div>
        <div id="kmsg"></div><button class="btn p block">Register kitchen</button></form>
        ${m.length ? m.map(k => `<div class="card"><div class="row between"><h3>${esc(k.name)}</h3><span class="row"><span class="badge">${k.prep_minutes} min prep</span><span class="badge">${esc(k.market)}</span></span></div>
          <div style="margin:8px 0">${k.items.length ? k.items.map(i => `<div class="row between sm" style="padding:8px 0;border-top:1px solid var(--line)"><span>${esc(i.name)}${i.beta ? '<span class="beta">MENU BETA</span>' : ''}</span>
            <span class="row"><span class="mono">${inr(i.price_paise)}</span><button class="link" style="color:var(--brick)" data-act="a-rm" data-id="${i.id}">remove</button></span></div>`).join('')
            : '<div class="xs mut">No menu items yet. Students won\'t see this kitchen until you add one.</div>'}</div>
          <form data-form="a-item" data-kid="${k.id}" class="row" style="align-items:flex-end"><div class="grow"><label>Item</label><input name="name" maxlength="80" required></div>
          <div style="width:100px"><label>Price ₹</label><input name="price" type="number" min="1" max="5000" step="0.5" required></div>
          <label class="row" style="margin:0 0 12px;font-weight:500"><input type="checkbox" name="beta" style="width:auto;min-height:0">Beta</label><button class="btn p">Add</button></form>
          <div id="imsg-${k.id}" style="margin-top:8px"></div></div>`).join('')
          : '<div class="empty"><b>No kitchens yet</b>Register one above, then add its menu.</div>'}</div>`;
      a11y();
    } catch (e) { this.fail(e); }
  },

  // ---------- team ----------
  async team() {
    try {
      const d = await api('GET', '/staff');
      if (this.tab !== 'team') return;
      $('#atab').innerHTML = `<div class="stack-lg"><form data-form="a-captain" class="card stack"><h3>Add a Wave Captain</h3>
        <div class="grid2 sm1"><div><label>Name</label><input name="name" maxlength="60" required></div>
        <div><label>Login username</label><input name="username" maxlength="40" autocapitalize="none" required></div></div>
        <div><label>Password (8+ characters)</label><input name="password" type="text" minlength="8" maxlength="72" required autocomplete="off"></div>
        <p class="xs mut">Share these with the captain. They log in on the same page as everyone else and only see the handover tools.</p>
        <div id="tmsg"></div><button class="btn p block">Create captain account</button></form>
        <div class="card"><h3 style="margin-bottom:6px">Staff</h3>${d.staff.map(s => `<div class="row between sm" style="padding:8px 0;border-top:1px solid var(--line)"><span><b>${esc(s.name)}</b> <span class="mut">@${esc(s.username)}</span></span><span class="badge ${s.role === 'admin' ? 'br' : ''}">${s.role.toUpperCase()}</span></div>`).join('')}
        <p class="xs mut" style="margin-top:10px">${plural(d.students, 'student')} signed up.</p></div></div>`;
      a11y();
    } catch (e) { this.fail(e); }
  }
};
Act['a-tab'] = el => Admin.show(el.dataset.tab);
Act['a-lock'] = el => Admin.lock(el);
Act['a-trips'] = el => Admin.trips(el);
Act['a-eco'] = el => Admin.eco(el);
Act['a-rm'] = async el => {                       // two taps, like Lock: removing an item is not undoable here
  if (!el.dataset.armed) {
    el.dataset.armed = 1; el.textContent = 'tap again to remove';
    return setTimeout(() => { if (el.isConnected) { delete el.dataset.armed; el.textContent = 'remove'; } }, 4000);
  }
  try { await api('POST', `/items/${el.dataset.id}/remove`); toast('Item removed'); Admin.kitchens(); } catch (e) { toast(e.message, 'err'); }
};
Inputs['a-cutoff'] = el => {
  if (Admin.dropTouched) return;
  const d = new Date(el.value); if (isNaN(d)) return;
  el.form.elements.drop.value = toLocalInput(new Date(d.getTime() + 40 * 6e4));
};
Inputs['a-drop'] = () => { Admin.dropTouched = true; };
Inputs['a-lab'] = el => {
  const lv = $('#lv-' + el.dataset.k); if (lv) lv.textContent = el.value;
  clearTimeout(Admin.labTimer); Admin.labTimer = setTimeout(() => Admin.labRun(), 150);
};

const submitTo = (f, box, fn, ok) => busy($('button', f), async () => {
  const m = box && $(box); if (m) m.innerHTML = '';
  try { await fn(); toast(ok); } catch (e) { if (m) m.innerHTML = errBox(e.message); toast(e.message, 'err'); }
});
Forms['a-wave'] = f => submitTo(f, '#wmsg', async () => {
  const cutoff = Math.floor(new Date(f.elements.cutoff.value) / 1000), drop = Math.floor(new Date(f.elements.drop.value) / 1000);
  await api('POST', '/waves', { hostel: f.elements.hostel.value.trim(), capacity: parseInt(f.elements.capacity.value, 10), cutoff, drop_at: drop, kind: f.elements.kind.value });
  Admin.slots();
}, 'Slot created. Students can order now.');
Forms['a-kitchen'] = f => submitTo(f, '#kmsg', async () => {
  await api('POST', '/kitchens', { name: f.elements.name.value.trim(), market: f.elements.market.value.trim(), prep_minutes: parseInt(f.elements.prep.value, 10) }); Admin.kitchens();
}, 'Kitchen registered. Now add its menu items.');
Forms['a-item'] = f => submitTo(f, '#imsg-' + f.dataset.kid, async () => {
  await api('POST', `/kitchens/${f.dataset.kid}/items`, { name: f.elements.name.value.trim(), price_paise: toPaise(f.elements.price.value), beta: f.elements.beta.checked }); Admin.kitchens();
}, 'Item added');
Forms['a-captain'] = f => submitTo(f, '#tmsg', async () => {
  await api('POST', '/staff', { name: f.elements.name.value.trim(), username: f.elements.username.value.trim(), password: f.elements.password.value }); Admin.team();
}, 'Captain account created');
