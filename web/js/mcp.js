// MCP drawer: shows every (simulated) Swiggy MCP call Campus Nights makes, and which tools are real vs proposed.
// Nothing here talks to Swiggy. The server records what it WOULD send, using real tool names.
const McpLog = {
  open: false, tab: 'calls', calls: [], tools: [], timer: null, expanded: new Set(), pending: null,
  toggle() {
    this.open = !this.open;
    const d = $('#mcp'); d.hidden = !this.open;
    clearInterval(this.timer);
    if (this.open) { this.load(); this.timer = setInterval(() => this.load(), 4000); }
  },
  bump() { if (!this.open) return; clearTimeout(this.pending); this.pending = setTimeout(() => this.load(), 500); },   // refresh soon after any action
  async load() {
    try {
      const [l, t] = await Promise.all([api('GET', '/mcp/log'), this.tools.length ? { tools: this.tools } : api('GET', '/mcp/tools')]);
      this.calls = l.calls; this.tools = t.tools; this.render();
    } catch { /* drawer is optional: never block the app */ }
  },
  badge(tag) { return tag === 'existing' ? '<span class="badge ex">EXISTING MCP · simulated</span>' : '<span class="badge pr">PROPOSED · Campus Nights</span>'; },
  render() {
    const d = $('#mcp'); if (!this.open) return;
    const ago = t => { const s = Math.max(0, Math.round(Date.now() / 1000 - t)); return s < 60 ? `${s}s ago` : `${Math.floor(s / 60)}m ago`; };
    const calls = this.calls.length ? this.calls.map(c => `<div class="call"><div class="hd" data-act="mcp-exp" data-id="${c.id}">${this.badge(c.tag)}
        <b class="mono">${esc(c.tool)}</b><span class="mut">${esc(c.server)}${c.user === 'system' ? ' · system' : ''} · ${ago(c.ts)}</span></div>
        ${this.expanded.has(String(c.id)) ? `<pre>request  ${esc(JSON.stringify(c.args, null, 1))}\nresponse ${esc(JSON.stringify(c.data, null, 1))}</pre>` : ''}</div>`).join('')
      : '<div class="empty"><b>No calls yet</b>Browse the menu or place an order and the calls appear here.</div>';
    const rows = s => this.tools.filter(t => t.server === s).map(t => `<div class="call"><div class="hd">${this.badge(t.tag)} <b class="mono">${esc(t.tool)}</b></div><div class="mut" style="margin-top:3px">${esc(t.about)}</div></div>`).join('');
    d.innerHTML = `<div class="row between"><h3>Swiggy MCP log</h3><button class="btn sm" data-act="mcp-toggle">Close</button></div>
      <p class="xs mut" style="margin:6px 0 10px"><b>Simulated.</b> Nothing is sent to mcp.swiggy.com. <span class="badge ex">EXISTING</span> is a real Swiggy tool name. <span class="badge pr">PROPOSED</span> is a Campus Nights idea Swiggy MCP does not offer today.</p>
      <div class="seg"><button class="${this.tab === 'calls' ? 'on' : ''}" data-act="mcp-tab" data-tab="calls">Live calls</button><button class="${this.tab === 'map' ? 'on' : ''}" data-act="mcp-tab" data-tab="map">Tool map</button></div>
      ${this.tab === 'calls' ? calls : `<h3 style="margin-top:12px">Swiggy Food</h3>${rows('food')}<h3 style="margin-top:12px">Swiggy Instamart</h3>${rows('instamart')}<h3 style="margin-top:12px">Swiggy Dineout</h3>${rows('dineout')}
        <h3 style="margin-top:12px">Campus Nights (proposed)</h3>${rows('campus')}
        <p class="xs mut" style="margin-top:10px">Real-server limits that shaped this design: a Food cart holds one restaurant, v1 payment is cash-on-delivery, and carts are capped at ₹1000.</p>`}`;
    a11y();
  }
};
Act['mcp-toggle'] = () => McpLog.toggle();
Act['mcp-tab'] = el => { McpLog.tab = el.dataset.tab; McpLog.render(); };
Act['mcp-exp'] = el => { const id = el.dataset.id; McpLog.expanded.has(id) ? McpLog.expanded.delete(id) : McpLog.expanded.add(id); McpLog.render(); };
