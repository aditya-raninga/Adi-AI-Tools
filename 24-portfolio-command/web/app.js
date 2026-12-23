/* Portfolio Command web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (h() builds text nodes); innerHTML is never used.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab,
 * and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'portfoliocommand.session';
  var S = { token: '', status: null, b: null, tab: 'portfolio', scen: 'My plan', brief: null, briefLoading: false, filter: 'all' };
  var ORDER = ['kill', 'pause', 'fix', 'review', 'continue'];
  var revision = 0, askRequest = 0, briefRequest = 0, drawerId = null;

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'style') el.setAttribute('style', v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, '');
      else el.setAttribute(k, String(v));
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    if (typeof c === 'string' || typeof c === 'number') { el.appendChild(document.createTextNode(String(c))); return; }
    el.appendChild(c);
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function svg(tag, attrs) { var el = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) el.setAttribute(k, attrs[k]); return el; }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function toast(m, err) { var t = $('toast'); t.textContent = m; t.className = 'toast' + (err ? ' err' : ''); clearTimeout(toast._t); toast._t = setTimeout(function () { t.className = 'toast hidden'; }, err ? 6000 : 3500); }
  function money(v) { if (v === null || v === undefined) return '–'; var s = S.b.symbol; var a = Math.abs(v); return (v < 0 ? '−' : '') + s + (a >= 1e6 ? (a / 1e6).toFixed(2) + 'M' : a >= 1e3 ? Math.round(a / 1e3) + 'k' : Math.round(a)); }
  function pct(v) { return v === null || v === undefined ? '–' : Math.round(v * 100) + '%'; }
  function utilisation(v) { return v === null || v === undefined ? 'n/a' : Math.round(v) + '%'; }
  function proj(id) { return S.b.projects.find(function (p) { return p.id === id; }); }
  function choiceOf(p) { var sc = S.b.scenarios[S.scen] || S.b.scenarios['My plan']; return sc.choices[p.id]; }

  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || ''), tm = /[#&]tab=(\w+)/.exec(location.hash || '');
    if (tm) S.tab = tm[1];
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    if (!S.token) { $('view').appendChild(h('div', { class: 'pad' }, 'Open the link printed in the terminal (it contains this session\'s key).')); return; }
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); ask($('ask-input').value); });
    $('btn-export').addEventListener('click', function () { api('POST', 'export', {}).then(function (r) { var a = h('a', { href: r.url, download: '' }); document.body.appendChild(a); a.click(); a.remove(); toast('Exported to ' + r.file); }).catch(function (e) { toast(e.message, true); }); });
    $('btn-import').addEventListener('click', openImport);
    $('btn-scen').addEventListener('click', newScenario);
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (b) { b.addEventListener('click', function () { S.tab = b.getAttribute('data-tab'); render(); }); });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') { closeDrawer(); closeModal(); }
    });
    api('GET', 'status').then(function (st) { S.status = st; badge(); return reload(); }).catch(function (e) { toast(e.message, true); });
  }
  function badge() {
    var b = $('ai-badge'), ai = S.status.ai;
    b.className = 'badge ' + (ai === 'live' ? 'live' : ai === 'saved' ? 'saved' : '');
    b.textContent = ai === 'live' ? 'Claude live' : ai === 'saved' ? 'AI: saved example' : 'AI off · maths only';
  }
  function reload(keepBrief) {
    var request = ++revision;
    askRequest++; briefRequest++; S.briefLoading = false;
    $('answer').classList.add('hidden');
    return api('GET', 'board').then(function (b) {
      if (request !== revision) return;
      S.b = b; if (!keepBrief) S.brief = null;
      if (!b.scenarios[S.scen]) S.scen = 'My plan';
      render();
      if (drawerId) { if (proj(drawerId)) openProject(drawerId); else closeDrawer(); }
    });
  }

  function render() {
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (x) { x.classList.toggle('on', x.getAttribute('data-tab') === S.tab); });
    var b = S.b;
    $('t-name').textContent = b.name;
    $('t-sub').textContent = (S.status.demo ? 'Demo · ' : '') + b.projects.length + ' projects · capacity ' + b.capacity + ' people · scenario: ' + S.scen;
    renderSide(); renderKpis(); renderTools(); renderView();
  }
  function renderSide() {
    var box = clear($('scen-list'));
    Object.keys(S.b.scenarios).forEach(function (n) {
      var s = S.b.scenarios[n];
      box.appendChild(h('button', { class: 'scenitem' + (n === S.scen ? ' on' : ''), onclick: function () { S.scen = n; render(); } },
        h('span', null, n), h('span', { style: 'color:var(--muted);font-size:12px' }, Math.round(s.utilisation) + '% · ' + money(s.value))));
    });
    var g = clear($('goals'));
    S.b.goals.forEach(function (x) { g.appendChild(h('div', { class: 'goal' + (x.current ? '' : ' retired') }, h('span', null, x.name), h('span', null, x.current ? '★'.repeat(x.weight) : 'retired'))); });
    var foot = clear($('side-foot'));
    foot.appendChild(h('div', null, S.status.demo ? 'Demo: Brightwork Studio (fictional). Edits last for this session.' : 'Saved in my_data/portfolio.json'));
    (S.status.suggested_questions || []).forEach(function (q) { foot.appendChild(h('span', { class: 'chip', onclick: function () { ask(q); } }, q)); });
  }
  function kpi(k, v, d, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v), h('div', { class: 'd' }, d)); }
  function renderKpis() {
    var b = S.b, asis = b.scenarios['As is'], cur = b.scenarios[S.scen], n = b.headline_numbers, box = clear($('kpis'));
    box.appendChild(kpi('Capacity booked today', utilisation(asis.utilisation), asis.fte + ' of ' + b.capacity + ' people', asis.utilisation > 100 ? 'bad' : 'good'));
    box.appendChild(kpi(S.scen, utilisation(cur.utilisation), cur.fte + ' people · ' + cur.funded + ' new funded', cur.utilisation > 100 ? 'bad' : 'good'));
    box.appendChild(kpi('Calls', n.kill + ' kill · ' + n.pause + ' pause', n.fix + ' to fix', n.kill ? 'bad' : 'good'));
    box.appendChild(kpi('Freed by ' + S.scen, cur.freed_fte + ' people', money(cur.budget_saved) + ' of budget not yet spent', 'good'));
    box.appendChild(kpi('Risk-adjusted value', money(cur.value), money(cur.budget) + ' to spend · ' + (cur.value_per_dollar || 0) + ' per $', 'warn'));
  }
  function renderTools() {
    var box = clear($('tab-tools'));
    if (S.tab === 'portfolio') {
      ['all', 'kill', 'pause', 'fix', 'continue'].forEach(function (f) { box.appendChild(h('button', { class: 'rolechip' + (S.filter === f ? ' on' : ''), onclick: function () { S.filter = f; renderTools(); renderView(); } }, f === 'all' ? 'All calls' : f)); });
    }
  }
  function renderView() {
    var v = clear($('view'));
    if (S.tab === 'portfolio') v.appendChild(table());
    else if (S.tab === 'matrix') v.appendChild(matrix());
    else if (S.tab === 'queue') v.appendChild(queue());
    else if (S.tab === 'scenarios') v.appendChild(scenarios());
    else v.appendChild(briefView());
  }

  function choiceSelect(p) {
    var opts = p.stage === 'proposed' ? ['fund', 'hold'] : ['continue', 'fix', 'pause', 'kill'];
    var fixed = S.scen === 'As is' || S.scen === 'Recommended';
    var cur = choiceOf(p) || (p.stage === 'proposed' ? 'hold' : p.decision);
    if (fixed) return h('span', { class: 'dec ' + cur }, cur);
    var s = h('select', { class: 'mini' });
    opts.forEach(function (o) { var op = h('option', { value: o }, o); if (o === cur) op.selected = true; s.appendChild(op); });
    s.addEventListener('click', function (e) { e.stopPropagation(); });
    s.addEventListener('change', function () { api('POST', 'choice', { scenario: S.scen, project: p.id, choice: s.value }).then(function () { reload(true); }).catch(function (e) { toast(e.message, true); }); });
    return s;
  }

  // ------------------------------------------------------------------ portfolio table
  function table() {
    var wrap = h('div', { class: 'pad' });
    var act = S.b.projects.filter(function (p) { return p.stage !== 'proposed' && (S.filter === 'all' || p.decision === S.filter); })
      .sort(function (a, c) { return ORDER.indexOf(a.decision) - ORDER.indexOf(c.decision) || c.score - a.score; });
    var card = h('div', { class: 'card' }, h('h3', null, 'Active projects'), h('div', { class: 'sub' }, 'The call is computed in code from fit with current goals, delivery odds and forward value for money (money already spent is ignored). Change a choice in your own scenario on the right.'));
    var t = h('table', { class: 'plain' });
    t.appendChild(h('thead', null, h('tr', null, ['Call', 'Project', 'Score', 'Fit', 'Odds', 'Left to spend', 'Risk-adj. value', 'Ratio', 'People', 'Sensitive', S.scen].map(function (c, i) { return h('th', { class: i >= 4 && i <= 8 ? 'num' : '' }, c); }))));
    var tb = h('tbody');
    act.forEach(function (p) {
      tb.appendChild(h('tr', { class: 'row', onclick: function () { openProject(p.id); } },
        h('td', null, h('span', { class: 'dec ' + p.decision }, p.decision)),
        h('td', null, h('b', null, p.id + ' ' + p.name), h('div', { style: 'font-size:12px;color:var(--muted)' }, (p.client || 'Internal') + (p.mandatory ? ' · required' : ''))),
        h('td', null, h('span', { class: 'sbar' }, h('i', { style: 'width:' + p.score + '%' })), Math.round(p.score)),
        h('td', null, p.fit || '?'), h('td', { class: 'num' }, pct(p.odds_calc)), h('td', { class: 'num' }, money(p.remaining)), h('td', { class: 'num' }, money(p.risk_value)),
        h('td', { class: 'num', style: 'color:' + (p.ratio < 1 ? 'var(--over)' : p.ratio < 1.5 ? 'var(--accent)' : 'var(--ok)') }, p.ratio === null ? '–' : p.ratio.toFixed(1) + '×'),
        h('td', { class: 'num' }, p.fte), h('td', null, p.flips.length ? h('span', { class: 'pill high', title: p.flips.map(function (f) { return f.knob + ' ' + f.change + ' → ' + f.flips_to; }).join('\n') }, 'close call') : ''),
        h('td', null, choiceSelect(p))));
    });
    t.appendChild(tb); card.appendChild(t); wrap.appendChild(card);
    return wrap;
  }

  // ------------------------------------------------------------------ matrix
  function matrix() {
    var wrap = h('div', { class: 'pad matrix' }), W = 1000, H = 560, L = 70, B = 50;
    var card = h('div', { class: 'card' }, h('h3', null, 'Value for money against delivery odds'), h('div', { class: 'sub' }, 'Bubble size: budget left to spend. Colour: the call. Top right earns its place; bottom left is where money goes to die.'));
    var sv = svg('svg', { viewBox: '0 0 ' + W + ' ' + H });
    var maxR = 4;
    function X(o) { return L + o * (W - L - 20); }
    function Y(r) { return H - B - Math.min(r, maxR) / maxR * (H - B - 20); }
    sv.appendChild(svg('rect', { x: X(0), y: Y(maxR), width: X(0.6) - X(0), height: Y(1) - Y(maxR), fill: 'rgba(245,158,11,0.05)' }));
    sv.appendChild(svg('rect', { x: X(0), y: Y(1), width: X(1) - X(0), height: Y(0) - Y(1), fill: 'rgba(239,68,68,0.06)' }));
    [0, 1, 1.5, 2, 3, 4].forEach(function (r) {
      sv.appendChild(svg('line', { x1: X(0), x2: X(1), y1: Y(r), y2: Y(r), stroke: r === 1 ? 'rgba(239,68,68,.5)' : '#262a33', 'stroke-dasharray': r === 1 ? '5 4' : '' }));
      var t = svg('text', { x: L - 10, y: Y(r) + 4, fill: '#7a8090', 'font-size': 12, 'text-anchor': 'end' }); t.textContent = r + '×'; sv.appendChild(t);
    });
    [0, 0.2, 0.4, 0.6, 0.8, 1].forEach(function (o) {
      sv.appendChild(svg('line', { x1: X(o), x2: X(o), y1: Y(maxR), y2: Y(0), stroke: o === 0.6 ? 'rgba(245,158,11,.4)' : '#262a33', 'stroke-dasharray': o === 0.6 ? '5 4' : '' }));
      var t = svg('text', { x: X(o), y: H - B + 20, fill: '#7a8090', 'font-size': 12, 'text-anchor': 'middle' }); t.textContent = Math.round(o * 100) + '%'; sv.appendChild(t);
    });
    var xl = svg('text', { x: (W + L) / 2, y: H - 8, fill: '#aeb3bf', 'font-size': 13, 'text-anchor': 'middle' }); xl.textContent = 'Delivery odds'; sv.appendChild(xl);
    var yl = svg('text', { x: 16, y: H / 2, fill: '#aeb3bf', 'font-size': 13, transform: 'rotate(-90 16 ' + H / 2 + ')', 'text-anchor': 'middle' }); yl.textContent = 'Risk-adjusted value ÷ budget left'; sv.appendChild(yl);
    var col = { continue: '#4ade80', fix: '#fbbf24', pause: '#cbd5e1', kill: '#f87171', review: '#93c5fd' };
    var placed = [], labels = svg('g', { 'pointer-events': 'none' });
    var maxB = Math.max.apply(null, S.b.projects.map(function (p) { return p.remaining || 0; }).concat([1]));
    S.b.projects.filter(function (p) { return p.stage !== 'proposed' && p.ratio !== null && p.ratio !== undefined; }).sort(function (a, c) { return c.ratio - a.ratio; }).forEach(function (p) {
      var r = 10 + 34 * Math.sqrt((p.remaining || 0) / maxB), cx = X(p.odds_calc), cy = Y(p.ratio);
      var g = svg('g', { style: 'cursor:pointer' });
      g.appendChild(svg('circle', { cx: cx, cy: cy, r: r, fill: col[p.decision], 'fill-opacity': 0.28, stroke: col[p.decision], 'stroke-width': 2 }));
      var t = svg('text', { x: cx, y: cy + 4, fill: '#ecedf0', 'font-size': 12, 'font-weight': 700, 'text-anchor': 'middle' }); t.textContent = p.id; g.appendChild(t);
      var lx = cx + r + 6, ly = cy + 4, wl = p.name.length * 6.6;
      for (var tries = 0; tries < 12 && placed.some(function (b) { return lx < b.x + b.w && lx + wl > b.x && Math.abs(ly - b.y) < 15; }); tries++) ly += (tries % 2 ? -1 : 1) * 16 * (tries + 1);
      placed.push({ x: lx, y: ly, w: wl });
      if (Math.abs(ly - cy - 4) > 2) labels.appendChild(svg('line', { x1: cx + r * 0.7, y1: cy, x2: lx - 2, y2: ly - 4, stroke: '#4b5160' }));
      var t2 = svg('text', { x: lx, y: ly, fill: '#aeb3bf', 'font-size': 12 }); t2.textContent = p.name; labels.appendChild(t2);
      g.addEventListener('click', function () { openProject(p.id); });
      sv.appendChild(g);
    });
    sv.appendChild(labels);
    card.appendChild(sv); wrap.appendChild(card);
    return wrap;
  }

  // ------------------------------------------------------------------ queue
  function queue() {
    var b = S.b, wrap = h('div', { class: 'pad' }), q = b.queue;
    var card = h('div', { class: 'card' }, h('h3', null, 'What to start next'),
      h('div', { class: 'sub' }, 'Ranked by CD3: cost of delay per week divided by weeks to deliver. Funded in that order while the people fit in the capacity left after the calls (dashed line). Doing the queue in CD3 order instead of the order it was submitted saves ' +
        money(q.waiting_cost_submitted - q.waiting_cost_cd3) + ' of value lost while waiting over the next year (' + money(q.waiting_cost_submitted) + ' → ' + money(q.waiting_cost_cd3) + ').'));
    var t = h('table', { class: 'plain' });
    t.appendChild(h('thead', null, h('tr', null, ['#', 'Project', 'Urgency', 'Cost of delay / month', 'A month late costs', 'Weeks', 'People', 'Budget', 'CD3', S.scen].map(function (c, i) { return h('th', { class: i >= 3 && i <= 8 ? 'num' : '' }, c); }))));
    var tb = h('tbody'), crossed = false, maxCd3 = 1;
    b.queue_order.forEach(function (id) { maxCd3 = Math.max(maxCd3, proj(id).queue.cd3); });
    b.queue_order.forEach(function (id) {
      var p = proj(id), r = p.queue;
      var line = !crossed && !r.funded; if (line) crossed = true;
      tb.appendChild(h('tr', { class: 'row' + (line ? ' fundline' : ''), onclick: function () { openProject(id); } }, h('td', null, r.rank),
        h('td', null, h('b', null, p.id + ' ' + p.name), h('div', { style: 'font-size:12px;color:var(--muted)' }, (p.client || 'Internal') + (r.funded ? ' · funded in Recommended' : ' · waits'))),
        h('td', null, p.urgency + (p.deadline ? ' (' + p.deadline + ')' : '')), h('td', { class: 'num' }, money(r.cod_month)), h('td', { class: 'num', title: r.month_delay_why }, money(r.month_delay)),
        h('td', { class: 'num' }, p.weeks), h('td', { class: 'num' }, p.fte), h('td', { class: 'num' }, money(p.remaining)),
        h('td', { class: 'num' }, h('span', { class: 'sbar' }, h('i', { style: 'width:' + (100 * r.cd3 / maxCd3) + '%' })), Math.round(r.cd3)), h('td', null, choiceSelect(p))));
    });
    t.appendChild(tb); card.appendChild(t); wrap.appendChild(card);
    return wrap;
  }

  // ------------------------------------------------------------------ scenarios
  function scenarios() {
    var b = S.b, names = Object.keys(b.scenarios), wrap = h('div', { class: 'pad' });
    var rows = [['People booked', 'fte', function (v) { return v + ' of ' + b.capacity; }, -1], ['Capacity used', 'utilisation', utilisation, 0],
      ['Budget to spend', 'budget', money, -1], ['Risk-adjusted value', 'value', money, 1], ['Value per $ spent', 'value_per_dollar', function (v) { return v === null ? '–' : v.toFixed(2); }, 1],
      ['People freed', 'freed_fte', function (v) { return v; }, 1], ['Budget saved', 'budget_saved', money, 1], ['New projects funded', 'funded', function (v) { return v; }, 1],
      ['Waiting cost / month', 'waiting_cost_month', money, -1], ['Projects stopped', 'stopped', function (v) { return v; }, 0]];
    var grid = h('div', { class: 'scen', style: '--n:' + names.length });
    grid.appendChild(h('div', { class: 'hd' }, 'Compare'));
    names.forEach(function (n) { grid.appendChild(h('div', { class: 'hd' }, n, n === S.scen ? ' ●' : '')); });
    rows.forEach(function (r) {
      grid.appendChild(h('div', { class: 'lbl' }, r[0]));
      var vals = names.map(function (n) { return b.scenarios[n][r[1]]; });
      var best = r[3] === 0 ? null : (r[3] > 0 ? Math.max.apply(null, vals) : Math.min.apply(null, vals));
      vals.forEach(function (v) { grid.appendChild(h('div', { class: best !== null && v === best ? 'best' : '' }, r[2](v))); });
    });
    var card = h('div', { class: 'card' }, h('h3', null, 'Scenario compare'), h('div', { class: 'sub' }, 'As is: everything carries on, nothing new starts. Recommended: the computed calls, plus the queue funded by CD3 into the capacity freed. My plan and your own scenarios: change any choice in the Portfolio or Queue tab.'), grid);
    if (S.scen !== 'As is' && S.scen !== 'Recommended' && S.scen !== 'My plan') card.appendChild(h('button', { class: 'btn small danger', style: 'margin-top:12px', onclick: function () { api('POST', 'scenario/delete', { name: S.scen }).then(function () { S.scen = 'My plan'; reload(true); }); } }, 'Delete ' + S.scen));
    wrap.appendChild(card);
    var diff = h('div', { class: 'card' }, h('h3', null, 'Where ' + S.scen + ' differs from As is'));
    var asis = b.scenarios['As is'].choices, cur = b.scenarios[S.scen].choices, any = false;
    b.projects.forEach(function (p) {
      if ((asis[p.id] || '') !== (cur[p.id] || '')) { any = true; diff.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'grow' }, p.id + ' ' + p.name), h('span', { class: 'dec ' + asis[p.id] }, asis[p.id]), ' → ', h('span', { class: 'dec ' + cur[p.id] }, cur[p.id]))); }
    });
    if (!any) diff.appendChild(h('div', { class: 'sub' }, 'No differences.'));
    wrap.appendChild(diff);
    return wrap;
  }

  // ------------------------------------------------------------------ brief
  function briefView() {
    var wrap = h('div', { class: 'pad brief' });
    if (!S.brief) {
      if (!S.briefLoading) {
        S.briefLoading = true;
        var request = ++briefRequest;
        api('GET', 'brief').then(function (x) {
          if (request !== briefRequest) return;
          S.brief = x; S.briefLoading = false; if (S.tab === 'brief') renderView();
        }).catch(function (e) { if (request === briefRequest) { S.briefLoading = false; toast(e.message, true); } });
      }
      wrap.appendChild(h('div', { class: 'card' }, h('span', { class: 'spin' }), ' Writing the decision brief…'));
      return wrap;
    }
    var b = S.brief;
    var mode = { claude: 'Written by Claude, every number checked against the portfolio', saved: 'Saved Claude example (demo), checked like a live answer', rules: 'Computed summary (no Claude)' }[b.mode];
    var c = h('div', { class: 'card' }, h('div', { class: 'eyebrow' }, mode), h('div', { class: 'headline' }, b.headline), h('p', null, b.summary));
    if (b.note) c.appendChild(h('div', { class: 'note' }, b.note));
    wrap.appendChild(c);
    var cols = h('div', { class: 'cols' }), l = h('div', { class: 'card' }, h('h3', null, 'The calls')), r = h('div');
    (b.calls || []).forEach(function (x) {
      var p = proj(x.project_id); if (!p) return;
      var d = p.stage === 'proposed' ? (p.queue && p.queue.funded ? 'fund' : 'hold') : p.decision;
      l.appendChild(h('div', { class: 'alloc', style: 'align-items:flex-start;cursor:pointer', onclick: function () { openProject(p.id); } }, h('span', { class: 'dec ' + d, style: 'margin-top:2px' }, d),
        h('div', { class: 'grow' }, h('b', null, p.id + ' ' + p.name), h('div', { style: 'color:var(--text-2)' }, x.note), x.quote ? h('div', { class: 'quote' }, '“' + x.quote + '”') : null)));
    });
    if (b.scenario_advice) r.appendChild(h('div', { class: 'card' }, h('h3', null, 'Scenarios'), h('p', null, b.scenario_advice)));
    var rk = h('div', { class: 'card' }, h('h3', null, 'Risks'));
    (b.risks || []).forEach(function (x) { rk.appendChild(h('p', null, x)); });
    r.appendChild(rk);
    cols.appendChild(l); cols.appendChild(r); wrap.appendChild(cols);
    return wrap;
  }

  // ------------------------------------------------------------------ drawer
  function closeDrawer() { drawerId = null; $('drawer').classList.add('hidden'); $('app').classList.remove('with-drawer'); }
  function openProject(id) {
    var p = proj(id); if (!p) return;
    drawerId = id;
    var d = clear($('drawer')); $('drawer').classList.remove('hidden'); $('app').classList.add('with-drawer');
    var dec = p.stage === 'proposed' ? (p.queue.funded ? 'fund' : 'hold') : p.decision;
    d.appendChild(h('div', { style: 'display:flex;justify-content:space-between' }, h('span', { class: 'dec ' + dec }, dec), h('button', { class: 'btn small ghost', onclick: closeDrawer }, 'Close')));
    d.appendChild(h('h2', null, p.id + ' ' + p.name));
    d.appendChild(h('div', { style: 'color:var(--muted);font-size:12px' }, (p.client || 'Internal') + ' · sponsor ' + (p.sponsor || '–') + ' · ' + (p.goal || 'no goal linked')));
    if (p.reasons) { d.appendChild(h('div', { class: 'section-t' }, 'Why')); p.reasons.forEach(function (r) { d.appendChild(h('p', { style: 'margin:4px 0;color:var(--text-2)' }, r)); }); }
    if (p.stage !== 'proposed') {
      d.appendChild(h('div', { class: 'section-t' }, 'Numbers'));
      [['Score', Math.round(p.score) + ' (rank ' + p.rank + ')'], ['Fit', (p.fit || '?') + ': ' + p.fit_why], ['Delivery odds', pct(p.odds_calc) + ': ' + p.odds_why],
        ['Left to spend', money(p.remaining)], ['Risk-adjusted value', money(p.risk_value)], ['Already spent (ignored)', money(p.spent)], ['People', p.fte]].forEach(function (x) {
        d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'grow sub' }, x[0]), h('span', { style: 'text-align:right;max-width:240px' }, x[1])));
      });
      d.appendChild(h('div', { class: 'section-t' }, 'Sensitivity'));
      if (!p.flips.length) d.appendChild(h('div', { class: 'sub' }, 'No single hand-set constant moved by 20% changes this call.'));
      p.flips.forEach(function (f) { d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'grow' }, f.knob + ' ' + f.change + ' (' + f.from_value + ' → ' + f.to_value + ')'), h('span', { class: 'dec ' + f.flips_to }, f.flips_to))); });
    } else {
      var r = p.queue;
      d.appendChild(h('div', { class: 'section-t' }, 'Cost of delay'));
      [['CD3 rank', r.rank], ['CD3', Math.round(r.cd3)], ['Cost of delay a month', money(r.cod_month)], ['A month late costs', money(r.month_delay) + ' (' + r.month_delay_why + ')'], ['Weeks', p.weeks], ['People', p.fte], ['Budget', money(p.remaining)]].forEach(function (x) {
        d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'grow sub' }, x[0]), h('span', null, x[1])));
      });
    }
    if (p.note) { d.appendChild(h('div', { class: 'section-t' }, 'Sponsor note')); d.appendChild(h('div', { class: 'quote' }, p.note)); }
    d.appendChild(h('div', { class: 'section-t' }, 'Update the inputs'));
    var st = h('input', { type: 'text', value: p.status }), od = h('input', { type: 'number', min: 0, max: 100, value: p.odds === null ? '' : Math.round(p.odds * 100), placeholder: 'from status' });
    var rm = h('input', { type: 'number', min: 0, value: p.remaining === null ? '' : p.remaining }), vl = h('input', { type: 'number', min: 0, value: p.value === null ? '' : p.value });
    var ft = h('input', { type: 'number', min: 0, step: 0.5, value: p.fte }), nt = h('input', { type: 'text', value: p.note });
    d.appendChild(h('div', { class: 'form' }, h('div', null, h('span', { class: 'lab' }, 'Status'), st), h('div', null, h('span', { class: 'lab' }, 'Delivery odds % (blank = from status)'), od),
      h('div', null, h('span', { class: 'lab' }, 'Budget left'), rm), h('div', null, h('span', { class: 'lab' }, 'Expected value'), vl), h('div', null, h('span', { class: 'lab' }, 'People'), ft),
      h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Sponsor note'), nt)));
    d.appendChild(h('div', { style: 'margin-top:12px' }, h('button', { class: 'btn primary', onclick: function () {
      api('POST', 'project/' + encodeURIComponent(p.id), { fields: { status: st.value, odds: od.value === '' ? '' : +od.value / 100, remaining: rm.value === '' ? '' : +rm.value, value: vl.value === '' ? '' : +vl.value, fte: +ft.value || 0, note: nt.value } })
        .then(function () { toast('Recalculated.'); reload(); }).catch(function (e) { toast(e.message, true); });
    } }, 'Save and recalculate')));
  }

  // ------------------------------------------------------------------ modals, ask
  function closeModal() { $('modal').classList.add('hidden'); clear($('modal')); }
  function modal(content) { var m = clear($('modal')); m.classList.remove('hidden'); m.appendChild(h('div', { class: 'dialog' }, content)); m.onclick = function (e) { if (e.target === m) closeModal(); }; }
  function newScenario() {
    var nm = h('input', { type: 'text', placeholder: 'e.g. Keep the London office' });
    var base = h('select'); Object.keys(S.b.scenarios).forEach(function (n) { var o = h('option', { value: n }, n); if (n === 'Recommended') o.selected = true; base.appendChild(o); });
    var go = h('button', { class: 'btn primary' }, 'Create');
    go.addEventListener('click', function () { api('POST', 'scenario', { name: nm.value, base: base.value }).then(function () { S.scen = nm.value.trim(); closeModal(); reload(true); }).catch(function (e) { toast(e.message, true); }); });
    modal([h('h2', null, 'New scenario'), h('div', { class: 'sub' }, 'Start from an existing set of choices, then change any project in the Portfolio or Queue tab.'),
      h('div', { class: 'form' }, h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Name'), nm), h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Start from'), base)),
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Cancel'), go)]);
  }
  function openImport() {
    var file = h('input', { type: 'file', accept: '.csv,.json' });
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return;
      var rd = new FileReader();
      rd.onload = function () { api('POST', 'import', { kind: /\.json$/i.test(f.name) ? 'json' : 'csv', content: String(rd.result) }).then(function (r) { closeModal(); toast('Imported ' + r.projects + ' projects.'); S.scen = 'My plan'; reload(); }).catch(function (e) { toast(e.message, true); }); };
      rd.readAsText(f);
    });
    var as = h('button', { class: 'btn', disabled: !S.status.asana.configured }, S.status.demo ? 'Import an Asana portfolio (demo recording)' : 'Import from Asana (read-only)');
    as.addEventListener('click', function () { as.disabled = true; api('POST', 'import/asana', {}).then(function (r) { closeModal(); toast('Read ' + r.projects + ' projects from Asana.'); reload(); }).catch(function (e) { as.disabled = false; toast(e.message, true); }); });
    modal([h('h2', null, 'Import'), h('div', { class: 'sub' }, 'A CSV from any PPM tool or spreadsheet (headers are matched loosely; see ', h('a', { href: '/templates/projects_template.csv', style: 'color:var(--accent)' }, 'projects_template.csv'), '), or this tool\'s JSON. Replaces the current portfolio.'),
      file, h('div', { class: 'section-t' }, 'Or read an Asana portfolio'), h('div', { class: 'sub' }, 'Projects, owners, dates, status updates and custom fields (budget, value, FTE...). GET requests only: nothing in Asana changes.'), as,
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Close'))]);
  }
  function ask(q) {
    q = (q || '').trim(); if (!q) return;
    var request = ++askRequest;
    $('ask-input').value = q;
    var box = clear($('answer')); box.classList.remove('hidden');
    box.appendChild(h('div', { class: 'a-body' }, h('span', { class: 'spin' }), ' Working it out…'));
    api('POST', 'ask', { question: q }).then(function (r) {
      if (request !== askRequest) return;
      clear(box);
      var meta = { claude: 'Claude, checked against the portfolio', saved: 'Saved Claude example (demo)', rules: 'Computed from the portfolio' }[r.mode] || '';
      box.appendChild(h('div', { class: 'a-body' }, h('div', null, r.answer), h('div', null, (r.project_ids || []).map(function (id) { return h('span', { class: 'chip', onclick: function () { openProject(id); } }, id); })),
        h('div', { class: 'a-meta' }, meta + (r.note ? ' · ' + r.note : ''))));
      box.appendChild(h('button', { class: 'btn small ghost', onclick: function () { askRequest++; box.classList.add('hidden'); } }, '×'));
    }).catch(function (e) { if (request === askRequest) clear(box).appendChild(h('div', null, e.message)); });
  }

  boot();
})();
