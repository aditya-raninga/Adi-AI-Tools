/* Runway web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (never innerHTML): client names and invoice text are untrusted.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and is sent as
 * X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'runway.session';
  var S = { token: '', data: null, status: null, view: 'forecast', week: null, sel: null, tone: null, scen: null, scenOut: null, afford: null };
  var VIEWS = [{ id: 'forecast', label: 'Cash forecast', icon: 'chart' }, { id: 'scenarios', label: 'Scenarios & hiring', icon: 'sliders' },
               { id: 'chase', label: 'Chase list', icon: 'mail' }, { id: 'clients', label: 'How clients pay', icon: 'people' },
               { id: 'data', label: 'Data & sources', icon: 'db' }];
  var TONES = ['friendly', 'firm', 'final'];
  var scenarioRequest = 0, affordableRequest = 0;

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  var SVGNS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs) { var el = document.createElementNS(SVGNS, tag); Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') el.textContent = attrs[k]; else el.setAttribute(k, attrs[k]); }); for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]); return el; }
  function icon(name) { var sv = s('svg', { class: 'ic' }); var u = s('use'); u.setAttribute('href', '#i-' + name); sv.appendChild(u); return sv; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.add('hidden'); }, 2600); }
  function sym() { return S.data ? S.data.symbol : '$'; }
  function money(v) { v = Math.round(v || 0); return (v < 0 ? '-' : '') + sym() + Math.abs(v).toLocaleString('en-US'); }
  function kmoney(v) { var a = Math.abs(v || 0); return (v < 0 ? '-' : '') + sym() + (a >= 1000 ? (a / 1000).toFixed(a >= 100000 ? 0 : 1) + 'k' : Math.round(a)); }
  function pct(v) { return Math.round((v || 0) * 100) + '%'; }
  function fmt(iso) { return new Date(iso + 'T00:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }
  function kpi(label, value, sub, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'lbl', text: label }), h('div', { class: 'val num', text: value }), h('div', { class: 'sub', text: sub })); }

  // ------------------------------------------------------------------ shell
  function shell() {
    var n = clear($('nav')), d = S.data;
    VIEWS.forEach(function (v) {
      var count = d && v.id === 'chase' ? d.chase.filter(function (c) { return c.state === 'open'; }).length : null;
      n.appendChild(h('button', { class: S.view === v.id ? 'on' : '', onclick: function () { S.view = v.id; render(); } }, icon(v.icon), v.label, count ? h('span', { class: 'count', text: String(count) }) : null));
    });
    if (!d) return;
    $('agency').textContent = d.agency;
    var m = clear($('mode')); m.className = 'mode ' + d.ai_mode; m.appendChild(h('span', { class: 'dot' }));
    m.appendChild(document.createTextNode(d.demo ? (d.ai_mode === 'off' ? 'Demo data · templates' : 'Demo data · saved Claude answers') : (d.ai_mode === 'live' ? 'Live Claude' : 'No Claude key: templates')));
    $('asof').textContent = 'Books as of ' + fmt(d.as_of) + ' · ' + (d.simulations || 0).toLocaleString('en-US') + ' simulated futures';
    var hl = clear($('headline'));
    if (d.ready) hl.appendChild(h('span', { text: d.headline.text }));
  }

  function render() {
    shell();
    var v = clear($('view'));
    $('title').textContent = VIEWS.filter(function (x) { return x.id === S.view; })[0].label;
    if (!S.data) return;
    if (!S.data.ready) { v.appendChild(h('div', { class: 'card card-b' }, h('h2', { text: 'Not enough to forecast yet' }), h('ul', { class: 'notes' }, S.data.notes.map(function (x) { return h('li', { text: x }); })))); return; }
    ({ forecast: forecastView, scenarios: scenarioView, chase: chaseView, clients: clientsView, data: dataView })[S.view](v);
  }

  // ------------------------------------------------------------------ fan chart
  function fan(weeks, buffer, opts) {
    opts = opts || {};
    var W = 1100, H = opts.h || 360, L = 70, R = 20, T = 18, B = 70;
    var all = [S.data.cash, buffer];
    weeks.forEach(function (w) { all.push(w.p10, w.p90); });
    (opts.compare || []).forEach(function (w) { all.push(w.p10, w.p90); });
    var lo = Math.min.apply(null, all) * 0.9, hi = Math.max.apply(null, all) * 1.05;
    if (lo > 0) lo = Math.max(0, lo - (hi - lo) * 0.1);
    function x(i) { return L + i / weeks.length * (W - L - R); }
    function y(v) { return T + (1 - (v - lo) / (hi - lo)) * (H - T - B); }
    var g = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart fan' });
    for (var k = 0; k <= 5; k++) { var vv = lo + (hi - lo) * k / 5; g.appendChild(s('line', { class: 'gl', x1: L, x2: W - R, y1: y(vv), y2: y(vv) })); g.appendChild(s('text', { x: L - 8, y: y(vv) + 4, 'text-anchor': 'end', text: kmoney(vv) })); }
    function band(ws, fill, op) {
      var top = 'M' + x(0) + ',' + y(S.data.cash), bot = '';
      ws.forEach(function (w, i) { top += ' L' + x(i + 1) + ',' + y(w.p90); });
      for (var i = ws.length - 1; i >= 0; i--) bot += ' L' + x(i + 1) + ',' + y(ws[i].p10);
      g.appendChild(s('path', { d: top + bot + ' L' + x(0) + ',' + y(S.data.cash) + ' Z', fill: fill, opacity: op }));
    }
    function line(ws, key, stroke, dash, width) {
      var d = 'M' + x(0) + ',' + y(S.data.cash);
      ws.forEach(function (w, i) { d += ' L' + x(i + 1) + ',' + y(w[key]); });
      g.appendChild(s('path', { d: d, fill: 'none', stroke: stroke, 'stroke-width': width || 2.5, 'stroke-dasharray': dash || '' }));
    }
    if (opts.compare) { band(opts.compare, 'var(--muted)', 0.10); line(opts.compare, 'p50', 'var(--muted)', '6 5', 2); }
    band(weeks, 'var(--accent)', 0.16);
    line(weeks, 'p10', 'var(--accent)', '2 4', 1.2); line(weeks, 'p90', 'var(--accent)', '2 4', 1.2);
    line(weeks, 'p50', 'var(--accent2)', '', 3);
    g.appendChild(s('line', { x1: L, x2: W - R, y1: y(buffer), y2: y(buffer), stroke: 'var(--bad)', 'stroke-width': 1.5, 'stroke-dasharray': '6 4' }));
    g.appendChild(s('text', { x: W - R, y: y(buffer) - 6, 'text-anchor': 'end', fill: 'var(--bad)', text: 'buffer ' + money(buffer) }));
    if (lo < 0) g.appendChild(s('line', { x1: L, x2: W - R, y1: y(0), y2: y(0), stroke: 'var(--muted)' }));
    // risk bars and labels per week
    weeks.forEach(function (w, i) {
      var bx = x(i + 1), pb = w.p_below_buffer, bh = Math.min(28, pb * 70);
      var grp = s('g', { class: 'wk' });
      grp.appendChild(s('rect', { class: 'hit', x: bx - 30, y: T, width: 60, height: H - T - 8, fill: S.week === w.index && !opts.compare ? 'rgba(45,212,191,.08)' : 'transparent' }));
      grp.appendChild(s('rect', { x: bx - 9, y: H - 22 - bh, width: 18, height: Math.max(1, bh), rx: 2, fill: pb >= 0.25 ? 'var(--bad)' : pb >= 0.1 ? 'var(--warn)' : 'var(--line2)' }));
      grp.appendChild(s('text', { x: bx, y: H - 6, 'text-anchor': 'middle', text: 'W' + w.index + ' ' + pct(pb) }));
      grp.appendChild(s('circle', { cx: bx, cy: y(w.p50), r: 3.5, fill: 'var(--accent2)' }));
      if (!opts.compare) grp.addEventListener('click', function () { S.week = w.index; render(); });
      g.appendChild(grp);
    });
    g.appendChild(s('text', { x: L, y: H - 52, text: 'Bars: chance the week ends below the buffer' }));
    return g;
  }

  // ------------------------------------------------------------------ forecast view
  function forecastView(v) {
    var d = S.data, hd = d.headline, last = d.weeks[d.weeks.length - 1];
    v.appendChild(h('div', { class: 'kpis' },
      kpi('Cash today', money(d.cash), d.cash_source, ''),
      kpi('Buffer', money(d.buffer), d.buffer_note, ''),
      kpi('Week ' + last.index + ' (P50)', money(hd.end_p50), 'P10 ' + kmoney(hd.end_p10) + ' · P90 ' + kmoney(hd.end_p90), hd.end_p10 < d.buffer ? 'warn' : 'good'),
      kpi('Worst week risk', pct(hd.max_p_below_buffer), 'chance of ending below the buffer', hd.max_p_below_buffer >= 0.25 ? 'bad' : hd.max_p_below_buffer >= 0.1 ? 'warn' : 'good'),
      kpi('Lowest point (P50)', money(hd.lowest_p50), 'week ' + hd.lowest_week, hd.lowest_p50 < d.buffer ? 'bad' : ''),
      kpi('Overdue to chase', money(d.overdue_total), d.chase.length + ' invoices', d.overdue_total ? 'warn' : 'good')));
    var chart = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: '13-week cash: P10 to P90 band, P50 line' }), h('span', { class: 'sp' }),
      h('span', { class: 'faint', text: 'Click a week for what goes in and out' }),
      h('button', { class: 'btn small', onclick: function () { exportFile('forecast'); } }, icon('download'), 'CSV')), h('div', { class: 'card-b' }, fan(d.weeks, d.buffer)));
    var sm = d.summary || {};
    var right = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'What it means' }), h('span', { class: 'sp' }),
      sm.checked_out || d.ai_mode === 'off' ? h('span', { class: 'faint', text: 'Plain summary' }) : h('span', { class: 'by' }, icon('spark'), 'Claude, amounts checked')),
      h('div', { class: 'card-b' }, h('p', { style: 'margin-top:0', text: sm.summary || '' }), h('div', { class: 'who', style: 'margin:14px 0 6px', text: 'THIS WEEK' }),
        h('ol', { style: 'margin:0;padding-left:18px' }, (sm.this_week || []).map(function (t) { return h('li', { style: 'margin:6px 0', text: t }); }))));
    v.appendChild(h('div', { class: 'grid2' }, chart, right));
    var wk = d.weeks.filter(function (w) { return w.index === (S.week || hd.lowest_week); })[0];
    function flows(list, sign) {
      return list.length ? list.map(function (f) { return h('div', { class: 'flow' }, h('span', { text: f.label }), h('span', { class: 'a ' + (sign < 0 ? 'down' : 'up'), text: (sign < 0 ? '-' : '+') + money(f.amount) })); })
        : [h('p', { class: 'faint', text: 'Nothing expected.' })];
    }
    v.appendChild(h('div', { class: 'card', style: 'margin-top:18px' }, h('div', { class: 'card-h' }, h('h2', { text: 'Week ' + wk.index + ': ' + fmt(wk.start) + ' to ' + fmt(wk.end) }),
      h('span', { class: 'muted', text: 'closes at ' + money(wk.p50) + ' (P10 ' + money(wk.p10) + ', P90 ' + money(wk.p90) + ') · ' + pct(wk.p_below_buffer) + ' chance below buffer' })),
      h('div', { class: 'card-b wkpanel' }, h('div', null, h('div', { class: 'who', text: 'EXPECTED IN (BASE CASE)' }), flows(wk.inflows, 1)),
        h('div', null, h('div', { class: 'who', text: 'GOING OUT (' + money(wk.money_out) + ')' }), flows(wk.outflows, -1)))));
  }

  // ------------------------------------------------------------------ scenarios
  function defaultScen() { return { pay_delay_days: 0, cost_cut_pct: 0, pipeline_factor: 1, lose_client: '', lose_from_week: 3, hires: [], cash_injection: 0 }; }

  function scenarioView(v) {
    var d = S.data;
    if (!S.scen) S.scen = Object.keys(d.saved_scenario || {}).length ? Object.assign(defaultScen(), d.saved_scenario) : defaultScen();
    var sc = S.scen;
    function slider(label, key, min, max, step, show) {
      var val = h('span', { class: 'v', text: show(sc[key]) });
      var inp = h('input', { type: 'range', min: min, max: max, step: step, value: sc[key] });
      inp.addEventListener('input', function () { sc[key] = parseFloat(inp.value); val.textContent = show(sc[key]); });
      inp.addEventListener('change', run);
      return h('div', null, h('label', null, label, val), inp);
    }
    var lose = h('select', null, h('option', { value: '', text: 'Nobody' }), d.scenario_defaults.clients.map(function (c) { var o = h('option', { value: c, text: c }); if (c === sc.lose_client) o.selected = true; return o; }));
    lose.addEventListener('change', function () { sc.lose_client = lose.value; run(); });
    var hires = h('div');
    function drawHires() {
      clear(hires);
      sc.hires.forEach(function (hr, i) {
        var role = h('input', { type: 'text', value: hr.role, placeholder: 'Role' }), cost = h('input', { type: 'number', value: hr.monthly_cost, step: 500, min: 0 }),
          wk = h('input', { type: 'number', value: hr.start_week, min: 1, max: 13 });
        [role, cost, wk].forEach(function (el) { el.addEventListener('change', function () { hr.role = role.value; hr.monthly_cost = parseFloat(cost.value) || 0; hr.start_week = parseInt(wk.value, 10) || 1; run(); }); });
        hires.appendChild(h('div', { class: 'hire' }, role, cost, wk, h('button', { class: 'iconbtn', onclick: function () { sc.hires.splice(i, 1); drawHires(); run(); }, 'aria-label': 'Remove' }, icon('x'))));
      });
      if (sc.hires.length) hires.insertBefore(h('div', { class: 'hire faint', style: 'font-size:11px' }, h('span', { text: 'ROLE' }), h('span', { text: 'MONTHLY COST' }), h('span', { text: 'FROM WEEK' }), h('span')), hires.firstChild);
    }
    drawHires();
    var affordBox = h('div');
    function showAfford() { clear(affordBox); if (S.afford) affordBox.appendChild(h('div', { class: 'answer', style: 'margin:10px 0 0' }, icon('people'), h('div', null, h('div', { class: 'who', text: 'Hiring headroom' }), h('p', { text: S.afford.note })))); }
    showAfford();
    var ctl = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Change the assumptions' })), h('div', { class: 'card-b ctl' },
      slider('Clients pay later (+) or sooner (-)', 'pay_delay_days', -15, 45, 5, function (x) { return (x > 0 ? '+' : '') + x + ' days'; }),
      slider('Cut non-payroll costs', 'cost_cut_pct', 0, 0.3, 0.05, function (x) { return Math.round(x * 100) + '%'; }),
      slider('Pipeline win chance', 'pipeline_factor', 0, 2, 0.1, function (x) { return 'x' + x.toFixed(1); }),
      slider('One-off cash in (loan, deposit)', 'cash_injection', 0, 100000, 5000, function (x) { return money(x); }),
      h('div', null, h('label', { text: 'Lose a retainer client' }), lose, slider('...from week (when a client is selected)', 'lose_from_week', 1, 13, 1, function (x) { return 'week ' + x; })),
      h('div', null, h('label', { text: 'Planned hires (resourcing)' }), hires,
        h('div', { style: 'display:flex;gap:8px' }, h('button', { class: 'btn small', onclick: function () { sc.hires.push({ role: 'Developer', monthly_cost: 9000, start_week: 4 }); drawHires(); run(); } }, '+ Add a hire'),
          h('button', { class: 'btn small', onclick: function () { var id = ++affordableRequest; api('POST', 'affordable', { start_week: (sc.hires[0] && sc.hires[0].start_week) || 1 }).then(function (r) { if (id !== affordableRequest || S.scen !== sc) return; S.afford = r; showAfford(); }).catch(function (e) { if (id === affordableRequest) toast(e.message); }); } }, 'How much payroll can we carry?')), affordBox),
      h('div', { style: 'display:flex;gap:8px' }, h('button', { class: 'btn primary', onclick: function () { run(true); } }, 'Save scenario'),
        h('button', { class: 'btn ghost', onclick: function () { scenarioRequest++; affordableRequest++; S.scen = defaultScen(); S.scenOut = null; S.afford = null; render(); } }, 'Reset'))));
    var out = h('div');
    v.appendChild(h('div', { class: 'scen-layout' }, ctl, out));
    function show(r) {
      clear(out);
      var a = r.headline, b = r.base_headline;
      function delta(x, y, inv) { var dd = x - y; return (dd >= 0 ? '+' : '') + (inv ? pct(dd) : money(dd)) + ' vs now'; }
      out.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(4,1fr)' },
        kpi('Week 13 (P50)', money(a.end_p50), delta(a.end_p50, b.end_p50), a.end_p50 >= b.end_p50 ? 'good' : 'bad'),
        kpi('Week 13 (P10)', money(a.end_p10), delta(a.end_p10, b.end_p10), a.end_p10 >= r.buffer ? 'good' : 'warn'),
        kpi('Worst week risk', pct(a.max_p_below_buffer), delta(a.max_p_below_buffer, b.max_p_below_buffer, true), a.max_p_below_buffer >= 0.25 ? 'bad' : a.max_p_below_buffer >= 0.1 ? 'warn' : 'good'),
        kpi('Lowest point (P50)', money(a.lowest_p50), 'week ' + a.lowest_week, a.lowest_p50 < r.buffer ? 'bad' : '')));
      out.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Scenario (teal) against today\'s forecast (grey, dashed)' })),
        h('div', { class: 'card-b' }, fan(r.weeks, r.buffer, { compare: r.base_weeks, h: 380 }), h('p', { class: 'muted', style: 'margin:8px 0 0', text: a.text }))));
    }
    function run(save) {
      var id = ++scenarioRequest, shouldSave = save === true;
      affordableRequest++; S.afford = null; showAfford(); S.scenOut = null;
      clear(out).appendChild(h('p', { class: 'muted', text: 'Calculating scenario...' }));
      api('POST', 'scenario', Object.assign({}, sc, { save: shouldSave })).then(function (r) {
        if (id !== scenarioRequest || S.scen !== sc) return;
        S.scenOut = r; if (out.isConnected) show(r);
        if (shouldSave) { S.data.saved_scenario = r.scenario; toast('Scenario saved on this computer.'); }
      }).catch(function (e) { if (id === scenarioRequest && S.scen === sc) toast(e.message); });
    }
    if (S.scenOut) show(S.scenOut); else run();
  }

  // ------------------------------------------------------------------ chase list
  function chaseView(v) {
    var d = S.data;
    if (!d.chase.some(function (c) { return c.invoice === S.sel; })) { S.sel = d.chase.length ? d.chase[0].invoice : null; S.tone = null; }
    var tb = h('tbody');
    d.chase.forEach(function (c, i) {
      tb.appendChild(h('tr', { class: 'row' + (S.sel === c.invoice ? ' sel' : ''), onclick: function () { S.sel = c.invoice; S.tone = null; render(); } },
        h('td', { class: 'faint', text: String(i + 1) }),
        h('td', null, h('div', { class: 'pname', text: c.client }), h('div', { class: 'pclient', text: c.invoice + ' · due ' + fmt(c.due) })),
        h('td', { class: 'r num' }, h('b', { text: money(c.amount) })), h('td', { class: 'r num', text: c.days_overdue + ' days' }),
        h('td', null, h('span', { class: 'tag ' + c.impact, text: c.impact + ' impact' })), h('td', null, h('span', { class: 'tag ' + c.risk, text: c.risk + ' risk' })),
        h('td', { text: c.tone }), h('td', null, h('span', { class: 'st ' + (c.state === 'paid' ? 'confirmed' : c.state === 'open' ? 'draft' : 'confirmed'), text: c.state }))));
    });
    var c = d.chase.filter(function (x) { return x.invoice === S.sel; })[0];
    var left = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Who to chase, in order' }), h('span', { class: 'muted', text: money(d.overdue_total) + ' overdue' }), h('span', { class: 'sp' }),
      h('button', { class: 'btn small', onclick: function () { exportFile('chase'); } }, icon('download'), 'CSV')),
      h('table', null, h('thead', null, h('tr', null, ['#', 'Client', 'Amount', 'Overdue', 'Cash impact', 'Risk', 'Tone', 'Status'].map(function (t, i) { return h('th', { class: i === 2 || i === 3 ? 'r' : '', text: t }); }))), tb));
    var right = h('div');
    if (c) {
      var tone = S.tone || c.tone || 'friendly';
      var dr = c.drafts[tone] || {};
      right = h('div', { class: 'card draft' }, h('div', { class: 'card-h' }, h('h2', { text: c.client + ' · ' + c.invoice }), h('span', { class: 'sp' }), h('b', { text: money(c.amount) })),
        h('div', { class: 'card-b' },
          c.note ? h('div', { class: 'answer', style: 'margin:0 0 12px' }, icon('spark'), h('div', null, h('div', { class: 'who', text: 'How to approach it' }), h('p', { text: c.note }))) : null,
          h('ul', { class: 'notes', style: 'margin:0 0 12px;padding-left:18px' }, c.reasons.concat(c.risk_reasons).map(function (r) { return h('li', { text: r }); })),
          h('div', { class: 'tabs2' }, TONES.map(function (t) { return h('button', { class: 'chip' + (t === tone ? ' on' : ''), onclick: function () { S.tone = t; render(); } }, t + (t === c.tone ? ' (suggested)' : '')); })),
          h('div', { class: 'draftbox' }, h('div', { class: 'subj', text: 'To: ' + (c.contact ? c.contact + ' <' + c.email + '>' : c.email || 'add a contact in clients.csv') }),
            h('div', { class: 'subj', text: 'Subject: ' + (dr.subject || '') }), h('pre', { text: dr.body || '' }),
            h('div', { class: 'faint', style: 'font-size:12px;margin-top:8px', text: c.template[tone] ? 'Template draft' : 'Drafted by Claude; invoice number and amounts checked' })),
          h('div', { style: 'display:flex;gap:8px;margin-top:12px;flex-wrap:wrap' },
            h('button', { class: 'btn primary', onclick: function () { if (navigator.clipboard) navigator.clipboard.writeText('Subject: ' + dr.subject + '\n\n' + dr.body).then(function () { toast('Copied. Send it from your own email.'); }); } }, icon('copy'), 'Copy email'),
            h('span', { class: 'seg' }, ['open', 'sent', 'promised', 'paid'].map(function (st) { return h('button', { class: c.state === st ? 'on' : '', onclick: function () { api('POST', 'chase/' + encodeURIComponent(c.invoice), { state: st }).then(load).then(function () { toast('Marked ' + st + ' (saved on this computer only).'); }); } }, st); })))));
    }
    v.appendChild(h('div', { class: 'chase-layout' }, left, right));
  }

  // ------------------------------------------------------------------ clients
  function clientsView(v) {
    var tb = h('tbody');
    S.data.clients.forEach(function (c) {
      var dots = h('div', { class: 'dots', title: 'days late on each paid invoice, oldest first' });
      c.history.forEach(function (x) { var sp = h('span', { class: x[1] > 30 ? 'vlate' : x[1] > 7 ? 'late' : '' }); sp.style.height = Math.max(3, Math.min(26, 3 + x[1] / 2)) + 'px'; dots.appendChild(sp); });
      tb.appendChild(h('tr', null, h('td', null, h('div', { class: 'pname', text: c.client }), c.assumed ? h('div', { class: 'pclient', text: 'no history: uses everyone\'s' }) : null),
        h('td', { class: 'r num', text: kmoney(c.revenue) + ' (' + pct(c.share) + ')' }), h('td', { class: 'r num', text: c.avg_days_late + ' d' }), h('td', { class: 'r num', text: c.worst_days_late + ' d' }),
        h('td', { class: 'r num' }, c.trend === null ? h('span', { class: 'faint', text: '-' }) : h('span', { class: c.trend > 3 ? 'trend-up' : c.trend < -3 ? 'trend-down' : 'muted', text: (c.trend > 0 ? '+' : '') + c.trend + ' d' })),
        h('td', null, dots), h('td', null, c.sentiment ? h('span', { class: 'pill ' + ({ Red: 'Leaking', Amber: 'Watch', Green: 'Healthy' }[c.sentiment] || ''), text: c.sentiment }) : h('span', { class: 'faint', text: '-' }))));
    });
    v.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Payment behaviour learned from paid invoices' }), h('span', { class: 'sp' }), h('span', { class: 'faint', text: 'This is what the simulation draws from' })),
      h('table', null, h('thead', null, h('tr', null, ['Client', 'Revenue (share)', 'Average late', 'Worst late', 'Trend', 'Last 12 invoices', 'Health'].map(function (t, i) { return h('th', { class: i > 0 && i < 5 ? 'r' : '', text: t }); }))), tb)));
  }

  // ------------------------------------------------------------------ data
  function dataView(v) {
    var st = S.status || {}, d = S.data, c = st.connectors || {};
    var costs = h('div');
    Object.keys(d.costs_by_category).forEach(function (k) { costs.appendChild(h('div', { class: 'flow' }, h('span', { text: k }), h('span', { class: 'a', text: money(d.costs_by_category[k]) + ' / month' }))); });
    v.appendChild(h('div', { class: 'grid2' },
      h('div', { style: 'display:flex;flex-direction:column;gap:18px' },
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Sources (read-only)' })), h('div', { class: 'card-b' },
          h('div', { class: 'flow' }, h('span', { text: 'Accounting' }), h('span', { class: 'tag', text: d.demo ? 'Xero (demo file)' : (c.accounting === 'none' ? 'not connected: CSV exports' : c.accounting + (c.accounting_connected ? ' connected' : ' needs sign-in')) })),
          h('div', { class: 'flow' }, h('span', { text: 'Stripe' }), h('span', { class: 'tag', text: c.stripe || d.demo ? 'on' : 'off' })),
          h('div', { class: 'flow' }, h('span', { text: 'CRM pipeline' }), h('span', { class: 'tag', text: d.demo ? 'HubSpot (demo file)' : c.crm })),
          h('p', { class: 'muted', text: 'Connections only read invoices, bills, balances and deals. Nothing is created, changed or sent. Set them up in settings.ini; python3 run.py --connect does the one-time sign-in.' }),
          h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, (st.templates || []).map(function (t) { return h('a', { class: 'btn small', href: '/templates/' + t, download: t }, icon('download'), t); })))),
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Fixed costs per month' }), h('span', { class: 'sp' }), h('b', { text: money(d.fixed_monthly) })), h('div', { class: 'card-b' }, costs))),
      h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Notes from this run' })), h('div', { class: 'card-b' },
        h('ul', { class: 'notes' }, (d.notes.length ? d.notes : ['Nothing to flag.']).map(function (n) { return h('li', { text: n }); })),
        d.uncollected.length ? h('div', null, h('p', { class: 'flag', text: 'Treated as uncollected in the conservative case:' }), h('ul', { class: 'notes' }, d.uncollected.map(function (u) { return h('li', { text: u.client + ' ' + u.invoice + ': ' + money(u.amount) + ', ' + u.days + ' days overdue' }); }))) : null,
        d.injection_flags.length ? h('div', null, h('p', { class: 'flag' }, icon('alert'), ' Instruction-like text (treated as data only):'), h('ul', { class: 'notes' }, d.injection_flags.map(function (f) { return h('li', { text: '"' + f.phrase + '" in ' + f.where }); }))) : null,
        d.claude_usage ? h('p', { class: 'faint', text: 'Claude this run: ' + d.claude_usage.calls + ' calls, about ' + d.claude_usage.cost_usd + ' USD.' }) : null))));
  }

  function exportFile(kind) {
    api('POST', 'export/' + kind, {}).then(function (j) {
      return fetch(j.url, { headers: { 'X-Session-Token': S.token } }).then(function (r) {
        if (!r.ok) throw new Error('Could not download export.');
        return r.blob();
      }).then(function (blob) {
        var url = URL.createObjectURL(blob), a = h('a', { href: url, download: j.url.split('/').pop() });
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      });
    }).catch(function (e) { toast(e.message); });
  }

  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'forecast')]).then(function (r) { S.status = r[0]; S.data = r[1]; render(); });
  }

  function init() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname + location.search); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    var q = /[?&]view=([a-z]+)/.exec(location.search); if (q && VIEWS.some(function (v) { return v.id === q[1]; })) S.view = q[1];
    $('refreshBtn').addEventListener('click', function () { scenarioRequest++; affordableRequest++; api('POST', 'refresh').then(function () { S.scenOut = null; S.afford = null; return load(); }).then(function () { toast('Re-ran the forecast.'); }).catch(function (e) { toast(e.message); }); });
    shell();
    load().catch(function (err) { clear($('view')).appendChild(h('div', { class: 'loading', text: 'Could not load: ' + err.message + '. Open the link printed in the terminal (it carries the session key).' })); });
  }
  init();
})();
