/* Engineering Flow web UI. Vanilla JS, no dependencies, SVG charts drawn here, works offline.
 * Every string from the API is inserted as text (never innerHTML): PR, incident and issue titles are third-party text.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'flow.session', SVGNS = 'http://www.w3.org/2000/svg';
  var C = { blue: '#3987e5', orange: '#d95926', aqua: '#199e70', yellow: '#c98500', violet: '#9085e9', red: '#e66767', grid: '#222e33', muted: '#8a9aa0', text: '#e8eef0' };
  var STAGES = [['coding', 'Coding', C.blue], ['pickup', 'Pickup (waiting for review)', C.orange], ['review', 'Review', C.violet], ['deploy', 'Merge to production', C.aqua]];
  var CATS = [['Feature', C.blue], ['Bug', C.orange], ['Tech debt', C.violet], ['KTLO', C.yellow]];
  var VIEWS = [['overview', 'Overview'], ['delivery', 'Delivery (DORA)'], ['cycle', 'Cycle time'], ['waits', 'Waits & WIP'], ['allocation', 'Allocation'], ['prs', 'Pull requests']];
  var S = { token: '', status: null, m: null, review: null, team: '', weeks: 12, view: 'overview', q: '' };

  function $(id) { return document.getElementById(id); }
  function setStyle(el, css) { String(css).split(';').forEach(function (d) { var i = d.indexOf(':'); if (i > 0) el.style.setProperty(d.slice(0, i).trim(), d.slice(i + 1).trim()); }); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      var v = props[k];
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v; else if (k === 'style') setStyle(el, v);
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c == null || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs || {}) if (attrs[k] != null) el.setAttribute(k, attrs[k]);
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c != null) el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); }
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function fmt(n, d) { return n == null ? '–' : Number(n).toFixed(d == null ? 1 : d); }
  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function qs() { return '?weeks=' + S.weeks + (S.team ? '&team=' + encodeURIComponent(S.team) : ''); }

  // ------------------------------------------------------------------ tooltip
  function tipOn(el, text) {
    el.addEventListener('mousemove', function (e) { var t = $('ctip'); t.textContent = text; t.hidden = false; t.style.left = (e.clientX + 14) + 'px'; t.style.top = (e.clientY + 12) + 'px'; });
    el.addEventListener('mouseleave', function () { $('ctip').hidden = true; });
    return el;
  }

  // ------------------------------------------------------------------ charts
  function axisY(svg, L, T, W, H, max, unit) {
    var lead = max / Math.pow(10, Math.floor(Math.log10(max || 1))), n = (lead === 2) ? 4 : 5;
    for (var g = 0; g <= n; g++) {
      var y = T + H - H * g / n;
      svg.appendChild(s('line', { x1: L, x2: L + W, y1: y, y2: y, stroke: C.grid }));
      svg.appendChild(s('text', { x: L - 8, y: y + 4, 'text-anchor': 'end', fill: C.muted, 'font-size': 11 }, fmt(max * g / n, max < 8 ? 1 : 0) + (unit || '')));
    }
  }
  function niceMax(v) { if (!v) return 1; var p = Math.pow(10, Math.floor(Math.log10(v))); var n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; }
  function weekLabel(w) { var d = new Date(w + 'T00:00:00Z'); return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }); }
  function stackedColumns(rows, keys, opts) {
    var W = 640, H = 230, L = 40, T = 14, B = 26, iw = W - L - 10, ih = H - T - B;
    var max = niceMax(Math.max.apply(null, rows.map(function (r) { return keys.reduce(function (a, k) { return a + (r[k[0]] || 0); }, 0); }).concat([1])));
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart', role: 'img', 'aria-label': opts.label });
    axisY(svg, L, T, iw, ih, max);
    var bw = iw / rows.length;
    rows.forEach(function (r, i) {
      var y = T + ih;
      keys.forEach(function (k) {
        var v = r[k[0]] || 0, hh = ih * v / max;
        if (v) {
          var rect = s('rect', { x: L + i * bw + bw * 0.18, y: y - hh, width: bw * 0.64, height: Math.max(0, hh - 2), rx: 3, fill: k[2] });
          svg.appendChild(tipOn(rect, opts.xlabel(r) + ': ' + v + ' ' + k[1].toLowerCase()));
        }
        y -= hh;
      });
      if (i % Math.ceil(rows.length / 8) === 0) svg.appendChild(s('text', { x: L + i * bw + bw / 2, y: H - 8, 'text-anchor': 'middle', fill: C.muted, 'font-size': 11 }, opts.xlabel(r)));
    });
    return svg;
  }
  function lineChart(rows, key, opts) {
    var W = 640, H = 230, L = 40, T = 14, B = 26, iw = W - L - 20, ih = H - T - B;
    var vals = rows.map(function (r) { return r[key]; });
    var max = niceMax(Math.max.apply(null, vals.filter(function (v) { return v != null; }).concat([0.5])));
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart', role: 'img', 'aria-label': opts.label });
    axisY(svg, L, T, iw, ih, max, opts.unit);
    var step = iw / Math.max(1, rows.length - 1), d = '', pts = [];
    rows.forEach(function (r, i) {
      var v = r[key]; if (v == null) return;
      var x = L + i * step, y = T + ih - ih * v / max;
      d += (d ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1); pts.push([x, y, r, v]);
      if (i % Math.ceil(rows.length / 8) === 0) svg.appendChild(s('text', { x: x, y: H - 8, 'text-anchor': 'middle', fill: C.muted, 'font-size': 11 }, opts.xlabel(r)));
    });
    svg.appendChild(s('path', { d: d, fill: 'none', stroke: opts.color || C.blue, 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    pts.forEach(function (p) {
      svg.appendChild(tipOn(s('circle', { cx: p[0], cy: p[1], r: 5, fill: '#11171a', stroke: opts.color || C.blue, 'stroke-width': 2 }), opts.xlabel(p[2]) + ': ' + fmt(p[3]) + (opts.unit || '')));
    });
    return svg;
  }
  function stackedBars(rows, keys, opts) {
    var rowH = 34, L = 130, W = 640, H = rows.length * rowH + 10, iw = W - L - 70;
    var total = function (r) { return keys.reduce(function (a, k) { return a + (r[k[0]] || 0); }, 0); };
    var max = opts.percent ? 100 : Math.max.apply(null, rows.map(total).concat([1]));
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart', role: 'img', 'aria-label': opts.label });
    rows.forEach(function (r, i) {
      var y = 6 + i * rowH, x = L;
      svg.appendChild(s('text', { x: L - 10, y: y + 17, 'text-anchor': 'end', fill: C.text, 'font-size': 13 }, r[opts.labelKey]));
      keys.forEach(function (k) {
        var v = r[k[0]] || 0, w = iw * v / max;
        if (w > 0) svg.appendChild(tipOn(s('rect', { x: x, y: y + 4, width: Math.max(0, w - 2), height: 20, rx: 3, fill: k[2] }), r[opts.labelKey] + ' · ' + k[1] + ': ' + fmt(v) + (opts.unit || '')));
        if (w > 34) svg.appendChild(s('text', { x: x + w / 2 - 1, y: y + 18, 'text-anchor': 'middle', fill: '#fff', 'font-size': 11, 'pointer-events': 'none' }, fmt(v, v < 10 && !opts.percent ? 1 : 0) + (opts.percent ? '%' : '')));
        x += w;
      });
      if (!opts.percent) svg.appendChild(s('text', { x: x + 8, y: y + 18, fill: C.muted, 'font-size': 12 }, fmt(total(r)) + (opts.unit || '')));
    });
    return svg;
  }
  function spark(vals, color) {
    var W = 200, H = 36, v = vals.map(function (x) { return x == null ? null : x; });
    var max = Math.max.apply(null, v.filter(function (x) { return x != null; }).concat([0.01])), d = '';
    v.forEach(function (x, i) { if (x == null) return; d += (d ? 'L' : 'M') + (i * W / Math.max(1, v.length - 1)).toFixed(1) + ' ' + (H - 3 - (H - 6) * x / max).toFixed(1); });
    return s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'spark', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, s('path', { d: d, fill: 'none', stroke: color, 'stroke-width': 2 }));
  }
  function legend(keys) { return h('div', { class: 'legend' }, keys.map(function (k) { return h('span', null, h('i', { style: 'background:' + k[2 in k ? 2 : 1] }), k[1] && typeof k[1] === 'string' && k.length === 3 ? k[1] : k[0]); })); }
  function panel(title, hint, body) { return h('div', { class: 'panel' }, h('h3', null, title), hint ? h('p', { class: 'hint' }, hint) : null, body); }

  // ------------------------------------------------------------------ boot and header
  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash), vm = /[&#]v=(\w+)/.exec(location.hash);
    if (vm) S.view = vm[1];
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    $('btn-data').addEventListener('click', openData);
    $('drawer-x').addEventListener('click', function () { ++prId; $('drawer').hidden = true; });
    $('drawer').addEventListener('click', function (e) { if (e.target === this) { ++prId; this.hidden = true; } });
    $('modal-x').addEventListener('click', function () { $('modal').hidden = true; });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); ask($('ask-input').value); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { ++prId; $('drawer').hidden = true; $('modal').hidden = true; }
      if (e.target.tagName === 'INPUT') return;
      var n = parseInt(e.key, 10); if (n >= 1 && n <= VIEWS.length) setView(VIEWS[n - 1][0]);
      if (e.key === '/') { e.preventDefault(); $('ask-input').focus(); }
    });
    api('GET', 'status').then(function (st) {
      S.status = st; header();
      if (!st.has_data) { openData(); return; }
      load();
    }).catch(function (e) { clear($('view')).appendChild(h('div', { class: 'empty' }, 'Could not reach the local server: ' + e.message + '. Open the link printed in the terminal.')); });
  }
  function header() {
    var st = S.status;
    $('chip-source').textContent = st.demo ? 'Demo · Brightwork Studio' : 'Source: ' + (st.source || 'none');
    $('chip-ai').textContent = { live: 'Claude on', saved: 'Claude: saved demo answers', off: 'Claude off' }[st.ai];
    $('chip-ai').className = 'chip' + (st.ai === 'live' ? ' live' : '');
    var tp = clear($('team-pills'));
    [''].concat(st.teams).forEach(function (t) {
      tp.appendChild(h('button', { type: 'button', class: S.team === t ? 'on' : '', onclick: function () { S.team = t; header(); load(); } }, t || 'All teams'));
    });
    var wp = clear($('week-pills'));
    [4, 8, 12].forEach(function (w) { wp.appendChild(h('button', { type: 'button', class: S.weeks === w ? 'on' : '', onclick: function () { S.weeks = w; header(); load(); } }, w + ' wks')); });
    var tabs = clear($('tabs'));
    VIEWS.forEach(function (v, i) { tabs.appendChild(h('button', { type: 'button', class: 'tab' + (S.view === v[0] ? ' on' : ''), title: 'Key ' + (i + 1), onclick: function () { setView(v[0]); } }, v[1])); });
  }
  function setView(v) { S.view = v; header(); render(); }
  var loadId = 0, askId = 0, prId = 0;
  function load() {
    var id = ++loadId, query = qs();
    ++askId; ++prId;
    $('drawer').hidden = true;
    clear($('ask-out')); clear($('ask-sugg')); $('verified').textContent = '';
    S.m = null; S.review = null;
    clear($('view')).appendChild(h('div', { class: 'mode' }, 'Loading selected metrics...'));
    clear($('review')).appendChild(h('div', { class: 'mode' }, 'Reviewing the flow...'));
    api('GET', 'metrics' + query).then(function (m) { if (id !== loadId) return; S.m = m; render(); })
      .catch(function (e) { if (id === loadId) clear($('view')).appendChild(h('div', { class: 'err-msg' }, e.message)); });
    api('GET', 'review' + query).then(function (r) { if (id !== loadId) return; S.review = r; renderReview(); })
      .catch(function (e) { if (id === loadId) clear($('review')).appendChild(h('div', { class: 'err-msg' }, e.message)); });
  }
  function render() {
    if (!S.m) return;
    var v = clear($('view'));
    ({ overview: overview, delivery: delivery, cycle: cycle, waits: waits, allocation: allocation, prs: prs })[S.view](v);
  }

  // ------------------------------------------------------------------ views
  function doraTiles(v) {
    var d = S.m.dora, wk = S.m.weekly;
    function tile(key, label, val, unit, sub, series, color, view) {
      v.appendChild(h('div', { class: 'tile', role: 'button', tabindex: '0', onclick: function () { setView(view); } },
        h('div', { class: 'k' }, label, h('span', { class: 'band ' + d[key].band }, d[key].band)), h('div', { class: 'v' }, val, h('small', null, unit)), h('div', { class: 'd' }, sub), spark(series, color)));
    }
    tile('deploy_frequency', 'Deploy frequency', fmt(d.deploy_frequency.per_week), '/ week', d.deploy_frequency.deploys + ' production deploys', wk.map(function (w) { return w.deploys; }), C.aqua, 'delivery');
    tile('lead_time', 'Lead time for changes', fmt(d.lead_time.median_days), 'days', 'median, first commit to production · P90 ' + fmt(d.lead_time.p90_days) + 'd', wk.map(function (w) { return w.lead_days; }), C.blue, 'cycle');
    tile('change_failure_rate', 'Change failure rate', fmt(d.change_failure_rate.rate), '%', d.change_failure_rate.failed + ' of ' + d.change_failure_rate.deploys + ' deploys failed or caused an incident', wk.map(function (w) { return w.total_deploys ? 100 * w.failed / w.total_deploys : 0; }), C.orange, 'delivery');
    tile('time_to_restore', 'Time to restore', fmt(d.time_to_restore.median_hours), 'hours', d.time_to_restore.incidents + ' incidents · ' + d.time_to_restore.open + ' open', wk.map(function (w) { return w.failed; }), C.red, 'delivery');
  }
  function overview(v) {
    var tiles = h('div', { class: 'dora' }); v.appendChild(tiles); doraTiles(tiles);
    var cyc = S.m.cycle.by_team.filter(function (t) { return t.prs; });
    var wrows = S.m.waits.statuses.slice(0, 7).map(function (r) { var o = { status: r.status }; o[r.kind] = r.median_days; return o; });
    v.appendChild(h('div', { class: 'grid3' },
      panel('Pull request cycle time by team', 'Median hours in each stage. The longest coloured block is where to look first.', [legend(STAGES), stackedBars(cyc, STAGES, { labelKey: 'team', unit: 'h', label: 'Cycle time by team' })]),
      panel('Where Jira work waits', 'Median days per status for finished issues. Flow efficiency: ' + fmt(S.m.waits.flow_efficiency) + '% of the time is active work.',
        [legend([['active', 'Active', C.blue], ['waiting', 'Waiting', C.orange]]), stackedBars(wrows, [['active', 'Active', C.blue], ['waiting', 'Waiting', C.orange], ['other', 'Other', C.muted]], { labelKey: 'status', unit: 'd', label: 'Waits by status' })])));
    v.appendChild(h('div', { class: 'grid3' },
      panel('Completed issues by category', 'Share of finished issues by category.', [legend(CATS.map(function (c) { return [c[0], c[0], c[1]]; })),
        stackedBars(S.m.allocation.by_team.filter(function (t) { return t.issues; }), CATS.map(function (c) { return [c[0], c[0], c[1]]; }), { labelKey: 'team', percent: true, label: 'Allocation by team' })]),
      panel('Deployments per week', null, [legend([['healthy', 'No incident', C.aqua], ['failed', 'Failed / incident', C.red]]), stackedColumns(S.m.weekly, [['healthy', 'No incident', C.aqua], ['failed', 'Failed / incident', C.red]], { label: 'Deployments per week', xlabel: function (r) { return weekLabel(r.week); } })])));
  }
  function delivery(v) {
    var tiles = h('div', { class: 'dora' }); v.appendChild(tiles); doraTiles(tiles);
    v.appendChild(h('div', { class: 'grid2' },
      panel('Deployments per week', 'Deployments without an incident and deployments that failed or led to an incident. Categories do not overlap.', [legend([['healthy', 'No incident', C.aqua], ['failed', 'Failed / incident', C.red]]), stackedColumns(S.m.weekly, [['healthy', 'No incident', C.aqua], ['failed', 'Failed / incident', C.red]], { label: 'Deployments', xlabel: function (r) { return weekLabel(r.week); } })]),
      panel('Lead time for changes, per week', 'Median days from first commit to production for changes shipped that week.', lineChart(S.m.weekly, 'lead_days', { label: 'Lead time', unit: 'd', xlabel: function (r) { return weekLabel(r.week); } }))));
    var repos = {};
    S.m.deploys.forEach(function (d) { var r = repos[d.repo] = repos[d.repo] || { repo: d.repo, team: d.team, n: 0, bad: 0 }; r.n++; if (!d.ok) r.bad++; });
    v.appendChild(h('div', { class: 'grid2' },
      panel('By repository', null, h('table', null, h('tr', null, h('th', null, 'Repository'), h('th', null, 'Team'), h('th', null, 'Deploys'), h('th', null, 'Failed / incident'), h('th', null, 'Rate')),
        Object.keys(repos).sort().map(function (k) { var r = repos[k]; return h('tr', { class: r.bad / r.n > 0.15 ? 'over' : '' }, h('td', null, r.repo), h('td', null, r.team), h('td', { class: 'num' }, r.n), h('td', { class: 'num' }, r.bad), h('td', { class: 'num' }, fmt(100 * r.bad / r.n) + '%')); }))),
      panel('Incidents', null, h('div', { style: 'max-height:340px;overflow:auto' }, h('table', null, h('tr', null, h('th', null, 'Incident'), h('th', null, 'Sev'), h('th', null, 'Started'), h('th', null, 'Restored in')),
        S.m.incidents.map(function (i) { return h('tr', null, h('td', null, h('div', null, i.title), h('div', { class: 'hint', style: 'margin:0' }, i.id)), h('td', null, i.severity), h('td', { class: 'num' }, i.started), h('td', { class: 'num' }, i.restore_hours == null ? 'open' : fmt(i.restore_hours) + 'h')); }))))));
  }
  function cycle(v) {
    var o = S.m.cycle.overall;
    var rows = [{ team: 'All teams', coding: o.coding, pickup: o.pickup, review: o.review, deploy: o.deploy }].concat(S.m.cycle.by_team.filter(function (t) { return t.prs; }));
    v.appendChild(panel('Cycle time breakdown', 'Median hours per stage for PRs merged in the window: coding (first commit to PR), pickup (PR to first review), review (first review to merge), deploy (merge to production).',
      [legend(STAGES), stackedBars(rows, STAGES, { labelKey: 'team', unit: 'h', label: 'Cycle time breakdown' })]));
    var slow = S.m.prs.filter(function (p) { return p.pickup_h != null; }).sort(function (a, b) { return b.pickup_h - a.pickup_h; }).slice(0, 10);
    v.appendChild(h('div', { class: 'grid2' },
      panel('Bigger PRs take longer', 'Median hours from PR opened to merged, by size (lines changed).', stackedBars(S.m.pr_size.map(function (b) { return { bucket: b.bucket + ' · ' + b.lines + ' (' + b.prs + ')', v: b.median_review_hours }; }), [['v', 'Open to merge', C.violet]], { labelKey: 'bucket', unit: 'h', label: 'PR size' })),
      panel('Longest waits for a first review', null, prTable(slow, ['pickup_h']))));
  }
  function waits(v) {
    var w = S.m.waits, wip = S.m.wip;
    v.appendChild(h('div', { class: 'grid2' },
      panel('Flow efficiency', 'Share of an issue\'s time (after work starts) spent in active statuses rather than waiting.', [h('div', { class: 'big' }, fmt(w.flow_efficiency) + '%'),
        h('div', { class: 'bar', style: 'height:10px' }, h('i', { style: 'width:' + w.flow_efficiency + '%' })), h('p', null, w.finished + ' issues finished · cycle time median ' + fmt(w.cycle_median_days) + ' days, P85 ' + fmt(w.cycle_p85_days) + ' days')]),
      panel('Time per status', null, h('table', null, h('tr', null, h('th', null, 'Status'), h('th', null, 'Kind'), h('th', null, 'Median'), h('th', null, 'Share of time')),
        w.statuses.map(function (r) { return h('tr', null, h('td', null, r.status), h('td', null, h('span', { class: 'tag ' + (r.kind === 'waiting' ? 'rw' : 'ok') }, r.kind)), h('td', { class: 'num' }, fmt(r.median_days) + 'd'), h('td', { class: 'num' }, fmt(r.share) + '%')); })))));
    v.appendChild(h('div', { class: 'grid2' },
      panel('Work in progress by person', 'WIP limit ' + wip.limit + '. Too much in progress at once means everything finishes later. ' + wip.open_prs + ' pull requests open.',
        h('table', null, h('tr', null, h('th', null, 'Person'), h('th', null, 'Team'), h('th', null, 'Items'), h('th', null, 'Active'), h('th', null, 'Waiting'), h('th', null, 'Oldest')),
          wip.people.map(function (p) { return h('tr', { class: p.items > wip.limit ? 'over' : '' }, h('td', null, p.person), h('td', null, p.team), h('td', { class: 'num' }, p.items + (p.items > wip.limit ? ' ▲' : '')), h('td', { class: 'num' }, p.active), h('td', { class: 'num' }, p.waiting), h('td', { class: 'num' }, fmt(p.oldest_days) + 'd')); }))),
      panel('Ageing work in progress', 'Started longest ago and still not done.', h('table', null, h('tr', null, h('th', null, 'Issue'), h('th', null, 'Status'), h('th', null, 'Who'), h('th', null, 'Age')),
        wip.ageing.map(function (w) { return h('tr', null, h('td', null, h('div', { class: 'num' }, w.key), h('div', { class: 'hint', style: 'margin:0' }, w.title)), h('td', null, w.status), h('td', null, w.assignee), h('td', { class: 'num' }, fmt(w.age_days) + 'd')); })))));
  }
  function allocation(v) {
    var keys = CATS.map(function (c) { return [c[0], c[0], c[1]]; });
    var rows = [Object.assign({ team: 'All teams' }, S.m.allocation.overall)].concat(S.m.allocation.by_team.filter(function (t) { return t.issues; }));
    v.appendChild(panel('Completed issues by category', 'Share of finished issues by category (from issue type and labels: tech-debt, ktlo). Features move the product forward; the rest keeps it running.', [legend(keys), stackedBars(rows, keys, { labelKey: 'team', percent: true, label: 'Allocation' })]));
    v.appendChild(panel('Throughput per week', 'Issues finished each week.', stackedColumns(S.m.weekly, [['finished', 'Issues finished', C.blue]], { label: 'Throughput', xlabel: function (r) { return weekLabel(r.week); } })));
  }
  function prTable(rows, extra) {
    return h('table', null, h('tr', null, h('th', null, 'Pull request'), h('th', null, 'Size'), h('th', null, 'Pickup'), h('th', null, 'Review'), h('th', null, 'Lead')),
      rows.map(function (p) {
        return h('tr', { class: 'click', onclick: function () { openPR(p.id); } }, h('td', null, h('div', { class: 'num' }, p.id), h('div', { class: 'hint', style: 'margin:0' }, p.title)), h('td', { class: 'num' }, p.size),
          h('td', { class: 'num' }, fmt(p.pickup_h) + 'h'), h('td', { class: 'num' }, fmt(p.review_h) + 'h'), h('td', { class: 'num' }, p.lead_days == null ? p.state : fmt(p.lead_days) + 'd'));
      }));
  }
  function prs(v) {
    var input = h('input', { type: 'search', placeholder: 'Search PR, title, author or team', value: S.q, style: 'width:320px' });
    var box = h('div', { style: 'max-height:66vh;overflow:auto' });
    function draw() {
      var q = S.q.toLowerCase();
      clear(box).appendChild(prTable(S.m.prs.filter(function (p) { return !q || (p.id + ' ' + p.title + ' ' + p.author + ' ' + p.team).toLowerCase().indexOf(q) >= 0; }).slice(0, 300)));
    }
    input.addEventListener('input', function () { S.q = input.value; draw(); });
    draw();
    v.appendChild(h('div', { class: 'panel' }, h('div', { class: 'toolbar' }, h('h3', { style: 'margin:0' }, 'Pull requests'), input, h('span', { class: 'hint', style: 'margin:0' }, S.m.prs.length + ' opened in the window')), box));
  }
  function openPR(id) {
    var request = ++prId;
    api('GET', 'pr/' + encodeURIComponent(id)).then(function (p) {
      if (request !== prId) return;
      var steps = p.steps.filter(function (x) { return x.at; });
      var t0 = new Date(steps[0].at).getTime(), t1 = new Date(steps[steps.length - 1].at).getTime() || t0 + 1;
      var b = clear($('drawer-body'));
      add(b, [h('h3', null, p.id), h('p', null, p.title),
        p.title_flags.length ? h('div', { class: 'note flag' }, 'This title matches a suspicious instruction pattern ("' + p.title_flags.join('", "') + '"). It is treated as data only.') : null,
        h('div', { class: 'steps' }, h('span', { class: 'tag' }, p.team), h('span', { class: 'tag' }, 'by ' + p.author), h('span', { class: 'tag' }, p.size + ' lines'), p.jira ? h('span', { class: 'tag' }, p.jira) : null,
          p.reviewers.length ? h('span', { class: 'tag' }, 'reviewed by ' + p.reviewers.join(', ')) : null),
        h('div', { class: 'timeline' }, steps.map(function (st, i) {
          var gap = i ? (new Date(st.at) - new Date(steps[i - 1].at)) / 3600000 : 0;
          return h('div', { class: 'tl' }, h('div', null, h('div', null, st.step), h('div', { class: 'when' }, st.at.replace('T', ' ').slice(0, 16))),
            h('div', { class: 'bar' }, h('i', { style: 'width:' + Math.max(2, 100 * (new Date(st.at).getTime() - t0) / (t1 - t0)) + '%' })), h('div', { class: 'num' }, i ? '+' + fmt(gap) + 'h' : ''));
        }))]);
      $('drawer').hidden = false;
    });
  }

  // ------------------------------------------------------------------ review rail and ask
  function spans(list) { return (list || []).map(function (sp) { return sp.num ? h('mark', { class: 'v' + (sp.ok ? '' : ' bad'), title: sp.ok ? 'Checked against: ' + sp.fact : 'Not found in the computed figures' }, sp.t) : document.createTextNode(sp.t); }); }
  function evid(id) {
    var isPR = /#\d+$/.test(id);
    return h('button', { class: 'casechip', type: 'button', onclick: function () { if (isPR) openPR(id); else { setView(/^INC-/.test(id) ? 'delivery' : 'waits'); } } }, id);
  }
  var METRIC_VIEW = { deploy_frequency: 'delivery', lead_time: 'delivery', change_failure_rate: 'delivery', time_to_restore: 'delivery', coding: 'cycle', pickup: 'cycle', review: 'cycle', deploy: 'cycle', waits: 'waits', flow_efficiency: 'waits', wip: 'waits', allocation: 'allocation' };
  function renderReview() {
    var x = S.review, box = clear($('review'));
    $('verified').textContent = x.numbers_checked ? x.numbers_verified + '/' + x.numbers_checked + ' numbers verified' : '';
    box.appendChild(h('div', { class: 'mode' }, { claude: 'Written by Claude · every number checked against the computed metrics', saved: 'Saved Claude review (demo) · every number checked', rules: 'Rule-based review (Claude off)' }[x.mode] || ''));
    if (x.note) box.appendChild(h('div', { class: 'note' }, x.note));
    (x.injection_flags || []).slice(0, 1).forEach(function (f) { box.appendChild(h('div', { class: 'note flag' }, 'Suspicious instruction pattern in ' + f.where + ' ("' + f.phrase + '"), flagged for review. ', /#\d+$/.test(f.where) ? h('button', { class: 'btn link', type: 'button', onclick: function () { openPR(f.where); } }, 'View') : null)); });
    if (x.headline) box.appendChild(h('div', { class: 'headline' }, spans(x.headline_spans)));
    (x.findings || []).forEach(function (f) {
      box.appendChild(h('div', { class: 'finding' }, h('div', { class: 'ft' }, h('span', { class: 'sev ' + f.severity }, f.severity), f.title), h('p', null, spans(f.detail_spans)),
        h('div', { class: 'meta' }, METRIC_VIEW[f.metric] ? h('button', { class: 'btn link', type: 'button', onclick: function () { setView(METRIC_VIEW[f.metric]); } }, 'Open ' + f.metric.replace(/_/g, ' ')) : null, (f.evidence || []).map(evid))));
    });
    if ((x.recommendations || []).length) box.appendChild(h('div', { class: 'recs' }, h('h4', null, 'What to change'), x.recommendations.map(function (r) { return h('div', { class: 'rec' }, h('b', null, r.action), h('span', null, spans(r.why_spans))); })));
    var sug = clear($('ask-sugg'));
    (S.status.demo ? ['Why is our lead time so long?', 'Which team has the most production incidents?', 'How is Squad Cobalt spending its time?'] : ['Why is our lead time so long?', 'Where does work wait?'])
      .forEach(function (q) { sug.appendChild(h('button', { type: 'button', onclick: function () { $('ask-input').value = q; ask(q); } }, q)); });
  }
  function ask(q) {
    if (!q.trim()) return;
    var request = ++askId;
    var out = clear($('ask-out')); out.appendChild(h('div', { class: 'mode' }, 'Thinking...'));
    api('POST', 'ask', { question: q, team: S.team, weeks: S.weeks }).then(function (r) {
      if (request !== askId) return;
      clear(out);
      out.appendChild(h('div', { class: 'a' }, spans(r.answer_spans)));
      if (r.evidence && r.evidence.length) out.appendChild(h('div', { class: 'steps' }, r.evidence.map(evid)));
      out.appendChild(h('div', { class: 'mode', style: 'margin-top:6px' }, (r.mode === 'claude' ? (r.saved ? 'Saved Claude answer (demo)' : 'Claude' + (r.tool_calls ? ', ' + r.tool_calls + ' look-ups' : '')) : 'Computed metrics matching your words') + ' · ' + r.numbers_verified + '/' + r.numbers_checked + ' numbers verified'));
      if (r.note) out.appendChild(h('div', { class: 'note' }, r.note));
    }).catch(function (e) { if (request !== askId) return; clear(out).appendChild(h('div', { class: 'err-msg' }, e.message)); });
  }

  // ------------------------------------------------------------------ data modal
  function openData() {
    var st = S.status, fields = {};
    function f(sys, name, lbl, type, val) { fields[sys + '.' + name] = h('input', { type: type || 'text', value: val || '', autocomplete: 'off' }); return h('label', { class: 'field' }, h('span', null, lbl), fields[sys + '.' + name]); }
    function connect(sys, msg) {
      var body = {}; Object.keys(fields).forEach(function (k) { if (k.indexOf(sys + '.') === 0) body[k.split('.')[1]] = fields[k].value; });
      clear(msg).appendChild(h('div', { class: 'hint' }, 'Connecting...'));
      api('POST', 'connect/' + sys, { fields: body }).then(function (r) {
        fields[sys + '.token'].value = '';
        clear(msg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail));
        if (r.ok) api('GET', 'status').then(function (x) { S.status = x; header(); load(); });
      });
    }
    function upload(kind) {
      var msg = h('div'), inp = h('input', { type: 'file', accept: '.csv,text/csv' });
      inp.addEventListener('change', function () {
        var file = inp.files[0]; if (!file) return;
        var rd = new FileReader();
        rd.onload = function () { api('POST', 'import/' + kind, { csv: String(rd.result) }).then(function (r) { clear(msg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail)); if (r.ok) api('GET', 'status').then(function (x) { S.status = x; header(); load(); }); }); };
        rd.readAsText(file);
      });
      return h('div', { class: 'field' }, h('span', null, kind.replace('_', ' ') + ' · ', h('a', { href: '/templates/' + kind + '_template.csv', style: 'color:#7fe0bd' }, 'template')), inp, msg);
    }
    var gm = h('div'), jm = h('div');
    add(clear($('modal-body')), [h('h3', null, 'Data'),
      h('p', { class: 'hint' }, st.demo ? 'You are on the demo (Brightwork Studio: ' + st.counts.prs + ' PRs, ' + st.counts.deploys + ' deploys, ' + st.counts.issues + ' issues). Run python3 run.py without --demo to use your own data.' : 'Engineering Flow only reads. It never comments, merges, deploys or changes anything.'),
      h('div', { class: 'panel' }, h('h3', null, 'GitHub (read-only)'), h('p', { class: 'hint' }, 'Pull requests, reviews, production deployments and issues labelled "incident". Use a fine-grained token with read-only access.'),
        f('github', 'owner', 'Owner (organisation or user)', 'text', st.github.owner), f('github', 'repos', 'Repositories (comma separated)', 'text', (st.github.repos || []).join(', ')),
        f('github', 'token', st.github.token_saved ? 'Token (saved; leave blank to keep)' : 'Token', 'password'), h('button', { class: 'btn primary', type: 'button', onclick: function () { connect('github', gm); } }, 'Connect GitHub'), gm),
      h('div', { class: 'panel' }, h('h3', null, 'Jira (read-only)'), h('p', { class: 'hint' }, 'Issue status history, types and labels for waits, WIP and allocation.'),
        f('jira', 'site', 'Jira site', 'text', st.jira.site), f('jira', 'email', 'Your Jira email', 'email', st.jira.email), f('jira', 'token', st.jira.token_saved ? 'API token (saved; leave blank to keep)' : 'API token', 'password'),
        f('jira', 'projects', 'Project keys (comma separated)', 'text', (st.jira.projects || []).join(', ')), h('button', { class: 'btn primary', type: 'button', onclick: function () { connect('jira', jm); } }, 'Connect Jira'), jm),
      h('div', { class: 'panel' }, h('h3', null, 'Or import CSV files'), upload('pull_requests'), upload('deployments'), upload('issues'))]);
    $('modal').hidden = false;
  }

  boot();
})();
