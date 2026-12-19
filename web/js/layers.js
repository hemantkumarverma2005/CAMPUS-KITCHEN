// Extra layers: Birthday Drop (Instamart add-ons + split payment), Menu Beta ratings, Campus Org events + invoice.
// Everything here is simulated and labelled as such.
const Layers = {
  // ---------- Birthday Drop ----------
  bd: {},                                     // per-slot form state
  bds(wid) { return this.bd[wid] ||= { on: false, celebrant: '', message: '', split: 1, addons: {}, products: [], q: 'cake' }; },
  payload(wid) {
    const s = this.bd[wid]; if (!s || !s.on) return null;
    return { celebrant: s.celebrant.trim(), message: s.message.trim(), split: s.split, addons: Object.entries(s.addons).map(([sku, qty]) => ({ sku, qty })) };
  },
  bdCard(wid) {
    const s = this.bds(wid);
    if (!s.on) return `<div class="card" style="border-style:dashed"><div class="row between"><div><b>🎂 Birthday Drop</b><div class="sm mut">Cake, candles and snacks from Instamart, delivered with your food. Split the bill with friends.</div></div>
      <button class="btn sm" data-act="bd-on">Add</button></div></div>`;
    const prod = s.products.map(p => { const q = s.addons[p.sku] || 0;
      return `<div class="item"><div class="grow"><div class="b">${esc(p.name)}</div><div class="sm mut">${inr(p.price_paise)}</div></div>
        ${q ? `<div class="step"><button data-act="bd-dec" data-sku="${p.sku}" aria-label="Remove one">−</button><span>${q}</span><button data-act="bd-inc" data-sku="${p.sku}" aria-label="Add one">+</button></div>` : `<button class="add" data-act="bd-inc" data-sku="${p.sku}">Add</button>`}</div>`; }).join('');
    return `<div class="card hl stack"><div class="row between"><b>🎂 Birthday Drop</b><button class="link" data-act="bd-off">Remove</button></div>
      <div class="grid2 sm1"><div><label>Birthday for</label><input data-input="bd-f" data-f="celebrant" maxlength="40" value="${esc(s.celebrant)}" placeholder="e.g. Riya"></div>
        <div><label>Split the bill between</label><select data-input="bd-f" data-f="split">${[1, 2, 3, 4, 5, 6].map(n => `<option value="${n}" ${s.split === n ? 'selected' : ''}>${n === 1 ? 'Just me' : n + ' friends'}</option>`).join('')}</select></div></div>
      <div><label>Message on the card</label><input data-input="bd-f" data-f="message" maxlength="120" value="${esc(s.message)}" placeholder="Happy birthday!"></div>
      <div><label>Find add-ons on Instamart</label><div class="row"><input data-input="bd-f" data-f="q" value="${esc(s.q)}" placeholder="cake, candles, snacks"><button class="btn" data-act="bd-search">Search</button></div></div>
      ${prod || '<div class="xs mut">Tap Search to see add-ons (simulated Instamart search_products).</div>'}</div>`;
  },
  redrawBd() { const el = $('#bdcard'); if (el) el.innerHTML = this.bdCard(Student.slot.id); a11y(); },
  async bdSearch() {
    const s = this.bds(Student.slot.id);
    try { s.products = (await api('POST', '/mcp/instamart/search_products', { query: s.q })).products; this.redrawBd(); }
    catch (e) { toast(e.message, 'err'); }
  },

  // ---------- Birthday split + Menu Beta rating inside an order card ----------
  birthdayBlock(o) {
    const b = o.birthday; if (!b) return '';
    const paid = b.shares.filter(s => s.paid).length;
    return `<div class="card" style="margin-top:12px;background:#fff8f1"><b>🎂 Birthday Drop for ${esc(b.celebrant)}</b>
      ${b.message ? `<div class="sm mut">“${esc(b.message)}”</div>` : ''}
      ${b.addons.map(a => `<div class="row between sm"><span>${a.qty} × ${esc(a.name)}</span><span class="mono">${inr(a.price_paise * a.qty)}</span></div>`).join('')}
      ${b.split_n > 1 ? `<div class="sm" style="margin-top:8px"><b>Split: ${paid}/${b.split_n} paid</b> · ${inr(b.share_paise)} each <span class="badge am">SIMULATED</span></div>
        <div class="row wrap" style="margin-top:6px">${b.shares.map(s => s.paid ? `<span class="badge go">Share ${s.idx + 1} paid</span>` : `<button class="btn sm" data-act="bd-pay" data-order="${o.order_id}" data-idx="${s.idx}">Mark share ${s.idx + 1} paid (demo)</button>`).join('')}</div>` : ''}</div>`;
  },
  draft: {},                                  // ratings the student has picked but not saved yet
  rateBlock(o) {
    if (o.status !== 'handed_out') return '';
    const done = Object.keys(o.rated).length === o.kitchens.length;
    const d = this.draft[o.order_id] ||= {};
    const rows = o.kitchens.map(k => { const r = o.rated[k.kitchen_id], cur = d[k.kitchen_id] ?? (r ? r.stars : 0);
      return `<div style="padding:6px 0;border-top:1px solid var(--line)"><div class="sm"><b>${esc(k.name)}</b></div>
        <div class="starrow" role="radiogroup" aria-label="Rate ${esc(k.name)}">${[1, 2, 3, 4, 5].map(n => `<button class="${n <= cur ? 'on' : ''}" data-act="star" data-order="${o.order_id}" data-k="${k.kitchen_id}" data-n="${n}" aria-label="${n} star${n > 1 ? 's' : ''}">★</button>`).join('')}</div></div>`; }).join('');
    return `<div class="card" style="margin-top:12px"><b>${done ? 'Thanks for rating!' : 'How was it? Rate your kitchens'}</b>
      <div class="xs mut">Menu Beta: ratings go to the kitchen's brand scorecard.</div>${rows}
      ${Object.keys(d).length ? `<button class="btn p block" style="margin-top:10px" data-act="rate-save" data-order="${o.order_id}">Save ratings</button>` : ''}</div>`;
  },

  // ---------- Campus Org: club dinner planner + GST invoice ----------
  ev: { venues: null, venue: null, slots: null, slot: null, events: [], invoice: null, club: '', party: 10, date: '', q: '' },
  async eventsMount(box) {
    const e = this.ev;
    if (!e.date) e.date = toLocalInput(new Date(Date.now() + 7 * 864e5)).slice(0, 10);
    try { e.events = (await api('GET', '/events')).events; } catch (x) { return box.innerHTML = errBox(x.message); }
    this.eventsRender(box);
  },
  eventsRender(box) {
    box = box || $('#sv'); const e = this.ev;
    if (e.invoice) return box.innerHTML = this.invoiceHtml(e.invoice);
    box.innerHTML = `<div class="stack-lg"><div><h1>Club events</h1><p class="mut">Plan a club dinner. Venues and slots come from Swiggy Dineout (simulated). You get a sample GST invoice.</p></div>
      <div class="card stack"><div class="grid2 sm1"><div><label>Club name</label><input data-input="ev-f" data-f="club" maxlength="60" value="${esc(e.club)}" placeholder="Robotics Club"></div>
        <div><label>Guests</label><input data-input="ev-f" data-f="party" type="number" min="2" max="200" value="${e.party}"></div></div>
        <div class="grid2 sm1"><div><label>Date</label><input data-input="ev-f" data-f="date" type="date" value="${esc(e.date)}"></div>
        <div><label>Cuisine or venue</label><input data-input="ev-f" data-f="q" value="${esc(e.q)}" placeholder="biryani, pizza…"></div></div>
        <button class="btn p block" data-act="ev-search">Find venues</button></div>
      ${e.venues ? `<div class="stack">${e.venues.map(v => `<div class="card ${e.venue?.id === v.id ? 'hl' : ''}"><div class="row between"><div><b>${esc(v.name)}</b><div class="sm mut">${esc(v.cuisine)} · ${esc(v.area)}</div></div>
        <div class="right"><div class="mono b">${inr(v.per_head_paise)}</div><div class="xs mut">per head</div></div></div>
        <button class="btn sm" style="margin-top:8px" data-act="ev-pick" data-id="${v.id}">${e.venue?.id === v.id ? 'Selected' : 'See slots'}</button></div>`).join('')}</div>` : ''}
      ${e.slots ? `<div class="card stack"><b>Available times on ${esc(e.date)}</b><div class="row wrap">${e.slots.map(s => `<button class="btn ${e.slot === s.time ? 'p' : ''}" ${s.seats < e.party ? 'disabled' : ''} data-act="ev-slot" data-time="${s.time}">${s.time} <span class="xs">· ${s.seats} seats</span></button>`).join('')}</div>
        ${e.slot ? `<button class="btn go block" data-act="ev-book">Book table (simulated)</button>` : ''}</div>` : ''}
      <div id="evmsg"></div>
      ${e.events.length ? `<div class="card"><h3>Your bookings</h3>${e.events.map(v => `<div class="row between sm" style="padding:8px 0;border-top:1px solid var(--line)"><span><b>${esc(v.club)}</b> · ${esc(v.venue)}<br><span class="mut">${esc(v.day)} ${esc(v.slot)} · ${plural(v.party, 'guest')}</span></span>
        <button class="btn sm" data-act="ev-inv" data-id="${v.id}">Invoice</button></div>`).join('')}</div>` : ''}</div>`;
    a11y();
  },
  invoiceHtml(v) {
    return `<div class="stack"><div class="row between noprint"><button class="link" data-act="ev-close">← Back</button><button class="btn p sm" data-act="ev-print">Print / save as PDF</button></div>
      <div class="invoice"><div class="row between"><h2>Tax invoice (sample)</h2><span class="badge am">SIMULATED</span></div>
      <p class="xs mut">${esc(v.notice)}</p>
      <div class="sm" style="margin:10px 0"><b>${esc(v.invoice_no)}</b> · booking ${esc(v.booking_ref)}<br>Bill to: <b>${esc(v.club)}</b><br>Seller GSTIN: ${esc(v.gstin)}</div>
      <table><tr><th>Item</th><th>Amount</th></tr>
      <tr><td>${esc(v.venue)} · ${esc(v.day)} ${esc(v.slot)}<br><span class="xs mut">${plural(v.party, 'guest')} × ${inr(v.per_head_paise)}</span></td><td class="mono">${inr(v.subtotal_paise)}</td></tr>
      <tr><td>CGST 2.5%</td><td class="mono">${inr(v.cgst_paise)}</td></tr><tr><td>SGST 2.5%</td><td class="mono">${inr(v.sgst_paise)}</td></tr>
      <tr><th>Total</th><th class="mono">${inr(v.total_paise)}</th></tr></table></div></div>`;
  }
};
Act['bd-on'] = () => { Layers.bds(Student.slot.id).on = true; Layers.redrawBd(); };
Act['bd-off'] = () => { Layers.bds(Student.slot.id).on = false; Layers.redrawBd(); };
Act['bd-search'] = () => Layers.bdSearch();
Act['bd-inc'] = el => { const s = Layers.bds(Student.slot.id); s.addons[el.dataset.sku] = Math.min(5, (s.addons[el.dataset.sku] || 0) + 1); Layers.redrawBd(); };
Act['bd-dec'] = el => { const s = Layers.bds(Student.slot.id), q = (s.addons[el.dataset.sku] || 0) - 1; q > 0 ? s.addons[el.dataset.sku] = q : delete s.addons[el.dataset.sku]; Layers.redrawBd(); };
Inputs['bd-f'] = el => { const s = Layers.bds(Student.slot.id); s[el.dataset.f] = el.dataset.f === 'split' ? +el.value : el.value; };
Act['bd-pay'] = async el => { try { await api('POST', `/my/orders/${el.dataset.order}/split/${el.dataset.idx}/pay`); toast('Share marked paid (demo)'); Student.loadOrders(true); } catch (e) { toast(e.message, 'err'); } };
Act.star = el => { (Layers.draft[el.dataset.order] ||= {})[el.dataset.k] = +el.dataset.n; Student.renderOrders(); };
Act['rate-save'] = async el => {
  const d = Layers.draft[el.dataset.order] || {};
  try { await api('POST', `/my/orders/${el.dataset.order}/rate`, { ratings: Object.entries(d).map(([k, n]) => ({ kitchen_id: +k, stars: n })) }); delete Layers.draft[el.dataset.order]; toast('Thanks! Rating saved.'); Student.loadOrders(true); }
  catch (e) { toast(e.message, 'err'); }
};
Inputs['ev-f'] = el => { const f = el.dataset.f; Layers.ev[f] = f === 'party' ? parseInt(el.value, 10) || 0 : el.value; if (f === 'date') { Layers.ev.slots = null; Layers.ev.slot = null; } };
Act['ev-search'] = async () => { const e = Layers.ev; try { e.venues = (await api('POST', '/mcp/dineout/search_restaurants_dineout', { query: e.q })).venues; e.venue = e.slots = e.slot = null; Layers.eventsRender(); } catch (x) { toast(x.message, 'err'); } };
Act['ev-pick'] = async el => { const e = Layers.ev; e.venue = e.venues.find(v => v.id === el.dataset.id); e.slot = null;
  try { e.slots = (await api('POST', '/mcp/dineout/get_available_slots', { venue_id: e.venue.id, date: e.date })).slots; Layers.eventsRender(); } catch (x) { toast(x.message, 'err'); } };
Act['ev-slot'] = el => { Layers.ev.slot = el.dataset.time; Layers.eventsRender(); };
Act['ev-book'] = async el => { const e = Layers.ev;
  await busy(el, async () => { try { const v = await api('POST', '/events', { club: e.club, venue_id: e.venue.id, day: e.date, slot: e.slot, party: e.party });
    e.invoice = v; e.venues = e.slots = e.venue = e.slot = null; toast('Table booked (simulated). Invoice ready.'); Layers.eventsRender(); }
    catch (x) { $('#evmsg').innerHTML = errBox(x.message); } }); };
Act['ev-inv'] = async el => { try { Layers.ev.invoice = await api('GET', `/events/${el.dataset.id}`); Layers.eventsRender(); } catch (x) { toast(x.message, 'err'); } };
Act['ev-close'] = () => { Layers.ev.invoice = null; Layers.eventsMount($('#sv')); };
Act['ev-print'] = () => window.print();
