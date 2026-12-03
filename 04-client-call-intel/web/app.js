/* Client Call Intel web UI. Vanilla JS, no dependencies, works offline against the local server.
 * Safety: every string from the API is inserted as text (never innerHTML); transcripts are other people's words.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage and sent as X-Session-Token.
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'call-intel.session';
  var VIEWS = [['library', 'lib', 'Library'], ['accounts', 'acct', 'Accounts'], ['coaching', 'coach', 'Coaching'], ['trackers', 'track', 'Trackers']];
  var S = { token: '', status: null, calls: [], view: 'library', call: null, hl: null, f: { account: '', risk: '', tracker: '' }, q: '' };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = String(v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, ''); else el.setAttribute(k, String(v));
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function svg(tag, attrs) { var e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
  function icon(name) { var s = svg('svg', { class: 'ic', 'aria-hidden': 'true' }); var u = svg('use', { href: '#i-' + name }); s.appendChild(u); return s; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('show'); }, 2600); }
  function fmtDate(iso) { if (!iso) return ''; return new Date(iso.slice(0, 10) + 'T12:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }); }
  function mmss(s) { s = Math.round(s || 0); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }
  function pct(x) { return Math.round((x || 0) * 100) + '%'; }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function riskPill(r, lvl) { return h('span', { class: 'risk ' + lvl, title: 'Risk score (0-100), computed in code' }, String(r)); }
  function sentEl(s) {
    if (s === null || s === undefined) return h('span', { class: 'sent neu', text: '—' });
    return h('span', { class: 'sent ' + (s > 15 ? 'pos' : s < -15 ? 'neg' : 'neu'), text: (s > 0 ? '+' : '') + s });
  }
  function talkBar(r) { return h('span', { class: 'talk', title: 'Our side ' + pct(r) + ' / client ' + pct(1 - r) }, h('i', { style: 'width:' + pct(r) })); }
  function tdot(t) { return h('span', { class: 'tdot', style: 'background:var(--t-' + t + ')' }); }
  function trackerTag(t, label) { return h('span', { class: 'tag' }, tdot(t), label || (S.status.trackers[t] || 'Commitment')); }

  // ------------------------------------------------------------------ boot + routing
  function boot() {
    var hp = new URLSearchParams(location.hash.slice(1));
    S.token = hp.get('t') || sessionStorage.getItem(TOKEN_KEY) || '';
    if (S.token) sessionStorage.setItem(TOKEN_KEY, S.token);
    if (hp.get('t')) history.replaceState(null, '', location.pathname);
    if (!S.token) { clear($('main')).appendChild(h('p', { text: 'Open the link printed in the terminal: it contains this session’s private key.' })); return; }
    $('search-form').addEventListener('submit', function (e) { e.preventDefault(); S.q = $('search').value.trim(); go('search'); });
    Promise.all([api('GET', 'status'), api('GET', 'calls')]).then(function (r) {
      S.status = r[0]; S.calls = r[1].calls;
      renderTop();
      if (hp.get('call')) openCall(hp.get('call'), hp.get('line') ? parseInt(hp.get('line'), 10) : null);
      else if (hp.get('q')) { S.q = hp.get('q'); $('search').value = S.q; go('search'); }
      else go(hp.get('v') || 'library');
    }).catch(function (e) { toast(e.message); });
  }
  function renderTop() {
    var nav = clear($('nav'));
    VIEWS.forEach(function (v) {
      nav.appendChild(h('button', { type: 'button', class: S.view === v[0] ? 'on' : '', onclick: function () { go(v[0]); } }, icon(v[1]), v[2]));
    });
    var r = clear($('top-right')), st = S.status;
    var ai = { live: 'Claude live', saved: 'Claude: saved demo answers', off: 'Claude off: rule-based briefs' }[st.ai];
    r.appendChild(h('span', { class: 'chip' + (st.ai !== 'off' ? ' ai' : ''), text: ai }));
    r.appendChild(h('button', { class: 'btn sm', type: 'button', onclick: openAsk }, icon('ask'), 'Ask'));
    r.appendChild(h('button', { class: 'btn sm primary', type: 'button', onclick: openImport }, icon('upload'), 'Add call'));
  }
  function go(view) {
    S.view = view; renderTop(); window.scrollTo(0, 0);
    ({ library: renderLibrary, accounts: renderAccounts, coaching: renderCoaching, trackers: renderTrackers, search: renderSearch }[view] || renderLibrary)();
  }

  // ------------------------------------------------------------------ library
  function renderLibrary() {
    var main = clear($('main')), calls = S.calls;
    var high = calls.filter(function (c) { return c.risk_level === 'high'; });
    var avg = function (f) { var xs = calls.map(function (c) { return c[f]; }).filter(function (x) { return x !== null; }); return xs.length ? xs.reduce(function (a, b) { return a + b; }, 0) / xs.length : 0; };
    var sum = function (k) { return calls.reduce(function (a, c) { return a + (c.counts[k] || 0); }, 0); };
    main.appendChild(h('div', { class: 'h1' }, h('h1', { text: 'Call library' }), h('span', { class: 'muted', text: calls.length + ' delivery calls · ' + (S.status.company || '') })));
    var stats = h('div', { class: 'stats' });
    [['High-risk calls', String(high.length), high.map(function (c) { return c.account.split(' ')[0]; }).join(', ') || 'none'],
      ['Avg client sentiment', (avg('sentiment') > 0 ? '+' : '') + Math.round(avg('sentiment')), 'from -100 to +100'],
      ['Our talk share', pct(avg('talk_ratio')), 'aim for under half on delivery calls'],
      ['Scope requests', String(sum('scope')), 'log each as a change request'],
      ['Escalations', String(sum('escalation')), sum('commitment') + ' commitments made']].forEach(function (s) {
      stats.appendChild(h('div', { class: 'panel stat' }, h('div', { class: 'k', text: s[0] }), h('div', { class: 'v num', text: s[1] }), h('div', { class: 's', text: s[2] })));
    });
    main.appendChild(stats);
    var panel = h('div', { class: 'panel' });
    var f = h('div', { class: 'filters' });
    var sel = h('select', { 'aria-label': 'Account' }, h('option', { value: '', text: 'All accounts' }), S.status.accounts.map(function (a) { return h('option', { value: a, text: a }); }));
    sel.value = S.f.account; sel.addEventListener('change', function () { S.f.account = sel.value; renderLibrary(); });
    f.appendChild(sel);
    ['high', 'medium', 'low'].forEach(function (r) {
      f.appendChild(h('button', { type: 'button', class: 'fchip' + (S.f.risk === r ? ' on' : ''), onclick: function () { S.f.risk = S.f.risk === r ? '' : r; renderLibrary(); } }, r[0].toUpperCase() + r.slice(1) + ' risk'));
    });
    ['escalation', 'scope', 'competitor', 'budget'].forEach(function (t) {
      f.appendChild(h('button', { type: 'button', class: 'fchip' + (S.f.tracker === t ? ' on' : ''), onclick: function () { S.f.tracker = S.f.tracker === t ? '' : t; renderLibrary(); } }, tdot(t), S.status.trackers[t]));
    });
    panel.appendChild(f);
    var tbl = h('table', { class: 'lib' }, h('thead', null, h('tr', null, ['Date', 'Call', 'Type', 'Length', 'Talk (us/them)', 'Sentiment', 'Risk', 'Moments', 'Coaching', 'Lead'].map(function (x) { return h('th', { text: x }); }))));
    var tb = h('tbody');
    calls.filter(function (c) {
      return (!S.f.account || c.account === S.f.account) && (!S.f.risk || c.risk_level === S.f.risk) && (!S.f.tracker || c.counts[S.f.tracker]);
    }).forEach(function (c) {
      var cnts = h('span', { class: 'counts' });
      ['escalation', 'risk', 'scope', 'commitment'].forEach(function (t) { if (c.counts[t]) cnts.appendChild(h('span', { class: 'cnt', title: t }, tdot(t), String(c.counts[t]))); });
      tb.appendChild(h('tr', { class: 'row', onclick: function () { openCall(c.id); } },
        h('td', { class: 'num', text: fmtDate(c.date) }), h('td', null, h('div', { class: 'ctitle', text: c.title + ' · ' + c.account }), h('div', { class: 'csum', text: c.summary })),
        h('td', { text: c.type }), h('td', { class: 'num', text: mmss(c.duration) }), h('td', null, talkBar(c.talk_ratio), h('span', { class: 'num muted', style: 'margin-left:8px;font-size:12px', text: pct(c.talk_ratio) })),
        h('td', null, sentEl(c.sentiment)), h('td', null, riskPill(c.risk, c.risk_level)), h('td', null, cnts), h('td', { class: 'num', text: String(c.coaching_score) }), h('td', { text: c.lead })));
    });
    tbl.appendChild(tb); panel.appendChild(tbl); main.appendChild(panel);
  }

  // ------------------------------------------------------------------ call detail
  function openCall(id, line) {
    api('GET', 'call/' + encodeURIComponent(id)).then(function (c) { S.call = c; S.hl = line === undefined ? null : line; S.view = 'call'; renderTop(); renderCall(); })
      .catch(function (e) { toast(e.message); });
  }
  function renderCall() {
    var c = S.call, m = c.metrics, main = clear($('main'));
    main.appendChild(h('div', { class: 'h1' }, h('button', { class: 'btn sm ghost', type: 'button', onclick: function () { go('library'); } }, icon('back'), 'Library'),
      h('div', null, h('div', { class: 'muted', style: 'font-size:13px', text: c.account + ' · ' + c.date_label + ' · ' + c.type + (c.source ? ' · ' + c.source : '') }), h('h1', { text: c.title })),
      h('span', { class: 'sp' }), h('span', { class: 'muted', text: m.speakers.map(function (s) { return s.name; }).join(', ') })));
    var ringColor = m.risk_level === 'high' ? 'var(--bad)' : m.risk_level === 'medium' ? 'var(--warn)' : 'var(--good)';
    var kp = h('div', { class: 'kpis' });
    kp.appendChild(h('div', { class: 'panel gauge' }, h('div', { class: 'ring', style: 'background:conic-gradient(' + ringColor + ' 0 ' + m.risk + '%, var(--line-2) ' + m.risk + '% 100%)' }, h('b', { text: String(m.risk) })),
      h('div', null, h('div', { class: 'muted', style: 'font-size:12px;text-transform:uppercase;letter-spacing:.06em;font-weight:650', text: 'Risk' }), h('div', { style: 'font-weight:700;font-size:16px', text: m.risk_level[0].toUpperCase() + m.risk_level.slice(1) }),
        h('div', { class: 'muted', style: 'font-size:12px', text: m.counts.escalation + ' escalation, ' + m.counts.scope + ' scope' }))));
    var sf = m.sentiment_first, ss = m.sentiment_second;
    kp.appendChild(kpi('Client sentiment', m.sentiment === null ? 'neutral' : (m.sentiment > 0 ? '+' : '') + m.sentiment,
      sf !== null && ss !== null ? 'first half ' + (sf > 0 ? '+' : '') + sf + ' → second half ' + (ss > 0 ? '+' : '') + ss : '', null));
    kp.appendChild(kpi('Talk ratio (us / client)', pct(m.talk_ratio) + ' / ' + pct(1 - m.talk_ratio), 'longest monologue ' + m.longest_monologue + 's',
      h('div', { class: 'bar2' }, h('i', { style: 'width:' + pct(m.talk_ratio) + ';background:var(--us)' }), h('i', { style: 'width:' + pct(1 - m.talk_ratio) + ';background:var(--them)' }))));
    kp.appendChild(kpi('Coaching score', m.coaching_score + ' / 100', m.acknowledged + ' of ' + m.concerns + ' concerns acknowledged', null));
    kp.appendChild(kpi('Commitments', String(m.commitments.length), m.commitments.filter(function (x) { return x.side === 'us' && !x.due; }).length + ' of ours without a date', null));
    main.appendChild(kp);
    main.appendChild(timeline(c));
    var cols = h('div', { class: 'cols' });
    var tr = h('div', { class: 'tr', id: 'tr' });
    var tags = {};
    m.moments.forEach(function (x) { (tags[x.line] = tags[x.line] || []).push(x); });
    c.lines.forEach(function (l) {
      var mono = l.n === m.monologue_line && m.longest_monologue > 60;
      tr.appendChild(h('div', { class: 'line ' + l.side + (S.hl === l.n ? ' lit' : '') + (mono ? ' mono' : ''), 'data-n': l.n },
        h('span', { class: 'ts', text: mmss(l.t) }), h('div', null, h('div', { class: 'sp' }, l.speaker, h('span', { class: 'muted', style: 'font-weight:400;font-size:12px;margin-left:8px', text: 'L' + l.n })),
          h('div', { text: l.text }), (tags[l.n] || mono) ? h('div', { class: 'tags' }, (tags[l.n] || []).map(function (x) { return trackerTag(x.tracker, x.label); }),
            mono ? h('span', { class: 'tag', style: 'color:var(--warn)', text: 'Monologue ' + m.longest_monologue + 's' }) : null) : null)));
    });
    cols.appendChild(h('div', { class: 'panel' }, h('div', { class: 'ph' }, 'Transcript', h('span', { class: 'sp' }), h('span', { class: 'muted', style: 'text-transform:none;letter-spacing:0', text: c.lines.length + ' lines' })), tr));
    var side = h('div', { class: 'side-col' });
    var b = c.brief, by = { claude: 'Claude', saved: 'Claude (saved demo answer)', rules: 'rule-based' }[c.brief_by];
    var bp = h('div', { class: 'brief' }, h('p', { text: b.summary }));
    (b.key_moments || []).forEach(function (k) {
      bp.appendChild(h('div', { class: 'km', onclick: function () { highlight(parseInt(k.line.slice(1), 10)); } }, h('span', { class: 'l', text: k.line }),
        h('div', null, h('div', { class: 'w', text: k.why }), h('div', { class: 'q', text: '“' + k.quote + '”' }))));
    });
    side.appendChild(h('div', { class: 'panel' }, h('div', { class: 'ph' }, 'Call brief', h('span', { class: 'sp' }), h('span', { class: 'muted', style: 'text-transform:none;letter-spacing:0', text: by })), bp));
    var co = h('div', { class: 'brief' });
    (b.coaching || []).forEach(function (t) { co.appendChild(h('div', { class: 'tip', text: t })); });
    if (b.next_step) co.appendChild(h('div', { class: 'next', text: 'Next: ' + b.next_step }));
    side.appendChild(h('div', { class: 'panel' }, h('div', { class: 'ph', text: 'Coaching' }), co, partsEl(m.coaching_parts)));
    var cm = h('div', { class: 'panel' }, h('div', { class: 'ph', text: 'Commitments' }));
    m.commitments.forEach(function (x) {
      cm.appendChild(h('div', { class: 'commit', style: 'cursor:pointer', onclick: function () { highlight(x.line); } }, h('b', { text: x.owner, style: 'white-space:nowrap' }),
        h('span', { style: 'flex:1', text: x.text }), h('span', { class: 'due' + (x.due ? '' : ' none'), text: x.due ? fmtDate(x.due) : (x.side === 'us' ? 'no date' : '—') })));
    });
    if (!m.commitments.length) cm.appendChild(h('div', { class: 'commit muted', text: 'None.' }));
    side.appendChild(cm);
    cols.appendChild(side);
    main.appendChild(cols);
    if (S.hl !== null) setTimeout(function () { highlight(S.hl); }, 50);
  }
  function kpi(k, v, s, extra) { return h('div', { class: 'panel kpi' }, h('div', { class: 'k', text: k }), h('div', { class: 'v num', text: v }), extra, h('div', { class: 's', text: s })); }
  function partsEl(parts) {
    var max = { 'Talk ratio in range': 25, 'Concerns acknowledged': 25, 'Our promises dated': 20, 'Next step agreed': 15, 'No long monologues': 15 };
    var box = h('div', { class: 'parts' });
    Object.keys(parts).forEach(function (k) {
      box.appendChild(h('div', { class: 'part' }, h('span', { text: k }), h('div', { class: 'bar2' }, h('i', { style: 'width:' + Math.round(100 * parts[k] / max[k]) + '%' })),
        h('span', { class: 'num muted', text: parts[k] + '/' + max[k] })));
    });
    return box;
  }
  function timeline(c) {
    var m = c.metrics, dur = Math.max(1, m.duration), box = h('div', { class: 'panel' }, h('div', { class: 'ph', text: 'Timeline' }));
    var tl = h('div', { class: 'timeline' });
    var mk = h('div', { class: 'markers' });
    m.moments.forEach(function (x) {
      if (x.tracker === 'praise' && m.moments.length > 8) return;
      mk.appendChild(h('span', { class: 'mk', title: (S.status.trackers[x.tracker] || 'Commitment') + ': ' + x.text, style: 'left:' + (100 * x.t / dur) + '%;background:var(--t-' + x.tracker + ')',
        onclick: function () { highlight(x.line); } }));
    });
    tl.appendChild(mk);
    m.speakers.forEach(function (s) {
      var track = h('div', { class: 'track' });
      c.lines.filter(function (l) { return l.speaker === s.name; }).forEach(function (l) {
        track.appendChild(h('span', { class: 'seg', title: mmss(l.t) + ' ' + l.text, style: 'left:' + (100 * l.t / dur) + '%;width:' + Math.max(0.6, 100 * l.dur / dur) + '%;background:var(--' + s.side + ')',
          onclick: function () { highlight(l.n); } }));
      });
      tl.appendChild(h('div', { class: 'lane' }, h('span', { class: 'who', text: s.name + ' · ' + mmss(s.seconds) }), track));
    });
    var lg = h('div', { class: 'legend' });
    ['escalation', 'risk', 'scope', 'budget', 'competitor', 'decision', 'commitment', 'praise'].forEach(function (t) {
      if (m.counts[t]) lg.appendChild(h('span', null, tdot(t), (S.status.trackers[t] || 'Commitment') + ' ' + m.counts[t]));
    });
    tl.appendChild(lg);
    box.appendChild(tl);
    return box;
  }
  function highlight(n) {
    var tr = $('tr'); if (!tr) return;
    Array.prototype.forEach.call(tr.querySelectorAll('.lit'), function (x) { x.classList.remove('lit'); });
    var el = tr.querySelector('[data-n="' + n + '"]');
    if (el) { el.classList.add('lit'); tr.scrollTop = el.offsetTop - tr.offsetTop - 60; el.scrollIntoView({ block: 'nearest' }); }
  }

  // ------------------------------------------------------------------ accounts
  function renderAccounts() {
    var main = clear($('main'));
    main.appendChild(h('div', { class: 'h1' }, h('h1', { text: 'Accounts' }), h('span', { class: 'muted', text: 'Risk and client sentiment across every call, worst first' })));
    api('GET', 'accounts').then(function (r) {
      var grid = h('div', { class: 'acards' });
      r.accounts.forEach(function (a) {
        var last = a.series[a.series.length - 1];
        var card = h('div', { class: 'panel acard' }, h('div', { class: 'top1' }, h('h2', { text: a.account }), h('span', { class: 'trend ' + a.trend, text: a.trend }),
          riskPill(a.last_risk, a.last_risk >= 60 ? 'high' : a.last_risk >= 30 ? 'medium' : 'low')), spark(a.series),
          h('div', { class: 'row3' }, h('span', null, h('b', { text: String(a.calls) }), ' calls'), h('span', null, h('b', { text: String(a.escalations) }), ' escalations'),
            h('span', null, h('b', { text: String(a.scope_requests) }), ' scope requests'), h('span', null, h('b', { text: String(a.commitments) }), ' commitments of ours'),
            h('span', null, 'last sentiment ', sentEl(last.sentiment))));
        var cl = h('div', { class: 'calls' });
        a.series.slice().reverse().forEach(function (s) {
          cl.appendChild(h('div', { class: 'cl', onclick: function () { openCall(s.id); } }, h('span', { class: 'num muted', text: fmtDate(s.date) }), h('span', { style: 'flex:1', text: s.title }),
            sentEl(s.sentiment), riskPill(s.risk, s.risk >= 60 ? 'high' : s.risk >= 30 ? 'medium' : 'low')));
        });
        card.appendChild(cl);
        grid.appendChild(card);
      });
      main.appendChild(grid);
    });
  }
  function spark(series) {
    var W = 400, H = 110, P = 14, n = series.length;
    var x = function (i) { return n === 1 ? W / 2 : P + i * (W - 2 * P) / (n - 1); };
    var yR = function (v) { return H - P - (v / 100) * (H - 2 * P); };
    var yS = function (v) { return H - P - ((v === null ? 0 : v) + 100) / 200 * (H - 2 * P); };
    var s = svg('svg', { class: 'spark', viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none', role: 'img', 'aria-label': 'Risk and sentiment by call' });
    s.appendChild(svg('line', { x1: P, x2: W - P, y1: yS(0), y2: yS(0), stroke: 'currentColor', 'stroke-opacity': '0.15', 'stroke-dasharray': '3 4' }));
    [['risk', yR, 'var(--bad)'], ['sentiment', yS, 'var(--them)']].forEach(function (d) {
      var pts = series.map(function (p, i) { return x(i) + ',' + d[1](p[d[0]]); }).join(' ');
      if (n > 1) s.appendChild(svg('polyline', { points: pts, fill: 'none', stroke: d[2], 'stroke-width': '2.5', 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke' }));
      series.forEach(function (p, i) { s.appendChild(svg('circle', { cx: x(i), cy: d[1](p[d[0]]), r: '4', fill: d[2] })); });
    });
    var wrap = h('div', null, s, h('div', { class: 'muted', style: 'font-size:11.5px;display:flex;gap:14px' }, h('span', null, h('span', { class: 'tdot', style: 'background:var(--bad)' }), ' risk'),
      h('span', null, h('span', { class: 'tdot', style: 'background:var(--them)' }), ' client sentiment')));
    return wrap;
  }

  // ------------------------------------------------------------------ coaching
  function renderCoaching() {
    var main = clear($('main'));
    main.appendChild(h('div', { class: 'h1' }, h('h1', { text: 'Coaching' }), h('span', { class: 'muted', text: 'For the people who lead client calls. Support, not surveillance: scores come from what was said, not how long anyone worked.' })));
    api('GET', 'coaching').then(function (r) {
      var t = h('table', { class: 'grid' }, h('thead', null, h('tr', null, ['Person', 'Calls led', 'Avg coaching score', 'Avg talk share', 'Longest monologue', 'Questions / call', 'Promises dated', 'Focus next'].map(function (x) { return h('th', { text: x }); }))));
      var tb = h('tbody');
      r.people.forEach(function (p) {
        tb.appendChild(h('tr', null, h('td', null, h('b', { text: p.name })), h('td', { class: 'num', text: String(p.calls_led) }),
          h('td', { class: 'num', text: p.avg_score === null ? '—' : String(p.avg_score) }), h('td', null, p.avg_talk_ratio === null ? '—' : [talkBar(p.avg_talk_ratio), ' ', pct(p.avg_talk_ratio)]),
          h('td', { class: 'num', text: p.calls_led ? p.longest_monologue + 's' : '—' }), h('td', { class: 'num', text: p.questions_per_call === null ? '—' : p.questions_per_call.toFixed(1) }),
          h('td', { class: 'num', text: p.dated_pct === null ? '—' : p.dated_pct + '% of ' + p.commitments }),
          h('td', null, p.focus ? [h('b', { text: p.focus }), h('div', { class: 'muted', style: 'font-size:12.5px', text: p.tip })] : h('span', { class: 'muted', text: 'Makes promises on calls but does not lead them.' }))));
      });
      t.appendChild(tb);
      main.appendChild(h('div', { class: 'panel' }, t));
      var worst = S.calls.slice().sort(function (a, b) { return a.coaching_score - b.coaching_score; }).slice(0, 3);
      var box = h('div', { class: 'panel', style: 'margin-top:14px' }, h('div', { class: 'ph', text: 'Calls worth replaying together' }));
      worst.forEach(function (c) {
        box.appendChild(h('div', { class: 'commit', style: 'cursor:pointer', onclick: function () { openCall(c.id); } }, h('span', { class: 'num muted', text: fmtDate(c.date) }),
          h('b', { style: 'flex:1', text: c.title + ' · ' + c.account }), h('span', { class: 'muted', text: 'led by ' + c.lead }), h('span', { class: 'num', text: 'score ' + c.coaching_score })));
      });
      main.appendChild(box);
    });
  }

  // ------------------------------------------------------------------ trackers + search
  function renderTrackers() {
    var main = clear($('main'));
    main.appendChild(h('div', { class: 'h1' }, h('h1', { text: 'Trackers' }), h('span', { class: 'muted', text: 'How often each signal came up, by account. Click a cell to see the moments.' })));
    api('GET', 'trackers').then(function (r) {
      var max = Math.max.apply(null, r.rows.map(function (x) { return Math.max.apply(null, r.accounts.map(function (a) { return x.by_account[a]; })); }).concat([1]));
      var t = h('table', { class: 'grid' }, h('thead', null, h('tr', null, h('th', { text: 'Tracker' }), r.accounts.map(function (a) { return h('th', { text: a }); }), h('th', { text: 'Total' }))));
      var tb = h('tbody');
      r.rows.forEach(function (row) {
        tb.appendChild(h('tr', null, h('td', null, trackerTag(row.tracker, row.label)), r.accounts.map(function (a) {
          var v = row.by_account[a];
          return h('td', null, h('span', { class: 'heat', title: row.label + ' in ' + a, style: 'background:color-mix(in srgb, var(--t-' + row.tracker + ') ' + Math.round(8 + 70 * v / max) + '%, transparent)',
            onclick: function () { S.q = ''; S.f.trackerSearch = row.tracker; S.f.accountSearch = a; go('search'); } }, String(v)));
        }), h('td', { class: 'num', text: String(row.total) })));
      });
      t.appendChild(tb);
      main.appendChild(h('div', { class: 'panel' }, t));
    });
  }
  function renderSearch() {
    var main = clear($('main')), tr = S.f.trackerSearch || '', acc = S.f.accountSearch || '';
    S.f.trackerSearch = ''; S.f.accountSearch = '';
    var title = S.q ? 'Moments matching “' + S.q + '”' : (S.status.trackers[tr] || 'Commitment') + ' moments' + (acc ? ' at ' + acc : '');
    main.appendChild(h('div', { class: 'h1' }, h('h1', { text: title })));
    api('GET', 'search?q=' + encodeURIComponent(S.q) + '&tracker=' + encodeURIComponent(tr) + '&account=' + encodeURIComponent(acc)).then(function (r) {
      var box = h('div', { class: 'hits' });
      if (!r.hits.length) box.appendChild(h('p', { class: 'muted', text: 'Nothing found.' }));
      r.hits.forEach(function (x) {
        box.appendChild(h('div', { class: 'panel hit', onclick: function () { openCall(x.call_id, x.line); } }, h('div', { class: 'meta' }, h('b', { style: 'color:var(--text)', text: x.call }), x.account + ' · ' + fmtDate(x.date) + ' · ' + mmss(x.t),
          x.trackers.map(function (t) { return trackerTag(t); })), h('div', { style: 'margin-top:4px' }, h('b', { text: x.speaker + ': ', style: 'color:var(--' + x.side + ')' }), mark(x.text, S.q))));
      });
      main.appendChild(box);
    });
  }
  function mark(text, q) {
    var words = (q || '').toLowerCase().split(/\W+/).filter(function (w) { return w.length > 2; });
    if (!words.length) return text;
    var out = [], re = new RegExp('(' + words.map(function (w) { return w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }).join('|') + ')', 'ig');
    text.split(re).forEach(function (part, i) { out.push(i % 2 ? h('mark', { text: part }) : part); });
    return out;
  }

  // ------------------------------------------------------------------ ask + import
  function openAsk() {
    var m = clear($('modal')); m.hidden = false;
    var input = h('input', { class: 'askin', type: 'text', placeholder: 'Which calls had scope requests? How is Kestrel trending?' });
    var out = h('div');
    input.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' || !input.value.trim()) return;
      clear(out).appendChild(h('p', { class: 'muted', text: 'Looking through the calls…' }));
      api('POST', 'ask', { question: input.value }).then(function (r) {
        clear(out);
        out.appendChild(h('p', { class: 'muted', style: 'font-size:12px;text-transform:uppercase;letter-spacing:.08em;margin:14px 0 4px', text: { claude: 'Claude', saved: 'Claude (saved demo answer)', search: 'Keyword search' }[r.mode] }));
        out.appendChild(h('p', { style: 'font-size:15px;line-height:1.6;margin:0 0 10px', text: r.answer }));
        (r.citations || []).forEach(function (c) {
          var parts = c.split(':L'), call = S.calls.filter(function (x) { return x.id === parts[0]; })[0];
          out.appendChild(h('button', { class: 'btn sm', type: 'button', style: 'margin:0 6px 6px 0', onclick: function () { m.hidden = true; openCall(parts[0], parseInt(parts[1], 10)); } },
            icon('play'), (call ? call.title + ' ' + fmtDate(call.date) : parts[0]) + ' · L' + parts[1]));
        });
      }).catch(function (e) { clear(out).appendChild(h('p', { text: e.message })); });
    });
    m.appendChild(h('div', { class: 'modal', role: 'dialog', 'aria-label': 'Ask' }, input, out));
    m.onclick = function (e) { if (e.target === m) m.hidden = true; };
    document.addEventListener('keydown', function esc(e) { if (e.key === 'Escape') { m.hidden = true; document.removeEventListener('keydown', esc); } });
    input.focus();
  }
  function openImport() {
    var m = clear($('modal')); m.hidden = false; m.onclick = null;
    var title = h('input', { type: 'text', placeholder: 'Weekly sync' }), acct = h('input', { type: 'text', placeholder: 'Client name' });
    var date = h('input', { type: 'date', value: S.status.today }), type = h('input', { type: 'text', placeholder: 'Status, Steering, Escalation…' });
    var tr = h('textarea', { placeholder: 'Paste a transcript: Zoom/Teams/Meet .vtt or .srt, or one "Name: what they said" line per turn' });
    var file = h('input', { type: 'file', accept: '.vtt,.srt,.txt,.md,.docx' }), docx = null;
    file.addEventListener('change', function () {
      docx = null;
      var f = file.files[0]; if (!f) return;
      if (/\.docx$/i.test(f.name)) f.arrayBuffer().then(function (buf) { if (file.files[0] !== f) return; var b = ''; new Uint8Array(buf).forEach(function (x) { b += String.fromCharCode(x); }); docx = btoa(b); tr.value = '(Word document: ' + f.name + ')'; }).catch(function () { toast('Could not read the selected file.'); });
      else f.text().then(function (t) { if (file.files[0] === f) tr.value = t; }).catch(function () { toast('Could not read the selected file.'); });
      if (!title.value) title.value = f.name.replace(/\.[^.]+$/, '');
    });
    tr.addEventListener('input', function () { docx = null; });
    m.appendChild(h('div', { class: 'modal', role: 'dialog', 'aria-label': 'Add a call' }, h('h2', { text: 'Add a call' }),
      h('p', { class: 'muted', text: 'The call is saved locally and measured straight away. List your team in settings.ini so talk ratio, sentiment and coaching use the right speakers.' }),
      h('div', { class: 'grid2' }, h('label', { class: 'field' }, 'Title', title), h('label', { class: 'field' }, 'Client', acct)),
      h('div', { class: 'grid2' }, h('label', { class: 'field' }, 'Date', date), h('label', { class: 'field' }, 'Type', type)),
      h('label', { class: 'field' }, 'Transcript', tr), file,
      h('div', { class: 'row' }, h('button', { class: 'btn ghost', type: 'button', text: 'Cancel', onclick: function () { m.hidden = true; } }),
        h('button', { class: 'btn primary', type: 'button', text: 'Analyse call', onclick: function () {
          var body = { title: title.value, account: acct.value, date: date.value, type: type.value };
          if (docx) body.docx_b64 = docx; else body.transcript = tr.value;
          api('POST', 'import', body).then(function (c) { m.hidden = true; return Promise.all([api('GET', 'calls'), api('GET', 'status')]).then(function (r) { S.calls = r[0].calls; S.status = r[1]; openCall(c.id); }); })
            .catch(function (e) { toast(e.message); });
        } }))));
  }

  boot();
}());
