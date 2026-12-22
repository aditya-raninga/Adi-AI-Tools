/* Ask the PMO web UI. Vanilla JS, no dependencies, SVG charts drawn here, works offline.
 * Every value from the API is inserted as text (never innerHTML): CRM and Jira text is third-party.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'pmo.session', SVGNS = 'http://www.w3.org/2000/svg';
  var SERIES = ['#3987e5', '#d95926', '#199e70', '#c98500', '#9085e9'];
  var GRID = '#2c2822', MUTED = '#9a9384', TEXT = '#efe9df';
  var VIEWS = [['ask', 'Ask'], ['dashboard', 'Dashboard'], ['sql', 'SQL'], ['data', 'Data']];
  var S = { token: '', status: null, view: 'ask', viewRev: 0, answerRev: 0, question: '', answer: null, recent: [], sql: '', sqlResult: null, sqlRev: 0, busy: false };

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
  function num(v) {
    if (typeof v !== 'number') return v == null ? '' : String(v);
    return Math.abs(v) >= 1000 ? Math.round(v).toLocaleString('en-US') : String(Math.round(v * 10) / 10);
  }
  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function tipOn(el, text) {
    el.addEventListener('mousemove', function (e) { var t = $('ctip'); t.textContent = text; t.hidden = false; t.style.left = (e.clientX + 14) + 'px'; t.style.top = (e.clientY + 12) + 'px'; });
    el.addEventListener('mouseleave', function () { $('ctip').hidden = true; });
    return el;
  }

  // ------------------------------------------------------------------ charts
  function niceMax(v) { if (!(v > 0)) return 1; var p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; }
  function label(v, max) { var t = String(v == null ? '' : v); return t.length > max ? t.slice(0, max - 1) + '…' : t; }
  function chart(r, compact) {
    var c = r.chart || { type: 'table' }, cols = r.columns, rows = r.rows;
    if (!rows.length) return h('p', { class: 'hint' }, 'No rows matched.');
    var xi = cols.indexOf(c.x), ys = (c.y || []).filter(function (y) { return cols.indexOf(y) >= 0; });
    if (c.type === 'number') { var yi0 = ys.length ? cols.indexOf(ys[0]) : 0; return h('div', { class: 'numtile' }, num(rows[0][yi0])); }
    if (c.type === 'table' || xi < 0 || !ys.length) return table(r);
    var yis = ys.map(function (y) { return cols.indexOf(y); });
    var max = niceMax(Math.max.apply(null, rows.map(function (row) { return Math.max.apply(null, yis.map(function (i) { return +row[i] || 0; })); })));
    var leg = ys.length > 1 ? h('div', { class: 'legend' }, ys.map(function (y, k) { return h('span', null, h('i', { style: 'background:' + SERIES[k] }), y.replace(/_/g, ' ')); })) : null;
    var longLabels = rows.some(function (row) { return String(row[xi]).length > 10; });
    var type = (c.type === 'bar' && rows.length > 4 && longLabels) ? 'hbar' : c.type;
    if (type === 'hbar') {
      var rh = compact ? 24 : 30, L = 170, W = 720, H = rows.length * rh * Math.max(1, ys.length * 0.8) + 10, iw = W - L - 80;
      var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart', role: 'img', 'aria-label': r.title });
      var bh = (rh - 8) / ys.length;
      rows.forEach(function (row, i) {
        var y = 5 + i * rh * Math.max(1, ys.length * 0.8);
        svg.appendChild(s('text', { x: L - 10, y: y + rh / 2 + 4, 'text-anchor': 'end', fill: TEXT, 'font-size': 12.5 }, label(row[xi], 24)));
        yis.forEach(function (yi, k) {
          var w = Math.max(2, iw * (+row[yi] || 0) / max);
          svg.appendChild(tipOn(s('rect', { x: L, y: y + 3 + k * bh, width: w, height: bh - 2, rx: 3, fill: SERIES[k] }), row[xi] + ' · ' + cols[yi].replace(/_/g, ' ') + ': ' + num(row[yi])));
          if (k === 0 || ys.length > 1) svg.appendChild(s('text', { x: L + w + 6, y: y + 3 + k * bh + bh / 2 + 3, fill: MUTED, 'font-size': 11 }, num(row[yi])));
        });
      });
      return h('div', null, leg, svg);
    }
    var W2 = 760, H2 = compact ? 230 : 300, L2 = 54, T = 12, B = 46, iw2 = W2 - L2 - 14, ih = H2 - T - B;
    var svg2 = s('svg', { viewBox: '0 0 ' + W2 + ' ' + H2, class: 'chart', role: 'img', 'aria-label': r.title });
    for (var g = 0; g <= 4; g++) {
      var gy = T + ih - ih * g / 4;
      svg2.appendChild(s('line', { x1: L2, x2: L2 + iw2, y1: gy, y2: gy, stroke: GRID }));
      svg2.appendChild(s('text', { x: L2 - 8, y: gy + 4, 'text-anchor': 'end', fill: MUTED, 'font-size': 11 }, num(max * g / 4)));
    }
    var every = Math.ceil(rows.length / (compact ? 6 : 10));
    if (type === 'line') {
      var step = iw2 / Math.max(1, rows.length - 1);
      yis.forEach(function (yi, k) {
        var d = '';
        rows.forEach(function (row, i) { d += (i ? 'L' : 'M') + (L2 + i * step).toFixed(1) + ' ' + (T + ih - ih * (+row[yi] || 0) / max).toFixed(1); });
        svg2.appendChild(s('path', { d: d, fill: 'none', stroke: SERIES[k], 'stroke-width': 2, 'stroke-linejoin': 'round' }));
        rows.forEach(function (row, i) { svg2.appendChild(tipOn(s('circle', { cx: L2 + i * step, cy: T + ih - ih * (+row[yi] || 0) / max, r: 4.5, fill: '#161411', stroke: SERIES[k], 'stroke-width': 2 }), row[xi] + ': ' + num(row[yi]))); });
      });
      rows.forEach(function (row, i) { if (i % every === 0) svg2.appendChild(s('text', { x: L2 + i * step, y: H2 - B + 18, 'text-anchor': 'middle', fill: MUTED, 'font-size': 11 }, label(row[xi], 12))); });
    } else {
      var bw = iw2 / rows.length, inner = bw * 0.7 / ys.length;
      rows.forEach(function (row, i) {
        yis.forEach(function (yi, k) {
          var v = +row[yi] || 0, hh = ih * v / max;
          svg2.appendChild(tipOn(s('rect', { x: L2 + i * bw + bw * 0.15 + k * inner, y: T + ih - hh, width: inner - 2, height: Math.max(1, hh), rx: 3, fill: SERIES[k] }), row[xi] + ' · ' + cols[yi].replace(/_/g, ' ') + ': ' + num(row[yi])));
        });
        if (i % every === 0) {
          var lx = L2 + i * bw + bw / 2;
          svg2.appendChild(s('text', { x: lx, y: H2 - B + 16, 'text-anchor': rows.length > 6 ? 'end' : 'middle', fill: MUTED, 'font-size': 11, transform: rows.length > 6 ? 'rotate(-28 ' + lx + ' ' + (H2 - B + 16) + ')' : null }, label(row[xi], 18)));
        }
      });
    }
    return h('div', null, leg, svg2);
  }
  function table(r) {
    return h('div', { class: 'tbl' }, h('table', null, h('tr', null, r.columns.map(function (c) { return h('th', null, c.replace(/_/g, ' ')); })),
      r.rows.slice(0, 300).map(function (row) { return h('tr', null, row.map(function (v) { return h('td', { class: typeof v === 'number' ? 'n' : '' }, num(v)); })); })));
  }
  function spans(list) { return (list || []).map(function (sp) { return sp.num ? h('mark', { class: 'v' + (sp.ok ? '' : ' bad'), title: sp.ok ? 'Checked against: ' + sp.fact : 'Not found in the result' }, sp.t) : document.createTextNode(sp.t); }); }

  // ------------------------------------------------------------------ result card
  function resultCard(r, opts) {
    opts = opts || {};
    var showSQL = { on: !!opts.sql }, showTable = { on: false };
    var body = h('div'), sqlBox = h('div'), tblBox = h('div');
    function redraw() {
      clear(sqlBox); clear(tblBox);
      if (showSQL.on) sqlBox.appendChild(h('pre', { class: 'sql' }, r.sql));
      if (showTable.on && r.chart && r.chart.type !== 'table') tblBox.appendChild(table(r));
    }
    var pinMsg = h('span', { class: 'hint', style: 'margin:0' });
    var modeTxt = { saved: 'Saved Claude answer (demo)', claude: 'Claude wrote this query', sql: 'Your query', rules: 'Summary written by the code' }[r.mode] || '';
    add(body, [
      h('div', { class: 'result-head' }, h('div', null, h('h3', null, r.title || 'Result'), r.question && r.mode !== 'sql' ? h('div', { class: 'q' }, '“' + r.question + '”') : null),
        h('div', { class: 'steps' },
          h('button', { class: 'btn small', type: 'button', onclick: function () { showSQL.on = !showSQL.on; redraw(); } }, 'SQL'),
          h('button', { class: 'btn small', type: 'button', onclick: function () { showTable.on = !showTable.on; redraw(); } }, 'Table'),
          h('button', { class: 'btn small primary', type: 'button', onclick: function () {
            api('POST', 'pin', { title: r.title, sql: r.sql, chart: r.chart, question: r.question }).then(function (x) { pinMsg.textContent = x.detail; }).catch(function (e) { pinMsg.textContent = e.message; });
          } }, 'Pin to dashboard'), pinMsg)),
      h('div', { class: 'insight' }, spans(r.insight_spans)),
      h('div', { class: 'checks' }, (r.checks || []).map(function (c) { return h('span', null, '✓ ' + c); }),
        r.numbers_checked ? h('span', null, '✓ ' + r.numbers_verified + '/' + r.numbers_checked + ' numbers verified') : null,
        h('span', { style: 'color:#9a9384;border-color:#3a352c' }, modeTxt + ' · ' + r.rows.length + ' row(s)' + (r.truncated ? ' (truncated)' : ''))),
      r.note ? h('div', { class: 'note' }, r.note) : null,
      r.assumptions ? h('div', { class: 'note' }, 'Assumption: ' + r.assumptions) : null,
      chart(r), tblBox, sqlBox]);
    redraw();
    return h('div', { class: 'panel' }, body);
  }

  // ------------------------------------------------------------------ views
  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash), vm = /[&#]v=(\w+)/.exec(location.hash), qm = /[&#]q=([^&]+)/.exec(location.hash);
    if (vm) S.view = vm[1];
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    document.addEventListener('keydown', function (e) {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
      var n = parseInt(e.key, 10); if (n >= 1 && n <= VIEWS.length) setView(VIEWS[n - 1][0]);
      if (e.key === '/') { e.preventDefault(); setView('ask'); var i = $('q'); if (i) i.focus(); }
    });
    api('GET', 'status').then(function (st) {
      S.status = st;
      $('chip-source').textContent = st.demo ? 'Demo · Brightwork Studio' : 'Your data';
      $('chip-ai').textContent = { live: 'Claude on', saved: 'Claude: saved demo answers', off: 'Claude off' }[st.ai];
      $('chip-ai').className = 'chip' + (st.ai === 'live' ? ' live' : '');
      if (!st.has_data) S.view = 'data';
      setView(S.view);
      if (qm && S.view === 'ask') ask(decodeURIComponent(qm[1]));
    }).catch(function (e) { clear($('view')).appendChild(h('div', { class: 'empty' }, 'Could not reach the local server: ' + e.message + '. Open the link printed in the terminal.')); });
  }
  function setView(v) {
    if (!VIEWS.some(function (x) { return x[0] === v; })) v = 'ask';
    S.viewRev++;
    S.view = v;
    var tabs = clear($('tabs'));
    VIEWS.forEach(function (x, i) { tabs.appendChild(h('button', { type: 'button', class: 'tab' + (v === x[0] ? ' on' : ''), title: 'Key ' + (i + 1), onclick: function () { setView(x[0]); } }, x[1])); });
    var el = clear($('view'));
    ({ ask: viewAsk, dashboard: viewDash, sql: viewSQL, data: viewData })[v](el);
  }

  function ask(q) {
    if (!q || !q.trim() || S.busy) return;
    S.busy = true; S.question = q; S.answer = null;
    var rev = ++S.answerRev;
    showAnswer();
    api('POST', 'ask', { question: q }).then(function (r) {
      S.busy = false;
      if (!r.error) S.recent = [r].concat(S.recent.filter(function (x) { return x.question !== r.question; })).slice(0, 8);
      if (rev === S.answerRev) { S.answer = r; showAnswer(); }
      showRecent();
    }).catch(function (e) { S.busy = false; if (rev === S.answerRev) { S.answer = { error: e.message }; showAnswer(); } });
  }
  function showAnswer() {
    var out = $('answer'); if (!out) return; clear(out);
    var r = S.answer;
    if (!r) {
      if (S.busy) out.appendChild(h('div', { class: 'panel' }, h('div', { class: 'mode' }, S.status.ai === 'live' ? 'Claude is writing the query, then the gate checks and runs it…' : 'Looking up…')));
      return;
    }
    if (r.error) {
      out.appendChild(h('div', { class: 'panel error-card' }, h('h3', null, 'Could not answer that'), h('p', null, r.error),
        r.suggestions ? h('div', null, h('p', { class: 'hint' }, 'Questions this demo can answer without Claude:'), h('div', { class: 'chips' }, r.suggestions.map(function (q) { return h('button', { type: 'button', onclick: function () { $('q').value = q; ask(q); } }, q); }))) : null,
        h('p', { class: 'hint', style: 'margin-top:10px' }, 'Or write it yourself: ', h('button', { class: 'btn link', type: 'button', onclick: function () { setView('sql'); } }, 'open the SQL tab'))));
      return;
    }
    out.appendChild(resultCard(r));
  }
  function showRecent() {
    var box = $('recent'); if (!box) return; clear(box);
    if (!S.recent.length) { box.appendChild(h('p', { class: 'hint' }, 'Your questions this session appear here.')); return; }
    S.recent.forEach(function (r) { box.appendChild(h('button', { type: 'button', onclick: function () { S.answerRev++; S.question = r.question; S.answer = r; if ($('q')) $('q').value = r.question; showAnswer(); } }, r.question)); });
  }
  function viewAsk(v) {
    var input = h('input', { id: 'q', type: 'text', placeholder: 'e.g. Which clients have the most overdue invoices?', autocomplete: 'off', maxlength: '500' });
    input.value = S.question;
    input.addEventListener('input', function () { S.question = input.value; });
    var form = h('form', { class: 'big-ask', onsubmit: function (e) { e.preventDefault(); ask(input.value); } }, input, h('button', { class: 'btn primary', type: 'submit' }, 'Ask'));
    var sugg = S.status.saved_questions.length ? S.status.saved_questions : ['How many hours did each client use last month?', 'Which invoices are overdue?', 'How many bugs are open per project?'];
    v.appendChild(h('div', { class: 'layout2' },
      h('div', null,
        h('div', { class: 'ask-hero' }, h('h1', null, 'Ask your delivery data a question'), h('p', null, 'Query imported delivery records and inspect the SQL, chart and table. The demo replays saved answers. Numeric checks support your review; check that the query answers your intended question.'),
          form, h('div', { class: 'chips' }, sugg.map(function (q) { return h('button', { type: 'button', onclick: function () { input.value = q; ask(q); } }, q); }))),
        h('div', { class: 'answer', id: 'answer' })),
      h('div', null, h('div', { class: 'panel recent' }, h('h3', null, 'Recent'), h('div', { id: 'recent' })),
        h('div', { class: 'panel' }, h('h3', null, 'How answers are checked'), h('p', { class: 'hint', style: 'margin:0' }, 'One statement, SELECT only, allowed tables and functions only, on a read-only connection with a time limit. Numbers in the takeaway must appear in the result or its totals.')))));
    showAnswer(); showRecent();
    input.focus();
  }
  function viewDash(v) {
    var rev = S.viewRev;
    v.appendChild(h('div', { class: 'mode' }, 'Loading the dashboard…'));
    api('GET', 'dashboard').then(function (d) {
      if (rev !== S.viewRev) return;
      clear(v);
      v.appendChild(h('div', { class: 'toolbar' }, h('h3', { style: 'margin:0' }, 'Dashboard'), h('span', { class: 'hint', style: 'margin:0' }, d.tiles.length + ' pinned queries, re-run against the current data every time you open this page.')));
      if (!d.tiles.length) { v.appendChild(h('div', { class: 'empty' }, 'Nothing pinned yet. Ask a question and press "Pin to dashboard".')); return; }
      v.appendChild(h('div', { class: 'tiles' }, d.tiles.map(function (t) {
        return h('div', { class: 'tile2' }, h('div', { class: 'result-head' }, h('h3', null, t.title),
          h('button', { class: 'btn small', type: 'button', title: 'Remove from the dashboard', onclick: function () { api('POST', 'unpin/' + encodeURIComponent(t.id)).then(function () { if (rev === S.viewRev) setView('dashboard'); }).catch(function (e) { if (rev === S.viewRev) clear(v).appendChild(h('div', { class: 'panel error-card' }, e.message)); }); } }, 'Unpin')),
          t.error ? h('p', { class: 'err-msg' }, t.error) : [h('div', { class: 'ins' }, spans(t.insight_spans)), chart({ chart: t.chart, columns: t.columns, rows: t.rows, title: t.title }, true)]);
      })));
    }).catch(function (e) { if (rev === S.viewRev) clear(v).appendChild(h('div', { class: 'panel error-card' }, e.message)); });
  }
  function viewSQL(v) {
    var viewRev = S.viewRev;
    var box = h('textarea', { class: 'sqlbox', spellcheck: 'false', 'aria-label': 'SQL query' });
    box.value = S.sql || 'SELECT c.name AS client, SUM(i.amount) AS invoiced\nFROM invoices i JOIN clients c ON c.client_id = i.client_id\nGROUP BY c.name\nORDER BY invoiced DESC';
    var out = h('div');
    function showResult(r) {
      clear(out);
      if (r) out.appendChild(r.error ? h('div', { class: 'panel error-card' }, h('h3', null, 'Blocked or failed'), h('p', null, r.error)) : resultCard(r, { sql: false }));
    }
    showResult(S.sqlResult);
    box.addEventListener('input', function () { S.sql = box.value; S.sqlRev++; S.sqlResult = null; clear(out); });
    function run() {
      S.sql = box.value;
      var rev = ++S.sqlRev;
      api('POST', 'query', { sql: box.value }).then(function (r) {
        if (rev !== S.sqlRev) return;
        S.sqlResult = r;
        if (viewRev === S.viewRev) showResult(r);
        else if (S.view === 'sql') setView('sql');
      }).catch(function (e) { if (rev === S.sqlRev) { S.sqlResult = { error: e.message }; if (viewRev === S.viewRev) showResult(S.sqlResult); } });
    }
    box.addEventListener('keydown', function (e) { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') run(); });
    v.appendChild(h('div', { class: 'layout2' },
      h('div', null, h('div', { class: 'panel' }, h('h3', null, 'Write SQL'), h('p', { class: 'hint' }, 'SQLite, read-only. Ctrl/⌘+Enter runs it. Writes, PRAGMA, ATTACH and anything outside the tables below are blocked.'), box,
        h('div', { style: 'margin-top:10px' }, h('button', { class: 'btn primary', type: 'button', onclick: run }, 'Run query'))), out),
      schemaPanel()));
  }
  function schemaPanel() {
    var sc = S.status.schema;
    return h('div', { class: 'panel schema' }, h('h3', null, 'Schema'), Object.keys(sc).map(function (t) {
      return [h('h4', null, t + ' (' + (S.status.counts[t] || 0) + ')'), sc[t].map(function (c) { return h('div', null, c.name + ' ', h('span', null, c.type.toLowerCase() + (c.note ? ' · ' + c.note : ''))); })];
    }));
  }
  function viewData(v) {
    var st = S.status, fields = {}, jm = h('div');
    function f(name, lbl, type, val) { fields[name] = h('input', { type: type || 'text', value: val || '', autocomplete: 'off' }); return h('label', { class: 'field' }, h('span', null, lbl), fields[name]); }
    function upload(t) {
      var msg = h('div'), inp = h('input', { type: 'file', accept: '.csv,text/csv', 'aria-label': 'Import ' + t });
      var count = h('td', { class: 'num' }, String(st.counts[t] || 0));
      inp.addEventListener('change', function () {
        var file = inp.files[0]; if (!file) return;
        var rd = new FileReader();
        rd.onload = function () { api('POST', 'import/' + t, { csv: String(rd.result) }).then(function (r) { clear(msg).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail)); if (r.ok) return api('GET', 'status').then(function (x) { S.status = x; count.textContent = String(x.counts[t] || 0); }); }).catch(function (e) { clear(msg).appendChild(h('div', { class: 'err-msg' }, e.message)); }); };
        rd.onerror = function () { clear(msg).appendChild(h('div', { class: 'err-msg' }, 'Could not read that file.')); };
        rd.readAsText(file);
      });
      return h('tr', null, h('td', { class: 'num' }, t), count, h('td', null, h('a', { href: '/templates/' + t + '_template.csv', style: 'color:#f3c97a' }, 'template')), h('td', null, inp, msg));
    }
    v.appendChild(h('div', { class: 'layout2' }, h('div', null,
      h('div', { class: 'panel' }, h('h3', null, 'Your data'), h('p', { class: 'hint' }, st.demo ? 'You are on the demo (Brightwork Studio). Run python3 run.py without --demo to load your own data.' : 'One CSV per table; each import replaces that table. Files stay in my_data/ on this computer.'),
        h('table', null, h('tr', null, h('th', null, 'Table'), h('th', null, 'Rows'), h('th', null, 'Format'), h('th', null, 'Import CSV')), Object.keys(st.schema).map(upload))),
      h('div', { class: 'panel' }, h('h3', null, 'Jira (read-only)'), h('p', { class: 'hint' }, 'Fills the issues table from your Jira projects. The token is kept in .env on this computer and never shown again.'),
        f('site', 'Jira site', 'text', st.jira.site), f('email', 'Your Jira email', 'email', st.jira.email), f('token', st.jira.token_saved ? 'API token (saved; leave blank to keep)' : 'API token', 'password'),
        f('projects', 'Project keys (comma separated)', 'text', (st.jira.projects || []).join(', ')),
        h('button', { class: 'btn primary', type: 'button', onclick: function () {
          var body = {}; for (var k in fields) body[k] = fields[k].value;
          clear(jm).appendChild(h('div', { class: 'hint' }, 'Connecting…'));
          api('POST', 'connect/jira', { fields: body }).then(function (r) { fields.token.value = ''; clear(jm).appendChild(h('div', { class: r.ok ? 'ok-msg' : 'err-msg' }, r.detail)); if (r.ok) api('GET', 'status').then(function (x) { S.status = x; }); });
        } }, 'Connect and load'), jm),
      (st.injection_flags || []).length ? h('div', { class: 'panel' }, h('h3', null, 'Safety notes'), st.injection_flags.slice(0, 5).map(function (x) { return h('div', { class: 'note flag' }, 'Text in ' + x.where + ' looks like an instruction aimed at an AI ("' + x.phrase + '"). It is treated as data only.'); })) : null),
      schemaPanel()));
  }

  boot();
})();
