// Student: pick a night slot -> tap items from up to 3 kitchens -> see the fee + savings -> pay (simulated) -> track it.
const Student = {
  MAXK: 3,
  tab: 'order', view: 'slots', waves: [], menu: [], idx: {}, slot: null, carts: {}, pm: 'upi', orders: [], highlight: null, poller: null, active: false,
  get cart() { return this.carts[this.slot?.id] ||= {}; },   // one cart per slot: switching tabs never wipes it

  mount(root) {
    this.active = true;
    root.innerHTML = `<div id="sv"></div>
      <nav class="tabbar"><button data-act="s-tab" data-tab="order"><span class="ic">🍽️</span>Order</button>
      <button data-act="s-tab" data-tab="orders"><span class="ic">🎫</span>My orders</button>
      <button data-act="s-tab" data-tab="events"><span class="ic">🎉</span>Club events</button></nav>`;
    this.show('order');
  },
  unmount() { this.active = false; clearInterval(this.poller); },
  show(tab) {
    this.tab = tab; clearInterval(this.poller);
    $$('.tabbar button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
    window.scrollTo(0, 0);
    if (tab === 'order') { this.view = 'slots'; this.loadSlots(); }
    else if (tab === 'orders') { this.loadOrders(); this.poller = setInterval(() => this.loadOrders(true), 20000); }
    else Layers.eventsMount($('#sv'));
  },
  loading: '<div class="empty">Loading…</div>',
  retry: (m, act) => `<div class="stack">${errBox(m)}<button class="btn block" data-act="${act}">Try again</button></div>`,

  // ---------- 1. choose a slot ----------
  async loadSlots() {
    const sv = $('#sv'); sv.innerHTML = this.loading;
    try {
      const [w, m] = await Promise.all([api('GET', '/waves'), api('GET', '/menu')]);
      if (!this.active || this.tab !== 'order') return;
      this.waves = w.waves; this.menu = m.kitchens; this.idx = {};
      m.kitchens.forEach(k => k.items.forEach(i => this.idx[i.id] = { ...i, kitchen_id: k.id, kitchen: k.name }));
      this.view = 'slots'; this.renderSlots();
    } catch (e) { sv.innerHTML = this.retry(e.message, 's-reload'); }
  },
  async refreshWaves() { try { this.waves = (await api('GET', '/waves')).waves; } catch { /* keep the old list */ } },
  renderSlots() {
    const me = Auth.user, mine = w => w.hostel.toLowerCase() === (me.hostel || '').toLowerCase();
    const ws = [...this.waves].sort((a, b) => mine(b) - mine(a) || a.cutoff - b.cutoff);
    $('#sv').innerHTML = `<div class="stack-lg"><div><h1>Hi ${esc(me.name.split(' ')[0])} 👋</h1>
      <p class="mut">Pick a night slot. Students in the same slot share one rider, so the fee drops as more join.</p></div>
      ${ws.length ? ws.map(w => this.slotCard(w, mine(w))).join('') :
        '<div class="empty"><b>No slots are open right now</b>New delivery slots show up here as soon as they are created. Check back soon.</div>'}</div>`;
  },
  ladder(w, n) { return `<div class="ladder" aria-label="Wave fee by number of orders">${w.tiers.map(t => `<span class="${n >= t.at ? 'on' : ''}"><b>${inr(t.fee_paise)}</b><i>${t.at}+ orders</i></span>`).join('')}</div>`; },
  slotCard(w, mine) {
    const pct = Math.round(w.orders / w.capacity * 100), full = w.seats_left === 0, nt = w.next_tier;
    const btn = w.my_order_id ? `<button class="btn block" data-act="s-mine">You've ordered here · View your order</button>`
      : full ? `<button class="btn block" disabled>Slot full</button>`
      : `<button class="btn p block" data-act="s-pick" data-id="${w.id}">Order from this slot</button>`;
    const need = w.orders < w.min_orders ? `<div class="sm" style="color:var(--amber-t);margin-top:6px">Needs ${plural(w.min_orders - w.orders, 'more order')} to run. Below ${w.min_orders}, the slot is cancelled and everyone is refunded.</div>` : '';
    return `<div class="card slot ${mine ? 'hl' : ''}"><div class="row between"><h2>${esc(w.hostel)} · ${fmtTime(w.drop_at)}</h2>
      <span class="row">${w.kind === 'birthday' ? '<span class="badge br">🎂 BIRTHDAY DROP</span>' : ''}${mine ? '<span class="badge br">YOUR HOSTEL</span>' : ''}</span></div>
      <div class="when"><div><span>Order within</span><b>${cd(w.cutoff)}</b></div><div><span>Delivered at gate</span><b>${fmtTime(w.drop_at)}</b></div>
      <div><span>Wave fee if you join</span><b>${inr(w.fee_if_join_paise)}</b></div></div>
      ${this.ladder(w, w.orders + 1)}
      <div class="sm" style="margin-bottom:8px">${nt ? `${plural(nt.more, 'more order')} → <b>${inr(nt.fee_paise)}</b> for everyone` : '<b>Lowest fee reached</b>'}</div>
      <div class="row between xs mut" style="margin-bottom:4px"><span>${full ? 'No seats left' : w.seats_left + ' seats left'}</span><span>${w.orders}/${w.capacity}</span></div>
      <div class="bar ${pct >= 80 ? 'am' : ''}" style="margin-bottom:10px"><i style="width:${pct}%"></i></div>${need}<div style="margin-top:12px">${btn}</div></div>`;
  },

  // ---------- 2. build the order ----------
  cartStats() {
    let n = 0, total = 0; const ks = new Set();
    for (const [id, q] of Object.entries(this.cart)) { const i = this.idx[id]; if (!i) continue; n += q; total += i.price_paise * q; ks.add(i.kitchen_id); }
    return { n, total, kitchens: ks.size };
  },
  ctl(id) {
    const q = this.cart[id] || 0;
    return q ? `<div class="step"><button data-act="s-dec" data-id="${id}" aria-label="Remove one">−</button><span>${q}</span><button data-act="s-inc" data-id="${id}" aria-label="Add one">+</button></div>`
             : `<button class="add" data-act="s-inc" data-id="${id}">Add</button>`;
  },
  renderMenu() {
    this.view = 'menu'; const w = this.slot;
    $('#sv').innerHTML = `<div class="stack-lg"><div><button class="link" data-act="s-back">← All slots</button>
      <div class="card hl" style="margin-top:10px"><div class="row between"><b>${esc(w.hostel)} · gate ${fmtTime(w.drop_at)}</b><span class="badge am">Closes in ${cd(w.cutoff)}</span></div>
      <div class="sm mut">${w.kind === 'birthday' ? '🎂 Birthday Drop slot. You can add cake and candles below.' : 'Mix up to 3 kitchens. One rider loop collects it all.'}</div></div></div>
      ${w.kind === 'birthday' ? `<div id="bdcard">${Layers.bdCard(w.id)}</div>` : ''}
      ${this.menu.length ? this.menu.map(k => `<section class="card kitchen"><h3>${esc(k.name)}<span class="xs mut">${esc(k.market)} · ${k.prep_minutes} min prep</span></h3>
        ${k.items.map(i => `<div class="item"><div class="grow"><div class="b">${esc(i.name)}${i.beta ? '<span class="beta">MENU BETA</span>' : ''}</div><div class="sm mut">${inr(i.price_paise)}</div></div>
          <span id="ctl-${i.id}">${this.ctl(i.id)}</span></div>`).join('')}</section>`).join('')
        : '<div class="empty"><b>The menu is empty</b>Kitchens haven\'t added items yet.</div>'}
      <p class="xs mut center">Campus Nights bundles up to ${this.MAXK} kitchens into one rider loop. (A single Swiggy cart holds one restaurant; the bundling is ours.)</p></div><div id="cartbar"></div>`;
    this.updateBar();
  },
  updateBar() {
    const s = this.cartStats();
    $('#cartbar').innerHTML = s.n ? `<div class="sticky-bar"><button class="btn p" data-act="s-review"><span>${plural(s.n, 'item')} · ${plural(s.kitchens, 'kitchen')}</span><span>${inr(s.total)} · Review →</span></button></div>` : '';
  },
  change(id, d) {
    const i = this.idx[id], q = (this.cart[id] || 0) + d;
    if (d > 0) {
      const ks = new Set(Object.keys(this.cart).map(x => this.idx[x].kitchen_id));
      if (!ks.has(i.kitchen_id) && ks.size >= this.MAXK) return toast(`You can order from up to ${this.MAXK} kitchens. That is what one rider loop covers.`, 'warn');
      if (q > 20) return toast('Max 20 of one item.', 'warn');
    }
    if (q <= 0) delete this.cart[id]; else this.cart[id] = q;
    const c = $('#ctl-' + id); if (c) c.innerHTML = this.ctl(id);
    if (this.view === 'review') this.renderReview(); else this.updateBar();
  },
  body() { return { items: Object.entries(this.cart).map(([id, qty]) => ({ item_id: +id, qty })), birthday: Layers.payload(this.slot.id) }; },

  async renderReview() {
    this.view = 'review'; const s = this.cartStats(), w = this.slot;
    if (!s.n) return this.renderMenu();
    if (!$('#rv')) $('#sv').innerHTML = this.loading;
    let q;
    try { q = await api('POST', `/waves/${w.id}/quote`, this.body()); }
    catch (e) { if (this.view === 'review') $('#sv').innerHTML = `<div class="stack-lg"><div>${errBox(e.message)}</div><button class="btn block" data-act="s-edit">← Back to your items</button></div>`; return; }
    if (this.view !== 'review') return;
    this.q = q;
    const by = {}; Object.keys(this.cart).forEach(id => (by[this.idx[id].kitchen_id] ||= []).push(id));
    const t = q.trip, nt = q.next_tier;
    const save = t.km_saved > 0
      ? `One rider loop covers all ${plural(q.kitchens.length, 'kitchen')}. Delivered alone, your order would mean about <b>${fmtKm(t.solo_km)}</b> of riding. Shared with ${plural(q.joining_as, 'student')} it is about <b>${fmtKm(t.your_share_km)}</b> each: <b>${t.km_saved_pct}% less</b> (${fmtKm(t.km_saved)} saved). You pay a ${inr(q.fee_paise)} wave fee instead of a typical ${inr(q.status_quo_fee_paise)} solo delivery fee: <b>you save ${inr(q.fee_saved_paise)}</b>.`
      : `You're the first in this slot, so nothing is shared yet. Every student who joins splits the same rider loop, and the fee falls for everyone.`;
    $('#sv').innerHTML = `<div id="rv" class="stack-lg"><div><button class="link" data-act="s-edit">← Edit items</button><h1 style="margin-top:8px">Review your order</h1></div>
      <div class="card"><div class="b">${esc(w.hostel)} slot · delivered around ${fmtTime(w.drop_at)}</div>
        <div class="sm mut">${q.kitchens.length > 1 ? `One rider loop collects from ${q.kitchens.length} kitchens.` : 'One rider collects it for you.'}</div></div>
      ${Object.values(by).map(ids => `<div class="card kitchen"><h3>${esc(this.idx[ids[0]].kitchen)}</h3>${ids.map(id => `<div class="item">
        <div class="grow"><div class="b">${esc(this.idx[id].name)}</div><div class="sm mut">${inr(this.idx[id].price_paise)} each</div></div>
        <span id="ctl-${id}">${this.ctl(id)}</span></div>`).join('')}</div>`).join('')}
      <div class="card"><h3>Fee breakdown</h3>
        <div class="line"><span>Items</span><span class="mono">${inr(q.food_paise)}</span></div>
        ${q.addons_paise ? `<div class="line"><span>Birthday add-ons (Instamart)</span><span class="mono">${inr(q.addons_paise)}</span></div>` : ''}
        <div class="line"><span>Wave fee <span class="xs mut">(you'd be order #${q.joining_as})</span></span><span class="mono">${inr(q.fee_paise)}</span></div>
        <div class="line tot"><span>Total payable</span><span class="mono">${inr(q.payable_paise)}</span></div>
        ${this.ladder(q, q.joining_as)}
        <div class="xs mut">${nt ? `After you, ${plural(nt.more, 'more order')} drops the fee to ${inr(nt.fee_paise)} for everyone. When the slot locks you are settled at the final fee and refunded the difference. Fees only go down.` : 'The fee is already at its lowest.'} If fewer than ${q.min_orders} students join, the slot is cancelled and you are fully refunded.</div></div>
      <div class="save"><b>What bundling saves you</b><div style="margin-top:4px">${save}</div><div class="xs mut" style="margin-top:6px">Distances, rider cost and the ${inr(q.status_quo_fee_paise)} solo fee are PLACEHOLDER assumptions.</div></div>
      <div class="card"><b>Kitchens fire at staggered times</b><div class="sm mut" style="margin:4px 0">So every bag is ready together when the rider arrives:</div>
        ${q.kitchens.map(k => `<div class="line sm"><span>${esc(k.name)} <span class="mut">· ${esc(k.market)}</span></span><span>${k.prep_minutes} min prep</span></div>`).join('')}</div>
      <div class="card stack"><b>Payment <span class="badge am">SIMULATED</span></b><div class="pay" role="radiogroup" aria-label="Payment method">
        <label><input type="radio" name="pm" value="upi" data-input="s-pm" ${this.pm === 'upi' ? 'checked' : ''}>UPI</label>
        <label><input type="radio" name="pm" value="wallet" data-input="s-pm" ${this.pm === 'wallet' ? 'checked' : ''}>Wallet</label></div>
        <div class="xs mut">No money moves. This is a prototype, so no real order is placed with Swiggy or anyone else.</div></div>
      <div id="omsg"></div></div>
      <div class="sticky-bar"><button class="btn p" data-act="s-pay"><span>Pay (simulated)</span><span>${inr(q.payable_paise)}</span></button></div>`;
    a11y();
  },
  pay(btn) {
    const q = this.q; if (!q) return;
    document.body.insertAdjacentHTML('beforeend', `<div class="modal" id="paymodal" role="dialog" aria-modal="true" aria-label="Simulated payment"><div><div class="badge am">SIMULATED ${this.pm === 'upi' ? 'UPI' : 'WALLET'}</div>
      <div class="spinner"></div><b>Confirming ${inr(q.payable_paise)}…</b><div class="xs mut" style="margin-top:6px">No money moves. Demo only.</div></div></div>`);
    setTimeout(() => this.place(btn), 900);
  },
  async place(btn) {
    const box = $('#omsg'); if (box) box.innerHTML = '';
    const w = this.slot;
    try {
      const d = await api('POST', `/waves/${w.id}/orders`, { ...this.body(), payment: { method: this.pm } });
      delete this.carts[w.id]; delete Layers.bd[w.id]; this.highlight = d.order_id;
      toast(d._status === 200 ? 'You already placed this exact order.' : `Paid ${inr(d.payable_paise)} (simulated). Your pickup code is ready.`, d._status === 200 ? 'warn' : 'ok');
      this.show('orders');
    } catch (e) {
      if (box) box.innerHTML = errBox(e.message) + (['wave_closed', 'wave_full', 'item_unavailable', 'already_ordered'].includes(e.code)
        ? '<button class="btn block" style="margin-top:10px" data-act="s-reload">Back to slots</button>' : '');
      toast(e.message, 'err');
    } finally { $('#paymodal')?.remove(); }
  },

  // ---------- 3. my orders + pickup code ----------
  async loadOrders(quiet) {
    const sv = $('#sv'); if (!quiet) sv.innerHTML = this.loading;
    try {
      const d = await api('GET', '/my/orders');
      if (!this.active || this.tab !== 'orders') return;
      this.orders = d.orders; this.renderOrders();
    } catch (e) { if (!quiet) sv.innerHTML = this.retry(e.message, 's-reload-orders'); }
  },
  renderOrders() {
    $('#sv').innerHTML = `<div class="stack-lg"><h1>My orders</h1>${this.orders.length ? this.orders.map(o => this.orderCard(o)).join('') :
      '<div class="empty"><b>No orders yet</b>Pick a slot and order something tasty.<br><br><button class="btn p" data-act="s-tab" data-tab="order">Order now</button></div>'}</div>`;
    a11y();
  },
  orderCard(o) {
    const w = o.wave, st = o.stage, steps = ['placed', 'cooking', 'on_the_way', 'delivered'], at = steps.indexOf(st);
    const label = { placed: 'PLACED', cooking: 'COOKING', on_the_way: 'ON THE WAY', delivered: 'DELIVERED', cancelled: 'CANCELLED' }[st];
    const line = { placed: `Slot closes in ${cd(w.cutoff)}. If fewer than ${w.min_orders} students join, it is cancelled and you are refunded.`,
      cooking: `Kitchens are cooking. They started at staggered times so everything is ready together${w.ready_at ? ' at <b>' + fmtTime(w.ready_at) + '</b>' : ''}.`,
      on_the_way: `Your rider has the bags. Be at the gate around <b>${fmtTime(w.drop_at)}</b>.`, delivered: 'Delivered. Enjoy your meal! 🎉',
      cancelled: `This slot didn't reach ${w.min_orders} orders, so it was cancelled. You were fully refunded <b>${inr(o.cancelled_refund_paise)}</b> (simulated). Try the next slot.` }[st];
    const cancelled = st === 'cancelled', delivered = st === 'delivered';
    const fee = o.fee_final_paise != null && !cancelled
      ? `<div class="line sm"><span>Wave fee: paid ${inr(o.fee_paid_paise)}, final ${inr(o.fee_final_paise)}</span><span class="mono">${inr(o.fee_final_paise)}</span></div>
         ${o.refund_paise ? `<div class="line sm" style="color:var(--go)"><span>Refund for the fee drop (simulated)</span><span class="mono">-${inr(o.refund_paise)}</span></div>` : ''}`
      : `<div class="line sm"><span>Wave fee paid${o.fee_now_paise != null && o.fee_now_paise < o.fee_paid_paise ? ` <span class="mut">· now ${inr(o.fee_now_paise)}, you'll be refunded the difference at lock</span>` : ''}</span><span class="mono">${inr(o.fee_paid_paise)}</span></div>`;
    return `<div class="card ${o.order_id === this.highlight ? 'hl' : ''}">
      <div class="row between"><div><b>${esc(w.hostel)} · ${fmtDay(w.drop_at)} ${fmtTime(w.drop_at)}</b>${w.kind === 'birthday' ? ' 🎂' : ''}<div class="xs mut">Order #${o.order_id} · payment ${esc(o.pay_ref || '')} (simulated)</div></div>
      <span class="badge ${delivered ? 'go' : cancelled ? 'red' : st === 'placed' ? 'br' : 'am'}">${label}</span></div>
      ${cancelled ? '' : `<div class="track">${['Placed', 'Cooking', 'On the way', 'Delivered'].map((t, i) => `<div class="${i <= at ? 'done' : ''}">${t}</div>`).join('')}</div>`}
      <p class="sm center" style="margin:6px 0 14px">${line}</p>
      ${cancelled ? '' : `<div class="ticket ${delivered ? 'used' : ''}"><div class="lbl">${delivered ? 'Pickup code (used)' : 'Your pickup code'}</div>
        <div class="code mono">${esc(o.code.toUpperCase())}</div>${delivered ? '' : '<div class="xs mut">Tell this to the Wave Captain at the gate. Don\'t share it with anyone else.</div>'}</div>`}
      <div style="margin-top:14px">${o.kitchens.map(k => `<div class="sm" style="padding:6px 0;border-top:1px solid var(--line)"><div class="row between"><b>${esc(k.name)}</b>
        ${k.state && !delivered && !cancelled ? `<span class="xs ${k.state === 'ready' ? '' : 'mut'}">${k.state === 'waiting' ? 'Starts cooking ' + fmtTime(k.fire_at) : k.state === 'cooking' ? 'Cooking · ready ' + fmtTime(k.ready_at) : 'Ready ✓'}</span>` : ''}</div>
        ${k.items.map(i => `<div class="row between mut"><span>${i.qty} × ${esc(i.name)}</span><span class="mono">${inr(i.price_paise * i.qty)}</span></div>`).join('')}</div>`).join('')}
        <div class="line sm"><span>Items</span><span class="mono">${inr(o.total_paise)}</span></div>
        ${o.addons_paise ? `<div class="line sm"><span>Birthday add-ons</span><span class="mono">${inr(o.addons_paise)}</span></div>` : ''}
        ${fee}
        ${o.credit_paise ? `<div class="line sm" style="color:var(--go)"><span>Quality credit (late or cold)</span><span class="mono">-${inr(o.credit_paise)}</span></div>` : ''}
        <div class="line tot"><span>Total paid</span><span class="mono">${inr(cancelled ? 0 : o.payable_paise - o.refund_paise - o.credit_paise)}</span></div></div>
      ${cancelled ? '' : Layers.birthdayBlock(o)}${Layers.rateBlock(o)}</div>`;
  },

  onZero(e) {   // a countdown hit zero
    if (!this.active) return;
    if (this.tab === 'orders') return this.loadOrders(true);
    if (this.tab !== 'order') return;
    if (this.view === 'slots') return this.loadSlots();
    if (this.slot && e.detail.epoch === this.slot.cutoff) {       // only the slot you are ordering from closes your cart
      toast('That slot just closed.', 'warn'); delete this.carts[this.slot.id]; return this.loadSlots();
    }
    this.refreshWaves();                                           // some other slot closed: don't kick you out of this one
  }
};
document.addEventListener('cd-zero', e => Student.onZero(e));
Act['s-tab'] = el => Student.show(el.dataset.tab);
Act['s-reload'] = () => Student.loadSlots();
Act['s-reload-orders'] = () => Student.loadOrders();
Act['s-mine'] = () => Student.show('orders');
Act['s-pick'] = el => { Student.slot = Student.waves.find(w => w.id === +el.dataset.id); Student.renderMenu(); window.scrollTo(0, 0); };
Act['s-back'] = () => Student.loadSlots();
Act['s-inc'] = el => Student.change(+el.dataset.id, 1);
Act['s-dec'] = el => Student.change(+el.dataset.id, -1);
Act['s-review'] = () => { Student.renderReview(); window.scrollTo(0, 0); };
Act['s-edit'] = () => Student.renderMenu();
Act['s-pay'] = el => Student.pay(el);
Inputs['s-pm'] = el => { Student.pm = el.value; };
