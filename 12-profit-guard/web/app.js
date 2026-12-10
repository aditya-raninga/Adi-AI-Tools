/* Profit Guard web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (never innerHTML): client messages and notes are untrusted.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and is sent
 * as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'profitguard.session';
  var S = { token: '', data: null, status: null, view: 'overview', filter: 'all', project: null, tab: 'forecast',
            whatif: { pct: 0, approve: false, result: null }, selCo: null, coProject: null };
  var projectRequest = 0, whatifRequest = 0, askRequest = 0;
  var VIEWS = [
    { id: 'overview', label: 'Portfolio', icon: 'grid' },
    { id: 'change', label: 'Change orders', icon: 'doc' },
    { id: 'util', label: 'Utilisation', icon: 'people' },
    { id: 'invoice', label: 'Invoicing', icon: 'invoice' },
    { id: 'data', label: 'Data & sources', icon: 'db' }
  ];
  var LEAK_COLORS = { unbilled_scope: '#f0b54a', overrun: '#ff8a5c', rework: '#ff6b6b', writeoff: '#c08bff', overservice: '#7aa7ff' };
  var TYPE = { fixed: 'Fixed fee', tm: 'Time & materials', retainer: 'Retainer' };
  var CO_STATES = [['open', 'Open'], ['sent', 'Sent'], ['approved', 'Approved'], ['billed', 'Billed'], ['waived', 'Waived']];

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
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
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') el.textContent = attrs[k]; else el.setAttribute(k, attrs[k]); });
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]);
    return el;
  }
  function icon(name) { var sv = s('svg', { class: 'ic' }); var u = s('use'); u.setAttribute('href', '#i-' + name); sv.appendChild(u); return sv; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function cur() { return (S.data && S.data.currency) || '$'; }
  function money(v) { v = Math.round(v || 0); return (v < 0 ? '-' : '') + cur() + Math.abs(v).toLocaleString('en-US'); }
  function kmoney(v) { var a = Math.abs(v || 0); return a >= 10000 ? cur() + (a / 1000).toFixed(a >= 100000 ? 0 : 1) + 'k' : money(v); }
  function pct(v, d) { return v === null || v === undefined ? '-' : (v * 100).toFixed(d || 0) + '%'; }
  function fmtDate(iso) { if (!iso) return ''; var d = new Date(iso + 'T00:00:00'); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.add('hidden'); }, 2600); }

  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined }).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }

  // ------------------------------------------------------------------ shell
  function nav() {
    var n = clear($('nav'));
    VIEWS.forEach(function (v) {
      var count = null;
      if (S.data && v.id === 'change') count = S.data.change_orders.filter(function (c) { return !c.in_scope && (c.state === 'open' || c.state === 'sent'); }).length;
      if (S.data && v.id === 'overview') count = S.data.kpis.leaking + S.data.kpis.watch;
      n.appendChild(h('button', { class: S.view === v.id ? 'on' : '', onclick: function () { closeDrawer(); S.view = v.id; render(); } },
        icon(v.icon), v.label, count ? h('span', { class: 'count', text: String(count) }) : null));
    });
    var d = S.data;
    if (!d) return;
    $('agency').textContent = d.agency;
    var m = clear($('mode'));
    m.className = 'mode ' + d.ai_mode;
    m.appendChild(h('span', { class: 'dot' }));
    m.appendChild(document.createTextNode(d.demo ? (d.ai_mode === 'live' ? 'Demo data · live Claude' : (d.ai_mode === 'saved' ? 'Demo data · saved Claude answers' : 'Demo data · rules only')) :
      (d.ai_mode === 'live' ? 'Live Claude' : 'Rule-based (no Claude key)')));
    $('asof').textContent = 'Figures as of ' + fmtDate(d.as_of) + ', ' + d.as_of.slice(0, 4);
  }

  function render() {
    nav();
    var v = clear($('view'));
    var title = VIEWS.filter(function (x) { return x.id === S.view; })[0];
    $('title').textContent = title ? title.label : '';
    if (!S.data) { v.appendChild(h('div', { class: 'loading', text: 'Loading...' })); return; }
    if (S.view === 'overview') overview(v);
    else if (S.view === 'change') changeOrders(v);
    else if (S.view === 'util') utilisation(v);
    else if (S.view === 'invoice') invoicing(v);
    else dataView(v);
  }

  // ------------------------------------------------------------------ overview
  function kpi(label, value, sub, cls) {
    return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'lbl', text: label }), h('div', { class: 'val num', text: value }), h('div', { class: 'sub', text: sub }));
  }

  function rangeBar(fc, floor) {
    var lo = -0.1, hi = 0.7, W = 190;
    function x(m) { return 6 + (Math.max(lo, Math.min(hi, m)) - lo) / (hi - lo) * (W - 12); }
    var color = fc.p50 < floor ? 'var(--bad)' : (fc.p10 < floor ? 'var(--warn)' : 'var(--good)');
    var sv = s('svg', { viewBox: '0 0 ' + W + ' 26' },
      s('line', { class: 'axis', x1: 6, x2: W - 6, y1: 13, y2: 13 }),
      s('line', { class: 'band', x1: x(fc.p10), x2: Math.max(x(fc.p90), x(fc.p10) + 1), y1: 13, y2: 13, stroke: color }),
      s('line', { class: 'floor', x1: x(floor), x2: x(floor), y1: 3, y2: 23 }),
      s('circle', { cx: x(fc.p50), cy: 13, r: 5, fill: color, class: 'p50' }));
    return h('div', { class: 'range' }, sv, h('div', { class: 'range-l num', text: 'P10 ' + pct(fc.p10) + ' · P50 ' + pct(fc.p50) + ' · P90 ' + pct(fc.p90) }));
  }

  function burnBar(p) {
    if (p.burn === null) return h('span', { class: 'faint', text: '-' });
    var fill = h('div', { class: 'fill' + (p.elapsed !== null && p.burn > p.elapsed + 0.05 ? ' over' : '') });
    fill.style.width = Math.min(100, p.burn * 100) + '%';
    var bar = h('div', { class: 'bar' }, fill);
    if (p.elapsed !== null) { var t = h('div', { class: 'tick', title: 'Time elapsed' }); t.style.left = (p.elapsed * 100) + '%'; bar.appendChild(t); }
    return h('div', { class: 'burn' }, bar, h('div', { class: 'cap num', text: pct(p.burn) + ' burned' + (p.elapsed !== null ? ' · ' + pct(p.elapsed) + ' of time' : '') }));
  }

  function overview(v) {
    var d = S.data, k = d.kpis;
    v.appendChild(h('div', { class: 'kpis' },
      kpi('Portfolio margin (P50)', pct(k.margin_p50), 'P10 ' + pct(k.margin_p10) + ' to P90 ' + pct(k.margin_p90) + ' on ' + kmoney(k.revenue), k.margin_p50 < 0.35 ? 'warn' : 'good'),
      kpi('Money at risk', money(k.at_risk), k.leaking + ' leaking · ' + k.watch + ' on watch', k.at_risk ? 'bad' : 'good'),
      kpi('Margin leaks', money(k.leak_total), 'rework, overruns, write-offs, unbilled scope', k.leak_total ? 'bad' : ''),
      kpi('Unbilled scope', money(k.unbilled_scope), money(k.co_pipeline) + ' change orders waiting', k.unbilled_scope ? 'warn' : ''),
      kpi('Ready to invoice', money(k.ready_to_invoice), 'earned, not yet invoiced', ''),
      kpi('Billable utilisation', pct(k.team_util), 'team, last 7 full weeks', k.team_util < 0.6 ? 'warn' : 'good')));

    var rows = d.projects.filter(function (p) { return S.filter === 'all' || p.status === S.filter || (S.filter === 'risk' && p.status !== 'Healthy'); });
    var chips = h('div', { class: 'filters' }, [['all', 'All'], ['risk', 'At risk'], ['Leaking', 'Leaking'], ['Watch', 'Watch'], ['Healthy', 'Healthy']].map(function (f) {
      return h('button', { class: 'chip' + (S.filter === f[0] ? ' on' : ''), onclick: function () { S.filter = f[0]; render(); } }, f[1]);
    }));
    var tbody = h('tbody');
    rows.forEach(function (p) {
      var cos = p.co_items.filter(function (c) { return c.state === 'open' || c.state === 'sent'; });
      tbody.appendChild(h('tr', { class: 'row', onclick: function () { openProject(p.id); } },
        h('td', null, h('span', { class: 'pill ' + p.status, text: p.status })),
        h('td', null, h('div', { class: 'pname', text: p.name }), h('div', { class: 'pclient', text: p.client + ' · ' + (TYPE[p.type] || p.type) })),
        h('td', null, burnBar(p)),
        h('td', null, rangeBar(p.forecast, p.floor)),
        h('td', { class: 'r num' }, p.at_risk ? h('span', { class: 'money-bad', text: money(p.at_risk) }) : h('span', { class: 'faint', text: '-' })),
        h('td', null, p.leaks.length ? h('div', null, h('span', { class: 'sw', style: '' }), p.leaks[0].label + ' ', h('span', { class: 'muted num', text: money(p.leaks[0].amount) })) : h('span', { class: 'faint', text: 'None' })),
        h('td', { class: 'r num' }, cos.length ? h('span', { class: 'tag', text: cos.length + ' · ' + kmoney(cos.reduce(function (a, c) { return a + c.price; }, 0)) }) : h('span', { class: 'faint', text: '-' }))));
    });
    tbody.querySelectorAll('.sw').forEach(function (el, i) { el.style.background = LEAK_COLORS[rows[i].leaks[0].kind] || '#888'; });
    var table = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Projects' }), h('span', { class: 'muted', text: rows.length + ' shown' }), h('span', { class: 'sp' }), chips),
      h('table', null, h('thead', null, h('tr', null, ['Status', 'Project', 'Budget burn', 'Margin forecast (floor dashed)', 'At risk', 'Top leak', 'Change orders'].map(function (t, i) {
        return h('th', { class: i === 4 || i === 6 ? 'r' : '', text: t });
      }))), tbody));

    // right column
    var leakSum = {};
    d.projects.forEach(function (p) { p.leaks.forEach(function (l) { leakSum[l.kind] = leakSum[l.kind] || { label: l.label, amount: 0 }; leakSum[l.kind].amount += l.amount; }); });
    var total = Object.keys(leakSum).reduce(function (a, k) { return a + leakSum[k].amount; }, 0) || 1;
    var bar = h('div', { class: 'leakbar' });
    var legend = h('div', { class: 'legend' });
    Object.keys(leakSum).sort(function (a, b) { return leakSum[b].amount - leakSum[a].amount; }).forEach(function (k) {
      var seg = h('div'); seg.style.width = (leakSum[k].amount / total * 100) + '%'; seg.style.background = LEAK_COLORS[k]; bar.appendChild(seg);
      var sw = h('span', { class: 'sw' }); sw.style.background = LEAK_COLORS[k];
      legend.appendChild(h('div', null, sw, leakSum[k].label)); legend.appendChild(h('div', { class: 'num', text: money(leakSum[k].amount) }));
    });
    var stories = h('div');
    d.projects.filter(function (p) { return p.story; }).forEach(function (p) {
      stories.appendChild(h('div', { class: 'story', onclick: function () { openProject(p.id, 'leaks'); } },
        h('div', { style: 'display:flex;gap:8px;align-items:center' }, h('span', { class: 'pill ' + p.status, text: p.status }), h('span', { class: 'muted', text: p.name }),
          p.story.by === 'claude' ? h('span', { class: 'by', style: 'margin-left:auto' }, icon('spark'), 'Claude') : h('span', { class: 'by faint', style: 'margin-left:auto', text: 'Rules' })),
        h('div', { class: 'h', text: p.story.headline }), h('div', { class: 'a', text: 'Next: ' + p.story.action })));
    });
    var right = h('div', { style: 'display:flex;flex-direction:column;gap:18px' },
      h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Where the margin goes' })), h('div', { class: 'card-b' }, bar, legend)),
      h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Needs your attention' })), stories));
    v.appendChild(h('div', { class: 'grid2' }, table, right));
  }

  // ------------------------------------------------------------------ project drawer
  function openProject(id, tab) {
    var request = ++projectRequest;
    ++whatifRequest;
    S.tab = tab || 'forecast';
    S.whatif = { pct: 0, approve: false, result: null };
    api('GET', 'project/' + encodeURIComponent(id)).then(function (p) { if (request !== projectRequest) return; S.project = p; drawer(); }).catch(function (e) { toast(e.message); });
  }
  function closeDrawer() { ++projectRequest; ++whatifRequest; S.project = null; $('drawer').classList.add('hidden'); $('drawerBg').classList.add('hidden'); }

  function drawer() {
    var p = S.project, dr = clear($('drawer'));
    $('drawer').classList.remove('hidden'); $('drawerBg').classList.remove('hidden');
    var tabs = [['forecast', 'Forecast'], ['leaks', 'Leaks' + (p.leaks.length ? ' (' + p.leaks.length + ')' : '')], ['cos', 'Change orders' + (p.co_items.length ? ' (' + p.co_items.length + ')' : '')],
      ['team', 'Team'], ['log', 'Time log'], ['sow', 'SOW & messages']];
    dr.appendChild(h('div', { class: 'd-head' },
      h('div', { class: 'd-title' }, h('span', { class: 'pill ' + p.status, text: p.status }), h('h2', { text: p.name }), h('button', { class: 'x', onclick: closeDrawer, 'aria-label': 'Close' }, icon('x'))),
      h('div', { class: 'd-meta' }, h('span', { text: p.client }), h('span', { text: TYPE[p.type] }), p.pm ? h('span', { text: 'PM ' + p.pm }) : null,
        p.start ? h('span', { text: fmtDate(p.start) + (p.end ? ' to ' + fmtDate(p.end) : '') }) : null, h('span', { text: p.status_reason })),
      h('div', { class: 'tabs' }, tabs.map(function (t) { return h('button', { class: S.tab === t[0] ? 'on' : '', onclick: function () { S.tab = t[0]; drawer(); } }, t[1]); }))));
    var b = h('div', { class: 'd-body' });
    dr.appendChild(b);
    ({ forecast: tabForecast, leaks: tabLeaks, cos: tabCos, team: tabTeam, log: tabLog, sow: tabSow })[S.tab](b, p);
  }

  function stat(label, val, sub) { return h('div', { class: 'stat' }, h('div', { class: 'lbl', text: label }), h('div', { class: 'val num', text: val }), sub ? h('div', { class: 'faint', style: 'font-size:12px', text: sub }) : null); }

  function burnChart(p) {
    var W = 700, H = 230, L = 52, R = 14, T = 14, B = 26;
    var ser = p.series; if (!ser.length) return h('div', { class: 'muted', text: 'No time logged yet.' });
    var budget = p.type === 'retainer' ? null : (p.type === 'tm' ? p.fee * (1 - p.floor) : p.fee * (1 - p.floor));
    var maxY = Math.max(ser[ser.length - 1].cum_cost, budget || 0) * 1.12 || 1;
    function x(i) { return L + i / Math.max(1, ser.length - 1) * (W - L - R); }
    function y(v) { return T + (1 - v / maxY) * (H - T - B); }
    var g = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart' });
    for (var i = 0; i <= 4; i++) { var vv = maxY * i / 4; g.appendChild(s('line', { class: 'gl', x1: L, x2: W - R, y1: y(vv), y2: y(vv) })); g.appendChild(s('text', { x: L - 6, y: y(vv) + 3, 'text-anchor': 'end', text: kmoney(vv) })); }
    var area = 'M' + x(0) + ',' + y(0), line = '';
    ser.forEach(function (pt, j) { area += ' L' + x(j) + ',' + y(pt.cum_cost); line += (j ? ' L' : 'M') + x(j) + ',' + y(pt.cum_cost); });
    area += ' L' + x(ser.length - 1) + ',' + y(0) + ' Z';
    g.appendChild(s('path', { d: area, fill: 'var(--accent)', opacity: '0.12' }));
    g.appendChild(s('path', { d: line, fill: 'none', stroke: 'var(--accent)', 'stroke-width': 2.4 }));
    if (budget) {
      g.appendChild(s('line', { x1: L, x2: W - R, y1: y(budget), y2: y(budget), stroke: 'var(--bad)', 'stroke-dasharray': '5 4', 'stroke-width': 1.5 }));
      g.appendChild(s('text', { x: W - R, y: y(budget) - 5, 'text-anchor': 'end', text: 'cost budget at ' + pct(p.floor) + ' floor ' + kmoney(budget), fill: 'var(--bad)' }));
    }
    ser.forEach(function (pt, j) { if (j % Math.ceil(ser.length / 8) === 0) g.appendChild(s('text', { x: x(j), y: H - 8, 'text-anchor': 'middle', text: fmtDate(pt.week) })); });
    return g;
  }

  function histogram(fc, floor) {
    var W = 700, H = 120, bins = fc.histogram || [], mx = Math.max.apply(null, bins.concat([1]));
    var g = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart' });
    var lo = fc.p10 - (fc.p90 - fc.p10) * 0.9, bw = (W - 20) / Math.max(1, bins.length);
    bins.forEach(function (c, i) {
      var hgt = c / mx * (H - 34);
      g.appendChild(s('rect', { x: 10 + i * bw + 1, y: H - 22 - hgt, width: bw - 2, height: hgt, rx: 2, fill: 'var(--accent)', opacity: 0.55 }));
    });
    g.appendChild(s('text', { x: 10, y: H - 6, text: 'Simulated final margin, 2,000 runs: P10 ' + pct(fc.p10) + ', P50 ' + pct(fc.p50) + ', P90 ' + pct(fc.p90) + ' (floor ' + pct(floor) + ')' }));
    return g;
  }

  function tabForecast(b, p) {
    var fc = p.forecast;
    b.appendChild(h('div', { class: 'stats' },
      stat('P50 margin', pct(fc.p50), 'P10 ' + pct(fc.p10) + ' · P90 ' + pct(fc.p90)),
      stat(p.type === 'tm' ? 'Projected revenue' : (p.type === 'retainer' ? 'Monthly fee' : 'Fee'), money(fc.revenue), p.type === 'tm' ? 'at ' + money(p.rate) + '/h' : ''),
      stat('Hours so far', p.hours.toLocaleString('en-US'), 'projected ' + Math.round(fc.hours_p50) + ' (P90 ' + Math.round(fc.hours_p90) + ')'),
      stat('Cost so far', money(p.cost), money(fc.cost_per_hour) + '/h recent mix')));
    b.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Cumulative cost' }), h('span', { class: 'sp' }), h('span', { class: 'faint', text: p.burn_label })), h('div', { class: 'card-b' }, burnChart(p))));
    b.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Margin forecast' }), h('span', { class: 'sp' }), h('span', { class: 'faint', text: fc.method })), h('div', { class: 'card-b' }, histogram(fc, p.floor))));
    // what-if
    var out = h('div');
    var slider = h('input', { type: 'range', min: -30, max: 60, step: 5, value: S.whatif.pct * 100 });
    var lbl = h('span', { class: 'num', text: (S.whatif.pct >= 0 ? '+' : '') + Math.round(S.whatif.pct * 100) + '% remaining hours' });
    var chk = h('input', { type: 'checkbox' }); chk.checked = S.whatif.approve;
    function run() {
      var request = ++whatifRequest;
      api('POST', 'whatif', { project_id: p.id, extra_hours_pct: S.whatif.pct, approve_change_orders: S.whatif.approve }).then(function (r) { if (request !== whatifRequest || !S.project || S.project.id !== p.id) return; S.whatif.result = r; showWhatif(out, r); }).catch(function (e) { if (request === whatifRequest) toast(e.message); });
    }
    slider.addEventListener('input', function () { S.whatif.pct = slider.value / 100; lbl.textContent = (S.whatif.pct >= 0 ? '+' : '') + slider.value + '% remaining hours'; });
    slider.addEventListener('change', run);
    chk.addEventListener('change', function () { S.whatif.approve = chk.checked; run(); });
    var open = p.co_items.filter(function (c) { return c.state === 'open' || c.state === 'sent'; });
    b.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'What if...' }), h('span', { class: 'faint', text: 'recomputed by the tool, not guessed' })),
      h('div', { class: 'card-b' }, h('div', { class: 'whatif' }, slider, lbl,
        h('label', { class: 'toggle' }, chk, 'The client approves the ' + open.length + ' pending change order(s) (' + money(open.reduce(function (a, c) { return a + c.price; }, 0)) + ')'), h('span')), out)));
    if (S.whatif.result) showWhatif(out, S.whatif.result);
  }

  function showWhatif(out, r) {
    clear(out);
    function cmp(label, a, b) {
      var d = b - a;
      return h('div', { class: 'stat' }, h('div', { class: 'lbl', text: label }), h('div', { class: 'val num', text: pct(b) }),
        h('div', { class: 'delta num ' + (d >= 0 ? 'up' : 'down'), text: (d >= 0 ? '+' : '') + (d * 100).toFixed(1) + ' pts vs now' }));
    }
    out.appendChild(h('div', { class: 'compare' }, cmp('P10', r.base.p10, r.forecast.p10), cmp('P50', r.base.p50, r.forecast.p50), cmp('P90', r.base.p90, r.forecast.p90)));
    out.appendChild(h('p', { class: 'muted', text: 'Scenario status: ' + r.status + '. ' + r.status_reason }));
  }

  function storyBlock(st) {
    var box = h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Why it is leaking' }), h('span', { class: 'sp' }),
      st.by === 'claude' ? h('span', { class: 'by' }, icon('spark'), (S.data.ai_mode === 'live' ? 'Claude, checked against the source' : 'Claude (saved), checked against the source')) : h('span', { class: 'faint', text: 'Rule-based summary' })));
    var body = h('div', { class: 'card-b' }, h('div', { style: 'font-weight:650;font-size:15px;margin-bottom:6px', text: st.headline }), h('p', { style: 'margin:0 0 8px', text: st.explanation }));
    (st.evidence || []).forEach(function (ev) {
      body.appendChild(h('div', { class: 'ev' }, h('div', { class: 'q', text: '"' + ev.quote + '"' }), h('div', { class: 'm', text: ev.entry_id + ' · ' + (ev.person || '') + ' · ' + fmtDate(ev.date) + (ev.hours ? ' · ' + ev.hours + ' h' : '') })));
    });
    body.appendChild(h('p', { style: 'margin:10px 0 0' }, h('b', { text: 'Do this week: ' }), st.action));
    box.appendChild(body);
    return box;
  }

  function tabLeaks(b, p) {
    if (p.story) b.appendChild(storyBlock(p.story));
    if (!p.leaks.length) b.appendChild(h('p', { class: 'muted', text: 'No leaks found on this project.' }));
    p.leaks.forEach(function (l) {
      var sw = h('span', { class: 'sw' }); sw.style.background = LEAK_COLORS[l.kind];
      b.appendChild(h('div', { class: 'leakcard' }, h('div', { style: 'font-weight:650' }, sw, l.label), h('div', { class: 'amt num', text: money(l.amount) }),
        h('div', { class: 'muted', text: l.detail }), h('div', { class: 'faint num', text: l.hours + ' h' })));
    });
  }

  function coCard(c, compact) {
    var price = h('span', { class: 'price num', text: money(c.price) });
    var seg = h('div', { class: 'seg' }, CO_STATES.map(function (st) {
      return h('button', { class: c.state === st[0] ? 'on' : '', onclick: function (e) { e.stopPropagation(); setCo(c.id, st[0]); } }, st[1]);
    }));
    return h('div', { class: 'co' + (S.selCo === c.id ? ' sel' : ''), onclick: function () { S.coProject = c.project; S.selCo = c.id; render(); } },
      h('div', { class: 'co-top' }, h('span', { class: 'what', text: c.what }), compact ? null : h('span', { class: 'muted', text: c.project_name }), c.in_scope ? h('span', { class: 'pill Healthy', style: 'margin-left:auto', text: 'Covered by SOW' }) : price),
      h('div', { class: 'quote' }, icon('quote'), h('span', { text: c.quote })),
      h('div', { class: 'sowq' }, h('b', { text: 'SOW: ' }), c.sow_quote || 'Not checked against the SOW (rule-based read). Review before sending.'),
      c.in_scope ? null : h('div', { class: 'co-foot' },
        c.work_done ? h('span', { class: 'done-flag', text: 'Already delivered: ' + c.logged_hours + ' h logged' }) : h('span', { class: 'est-flag', text: 'Estimate: size ' + c.size + ' = ' + c.estimate_hours + ' h' }),
        h('span', { class: 'faint num', text: c.hours + ' h x ' + money(c.rate) + '/h (' + c.role + ')' }),
        h('span', { class: 'faint', text: c.from.replace(/<.*>/, '') + ' · ' + c.channel + ' · ' + fmtDate(c.date) }),
        h('span', { style: 'margin-left:auto' }, seg)));
  }

  function setCo(id, state) {
    api('POST', 'co/' + id, { state: state }).then(function () { return load(); }).then(function () {
      toast('Marked ' + state + '. Saved locally only; nothing was sent.');
      if (S.project) openProject(S.project.id, S.tab);
    }).catch(function (e) { toast(e.message); });
  }

  function tabCos(b, p) {
    if (!p.co_items.length) { b.appendChild(h('p', { class: 'muted', text: 'No out-of-scope requests found in this project\'s messages.' })); return; }
    p.co_items.forEach(function (c) { b.appendChild(coCard(c, true)); });
    if (p.draft) b.appendChild(draftCard(p.id, p.draft));
  }

  function draftCard(pid, d) {
    var pre = h('pre', { text: d.body });
    return h('div', { class: 'card draft' }, h('div', { class: 'card-h' }, h('h2', { text: 'Change-order email draft' }), h('span', { class: 'sp' }),
      d.by === 'claude' ? h('span', { class: 'by' }, icon('spark'), 'Claude, prices checked') : h('span', { class: 'faint', text: 'Template' })),
      h('div', { class: 'card-b' }, h('div', { class: 'subj', text: 'Subject: ' + d.subject }), pre,
        h('div', { class: 'actions' },
          h('button', { class: 'btn primary', onclick: function () { copy('Subject: ' + d.subject + '\n\n' + d.body); } }, icon('copy'), 'Copy email'),
          h('button', { class: 'btn', onclick: function () { exportFile('draft', pid); } }, icon('download'), 'Download .txt'),
          h('span', { class: 'faint', style: 'align-self:center', text: 'Total ' + money(d.total) + ' · you send it, not the tool' }))));
  }

  function copy(text) {
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { toast('Copied. Paste it into your email.'); });
  }

  function tabTeam(b, p) {
    var mx = Math.max.apply(null, p.people.map(function (x) { return x.hours; }).concat([1]));
    var card = h('div', { class: 'card-b' });
    p.people.forEach(function (x) {
      var bar = h('div', { class: 'b' }); bar.style.width = (x.hours / mx * 100) + '%';
      card.appendChild(h('div', { class: 'peoplebar' }, h('div', null, h('div', { text: x.name }), h('div', { class: 'faint', style: 'font-size:11px', text: x.role })), h('div', null, bar), h('div', { class: 'num r', text: x.hours + ' h · ' + money(x.cost) })));
    });
    b.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Hours and cost by person' })), card));
  }

  function tabLog(b, p) {
    var rw = /\b(redo|re-do|rework|again|second time|round [3-9]|v[3-9])\b/i;
    var tb = h('tbody');
    p.entries.forEach(function (e) {
      tb.appendChild(h('tr', { class: rw.test(e.notes) ? 'rw' : (!e.billable ? 'nb' : '') }, h('td', { class: 'faint', text: e.id }), h('td', { text: fmtDate(e.date) }), h('td', { text: e.person }),
        h('td', { class: 'num r', text: e.hours }), h('td', { text: e.billable ? '' : 'non-billable' }), h('td', { text: e.notes })));
    });
    b.appendChild(h('p', { class: 'faint', text: 'Latest 80 entries. Red rows read like rework; purple rows are non-billable.' }));
    b.appendChild(h('div', { class: 'card' }, h('table', { class: 'entries' }, tb)));
  }

  function tabSow(b, p) {
    p.messages.forEach(function (m) {
      b.appendChild(h('div', { class: 'ev' }, h('div', { text: m.text }), h('div', { class: 'm', text: m.id + ' · ' + m.from + ' · ' + m.channel + ' · ' + fmtDate(m.date) })));
    });
    b.appendChild(p.sow ? h('pre', { class: 'sow', text: p.sow }) : h('p', { class: 'muted', text: 'No SOW on file for this project.' }));
  }

  // ------------------------------------------------------------------ change orders view
  function changeOrders(v) {
    var d = S.data, k = d.kpis;
    var out = d.change_orders.filter(function (c) { return !c.in_scope; });
    var inS = d.change_orders.filter(function (c) { return c.in_scope; });
    v.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(4,1fr)' },
      kpi('Waiting for a change order', money(k.co_pipeline), out.filter(function (c) { return c.state === 'open' || c.state === 'sent'; }).length + ' request(s)', 'warn'),
      kpi('Delivered but unbilled', money(k.unbilled_scope), 'work already done outside the SOW', k.unbilled_scope ? 'bad' : ''),
      kpi('Approved or billed', money(k.co_approved), 'recovered revenue', 'good'),
      kpi('Covered by the SOW', String(inS.length), 'requests that are already paid for', '')));
    var left = h('div');
    var groups = {};
    out.forEach(function (c) { (groups[c.project] = groups[c.project] || []).push(c); });
    Object.keys(groups).forEach(function (pid) {
      var g = groups[pid];
      left.appendChild(h('div', { class: 'co-group' }, h('h3', null, g[0].project_name, h('span', { class: 'faint', text: g[0].client })), g.map(function (c) { return coCard(c, true); })));
    });
    if (inS.length) left.appendChild(h('div', { class: 'co-group' }, h('h3', { text: 'Covered by the SOW (no charge)' }), inS.map(function (c) { return coCard(c, false); })));
    var pid = S.coProject || (out[0] && out[0].project);
    var dr = d.drafts[pid];
    var right = dr ? draftCard(pid, dr) : h('div', { class: 'card card-b muted', text: 'Select a request to see its change-order draft.' });
    v.appendChild(h('div', { class: 'co-layout' }, left, h('div', null,
      h('div', { style: 'display:flex;gap:8px;margin-bottom:10px' }, h('button', { class: 'btn', onclick: function () { exportFile('change_orders'); } }, icon('download'), 'Export all as CSV')), right)));
  }

  // ------------------------------------------------------------------ utilisation
  function heatColor(u) {
    if (u >= 1.0) return '#ff6b6b';
    if (u >= 0.85) return '#f0b54a';
    if (u >= 0.65) return '#4fd18b';
    if (u >= 0.45) return '#2e8f63';
    return '#3a4250';
  }
  function utilisation(v) {
    var u = S.data.utilisation;
    var t = h('table', { class: 'heat' });
    t.appendChild(h('tr', null, h('th'), u.weeks.map(function (w, i) { return h('th', { class: 'faint', text: (i === u.weeks.length - 1 ? 'This wk ' : 'Wk of ') + fmtDate(w) }); }), h('th', { class: 'faint', text: 'Average' })));
    u.people.forEach(function (p) {
      t.appendChild(h('tr', null, h('td', { class: 'who' }, h('div', { text: p.name }), h('div', { class: 'r', text: p.role + ' · ' + p.capacity + ' h/wk' })),
        p.cells.map(function (c) {
          var cell = h('div', { class: 'cell num', title: c.billable + ' billable of ' + c.hours + ' h', text: pct(c.util) });
          cell.style.background = heatColor(c.util); if (c.util < 0.45) cell.style.color = 'var(--muted)';
          return h('td', null, cell);
        }),
        h('td', null, h('div', { class: 'cell num', style: 'background:var(--panel2);color:var(--text)', text: pct(p.avg_util) }))));
    });
    var scale = h('div', { class: 'scale' }, 'Billable utilisation:', [['#3a4250', '<45%'], ['#2e8f63', '45%'], ['#4fd18b', '65%'], ['#f0b54a', '85%'], ['#ff6b6b', '100%+']].map(function (x) {
      var sp = h('span'); sp.style.background = x[0]; return [sp, x[1]];
    }));
    var over = u.people.filter(function (p) { return p.avg_util >= 0.9; }), under = u.people.filter(function (p) { return p.avg_util < 0.45; });
    v.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(3,1fr)' },
      kpi('Team billable utilisation', pct(u.team_util), 'billable hours / capacity', u.team_util < 0.6 ? 'warn' : 'good'),
      kpi('Running hot (90%+)', String(over.length), over.map(function (p) { return p.name; }).join(', ') || 'nobody', over.length ? 'bad' : 'good'),
      kpi('Light on billable work (<45%)', String(under.length), under.map(function (p) { return p.name; }).join(', ') || 'nobody', under.length ? 'warn' : '')));
    v.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'People x weeks' }), h('span', { class: 'sp' }), scale), h('div', { class: 'card-b' }, t)));
  }

  // ------------------------------------------------------------------ invoicing
  function invoicing(v) {
    var rows = S.data.invoicing, mx = Math.max.apply(null, rows.map(function (r) { return r.earned; }).concat([1]));
    var tb = h('tbody');
    rows.forEach(function (r) {
      var b1 = h('div', { style: 'height:8px;border-radius:4px;background:var(--line2);position:relative' });
      var f = h('div', { style: 'position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--info)' }); f.style.width = (r.invoiced / mx * 100) + '%';
      var g = h('div', { style: 'position:absolute;top:0;bottom:0;border-radius:4px;background:var(--accent)' }); g.style.left = (r.invoiced / mx * 100) + '%'; g.style.width = (r.ready / mx * 100) + '%';
      b1.appendChild(f); b1.appendChild(g);
      tb.appendChild(h('tr', { class: 'row', onclick: function () { openProject(r.id); } }, h('td', null, h('div', { class: 'pname', text: r.name }), h('div', { class: 'pclient', text: r.client + ' · ' + TYPE[r.type] })),
        h('td', { style: 'width:34%' }, b1), h('td', { class: 'r num', text: money(r.earned) }), h('td', { class: 'r num', text: money(r.invoiced) }),
        h('td', { class: 'r num' }, r.ready ? h('b', { style: 'color:var(--accent2)', text: money(r.ready) }) : h('span', { class: 'faint', text: '-' }))));
    });
    v.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(3,1fr)' },
      kpi('Ready to invoice', money(S.data.kpis.ready_to_invoice), 'earned value not yet invoiced', 'warn'),
      kpi('Invoiced to date', money(rows.reduce(function (a, r) { return a + r.invoiced; }, 0)), 'from invoices.csv', ''),
      kpi('Approved change orders', money(S.data.kpis.co_approved), 'added to earned value', 'good')));
    v.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Earned vs invoiced' }), h('span', { class: 'faint', text: 'blue invoiced · gold ready to invoice' }), h('span', { class: 'sp' }),
      h('button', { class: 'btn small', onclick: function () { exportFile('invoicing'); } }, icon('download'), 'CSV')),
      h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Project' }), h('th'), h('th', { class: 'r', text: 'Earned' }), h('th', { class: 'r', text: 'Invoiced' }), h('th', { class: 'r', text: 'Ready' }))), tb)));
    v.appendChild(h('p', { class: 'faint', text: 'Earned: fixed fee x % complete (or hours against forecast), billable hours x rate for time and materials, months started x fee for retainers, plus approved change orders.' }));
  }

  // ------------------------------------------------------------------ data
  function dataView(v) {
    var st = S.status || {}, d = S.data;
    var kind = h('select', null, [['projects', 'Projects'], ['people', 'People and rates'], ['time_entries', 'Time entries (or a Harvest/Clockify export)'], ['invoices', 'Invoices'], ['messages', 'Client messages']].map(function (k) { return h('option', { value: k[0], text: k[1] }); }));
    var file = h('input', { type: 'file', accept: '.csv,text/csv' });
    var msg = h('div', { class: 'muted', style: 'margin-top:8px' });
    var go = h('button', { class: 'btn primary', onclick: function () {
      if (!file.files[0]) { msg.textContent = 'Choose a CSV file first.'; return; }
      var r = new FileReader();
      r.onload = function () { api('POST', 'import', { kind: kind.value, text: r.result }).then(function (j) { msg.textContent = j.detail; if (j.ok) load(); }); };
      r.readAsText(file.files[0]);
    } }, 'Import');
    var tpl = h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, (st.templates || []).map(function (t) { return h('a', { class: 'btn small', href: '/templates/' + t, download: t }, icon('download'), t); }));
    var conns = h('div');
    Object.keys(st.connectors || {}).forEach(function (c) {
      var x = st.connectors[c];
      conns.appendChild(h('div', { style: 'display:flex;gap:10px;align-items:center;margin:6px 0' }, h('b', { text: c === 'harvest' ? 'Harvest' : 'Clockify' }),
        h('span', { class: 'tag', text: x.enabled ? (x.token_set ? 'connected (read-only)' : 'switched on, token missing') : 'not connected' })));
    });
    v.appendChild(h('div', { class: 'grid2' },
      h('div', { style: 'display:flex;flex-direction:column;gap:18px' },
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Import your files' })), h('div', { class: 'card-b' },
          d.demo ? h('p', { class: 'flag', text: 'You are looking at the demo. Run python3 run.py (without --demo) to import your own files.' }) : null,
          h('div', { class: 'drop' }, h('div', { style: 'display:flex;gap:10px;justify-content:center;flex-wrap:wrap' }, kind, file, go), msg),
          h('p', { class: 'muted', text: 'Blank templates (same columns the tool reads):' }), tpl)),
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Timesheet connections (read-only)' })), h('div', { class: 'card-b' }, conns,
          h('p', { class: 'muted', text: 'Switch these on in settings.ini and put HARVEST_TOKEN or CLOCKIFY_API_KEY in the .env file. They only ever read time entries.' })))),
      h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Notes from this run' })), h('div', { class: 'card-b' },
        h('ul', { class: 'notes' }, (d.notes.length ? d.notes : ['Nothing to flag.']).map(function (n) { return h('li', { text: n }); })),
        d.injection_flags.length ? h('div', null, h('p', { class: 'flag' }, icon('alert'), ' Instruction-like text in client data (treated as data only):'),
          h('ul', { class: 'notes' }, d.injection_flags.map(function (f) { return h('li', { text: '"' + f.phrase + '" in ' + f.where }); }))) : null,
        d.claude_usage ? h('p', { class: 'faint', text: 'Claude this run: ' + d.claude_usage.calls + ' calls, ' + d.claude_usage.tool_calls + ' tool calls, about ' + d.claude_usage.cost_usd + ' USD.' }) : null))));
  }

  // ------------------------------------------------------------------ actions
  function exportFile(kind, pid) {
    api('POST', 'export/' + kind, { project_id: pid || '' }).then(function (j) {
      var a = h('a', { href: j.url, download: '' }); document.body.appendChild(a); a.click(); a.remove();
    }).catch(function (e) { toast(e.message); });
  }

  function ask(q) {
    var request = ++askRequest;
    var box = $('answer');
    clear(box); box.classList.remove('hidden');
    box.appendChild(h('div', null, h('div', { class: 'who', text: 'Thinking...' })));
    api('POST', 'ask', { question: q }).then(function (r) {
      if (request !== askRequest) return;
      clear(box);
      var links = h('div', { style: 'margin-top:6px;display:flex;gap:6px' }, (r.project_ids || []).map(function (id) {
        var p = S.data.projects.filter(function (x) { return x.id === id; })[0];
        return p ? h('button', { class: 'chip', onclick: function () { openProject(id); } }, p.name) : null;
      }));
      box.appendChild(h('div', { style: 'flex:1' }, h('div', { class: 'who' }, r.mode === 'claude' ? 'Claude · numbers checked against the tool' : 'Profit Guard · from the computed figures'),
        h('p', { text: r.answer }), links));
      box.appendChild(h('button', { class: 'x', onclick: function () { ++askRequest; box.classList.add('hidden'); } }, icon('x')));
    }).catch(function (e) { if (request !== askRequest) return; clear(box); box.appendChild(h('p', { text: e.message })); });
  }

  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'portfolio')]).then(function (r) { S.status = r[0]; S.data = r[1]; render(); });
  }

  function init() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname + location.search); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    $('askForm').addEventListener('submit', function (e) { e.preventDefault(); var q = $('askInput').value.trim(); if (q) ask(q); });
    $('refreshBtn').addEventListener('click', function () { api('POST', 'refresh').then(function () { setTimeout(load, 400); toast('Refreshed.'); }); });
    $('drawerBg').addEventListener('click', closeDrawer);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeDrawer();
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT') { e.preventDefault(); $('askInput').focus(); }
    });
    var qs = /[?&]view=([a-z]+)/.exec(location.search), qp = /[?&]project=([A-Za-z0-9]+)/.exec(location.search);
    if (qs) S.view = qs[1];
    nav();
    load().then(function () { if (qp) openProject(qp[1], (/[?&]tab=([a-z]+)/.exec(location.search) || [])[1]); }).catch(function (e) { clear($('view')).appendChild(h('div', { class: 'loading', text: 'Could not load: ' + e.message + '. Open the link printed in the terminal (it carries the session key).' })); });
  }
  init();
})();
