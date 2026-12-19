// Small shared helpers: DOM, formatting, toasts, buttons, countdowns, click delegation.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
// minus sign goes BEFORE the rupee sign: -₹234, never ₹-234
const inr = p => (p < 0 ? '-' : '') + '₹' + (Math.abs(p) / 100).toLocaleString('en-IN', { minimumFractionDigits: p % 100 ? 2 : 0, maximumFractionDigits: 2 });
const plural = (n, w, pl) => `${n} ${n === 1 ? w : (pl || w + 's')}`;
const fmtKm = k => `${Math.round(k * 10) / 10} km`;
const stars = n => '★'.repeat(n) + '☆'.repeat(5 - n);
const toPaise = r => Math.round(parseFloat(r) * 100);

const fmtTime = s => new Date(s * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
const fmtDay = s => {
  const d = new Date(s * 1000), t = new Date(), tm = new Date(Date.now() + 864e5);
  if (d.toDateString() === t.toDateString()) return 'Today';
  if (d.toDateString() === tm.toDateString()) return 'Tomorrow';
  return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
};
const fmtWhen = s => `${fmtDay(s)}, ${fmtTime(s)}`;
const fmtLeft = sec => {
  if (sec <= 0) return 'closed';
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), x = sec % 60;
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m ${String(x).padStart(2, '0')}s`;
};
// datetime-local value for a Date (local time)
const toLocalInput = d => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);

function toast(msg, kind = 'ok') {
  const el = document.createElement('div');
  el.className = 'toast';
  el.style.background = kind === 'ok' ? '#15803D' : kind === 'warn' ? '#B45309' : '#B91C1C';
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => el.remove(), 3500);
}
async function busy(btn, fn) {
  if (!btn) return fn();
  btn.disabled = true; btn.classList.add('loading');
  try { return await fn(); } finally { btn.disabled = false; btn.classList.remove('loading'); }
}
const errBox = m => `<div class="err">${esc(m)}</div>`;
const okBox = m => `<div class="ok">${m}</div>`;
const waveBadge = s => s === 'open' ? '<span class="badge go">OPEN</span>' : s === 'locked' ? '<span class="badge am">LOCKED</span>' : `<span class="badge">${esc(s)}</span>`;

// Live countdowns: <span data-cd="epoch"></span>. Fires "cd-zero" (detail.epoch = that countdown) once when one reaches zero.
setInterval(() => $$('[data-cd]').forEach(el => {
  const left = Math.floor(el.dataset.cd - Date.now() / 1000);
  el.textContent = fmtLeft(left);
  if (left <= 0 && !el.dataset.fired) { el.dataset.fired = 1; document.dispatchEvent(new CustomEvent('cd-zero', { detail: { epoch: +el.dataset.cd } })); }
}), 1000);
const cd = epoch => `<span class="mono" data-cd="${epoch}">${fmtLeft(Math.floor(epoch - Date.now() / 1000))}</span>`;

// Click / submit / input delegation: elements declare data-act / data-form / data-input.
const Act = {}, Forms = {}, Inputs = {};
document.addEventListener('click', e => { const el = e.target.closest('[data-act]'); if (el && Act[el.dataset.act]) Act[el.dataset.act](el, e); });
document.addEventListener('submit', e => { const f = e.target.closest('[data-form]'); if (f && Forms[f.dataset.form]) { e.preventDefault(); Forms[f.dataset.form](f, e); } });
document.addEventListener('input', e => { const el = e.target.closest('[data-input]'); if (el && Inputs[el.dataset.input]) Inputs[el.dataset.input](el, e); });

// Accessibility: tie every <label> to its field, and give tab-like button groups tab roles. Runs after every render.
let _lid = 0;
function a11y() {
  $$('label:not([for])').forEach(l => {
    const f = l.nextElementSibling?.matches('input,select,textarea') ? l.nextElementSibling : l.parentElement?.querySelector('input,select,textarea');
    if (!f) return;
    if (!f.id) f.id = 'f' + (++_lid);
    l.htmlFor = f.id;
  });
  $$('.seg,.tabs,.tabbar').forEach(g => {
    g.setAttribute('role', 'tablist');
    $$('button', g).forEach(b => { b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', b.classList.contains('on') ? 'true' : 'false'); });
  });
}
