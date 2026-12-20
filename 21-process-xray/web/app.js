/* Process X-Ray web UI. Vanilla JS, no dependencies, works offline against the local server.
 * Every string from the API is inserted as text (never innerHTML): ticket summaries are third-party text.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'xray.session';
  var SVGNS = 'http://www.w3.org/2000/svg';
  var revision = 0, askRequest = 0, caseRequest = 0;
  var S = { token: '', status: null, a: null, xray: null, filters: {}, view: 'map', metric: 'freq', paths: 70, rework: true,
            selected: null, caseQuery: '', caseSort: 'days' };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      var v = props[k];
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k === 'style') setStyle(el, v);
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  // CSP forbids style attributes, so styles go through the CSSOM instead.
  function setStyle(el, css) {
    String(css).split(';').forEach(function (d) { var i = d.indexOf(':'); if (i > 0) el.style.setProperty(d.slice(0, i).trim(), d.slice(i + 1).trim()); });
  }
  function add(el, c) {
    if (c == null || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs || {}) el.setAttribute(k, attrs[k]);
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c != null) el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); }
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function fmt(n, d) { return n == null ? '–' : Number(n).toFixed(d == null ? 1 : d); }

  // ------------------------------------------------------------------ API
  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined }).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }
  function qs() {
    var p = [];
    for (var k in S.filters) if (S.filters[k]) p.push(encodeURIComponent(k) + '=' + encodeURIComponent(S.filters[k]));
    return p.length ? '?' + p.join('&') : '';
  }

  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash), vm = /[&#]v=(\w+)/.exec(location.hash);
    if (vm) S.view = vm[1];
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    wire();
    api('GET', 'status').then(function (st) {
      S.status = st;
      renderChips();
      if (!st.cases) { openData(true); return; }
      refresh(true).then(function () { if (S.view !== 'map') setView(S.view); });
    }).catch(function (e) {
      clear($('main')).appendChild(h('div', { class: 'empty' }, 'Could not reach the local server: ' + e.message + '. Open the link printed in the terminal.'));
    });
  }

  function refresh(withXray) {
    var request = ++revision;
    ++askRequest;
    closeDrawer();
    clear($('ask-out'));
    clear($('xray'));
    $('verified').textContent = '';
    return api('GET', 'analysis' + qs()).then(function (a) {
      if (request !== revision) return;
      S.a = a;
      renderFilters(); renderKpis(); renderView();
      return loadXray(request);
    }).catch(function (e) { if (request === revision) clear($('xray')).appendChild(h('div', { class: 'err-msg' }, e.message)); });
  }
  function loadXray(request) {
    clear($('xray')).appendChild(h('div', { class: 'mode' }, 'Reading the process...'));
    return api('GET', 'xray' + qs()).then(function (x) { if (request !== revision) return; S.xray = x; renderXray(); });
  }

  // ------------------------------------------------------------------ header
  function renderChips() {
    var st = S.status;
    $('chip-source').textContent = st.demo ? 'Demo · Brightwork Studio' : ({ csv: 'Imported CSV', jira: 'Jira (read-only)', none: 'No data' }[st.source] || st.source);
    var ai = { live: 'Claude on', saved: 'Claude: saved demo answers', off: 'Claude off' }[st.ai];
    $('chip-ai').textContent = ai;
    $('chip-ai').className = 'chip' + (st.ai === 'live' ? ' live' : '');
    $('side-note').textContent = (st.model.flow || []).join(' → ');
  }
  function renderFilters() {
    var box = clear($('filters'));
    var attrs = S.a.attributes || {};
    [['client', 'Client'], ['type', 'Type'], ['priority', 'Priority'], ['team', 'Team']].forEach(function (p) {
      var vals = attrs[p[0]] || [];
      if (!vals.length) return;
      var sel = h('select', { 'aria-label': p[1], onchange: function () { S.filters[p[0]] = sel.value; delete S.filters.variant; S.selected = null; refresh(); } },
        h('option', { value: '' }, 'All'), vals.map(function (v) { return h('option', { value: v }, v); }));
      sel.value = S.filters[p[0]] || '';
      box.appendChild(h('label', null, p[1], sel));
    });
    var any = Object.keys(S.filters).some(function (k) { return S.filters[k]; });
    if (any) box.appendChild(h('button', { class: 'btn small', type: 'button', onclick: function () { S.filters = {}; refresh(); } }, 'Clear filters'));
  }
  function renderKpis() {
    var sm = S.a.summary || {};
    var box = clear($('kpis'));
    function k(label, v, unit, d, alert) {
      box.appendChild(h('div', { class: 'kpi' + (alert ? ' alert' : '') }, h('div', { class: 'k' }, label),
        h('div', { class: 'v' }, String(v), unit ? h('small', null, unit) : null), h('div', { class: 'd' }, d || '')));
    }
    k('Cases', sm.cases, '', sm.closed_cases + ' closed · ' + sm.open_cases + ' open');
    k('Median throughput', fmt(sm.median_throughput_days), 'days', 'P90 ' + fmt(sm.p90_throughput_days) + ' days');
    k('Rework', fmt(sm.rework_rate), '%', sm.rework_cases + ' cases repeat a step', sm.rework_rate > 15);
    k('Conformance', fmt(sm.conformance_rate), '%', sm.conforming_cases + ' follow the intended flow', sm.conformance_rate < 80);
    k('Variants', sm.variants, '', 'top path covers ' + fmt(sm.top_variant_share) + '%');
    k('Events', sm.events, '', (sm.activities || 0) + ' distinct steps');
    k('Period', (sm.first_event || '').slice(5), '', 'to ' + (sm.last_event || ''));
  }

  // ------------------------------------------------------------------ views
  function wire() {
    Array.prototype.forEach.call(document.querySelectorAll('.nav'), function (b) {
      b.addEventListener('click', function () { setView(b.getAttribute('data-view')); });
    });
    Array.prototype.forEach.call(document.querySelectorAll('.seg button'), function (b) {
      b.addEventListener('click', function () {
        S.metric = b.getAttribute('data-metric');
        Array.prototype.forEach.call(document.querySelectorAll('.seg button'), function (x) { x.classList.toggle('on', x === b); });
        drawMap();
      });
    });
    $('paths').addEventListener('input', function () { S.paths = +this.value; $('paths-val').textContent = S.paths + '%'; drawMap(); });
    $('show-rework').addEventListener('change', function () { S.rework = this.checked; drawMap(); });
    $('btn-data').addEventListener('click', function () { openData(false); });
    $('btn-flow').addEventListener('click', openFlow);
    $('drawer-x').addEventListener('click', closeDrawer);
    $('drawer').addEventListener('click', function (e) { if (e.target === this) closeDrawer(); });
    $('modal-x').addEventListener('click', function () { $('modal').hidden = true; });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); ask($('ask-input').value); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeDrawer(); $('modal').hidden = true; }
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA') return;
      var map = { '1': 'map', '2': 'variants', '3': 'bottlenecks', '4': 'conformance', '5': 'cases' };
      if (map[e.key]) setView(map[e.key]);
      if (e.key === '/') { e.preventDefault(); $('ask-input').focus(); }
    });
    window.addEventListener('resize', function () { if (S.view === 'map') drawMap(); });
  }
  function setView(v) {
    S.view = v;
    Array.prototype.forEach.call(document.querySelectorAll('.nav'), function (b) { b.classList.toggle('on', b.getAttribute('data-view') === v); });
    ['map', 'variants', 'bottlenecks', 'conformance', 'cases'].forEach(function (x) { $('view-' + x).hidden = x !== v; });
    renderView();
  }
  function renderView() {
    if (!S.a || !S.a.summary) return;
    var pill = $('variant-pill');
    pill.hidden = !S.filters.variant;
    if (S.filters.variant) {
      clear(pill).appendChild(document.createTextNode('Showing variant ' + S.filters.variant));
      pill.appendChild(h('button', { type: 'button', 'aria-label': 'Show all variants', onclick: function () { S.filters.variant = ''; refresh(false); } }, '×'));
    }
    ({ map: drawMap, variants: renderVariants, bottlenecks: renderBottlenecks, conformance: renderConformance, cases: renderCases })[S.view]();
  }

  // ------------------------------------------------------------------ process map (SVG, layout computed here)
  function drawMap() {
    var svg = $('map');
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var a = S.a, flow = (a.model.flow || []), acts = {};
    a.activities.forEach(function (x) { acts[x.name] = x; });
    var main = flow.filter(function (n) { return acts[n]; });
    var extra = a.activities.filter(function (x) { return main.indexOf(x.name) < 0; }).map(function (x) { return x.name; });
    var NW = 158, NH = 72, GAP = 50, LANE = 160;
    var W = Math.max(1100, 200 + main.length * (NW + GAP)), H = 480;
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    var pos = {};
    main.forEach(function (n, i) { pos[n] = { x: 120 + i * (NW + GAP), y: LANE, w: NW, h: NH }; });
    pos.__start__ = { x: 40, y: LANE + NH / 2 - 14, w: 28, h: 28, circle: true };
    pos.__end__ = { x: 120 + main.length * (NW + GAP) - GAP + 34, y: LANE + NH / 2 - 14, w: 28, h: 28, circle: true };
    // side states sit under the steps they connect to
    extra.forEach(function (n, j) {
      var xs = [];
      a.edges.forEach(function (e) {
        if (e.from === n && pos[e.to] && !pos[e.to].side) xs.push(pos[e.to].x);
        if (e.to === n && pos[e.from] && !pos[e.from].side) xs.push(pos[e.from].x);
      });
      var x = xs.length ? xs.reduce(function (p, c) { return p + c; }, 0) / xs.length : 120 + j * (NW + GAP);
      pos[n] = { x: x + j * 30, y: LANE + 210, w: NW, h: NH, side: true };
    });
    var defs = s('defs', null);
    [['a-fwd', '#9085e9'], ['a-back', '#e8873a'], ['a-skip', '#d55181'], ['a-side', '#8a89a0']].forEach(function (m) {
      defs.appendChild(s('marker', { id: m[0], viewBox: '0 0 10 10', refX: '8', refY: '5', markerWidth: '6', markerHeight: '6', orient: 'auto-start-reverse' },
        s('path', { d: 'M0 0L10 5L0 10z', fill: m[1] })));
    });
    svg.appendChild(defs);

    var edges = a.edges.filter(function (e) { return pos[e.from] && pos[e.to]; });
    var sorted = edges.slice().sort(function (x, y) { return y.count - x.count; });
    var keepN = Math.max(1, Math.ceil(sorted.length * S.paths / 100));
    var keep = sorted.slice(0, keepN);
    if (!S.rework) keep = keep.filter(function (e) { return !e.backward; });
    var maxC = Math.max.apply(null, edges.map(function (e) { return e.count; }).concat([1]));
    var gEdges = s('g'), gLabels = s('g'), gNodes = s('g');
    svg.appendChild(gEdges); svg.appendChild(gNodes); svg.appendChild(gLabels);
    var idx = function (n) { return main.indexOf(n); };
    var maxDays = Math.max.apply(null, a.edges.map(function (e) { return e.median_days || 0; }).concat([0.1]));

    keep.forEach(function (e) {
      var p = pos[e.from], q = pos[e.to], d, kind = 'fwd', lx, ly;
      var i = idx(e.from), j = idx(e.to);
      var pmx = p.x + p.w / 2, qmx = q.x + q.w / 2;
      if (p.side || q.side) {
        kind = 'side';
        var y1 = p.side ? p.y : p.y + p.h, y2 = q.side ? q.y : q.y + q.h;
        var off = p.side ? 26 : -26;
        d = 'M' + (pmx + off) + ' ' + y1 + ' C' + (pmx + off) + ' ' + (y1 + (y2 - y1) / 2) + ' ' + (qmx - off) + ' ' + (y1 + (y2 - y1) / 2) + ' ' + (qmx - off) + ' ' + y2;
        lx = (pmx + qmx) / 2 + off; ly = (y1 + y2) / 2;
      } else if (e.from === '__start__' || e.to === '__end__') {
        if ((e.from === '__start__' && j === 0) || (e.to === '__end__' && i === main.length - 1)) {
          d = 'M' + (p.x + p.w) + ' ' + (p.y + p.h / 2) + ' L' + q.x + ' ' + (q.y + q.h / 2);
          lx = (p.x + p.w + q.x) / 2; ly = p.y + p.h / 2 - 12;
        } else {
          kind = 'skip';
          var top = LANE - 60 - 22 * Math.abs((e.to === '__end__' ? main.length : j) - (e.from === '__start__' ? -1 : i));
          d = 'M' + pmx + ' ' + p.y + ' Q' + ((pmx + qmx) / 2) + ' ' + (top - 40) + ' ' + qmx + ' ' + q.y;
          lx = (pmx + qmx) / 2; ly = (p.y + q.y) / 4 + (top - 40) / 2;
        }
      } else if (e.backward) {
        kind = 'back';
        var depth = LANE + NH + 40 + 30 * Math.abs(i - j);
        d = 'M' + (pmx - 18) + ' ' + (p.y + p.h) + ' Q' + ((pmx + qmx) / 2) + ' ' + (depth + 40) + ' ' + (qmx + 18) + ' ' + (q.y + q.h);
        lx = (pmx + qmx) / 2; ly = (p.y + p.h + q.y + q.h) / 4 + (depth + 40) / 2;
      } else if (j === i + 1) {
        d = 'M' + (p.x + p.w) + ' ' + (p.y + p.h / 2) + ' L' + q.x + ' ' + (q.y + q.h / 2);
        lx = (p.x + p.w + q.x) / 2; ly = p.y + p.h / 2 - 12;
      } else {
        kind = 'skip';
        var top2 = LANE - 50 - 26 * Math.abs(j - i);
        d = 'M' + (pmx + 14) + ' ' + p.y + ' Q' + ((pmx + qmx) / 2) + ' ' + top2 + ' ' + (qmx - 14) + ' ' + q.y;
        lx = (pmx + qmx) / 2; ly = (p.y + q.y) / 4 + top2 / 2;
      }
      var color = { fwd: '#9085e9', back: '#e8873a', skip: '#d55181', side: '#8a89a0' }[kind];
      var width = 1.5 + 7 * e.count / maxC;
      if (S.metric === 'time' && kind !== 'side') {
        var t = (e.median_days || 0) / maxDays;
        color = kind === 'back' ? '#e8873a' : mix('#6d63c7', '#e66767', t);
      }
      var g = s('g', { class: 'edge' + (S.selected && S.selected.edge === e ? ' sel' : '') });
      g.appendChild(s('path', { class: 'vis', d: d, fill: 'none', stroke: color, 'stroke-width': width.toFixed(1), 'stroke-linecap': 'round',
        opacity: kind === 'side' ? 0.7 : 0.9, 'marker-end': 'url(#a-' + kind + ')' }));
      var hit = s('path', { class: 'hit', d: d });
      g.appendChild(hit);
      g.addEventListener('mousemove', function (ev) { tip(ev, edgeTip(e)); });
      g.addEventListener('mouseleave', hideTip);
      g.addEventListener('click', function () { S.selected = { edge: e }; drawMap(); showEdge(e); });
      gEdges.appendChild(g);
      var label = S.metric === 'time' ? (e.from === '__start__' || e.to === '__end__' ? '' : fmt(e.median_days) + 'd') : String(e.count);
      if (label) {
        var tw = label.length * 8 + 12;
        gLabels.appendChild(s('g', { class: 'elabel' }, s('rect', { x: lx - tw / 2, y: ly - 11, width: tw, height: 22, rx: 11 }),
          s('text', { x: lx, y: ly + 5, 'text-anchor': 'middle' }, label)));
      }
    });

    var maxE = Math.max.apply(null, a.activities.map(function (x) { return x.events; }));
    var maxM = Math.max.apply(null, a.activities.map(function (x) { return x.median_days; }).concat([0.1]));
    Object.keys(pos).forEach(function (n) {
      var p = pos[n];
      if (p.circle) {
        gNodes.appendChild(s('g', null, s('circle', { cx: p.x + 14, cy: p.y + 14, r: 13, fill: n === '__start__' ? '#1b1a2e' : '#1b2e24',
          stroke: n === '__start__' ? '#9085e9' : '#3fbf7a', 'stroke-width': 2 }),
          s('text', { x: p.x + 14, y: p.y + 46, 'text-anchor': 'middle', fill: '#8a89a0', 'font-size': 11 }, n === '__start__' ? 'Start' : 'End')));
        return;
      }
      var x = acts[n];
      var t = S.metric === 'time' ? x.median_days / maxM : x.events / maxE;
      var fill = S.metric === 'time' ? mix('#1f1d33', '#6b2b33', t) : mix('#1a1930', '#3c3478', t);
      var stroke = S.metric === 'time' ? mix('#4d4875', '#e66767', t) : mix('#3a3760', '#9085e9', t);
      var isBn = (S.a.bottlenecks || []).slice(0, 2).indexOf(n) >= 0 && S.metric === 'time';
      var g = s('g', { class: 'node' + (S.selected && S.selected.node === n ? ' sel' : ''), transform: 'translate(' + p.x + ',' + p.y + ')', tabindex: '0', role: 'button', 'aria-label': n });
      g.appendChild(s('rect', { width: p.w, height: p.h, rx: 12, fill: fill, stroke: stroke, 'stroke-dasharray': x.in_model ? null : '4 3' }));
      g.appendChild(s('text', { x: p.w / 2, y: 30, 'text-anchor': 'middle', fill: '#ecebf4', 'font-size': 16, 'font-weight': 600 }, n));
      var sub = S.metric === 'time' ? (n === a.model.flow[a.model.flow.length - 1] ? x.events + ' done' : 'median ' + fmt(x.median_days) + 'd') : x.events + ' visits';
      g.appendChild(s('text', { x: p.w / 2, y: 53, 'text-anchor': 'middle', fill: '#b9b8c9', 'font-size': 12.5, 'font-family': 'ui-monospace, Menlo, monospace' }, sub));
      if (isBn) g.appendChild(s('text', { x: p.w - 10, y: 16, 'text-anchor': 'end', fill: '#e66767', 'font-size': 10, 'font-weight': 700 }, 'SLOW'));
      if (x.open_now) g.appendChild(s('circle', { cx: 12, cy: 12, r: 4, fill: '#e3a72f' }));
      g.addEventListener('mousemove', function (ev) { tip(ev, nodeTip(x)); });
      g.addEventListener('mouseleave', hideTip);
      g.addEventListener('click', function () { S.selected = { node: n }; drawMap(); showNode(x); });
      g.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { S.selected = { node: n }; showNode(x); } });
      gNodes.appendChild(g);
    });
    svg.appendChild(s('text', { x: 20, y: H - 16, fill: '#8a89a0', 'font-size': 13 },
      'Showing ' + keep.length + ' of ' + edges.length + ' transitions · line width = number of times · ' +
      (S.metric === 'time' ? 'colour = median days' : 'amber dot = tickets sitting there now')));
    quickFacts();
  }
  function quickFacts() {
    var box = clear($('map-facts')), a = S.a;
    var slow = a.activities.filter(function (x) { return x.name === (a.bottlenecks || [])[0]; })[0];
    var loop = (a.loops || [])[0], dev = (a.deviations || []).filter(function (d) { return d.type !== 'rework'; })[0], drv = (a.drivers || [])[0];
    function card(k, title, body, onclick) { box.appendChild(h('button', { class: 'fact', type: 'button', onclick: onclick }, h('div', { class: 'k' }, k), h('div', { class: 't' }, title), h('div', { class: 'd' }, body))); }
    if (slow) card('Most time held', slow.name, fmt(slow.share_of_time) + '% of all time · median ' + fmt(slow.median_days) + ' days', function () { showNode(slow); });
    if (loop) card('Biggest rework loop', loop.from + ' → ' + loop.to, loop.cases + ' tickets (' + fmt(loop.rate) + '%) sent back', function () { var e = a.edges.filter(function (x) { return x.from === loop.from && x.to === loop.to; })[0]; if (e) showEdge(e); });
    if (dev) card('Top deviation', dev.detail, dev.cases + ' tickets' + (dev.top_client && dev.top_client.client ? ' · mostly ' + dev.top_client.client : ''), function () { setView('conformance'); });
    if (drv) card('Stand-out group', drv.value, fmt(drv.rate) + '% ' + { slow: 'slow', rework: 'reworked', nonconforming: 'off-flow' }[drv.metric] + ' vs ' + fmt(drv.overall) + '% overall', function () { S.filters = {}; S.filters[drv.attribute] = drv.value; refresh(); });
  }
  function mix(c1, c2, t) {
    t = Math.max(0, Math.min(1, t || 0));
    var a = [1, 3, 5].map(function (i) { return parseInt(c1.substr(i, 2), 16); });
    var b = [1, 3, 5].map(function (i) { return parseInt(c2.substr(i, 2), 16); });
    return '#' + a.map(function (v, i) { return ('0' + Math.round(v + (b[i] - v) * t).toString(16)).slice(-2); }).join('');
  }
  function label(n) { return n === '__start__' ? 'Start' : n === '__end__' ? 'End' : n; }
  function nodeTip(x) { return [h('b', null, x.name), h('div', null, x.events + ' visits by ' + x.cases + ' tickets'), h('div', null, 'Median ' + fmt(x.median_days) + ' days · P90 ' + fmt(x.p90_days) + ' days'), h('div', null, fmt(x.share_of_time) + '% of all time · ' + x.open_now + ' open now')]; }
  function edgeTip(e) { return [h('b', null, label(e.from) + ' → ' + label(e.to)), h('div', null, e.count + ' times, ' + e.cases + ' tickets'), e.from !== '__start__' && e.to !== '__end__' ? h('div', null, 'Median ' + fmt(e.median_days) + ' days to move') : null, e.backward ? h('div', { style: 'color:#e8873a' }, 'Sent back: rework') : null]; }
  function tip(ev, content) {
    var t = $('tip'), wrap = $('map-wrap').getBoundingClientRect();
    clear(t); add(t, content); t.hidden = false;
    var x = ev.clientX - wrap.left + 14, y = ev.clientY - wrap.top + 14;
    if (x > wrap.width - 290) x -= 300;
    t.style.left = x + 'px'; t.style.top = y + 'px';
  }
  function hideTip() { $('tip').hidden = true; }

  // ------------------------------------------------------------------ drawer: node, edge, case
  function caseChip(id) { return h('button', { class: 'casechip', type: 'button', onclick: function () { openCase(id); } }, id); }
  function drawer(content) { ++caseRequest; var b = clear($('drawer-body')); add(b, content); $('drawer').hidden = false; }
  function closeDrawer() { ++caseRequest; $('drawer').hidden = true; if (S.selected) { S.selected = null; if (S.view === 'map' && S.a) drawMap(); } }
  function kv(pairs) { return h('div', { class: 'kv' }, pairs.map(function (p) { return h('div', null, h('div', { class: 'k' }, p[0]), h('div', { class: 'v' }, String(p[1]))); })); }
  function showNode(x) {
    var outs = S.a.edges.filter(function (e) { return e.from === x.name; }), ins = S.a.edges.filter(function (e) { return e.to === x.name; });
    drawer([h('h3', null, x.name), h('p', { class: 'hint' }, x.in_model ? 'Step in the intended flow' : 'Not in the intended flow'),
      kv([['Visits', x.events], ['Tickets', x.cases], ['Median days', fmt(x.median_days)], ['P90 days', fmt(x.p90_days)], ['Share of time', fmt(x.share_of_time) + '%'], ['Repeated in', x.repeat_cases + ' tickets']]),
      h('h4', null, 'Comes from'), flowTable(ins, 'from'), h('h4', null, 'Goes to'), flowTable(outs, 'to'),
      h('h4', null, 'Longest stays'), h('div', { class: 'steps' }, x.slowest_cases.map(caseChip))]);
  }
  function flowTable(rows, key) {
    return h('table', null, h('tr', null, h('th', null, 'Step'), h('th', null, 'Times'), h('th', null, 'Median days')),
      rows.map(function (e) { return h('tr', null, h('td', null, label(e[key]), e.backward ? ' ' : null, e.backward ? h('span', { class: 'tag rw' }, 'rework') : null), h('td', { class: 'num' }, String(e.count)), h('td', { class: 'num' }, fmt(e.median_days))); }));
  }
  function showEdge(e) {
    drawer([h('h3', null, label(e.from) + ' → ' + label(e.to)), e.backward ? h('span', { class: 'tag rw' }, 'Sent back (rework)') : null,
      kv([['Times', e.count], ['Tickets', e.cases], ['Median days', fmt(e.median_days)], ['P90 hours', fmt(e.p90_hours)]]),
      h('h4', null, 'Example tickets'), h('div', { class: 'steps' }, e.example_cases.map(caseChip))]);
  }
  function openCase(id) {
    var request = ++caseRequest, context = revision;
    api('GET', 'case/' + encodeURIComponent(id)).then(function (c) {
      if (request !== caseRequest || context !== revision) return;
      var maxd = Math.max.apply(null, c.steps.map(function (x) { return x.days; }).concat([0.1]));
      var row = (S.a.cases || []).filter(function (r) { return r.id === id; })[0] || {};
      drawer([h('h3', null, c.id), h('p', null, c.summary),
        c.summary_flags && c.summary_flags.length ? h('div', { class: 'note flag' }, 'This ticket text contains instructions aimed at an AI ("' + c.summary_flags.join('", "') + '"). It is treated as data only and flagged in the X-Ray.') : null,
        h('div', { class: 'steps' }, Object.keys(c.attrs).map(function (k) { return h('span', { class: 'tag' }, k + ': ' + c.attrs[k]); })),
        kv([['Total days', fmt(row.days)], ['Variant', row.variant || '–'], ['Steps', c.steps.length], ['Status', row.closed ? 'Closed' : 'Open: ' + row.current]]),
        c.deviations.length ? h('div', null, h('h4', null, 'Deviations'), c.deviations.map(function (d) { return h('div', { class: 'tag no', style: 'margin:2px' }, d); })) : h('span', { class: 'tag ok' }, 'Follows the intended flow'),
        h('div', { class: 'timeline' }, c.steps.map(function (st, i) {
          var back = i > 0 && S.a.model.flow.indexOf(st.activity) >= 0 && S.a.model.flow.indexOf(st.activity) < S.a.model.flow.indexOf(c.steps[i - 1].activity);
          return h('div', { class: 'tl' }, h('div', null, h('div', null, st.activity), h('div', { class: 'when' }, st.at.replace('T', ' ').slice(0, 16) + (st.resource ? ' · ' + st.resource : ''))),
            h('div', { class: 'bar' }, h('i', { class: back ? 'back' : '', style: 'width:' + Math.max(2, 100 * st.days / maxd) + '%' })),
            h('div', { class: 'num' }, st.open ? fmt(st.days) + 'd…' : fmt(st.days) + 'd'));
        }))]);
    });
  }

  // ------------------------------------------------------------------ variants
  function renderVariants() {
    var v = clear($('view-variants'));
    v.appendChild(h('div', { class: 'panel' }, h('h3', null, 'Variants'), h('p', { class: 'hint' }, 'Every distinct path tickets took, most common first. Click one to see only those tickets on the map.')));
    var flow = S.a.model.flow;
    S.a.variants.slice(0, 30).forEach(function (x) {
      var chips = [];
      x.steps.forEach(function (st, i) {
        if (i) chips.push(h('span', { class: 'arrow' }, '›'));
        var back = i > 0 && flow.indexOf(st) >= 0 && flow.indexOf(st) < flow.indexOf(x.steps[i - 1]);
        chips.push(h('span', { class: 'step' + (back ? ' back' : '') }, st));
      });
      v.appendChild(h('div', { class: 'variant' + (S.filters.variant === x.id ? ' sel' : ''), onclick: function () { S.filters.variant = x.id; setView('map'); refresh(false); } },
        h('div', { class: 'vid' }, x.id), h('div', null, h('div', { class: 'steps' }, chips),
          h('div', { style: 'margin-top:6px' }, x.conforming ? h('span', { class: 'tag ok' }, 'conforms') : x.deviations.map(function (d) { return h('span', { class: 'tag no', style: 'margin-right:4px' }, d); }))),
        h('div', { class: 'vstats' }, h('div', null, h('b', { class: 'num' }, String(x.cases)), ' tickets · ', h('span', { class: 'num' }, fmt(x.share) + '%')),
          h('div', null, x.median_days == null ? 'none closed yet' : 'median ' + fmt(x.median_days) + ' days'), h('div', { class: 'bar' }, h('i', { style: 'width:' + Math.min(100, x.share * 2) + '%' })))));
    });
  }

  // ------------------------------------------------------------------ bottlenecks
  function renderBottlenecks() {
    var v = clear($('view-bottlenecks'));
    var acts = S.a.activities.filter(function (x) { return x.median_days > 0; }).sort(function (a, b) { return b.total_days - a.total_days; });
    var maxP = Math.max.apply(null, acts.map(function (x) { return x.p90_days; }).concat([0.1]));
    var W = 920, rowH = 34, H = acts.length * rowH + 40, L = 140, R = 260;
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': 'Median and P90 days per step' });
    svg.style.width = '100%'; svg.style.maxWidth = W + 'px';
    for (var g = 0; g <= 4; g++) {
      var gx = L + (W - L - R) * g / 4;
      svg.appendChild(s('line', { x1: gx, x2: gx, y1: 10, y2: H - 22, stroke: '#262838' }));
      svg.appendChild(s('text', { x: gx, y: H - 6, fill: '#8a89a0', 'font-size': 11, 'text-anchor': 'middle' }, fmt(maxP * g / 4) + 'd'));
    }
    acts.forEach(function (x, i) {
      var y = 14 + i * rowH, sc = (W - L - R) / maxP;
      var grp = s('g', null, s('text', { x: L - 10, y: y + 15, fill: '#ecebf4', 'font-size': 13, 'text-anchor': 'end' }, x.name),
        s('rect', { x: L, y: y + 6, width: Math.max(2, x.p90_days * sc), height: 12, rx: 4, fill: '#3a3366' }),
        s('rect', { x: L, y: y + 6, width: Math.max(2, x.median_days * sc), height: 12, rx: 4, fill: '#9085e9' }),
        s('text', { x: L + x.p90_days * sc + 8, y: y + 16, fill: '#b9b8c9', 'font-size': 11, 'font-family': 'ui-monospace, Menlo, monospace' }, fmt(x.median_days) + ' / ' + fmt(x.p90_days) + 'd · ' + fmt(x.share_of_time) + '% of time'));
      grp.appendChild(s('title', null, x.name + ': median ' + fmt(x.median_days) + ' days, P90 ' + fmt(x.p90_days) + ' days'));
      grp.style.cursor = 'pointer';
      grp.addEventListener('click', function () { showNode(x); });
      svg.appendChild(grp);
    });
    v.appendChild(h('div', { class: 'panel' }, h('h3', null, 'Where tickets wait'), h('p', { class: 'hint' }, 'Time spent in each step: median (solid) and P90 (pale), ordered by total time consumed. Click a bar for details.'),
      h('div', { class: 'steps', style: 'margin-bottom:8px' }, h('span', { class: 'lg fwd' }), 'median', h('span', { class: 'lg', style: 'background:#3a3366' }), 'P90'), svg));
    var m = (S.a.step_matrix || {}).client || [];
    if (m.length) {
      var steps = S.a.model.flow.filter(function (st) { return m.some(function (r) { return r.steps[st] != null; }); });
      var mx = 0; m.forEach(function (r) { steps.forEach(function (st) { mx = Math.max(mx, r.steps[st] || 0); }); });
      v.appendChild(h('div', { class: 'panel' }, h('h3', null, 'Median days per step, by client'), h('p', { class: 'hint' }, 'Darker = longer. Spot the client whose tickets stall in one step.'),
        h('table', { class: 'heat' }, h('tr', null, h('th', null, 'Client'), steps.map(function (st) { return h('th', { style: 'text-align:center' }, st); })),
          m.map(function (r) {
            return h('tr', null, h('td', null, r.value + ' ', h('span', { class: 'tag' }, r.cases + '')), steps.map(function (st) {
              var val = r.steps[st], t = val == null ? 0 : val / (mx || 1);
              return h('td', { class: 'h', style: 'background:' + mix('#191a26', '#b8463f', t) + ';color:' + (t > 0.55 ? '#fff' : '#b9b8c9') }, val == null ? '–' : fmt(val));
            }));
          }))));
    }
  }

  // ------------------------------------------------------------------ conformance
  function renderConformance() {
    var v = clear($('view-conformance')), sm = S.a.summary;
    var devs = S.a.deviations, maxD = Math.max.apply(null, devs.map(function (d) { return d.cases; }).concat([1]));
    v.appendChild(h('div', { class: 'grid2' },
      h('div', { class: 'panel' }, h('h3', null, 'Fitness'), h('p', { class: 'hint' }, 'Share of tickets that follow the intended flow with no skipped step, no step sent back and no unexpected step.'),
        h('div', { class: 'big' }, fmt(sm.conformance_rate) + '%'), h('div', { class: 'bar', style: 'height:10px' }, h('i', { style: 'width:' + sm.conformance_rate + '%;background:#3fbf7a' })),
        h('p', null, sm.conforming_cases + ' of ' + sm.cases + ' tickets conform.'),
        h('div', { class: 'steps' }, S.a.model.flow.map(function (st, i) { return [i ? h('span', { class: 'arrow' }, '›') : null, h('span', { class: 'step' }, st + (S.a.model.optional.indexOf(st) >= 0 ? ' (optional)' : ''))]; })),
        h('p', { class: 'hint', style: 'margin-top:10px' }, 'Side states allowed anywhere: ' + (S.a.model.side.join(', ') || 'none')),
        h('button', { class: 'btn small', type: 'button', onclick: openFlow }, 'Edit intended flow')),
      h('div', { class: 'panel' }, h('h3', null, 'What drives the problems'), h('p', { class: 'hint' }, 'Groups where slow, reworked or off-flow tickets are at least 1.5 times as common as overall.'),
        S.a.drivers.length ? h('table', null, h('tr', null, h('th', null, 'Group'), h('th', null, 'Problem'), h('th', null, 'Rate'), h('th', null, 'Overall')),
          S.a.drivers.map(function (d) {
            return h('tr', { class: 'click', onclick: function () { S.filters = {}; S.filters[d.attribute] = d.value; refresh(); } }, h('td', null, d.value, ' ', h('span', { class: 'tag' }, d.attribute)),
              h('td', null, { slow: 'slow', rework: 'rework', nonconforming: 'off-flow' }[d.metric]), h('td', { class: 'num' }, fmt(d.rate) + '%'), h('td', { class: 'num' }, fmt(d.overall) + '% (' + d.lift + '×)'));
          })) : h('p', { class: 'hint' }, 'No group stands out.'))));
    v.appendChild(h('div', { class: 'panel' }, h('h3', null, 'Deviations from the intended flow'),
      devs.length ? h('table', null, h('tr', null, h('th', null, 'Deviation'), h('th', null, 'Tickets'), h('th', null, ''), h('th', null, 'Most affected'), h('th', null, 'Examples')),
        devs.map(function (d) {
          return h('tr', null, h('td', null, h('span', { class: 'tag ' + (d.type === 'rework' ? 'rw' : 'no') }, d.type), ' ', d.detail), h('td', { class: 'num' }, d.cases + ' (' + fmt(d.rate) + '%)'),
            h('td', { style: 'width:140px' }, h('div', { class: 'bar' }, h('i', { style: 'width:' + 100 * d.cases / maxD + '%;background:' + (d.type === 'rework' ? '#e8873a' : '#d55181') }))),
            h('td', null, d.top_client && d.top_client.client ? d.top_client.client + ' (' + d.top_client.cases + ')' : ''), h('td', null, h('div', { class: 'steps' }, d.example_cases.slice(0, 3).map(caseChip))));
        })) : h('p', null, 'Every ticket follows the intended flow.')));
  }

  // ------------------------------------------------------------------ cases
  function renderCases() {
    var v = clear($('view-cases'));
    var q = S.caseQuery.toLowerCase();
    var rows = (S.a.cases || []).filter(function (c) { return !q || (c.id + ' ' + c.client + ' ' + c.type + ' ' + c.current + ' ' + c.deviations.join(' ')).toLowerCase().indexOf(q) >= 0; });
    rows.sort(function (a, b) { return S.caseSort === 'days' ? b.days - a.days : a[S.caseSort] < b[S.caseSort] ? -1 : 1; });
    var input = h('input', { type: 'search', placeholder: 'Search ticket, client, step or deviation', value: S.caseQuery, style: 'width:320px' });
    input.addEventListener('input', function () { S.caseQuery = input.value; var pos = input.selectionStart; renderCases(); var n = document.querySelector('#view-cases input'); n.focus(); n.setSelectionRange(pos, pos); });
    function th(key, lbl) { return h('th', { style: 'cursor:pointer', onclick: function () { S.caseSort = key; renderCases(); } }, lbl + (S.caseSort === key ? ' ▾' : '')); }
    v.appendChild(h('div', { class: 'panel' }, h('div', { class: 'toolbar' }, h('h3', { style: 'margin:0' }, 'Cases'), input, h('span', { class: 'hint', style: 'margin:0' }, rows.length + ' shown')),
      h('div', { style: 'max-height:62vh;overflow:auto' }, h('table', null, h('tr', null, th('id', 'Ticket'), th('client', 'Client'), th('type', 'Type'), th('days', 'Days'), th('variant', 'Variant'), h('th', null, 'Now'), h('th', null, 'Flags')),
        rows.slice(0, 400).map(function (c) {
          return h('tr', { class: 'click', onclick: function () { openCase(c.id); } }, h('td', { class: 'num' }, c.id), h('td', null, c.client), h('td', null, c.type), h('td', { class: 'num' }, fmt(c.days)), h('td', { class: 'num' }, c.variant),
            h('td', null, c.closed ? 'Done' : c.current), h('td', null, c.rework ? h('span', { class: 'tag rw' }, 'rework') : null, ' ', c.conforming ? null : h('span', { class: 'tag no' }, 'off-flow')));
        })))));
  }

  // ------------------------------------------------------------------ X-Ray rail
  function spans(list) {
    return (list || []).map(function (sp) {
      if (!sp.num) return document.createTextNode(sp.t);
      return h('mark', { class: 'v' + (sp.ok ? '' : ' bad'), title: sp.ok ? 'Checked against: ' + sp.fact : 'Not found in the computed figures' }, sp.t);
    });
  }
  function renderXray() {
    var x = S.xray, box = clear($('xray'));
    $('verified').textContent = x.numbers_checked ? x.numbers_verified + '/' + x.numbers_checked + ' numbers verified' : '';
    box.appendChild(h('div', { class: 'mode' }, { claude: 'Explained by Claude · every number checked against the computed process', saved: 'Saved Claude explanation (demo) · every number checked', rules: 'Rule-based findings (Claude off)', none: '' }[x.mode] || ''));
    if (x.note) box.appendChild(h('div', { class: 'note' }, x.note));
    (x.injection_flags || []).slice(0, 1).forEach(function (f) {
      box.appendChild(h('div', { class: 'note flag' }, 'Prompt-injection attempt found in ' + f.where + ' ("' + f.phrase + '"). It was treated as data and ignored. ', h('button', { class: 'btn link', type: 'button', onclick: function () { openCase(f.where.replace('ticket ', '')); } }, 'View ticket')));
    });
    if (x.headline) box.appendChild(h('div', { class: 'headline' }, spans(x.headline_spans)));
    (x.findings || []).forEach(function (f) {
      box.appendChild(h('div', { class: 'finding' }, h('div', { class: 'ft' }, h('span', { class: 'sev ' + f.severity }, f.severity), f.title),
        h('p', null, spans(f.detail_spans)),
        h('div', { class: 'meta' }, f.activity ? h('button', { class: 'btn link', type: 'button', onclick: function () { var a = S.a.activities.filter(function (y) { return y.name === f.activity; })[0]; if (a) { setView('map'); S.selected = { node: a.name }; drawMap(); showNode(a); } } }, 'Show ' + f.activity) : null,
          (f.evidence_cases || []).map(caseChip))));
    });
    if ((x.recommendations || []).length) {
      box.appendChild(h('div', { class: 'recs' }, h('h4', null, 'What to change'), x.recommendations.map(function (r) { return h('div', { class: 'rec' }, h('b', null, r.action), h('span', null, spans(r.why_spans))); })));
    }
    var sug = clear($('ask-sugg'));
    var qsugg = S.status && S.status.demo ? ['Why are Kestrel tickets so slow?', 'Where does rework happen?', 'How much time is lost to Blocked?'] : ['Where do tickets wait longest?', 'Where does rework happen?'];
    qsugg.forEach(function (q) { sug.appendChild(h('button', { type: 'button', onclick: function () { $('ask-input').value = q; ask(q); } }, q)); });
  }
  function ask(q) {
    if (!q.trim()) return;
    var request = ++askRequest, context = revision;
    var out = clear($('ask-out'));
    out.appendChild(h('div', { class: 'mode' }, 'Thinking...'));
    var f = {}; for (var k in S.filters) if (S.filters[k]) f[k] = S.filters[k];
    api('POST', 'ask', { question: q, filters: f }).then(function (r) {
      if (request !== askRequest || context !== revision) return;
      clear(out);
      out.appendChild(h('div', { class: 'a' }, spans(r.answer_spans)));
      if (r.cases && r.cases.length) out.appendChild(h('div', { class: 'steps' }, r.cases.map(caseChip)));
      out.appendChild(h('div', { class: 'mode', style: 'margin-top:6px' }, (r.mode === 'claude' ? (r.saved ? 'Saved Claude answer (demo)' : 'Claude' + (r.tool_calls ? ', ' + r.tool_calls + ' look-ups' : '')) : 'Computed facts matching your words') +
        ' · ' + r.numbers_verified + '/' + r.numbers_checked + ' numbers verified'));
      if (r.note) out.appendChild(h('div', { class: 'note' }, r.note));
    }).catch(function (e) { if (request === askRequest && context === revision) clear(out).appendChild(h('div', { class: 'err-msg' }, e.message)); });
  }

  // ------------------------------------------------------------------ data and flow modals
  function modal(content) { add(clear($('modal-body')), content); $('modal').hidden = false; }
  function openData(first) {
    var msg = h('div');
    var file = h('input', { type: 'file', accept: '.csv,text/csv' });
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return;
      if (f.size > 3800000) { clear(msg).appendChild(h('div', { class: 'err-msg' }, 'That file is over 3.8 MB. Trim it to the period you want to analyse.')); return; }
      var rd = new FileReader();
      rd.onload = function () {
        api('POST', 'import', { csv: String(rd.result) }).then(function (r) {
          clear(msg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail));
          if (r.ok) api('GET', 'status').then(function (st) { S.status = st; S.filters = {}; renderChips(); refresh(); });
        });
      };
      rd.readAsText(f);
    });
    var fields = {};
    function field(name, lbl, type, val) { fields[name] = h('input', { type: type || 'text', value: val || '', autocomplete: 'off' }); return h('label', { class: 'field' }, h('span', null, lbl), fields[name]); }
    var j = (S.status && S.status.jira) || {};
    var jmsg = h('div');
    modal([h('h3', null, first ? 'Load an event log' : 'Data'),
      h('p', { class: 'hint' }, S.status && S.status.demo ? 'You are on the demo (Brightwork Studio, ' + (S.status.cases) + ' tickets). Importing a CSV switches this session to your own data.' : 'Process X-Ray only reads. It never changes anything in Jira.'),
      h('div', { class: 'panel' }, h('h3', null, 'Import a CSV'), h('p', { class: 'hint' }, 'One row per event: case_id, activity, timestamp (plus optional resource, client, type, priority, summary). ', h('a', { href: '/templates/event_log_template.csv', style: 'color:#b3abf3' }, 'Download the template')), file, msg),
      h('div', { class: 'panel' }, h('h3', null, 'Connect Jira (read-only)'), h('p', { class: 'hint' }, 'Status history of every issue in the projects you list. Uses an API token, kept on this computer in .env and never shown again.'),
        field('site', 'Jira site', 'text', j.site), field('email', 'Your Jira email', 'email', j.email), field('token', j.token_saved ? 'API token (saved; leave blank to keep)' : 'API token', 'password', ''),
        field('projects', 'Project keys (comma separated)', 'text', (j.projects || []).join(', ')),
        h('button', { class: 'btn primary', type: 'button', onclick: function () {
          var body = {}; for (var k in fields) body[k] = fields[k].value;
          clear(jmsg).appendChild(h('div', { class: 'hint' }, 'Connecting...'));
          api('POST', 'connect/jira', { fields: body }).then(function (r) {
            fields.token.value = '';
            clear(jmsg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail));
            if (r.ok) api('GET', 'status').then(function (st) { S.status = st; renderChips(); if (st.cases) refresh(); });
          });
        } }, 'Connect and load'), jmsg)]);
  }
  function openFlow() {
    var m = (S.status && S.status.model) || (S.a && S.a.model);
    var flow = m.flow.slice(), optional = m.optional.slice(), side = m.side.slice();
    var all = (S.a ? S.a.activities.map(function (a) { return a.name; }) : []);
    var listBox = h('ol'), msg = h('div');
    function draw() {
      clear(listBox);
      flow.forEach(function (st, i) {
        var opt = h('input', { type: 'checkbox' }); opt.checked = optional.indexOf(st) >= 0;
        opt.addEventListener('change', function () { optional = opt.checked ? optional.concat([st]) : optional.filter(function (x) { return x !== st; }); });
        listBox.appendChild(h('li', null, h('span', { class: 'num', style: 'color:#8a89a0' }, String(i + 1)), h('span', { class: 'grow' }, st),
          i > 0 && i < flow.length - 1 ? h('label', { class: 'check' }, opt, 'optional') : null,
          h('button', { class: 'btn small', type: 'button', 'aria-label': 'Move up', onclick: function () { if (i) { flow.splice(i - 1, 0, flow.splice(i, 1)[0]); draw(); } } }, '↑'),
          h('button', { class: 'btn small', type: 'button', 'aria-label': 'Move down', onclick: function () { if (i < flow.length - 1) { flow.splice(i + 1, 0, flow.splice(i, 1)[0]); draw(); } } }, '↓'),
          h('button', { class: 'btn small', type: 'button', 'aria-label': 'Remove', onclick: function () { flow.splice(i, 1); draw(); } }, '×')));
      });
      var missing = all.filter(function (a) { return flow.indexOf(a) < 0; });
      if (missing.length) listBox.appendChild(h('li', null, h('span', { class: 'grow hint' }, 'Not in the flow:'), missing.map(function (a) {
        var isSide = side.indexOf(a) >= 0;
        return [h('button', { class: 'btn small', type: 'button', onclick: function () { flow.splice(flow.length - 1, 0, a); side = side.filter(function (x) { return x !== a; }); draw(); } }, '+ ' + a),
          h('button', { class: 'btn small' + (isSide ? ' primary' : ''), type: 'button', title: 'Allowed anywhere (like Blocked)', onclick: function () { side = isSide ? side.filter(function (x) { return x !== a; }) : side.concat([a]); draw(); } }, isSide ? 'side state ✓' : 'side state?')];
      })));
    }
    draw();
    modal([h('h3', null, 'Intended flow'), h('p', { class: 'hint' }, 'The order tickets are supposed to follow. Conformance checks every ticket against it: a skipped required step, a step sent back, or a step not listed is a deviation. Side states (like Blocked) may happen anywhere.'),
      h('div', { class: 'flow-edit' }, listBox), h('div', { style: 'margin-top:12px' }, h('button', { class: 'btn primary', type: 'button', onclick: function () {
        api('POST', 'model', { flow: flow, optional: optional, side: side }).then(function (r) {
          clear(msg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail));
          if (r.ok) api('GET', 'status').then(function (st) { S.status = st; renderChips(); refresh(); });
        });
      } }, 'Save and re-check'), msg)]);
  }

  boot();
})();
