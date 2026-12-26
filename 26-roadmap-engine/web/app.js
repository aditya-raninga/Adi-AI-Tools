/* Roadmap Engine web UI. Vanilla JS, no dependencies.
 * Safety: every string from the API is inserted as text (h() / textContent), never as HTML. Feedback is third-party text.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'roadmap.session';
  var S = { token: '', view: 'inbox', ws: null, status: null, sel: null, filter: 'all', source: '', account: '', theme: null,
            sort: 'rice', dir: -1, drag: null, askSeq: 0, briefSeq: 0 };
  var LANES = [['now', 'Now'], ['next', 'Next'], ['later', 'Later'], ['shipped', 'Shipped']];
  var SRC = { call: 'CA', ticket: 'TK', email: 'EM', slack: 'SL', survey: 'SV', jira: 'JR', note: 'NT' };
  var AV = ['#f2a93b', '#6cb2ff', '#a79bff', '#4cc9b0', '#ff9fb2', '#7bd88f', '#ffcf7a', '#c9c4b5', '#ff8f6b'];

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = String(v);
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
    el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg, err) {
    var t = h('div', { class: 'toast' + (err ? ' err' : ''), text: msg });
    $('toasts').appendChild(t);
    setTimeout(function () { t.remove(); }, err ? 7000 : 4200);
  }
  function readToken() {
    var tok = '';
    window.location.hash.replace(/^#/, '').split('&').forEach(function (p) {
      var i = p.indexOf('=');
      if (i > 0 && p.slice(0, i) === 't') tok = decodeURIComponent(p.slice(i + 1));
      if (i > 0 && p.slice(0, i) === 'v') S.view = decodeURIComponent(p.slice(i + 1));
    });
    if (tok) { try { sessionStorage.setItem(TOKEN_KEY, tok); } catch (e) { /* memory only */ } }
    else { try { tok = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { tok = ''; } }
    if (window.location.hash && history.replaceState) history.replaceState(null, '', location.pathname);
    return tok;
  }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch(path, o).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
        return d;
      });
    }, function () { throw new Error('Cannot reach Roadmap Engine. Is run.py still running?'); });
  }
  function fmt(n) { return (Math.round(n * 10) / 10).toString(); }
  function pct(n) { return Math.round(n * 100) + '%'; }
  function initials(name) { return name.split(/\s+/).filter(function (w) { return /^[A-Z]/.test(w); }).slice(0, 2).map(function (w) { return w[0]; }).join(''); }
  function color(name) { var s = 0; for (var i = 0; i < name.length; i++) s = (s * 31 + name.charCodeAt(i)) % 997; return AV[s % AV.length]; }
  function byId(list) { var m = {}; list.forEach(function (x) { m[x.id] = x; }); return m; }

  // ------------------------------------------------------------------ load + chrome
  function load() {
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/workspace')]).then(function (r) {
      S.status = r[0]; S.ws = r[1]; render();
    }).catch(function (e) { toast(e.message, true); });
  }
  function render() {
    var ws = S.ws, st = S.status;
    $('product').textContent = ws.product || 'Your product';
    var pill = $('ai-pill');
    pill.className = 'pill ' + st.ai;
    pill.textContent = st.ai === 'live' ? 'Claude: live' : st.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude: off (rules)';
    $('btn-reset').hidden = !st.demo;
    var cn = $('c-new'); cn.textContent = ws.counts.new || ''; cn.className = 'count' + (ws.counts.new ? ' hot' : '');
    $('c-ins').textContent = ws.counts.insights; $('c-feat').textContent = ws.counts.features;
    var log = clear($('log'));
    ws.log.forEach(function (l) { log.appendChild(h('li', null, h('time', { text: l.at }), l.text)); });
    var top = ws.features.filter(function (f) { return f.lane !== 'shipped'; })[0];
    var critical = ws.insights.filter(function (i) { return i.importance === 'critical'; }).length;
    var k = clear($('kpis'));
    [[ws.counts.feedback, 'feedback items from ' + ws.counts.accounts + ' accounts'], [ws.counts.new, 'new, not yet processed', ws.counts.new ? 'acc' : ''],
     [ws.counts.insights, 'insights, every quote verified'], [critical, 'critical needs'],
     [top ? fmt(top.rice) : '-', top ? 'top RICE: ' + top.title : 'no features yet', 'acc']].forEach(function (x) {
      k.appendChild(h('div', { class: 'kpi ' + (x[2] || '') }, h('div', { class: 'v', text: x[0] }), h('div', { class: 'l', text: x[1] })));
    });
    document.querySelectorAll('.nav-item').forEach(function (b) { b.classList.toggle('on', b.dataset.view === S.view); });
    ['inbox', 'insights', 'features', 'roadmap', 'brief'].forEach(function (v) { $('view-' + v).hidden = v !== S.view; });
    ({ inbox: renderInbox, insights: renderInsights, features: renderFeatures, roadmap: renderBoard, brief: renderBrief })[S.view]();
  }
  function go(view) { S.briefSeq++; S.view = view; render(); }

  // ------------------------------------------------------------------ inbox
  function renderInbox() {
    var ws = S.ws, f = clear($('inbox-filters'));
    [['all', 'All'], ['new', 'New'], ['processed', 'Processed'], ['flagged', 'Flagged']].forEach(function (x) {
      f.appendChild(h('button', { class: 'chip' + (S.filter === x[0] ? ' on' : ''), type: 'button', text: x[1], onclick: function () { S.filter = x[0]; renderInbox(); } }));
    });
    var srcSel = h('select', { 'aria-label': 'Source', onchange: function () { S.source = this.value; renderInbox(); } }, h('option', { value: '', text: 'All sources' }));
    Object.keys(SRC).forEach(function (s) { srcSel.appendChild(h('option', { value: s, text: s, selected: S.source === s })); });
    var accSel = h('select', { 'aria-label': 'Account', onchange: function () { S.account = this.value; renderInbox(); } }, h('option', { value: '', text: 'All accounts' }));
    ws.accounts.forEach(function (a) { accSel.appendChild(h('option', { value: a.name, text: a.name, selected: S.account === a.name })); });
    f.appendChild(srcSel); f.appendChild(accSel);
    var items = ws.feedback.slice().reverse().filter(function (x) {
      if (S.filter === 'new' && x.status !== 'new') return false;
      if (S.filter === 'processed' && x.status !== 'processed') return false;
      if (S.filter === 'flagged' && !x.flags.length) return false;
      return (!S.source || x.source === S.source) && (!S.account || x.account === S.account);
    });
    var insBy = {};
    ws.insights.forEach(function (i) { (insBy[i.feedback_id] = insBy[i.feedback_id] || []).push(i); });
    var list = clear($('inbox-list'));
    if (!items.length) list.appendChild(h('div', { class: 'empty', text: 'Nothing here. Import feedback to start.' }));
    items.forEach(function (x) {
      list.appendChild(h('div', { class: 'fb' + (S.sel === x.id ? ' sel' : ''), role: 'option', tabindex: '0', onclick: function () { S.sel = x.id; renderInbox(); } },
        h('div', { class: 'src ' + x.source, text: SRC[x.source] || 'NT', title: x.source }),
        h('div', { style: null }, h('div', { class: 'fb-title', text: x.title }), h('div', { class: 'fb-sub', text: x.account + (x.person ? ' · ' + x.person : '') }),
          h('div', { class: 'fb-ex', text: x.text })),
        h('div', { class: 'fb-side' }, h('span', { text: x.date }),
          x.status === 'new' ? h('span', { class: 'tag new', text: 'new' }) : h('span', { class: 'tag', text: (insBy[x.id] || []).length + ' insight' + ((insBy[x.id] || []).length === 1 ? '' : 's') }),
          x.flags.length ? h('span', { class: 'tag warn', text: 'injection flagged' }) : null)));
    });
    if (!items.some(function (x) { return x.id === S.sel; })) S.sel = null;
    $('pop').hidden = true;
    if (!S.sel && items.length) S.sel = (items.filter(function (x) { return (insBy[x.id] || []).length > 1; })[0] || items[0]).id;
    renderDetail(insBy);
  }
  function renderDetail(insBy) {
    var d = clear($('inbox-detail'));
    var x = S.ws.feedback.filter(function (f) { return f.id === S.sel; })[0];
    if (!x) { d.appendChild(h('div', { class: 'empty', text: 'Select feedback to read it.' })); return; }
    var ins = insBy[x.id] || [], feats = byId(S.ws.features), themes = byId(S.ws.themes);
    var acct = S.ws.accounts.filter(function (a) { return a.name === x.account; })[0];
    d.appendChild(h('div', { class: 'd-head' }, h('div', { class: 'src ' + x.source, text: SRC[x.source] || 'NT' }), h('h2', { text: x.title })));
    d.appendChild(h('div', { class: 'd-meta', text: x.id + ' · ' + x.source + ' · ' + x.account + (acct && acct.status === 'prospect' ? ' (prospect)' : '') +
      (acct && acct.value ? ' · $' + Math.round(acct.value / 1000) + 'k/month' : '') + (x.person ? ' · ' + x.person : '') + (x.date ? ' · ' + x.date : '') }));
    if (x.flags.length) d.appendChild(h('div', { class: 'flagbox' }, h('b', { text: 'Prompt-injection guard: ' }),
      'this feedback contains text aimed at an AI (“' + x.flags.join('”, “') + '”). It is treated as data only and never changes scores.'));
    d.appendChild(highlighted(x.text, ins));
    d.appendChild(h('div', { class: 'd-tip', text: 'Tip: select any words above to link them to a feature yourself. Highlights are the quotes already captured.' }));
    var head = h('div', { class: 'panel-head' }, h('h2', { text: 'Insights from this feedback' }));
    if (x.status === 'new') head.appendChild(h('button', { class: 'btn primary small', type: 'button', text: 'Process with ' + (S.status.ai === 'off' ? 'rules' : 'Claude'),
      onclick: function () { process([x.id]); } }));
    d.appendChild(head);
    if (!ins.length) d.appendChild(h('div', { class: 'muted', text: x.status === 'new' ? 'Not processed yet.' : 'No insights.' }));
    ins.forEach(function (i) {
      var f = feats[i.feature_id], t = themes[i.theme_id];
      d.appendChild(h('div', { class: 'ins' },
        h('div', null, h('q', { text: i.quote }), h('div', { class: 'need', text: i.need }),
          h('div', { class: 'links' }, f ? h('button', { class: 'fchip', type: 'button', text: f.title, onclick: function () { openFeature(f.id); } }) : null,
            t ? h('span', { class: 'tchip', text: t.name }) : null, h('span', { class: 'tag ' + impCls(i.importance), text: i.importance }),
            h('span', { class: 'verified', text: '✓ quote verified' }), h('span', { class: 'by', text: 'by ' + i.by + ' · ' + i.id }))),
        h('button', { class: 'link', type: 'button', text: 'Unlink', onclick: function () {
          api('POST', '/api/insight/' + encodeURIComponent(i.id) + '/delete', {}).then(load);
        } })));
    });
  }
  function impCls(i) { return i === 'critical' ? 'crit' : i === 'important' ? 'imp' : 'nice'; }
  function highlighted(text, ins) {
    var box = h('div', { class: 'd-text', id: 'fb-text' });
    var marks = [];
    ins.forEach(function (i) {
      var at = text.indexOf(i.quote);
      if (at >= 0) marks.push([at, at + i.quote.length, i.importance]);
    });
    marks.sort(function (a, b) { return a[0] - b[0]; });
    var pos = 0;
    marks.forEach(function (m) {
      if (m[0] < pos) return;
      box.appendChild(document.createTextNode(text.slice(pos, m[0])));
      box.appendChild(h('mark', { class: m[2] === 'critical' ? 'crit' : '', text: text.slice(m[0], m[1]) }));
      pos = m[1];
    });
    box.appendChild(document.createTextNode(text.slice(pos)));
    box.addEventListener('mouseup', function () { setTimeout(selectionPop, 10); });
    return box;
  }
  function selectionPop() {
    var sel = window.getSelection(), pop = $('pop');
    var txt = sel ? sel.toString().trim() : '';
    if (!txt || txt.length < 4 || !sel.rangeCount || !$('fb-text') || !$('fb-text').contains(sel.anchorNode)) { pop.hidden = true; return; }
    var r = sel.getRangeAt(0).getBoundingClientRect();
    var fs = clear($('pop-feature'));
    S.ws.features.filter(function (f) { return f.lane !== 'shipped'; }).forEach(function (f) { fs.appendChild(h('option', { value: f.id, text: f.title })); });
    pop.style.left = Math.max(10, r.left + window.scrollX) + 'px';
    pop.style.top = (r.bottom + window.scrollY + 8) + 'px';
    pop.dataset.quote = txt;
    pop.dataset.feedback = S.sel;
    pop.hidden = false;
  }

  function process(ids) {
    var b = $('btn-process'); b.disabled = true; b.textContent = 'Processing…';
    return api('POST', '/api/process', ids ? { ids: ids } : {}).then(function (r) {
      toast(r.processed ? 'Processed ' + r.processed + ' item(s): ' + r.insights_added + ' insight(s) added' + (r.by_rules ? ', ' + r.by_rules + ' by keyword rules' : '') +
        (r.dropped ? ', ' + r.dropped + ' dropped by the checks' : '') + '.' : 'The inbox is already processed.');
      (r.notes || []).slice(0, 2).forEach(function (n) { toast(n, true); });
      return load();
    }).catch(function (e) { toast(e.message, true); }).then(function () { b.disabled = false; b.textContent = 'Process inbox'; });
  }

  // ------------------------------------------------------------------ insights + themes
  function renderInsights() {
    var ws = S.ws, grid = clear($('themes'));
    var max = Math.max.apply(null, ws.themes.map(function (t) { return t.insights; }).concat([1]));
    ws.themes.slice().sort(function (a, b) { return b.insights - a.insights; }).forEach(function (t) {
      grid.appendChild(h('button', { class: 'theme' + (S.theme === t.id ? ' on' : ''), type: 'button', onclick: function () { S.theme = S.theme === t.id ? null : t.id; renderInsights(); } },
        h('div', { class: 'n', text: t.insights }), h('h3', { text: t.name }), h('div', { class: 'd', text: t.accounts.length + ' account(s): ' + t.accounts.join(', ') }),
        h('div', { class: 'bar' }, h('i', { style: null, 'data-w': t.insights / max }))));
    });
    grid.querySelectorAll('.bar > i').forEach(function (i) { i.style.width = (parseFloat(i.dataset.w) * 100) + '%'; });
    var th = byId(ws.themes), feats = byId(ws.features), fb = byId(ws.feedback);
    $('ins-title').textContent = S.theme ? th[S.theme].name + ': insights' : 'All insights';
    $('ins-clear').hidden = !S.theme;
    var list = clear($('ins-list'));
    ws.insights.filter(function (i) { return !S.theme || i.theme_id === S.theme; }).slice().sort(function (a, b) {
      return ['critical', 'important', 'nice'].indexOf(a.importance) - ['critical', 'important', 'nice'].indexOf(b.importance);
    }).forEach(function (i) {
      var src = fb[i.feedback_id] || {}, f = feats[i.feature_id];
      list.appendChild(h('div', { class: 'ins-row' },
        h('span', { class: 'id', text: i.id, onclick: function () { S.sel = i.feedback_id; go('inbox'); } }),
        h('div', null, h('q', { text: i.quote }), h('div', { class: 'sub', text: src.account + ' · ' + src.source + ' · ' + src.date })),
        f ? h('button', { class: 'fchip', type: 'button', text: f.title, onclick: function () { openFeature(f.id); } }) : h('span', { class: 'muted', text: 'no feature' }),
        h('span', { class: 'tag ' + impCls(i.importance), text: i.importance })));
    });
  }

  // ------------------------------------------------------------------ features (RICE)
  function renderFeatures() {
    var ws = S.ws, mode = ws.settings.reach_mode || 'revenue';
    document.querySelectorAll('#reach-seg button').forEach(function (b) { b.classList.toggle('on', b.dataset.reach === mode); });
    var th = byId(ws.themes), t = clear($('feat-table'));
    var cols = [['rank', '#'], ['title', 'Feature'], ['lane', 'Lane'], ['reach', mode === 'revenue' ? 'Reach $k' : 'Reach'], ['impact', 'Impact'],
                ['confidence', 'Confidence'], ['effort', 'Effort (pw)'], ['rice', 'RICE'], ['insight_count', 'Evidence']];
    var tr = h('tr');
    cols.forEach(function (c) { tr.appendChild(h('th', { text: c[1] + (S.sort === c[0] ? (S.dir < 0 ? ' ↓' : ' ↑') : ''), onclick: function () {
      if (S.sort === c[0]) S.dir = -S.dir; else { S.sort = c[0]; S.dir = c[0] === 'title' || c[0] === 'rank' ? 1 : -1; } renderFeatures(); } })); });
    t.appendChild(h('thead', null, tr));
    var body = h('tbody');
    ws.features.slice().sort(function (a, b) { var x = a[S.sort], y = b[S.sort]; return (x > y ? 1 : x < y ? -1 : 0) * S.dir; }).forEach(function (f) {
      var imp = h('select', { onchange: function () { saveFeat(f.id, { impact: this.value }); } });
      [['auto', 'auto (' + fmt(f.impact) + ')'], ['3', '3 massive'], ['2', '2 high'], ['1', '1 medium'], ['0.5', '0.5 low'], ['0.25', '0.25 minimal']].forEach(function (o) {
        imp.appendChild(h('option', { value: o[0], text: o[1], selected: f.impact_auto ? o[0] === 'auto' : parseFloat(o[0]) === f.impact }));
      });
      var conf = h('select', { onchange: function () { saveFeat(f.id, { confidence: this.value }); } });
      [['auto', 'auto (' + pct(f.confidence) + ')'], ['1', '100%'], ['0.8', '80%'], ['0.5', '50%']].forEach(function (o) {
        conf.appendChild(h('option', { value: o[0], text: o[1], selected: f.confidence_auto ? o[0] === 'auto' : parseFloat(o[0]) === f.confidence }));
      });
      var eff = h('input', { type: 'number', min: '0.25', step: '0.5', value: f.effort, 'aria-label': 'Effort', onchange: function () { saveFeat(f.id, { effort: this.value }); } });
      body.appendChild(h('tr', null,
        h('td', { class: 'rank', text: f.rank }),
        h('td', null, h('div', { class: 'ftitle', text: f.title + (f.suggested ? ' (suggested)' : ''), onclick: function () { openFeature(f.id); } }),
          h('div', { class: 'sub', text: (th[f.theme_id] ? th[f.theme_id].name + ' · ' : '') + (f.accounts.join(', ') || 'no accounts yet') })),
        h('td', null, h('span', { class: 'lane-tag lane-' + f.lane, text: f.lane })),
        h('td', { class: 'num', text: fmt(f.reach) }), h('td', null, imp), h('td', null, conf), h('td', null, eff),
        h('td', null, h('span', { class: 'rice', text: fmt(f.rice) })),
        h('td', { class: 'num', text: f.insight_count + (f.critical ? ' (' + f.critical + ' critical)' : '') })));
    });
    t.appendChild(body);
  }
  function saveFeat(id, patch) {
    patch.id = id;
    api('POST', '/api/feature', patch).then(load).catch(function (e) { toast(e.message, true); });
  }
  function openFeature(id) {
    var f = S.ws.features.filter(function (x) { return x.id === id; })[0];
    if (!f) return;
    var fb = byId(S.ws.feedback), th = byId(S.ws.themes), b = clear($('drawer-body'));
    b.appendChild(h('div', { class: 'eyebrow', text: f.id + ' · ' + (th[f.theme_id] ? th[f.theme_id].name : 'no theme') }));
    b.appendChild(h('h2', { text: f.title }));
    b.appendChild(h('p', { class: 'muted', text: f.description || '' }));
    var stats = h('div', { class: 'stats' });
    [[fmt(f.rice), 'RICE (rank #' + f.rank + ')'], [fmt(f.reach), f.reach_mode === 'revenue' ? 'reach: $k per month' : 'reach: accounts'], [fmt(f.impact), 'impact' + (f.impact_auto ? ' (auto)' : '')],
     [pct(f.confidence), 'confidence' + (f.confidence_auto ? ' (auto)' : '')], [fmt(f.effort), 'effort, person-weeks'], [f.lane, 'lane']].forEach(function (s) {
      stats.appendChild(h('div', { class: 'stat' }, h('div', { class: 'v', text: s[0] }), h('div', { class: 'l', text: s[1] })));
    });
    b.appendChild(stats);
    var lane = h('div', { class: 'seg' });
    LANES.forEach(function (l) { lane.appendChild(h('button', { type: 'button', class: f.lane === l[0] ? 'on' : '', text: l[1], onclick: function () {
      api('POST', '/api/move', { feature_id: f.id, lane: l[0] }).then(load).then(function () { openFeature(f.id); }); } })); });
    b.appendChild(h('p', null, lane));
    b.appendChild(h('h3', { text: 'What customers said (' + f.insight_count + ')' }));
    S.ws.insights.filter(function (i) { return i.feature_id === f.id; }).forEach(function (i) {
      var src = fb[i.feedback_id] || {};
      b.appendChild(h('blockquote', { class: 'quote' }, '“' + i.quote + '”', h('span', { class: 'who', text: src.person + ', ' + src.account + ' · ' + src.source + ' · ' + src.date + ' · ' + i.importance + ' · ✓ verified' })));
    });
    $('drawer').hidden = false; $('scrim').hidden = false;
  }
  function closeDrawer() { $('drawer').hidden = true; $('scrim').hidden = true; }

  // ------------------------------------------------------------------ roadmap board
  function renderBoard() {
    var ws = S.ws, board = clear($('board')), th = byId(ws.themes);
    LANES.forEach(function (l) {
      var cap = ws.capacity[l[0]] || 0, load_ = ws.load[l[0]] || 0;
      var lane = h('div', { class: 'lane', 'data-lane': l[0] });
      lane.appendChild(h('div', { class: 'lane-head' }, h('h3', { text: l[1] }), h('span', { class: 'cap', text: fmt(load_) + (cap ? ' / ' + fmt(cap) : '') + ' pw' })));
      var bar = h('div', { class: 'capbar' + (cap && load_ > cap ? ' over' : '') }, h('i'));
      bar.firstChild.style.width = (cap ? Math.min(100, load_ / cap * 100) : (l[0] === 'shipped' ? 100 : 30)) + '%';
      lane.appendChild(bar);
      ws.features.filter(function (f) { return f.lane === l[0]; }).forEach(function (f) {
        var avs = h('div', { class: 'avatars' });
        f.accounts.slice(0, 5).forEach(function (a) { var av = h('span', { class: 'av', title: a, text: initials(a) }); av.style.background = color(a); avs.appendChild(av); });
        var card = h('div', { class: 'card' + (f.suggested ? ' suggested' : ''), draggable: 'true', 'data-id': f.id, onclick: function () { openFeature(f.id); } },
          h('div', { class: 'card-top' }, h('div', { class: 'card-title', text: f.title }), h('span', { class: 'score', title: 'RICE score', text: fmt(f.rice) })),
          h('div', { class: 'theme-line', text: th[f.theme_id] ? th[f.theme_id].name : '' }),
          h('div', { class: 'card-meta' }, h('span', { text: '#' + f.rank }), h('span', { text: f.insight_count + ' quotes' }), h('span', { text: fmt(f.effort) + ' pw' }),
            f.prospects.length ? h('span', { class: 'tag imp', text: 'deal at stake' }) : null, avs));
        card.addEventListener('dragstart', function (e) { S.drag = f.id; card.classList.add('dragging'); e.dataTransfer.setData('text/plain', f.id); });
        card.addEventListener('dragend', function () { card.classList.remove('dragging'); });
        lane.appendChild(card);
      });
      lane.addEventListener('dragover', function (e) { e.preventDefault(); lane.classList.add('drop'); });
      lane.addEventListener('dragleave', function () { lane.classList.remove('drop'); });
      lane.addEventListener('drop', function (e) {
        e.preventDefault(); lane.classList.remove('drop');
        var id = S.drag || e.dataTransfer.getData('text/plain');
        api('POST', '/api/move', { feature_id: id, lane: l[0] }).then(load).catch(function (er) { toast(er.message, true); });
      });
      board.appendChild(lane);
    });
  }

  // ------------------------------------------------------------------ brief
  function renderBrief(force) {
    var seq = ++S.briefSeq;
    var box = clear($('brief'));
    box.appendChild(h('div', { class: 'empty', text: force ? 'Writing the brief…' : 'Loading the brief…' }));
    api(force ? 'POST' : 'GET', '/api/brief', force ? {} : undefined).then(function (b) {
      if (seq !== S.briefSeq || S.view !== 'brief') return;
      S.ws.brief = b;
      var ws = S.ws, feats = byId(ws.features), ins = byId(ws.insights), fb = byId(ws.feedback);
      clear(box);
      box.appendChild(h('div', { class: 'brief-head' }, h('div', { class: 'eyebrow', text: 'Roadmap brief · ' + (ws.product || '') + ' · written by ' + b.by }),
        h('h1', { text: b.headline }), h('p', { text: b.summary }),
        h('div', { class: 'row-end' }, h('button', { class: 'btn', type: 'button', text: 'Print / save PDF', onclick: function () { window.print(); } }),
          h('button', { class: 'btn primary', type: 'button', text: 'Rewrite brief', onclick: function () { renderBrief(true); } }))));
      if (b.note) box.appendChild(h('p', { class: 'note', text: b.note }));
      (b.watch || []).forEach(function (w) {
        box.appendChild(h('div', { class: 'watch' }, h('b', { text: 'Watch: ' }), w.text, quotes(w.insight_ids, ins, fb)));
      });
      (b.items || []).forEach(function (it) {
        var f = feats[it.feature_id]; if (!f) return;
        var stats = h('div', { class: 'stats' });
        [[fmt(f.rice), 'RICE, rank #' + f.rank], [f.lane, 'lane'], [fmt(f.reach), f.reach_mode === 'revenue' ? '$k/month asking' : 'accounts'], [fmt(f.effort), 'person-weeks']].forEach(function (s) {
          stats.appendChild(h('div', { class: 'stat' }, h('div', { class: 'v', text: s[0] }), h('div', { class: 'l', text: s[1] })));
        });
        box.appendChild(h('div', { class: 'bitem' }, h('div', null, h('h3', { class: 'ftitle', text: f.title, onclick: function () { openFeature(f.id); } }),
          h('p', { class: 'why', text: it.why }), quotes(it.insight_ids, ins, fb)), stats));
      });
      box.appendChild(h('p', { class: 'note', text: 'Scores come from code (RICE). Every quote above was checked word for word against the original feedback. Generated ' + b.generated_at + '.' }));
    }).catch(function (e) { clear(box); box.appendChild(h('div', { class: 'empty', text: e.message })); });
  }
  function quotes(ids, ins, fb) {
    var wrap = h('div');
    (ids || []).forEach(function (id) {
      var i = ins[id]; if (!i) return;
      var src = fb[i.feedback_id] || {};
      wrap.appendChild(h('blockquote', { class: 'quote' }, '“' + i.quote + '”', h('span', { class: 'who', text: src.account + ' · ' + src.date + ' · ' + id + ' · ✓ verified' })));
    });
    return wrap;
  }

  // ------------------------------------------------------------------ ask
  function ask(q) {
    var seq = ++S.askSeq;
    var box = clear($('answer'));
    box.hidden = false;
    box.appendChild(h('p', { class: 'muted', text: 'Thinking…' }));
    api('POST', '/api/ask', { question: q }).then(function (r) {
      if (seq !== S.askSeq) return;
      clear(box);
      box.appendChild(h('p', { text: r.answer }));
      var cites = h('div', { class: 'cites' }), ins = byId(S.ws.insights), fb = byId(S.ws.feedback);
      (r.citations || []).forEach(function (c) {
        var i = ins[c], f = i ? fb[i.feedback_id] : fb[c];
        cites.appendChild(h('button', { class: 'cite', type: 'button', onclick: function () { box.hidden = true; S.sel = f ? f.id : null; go('inbox'); } },
          h('b', { text: c }), i ? '“' + i.quote + '” ' : (f ? f.title + ' ' : ''), f ? '(' + f.account + ')' : ''));
      });
      box.appendChild(cites);
      box.appendChild(h('div', { class: 'meta', text: 'Answered by ' + r.mode + (r.matched ? ' · closest saved question: ' + r.matched : '') + ' · Esc to close' }));
    }).catch(function (e) { clear(box); box.appendChild(h('p', { text: e.message })); });
  }

  // ------------------------------------------------------------------ import / export
  function download(kind) {
    api('GET', '/api/export/' + encodeURIComponent(kind)).then(function (r) {
      var url = URL.createObjectURL(new Blob([r.content], { type: r.mime }));
      var a = h('a', { href: url, download: r.filename }); document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
      toast('Saved ' + r.filename + ' to your downloads.');
    }).catch(function (e) { toast(e.message, true); });
  }
  function openModal() {
    $('modal').hidden = false;
    var j = (S.status.connections || [])[0] || {};
    $('j-site').value = j.site || ''; $('j-jql').value = j.jql || '';
    $('j-status').textContent = j.connected ? 'Connected to ' + j.site + ' (read-only).' : (S.status.demo ? 'The demo has no Jira connection.' : 'Not connected.');
  }

  // ------------------------------------------------------------------ wiring
  function wire() {
    document.querySelectorAll('.nav-item').forEach(function (b) { b.addEventListener('click', function () { go(b.dataset.view); }); });
    $('btn-process').addEventListener('click', function () { process(); });
    $('btn-autoplan').addEventListener('click', function () {
      api('POST', '/api/autoplan', {}).then(function (r) {
        toast(r.moves.length ? r.moves.length + ' move(s): ' + r.moves.slice(0, 3).map(function (m) { return m.title + ' → ' + m.to; }).join('; ') : 'The board already matches RICE.');
        return load();
      });
    });
    $('btn-reset').addEventListener('click', function () { api('POST', '/api/reset', {}).then(function () { S.sel = null; toast('Demo reset.'); load(); }); });
    $('ins-clear').addEventListener('click', function () { S.theme = null; renderInsights(); });
    document.querySelectorAll('#reach-seg button').forEach(function (b) { b.addEventListener('click', function () {
      api('POST', '/api/settings', { reach_mode: b.dataset.reach }).then(load); }); });
    $('btn-newfeat').addEventListener('click', function () {
      var t = window.prompt('New feature title');
      if (t) api('POST', '/api/feature', { title: t }).then(function () { toast('Feature added to Later.'); load(); }).catch(function (e) { toast(e.message, true); });
    });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); var q = $('ask-input').value.trim(); if (q) ask(q); });
    $('btn-export').addEventListener('click', function (e) { e.stopPropagation(); $('export-menu').hidden = !$('export-menu').hidden; });
    document.querySelectorAll('[data-export]').forEach(function (b) { b.addEventListener('click', function () { $('export-menu').hidden = true; download(b.dataset.export); }); });
    $('btn-import').addEventListener('click', openModal);
    $('modal-close').addEventListener('click', function () { $('modal').hidden = true; });
    document.querySelectorAll('#modal-tabs button').forEach(function (b) { b.addEventListener('click', function () {
      document.querySelectorAll('#modal-tabs button').forEach(function (x) { x.classList.toggle('on', x === b); });
      document.querySelectorAll('.tab').forEach(function (p) { p.hidden = p.dataset.pane !== b.dataset.tab; });
    }); });
    $('file').addEventListener('change', function () {
      var f = this.files[0]; if (!f) return;
      var rd = new FileReader(); rd.onload = function () { $('paste').value = rd.result; }; rd.readAsText(f);
    });
    $('btn-doimport').addEventListener('click', function () {
      var text = $('paste').value.trim(); if (!text) return toast('Paste or choose a file first.', true);
      var fmt_ = /^[\[{]/.test(text) ? 'json' : 'csv';
      api('POST', '/api/import', { format: fmt_, text: text }).then(function (r) {
        toast('Imported ' + r.added + ' item(s)' + (r.skipped ? ', ' + r.skipped + ' already there' : '') + '.');
        (r.errors || []).slice(0, 2).forEach(function (x) { toast(x, true); });
        $('modal').hidden = true; S.filter = 'new'; go('inbox'); load();
      }).catch(function (e) { toast(e.message, true); });
    });
    $('btn-addone').addEventListener('click', function () {
      api('POST', '/api/feedback', { account: $('one-account').value, person: $('one-person').value, source: $('one-source').value,
        title: $('one-title').value, text: $('one-text').value }).then(function (r) {
        if (!r.ok) return toast(r.detail, true);
        toast('Added ' + r.detail + ' to the inbox.'); $('modal').hidden = true; S.sel = r.detail; go('inbox'); load();
      });
    });
    $('btn-jtest').addEventListener('click', function () {
      $('j-status').textContent = 'Checking…';
      api('POST', '/api/connect/jira', { fields: { site: $('j-site').value, email: $('j-email').value, JIRA_API_TOKEN: $('j-token').value, jql: $('j-jql').value } })
        .then(function (r) { $('j-status').textContent = r.detail; $('j-token').value = ''; return load(); });
    });
    $('btn-jsync').addEventListener('click', function () {
      api('POST', '/api/sync/jira', {}).then(function (r) { $('j-status').textContent = r.detail; if (r.ok) load(); });
    });
    $('pop-save').addEventListener('click', function () {
      var pop = $('pop');
      api('POST', '/api/insight', { feedback_id: pop.dataset.feedback, quote: pop.dataset.quote, feature_id: $('pop-feature').value, importance: $('pop-imp').value, need: '' })
        .then(function () { pop.hidden = true; toast('Quote linked and verified.'); load(); }).catch(function (e) { toast(e.message, true); });
    });
    $('drawer-close').addEventListener('click', closeDrawer);
    $('scrim').addEventListener('click', closeDrawer);
    document.addEventListener('click', function (e) {
      if (!$('answer').contains(e.target) && e.target !== $('ask-input')) $('answer').hidden = true;
      if (!$('export-menu').contains(e.target)) $('export-menu').hidden = true;
      if (!$('pop').contains(e.target) && !($('fb-text') && $('fb-text').contains(e.target))) $('pop').hidden = true;
    });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') { S.askSeq++; closeDrawer(); $('answer').hidden = true; $('modal').hidden = true; $('pop').hidden = true; }
    });
  }

  S.token = readToken();
  wire();
  if (!S.token) { document.body.appendChild(h('div', { class: 'toast err', text: 'Open the link printed by run.py (it carries the session key).' })); }
  else load();
})();
