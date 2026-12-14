/* Forecast Truth web UI. Vanilla JS, no dependencies.
 * Safety: API strings go in through textContent (h()); innerHTML is never used. The session token comes from the URL
 * fragment (#t=...), is kept in sessionStorage for this tab, and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'forecast-truth.session';
  var SVGNS = 'http://www.w3.org/2000/svg';
  var S = { token: '', view: 'forecast', status: null, summary: null, deals: null, stalled: null, cat: 'all', owner: '', q: '', period: true, deal: null };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = String(v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : String(v));
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (arguments.length > 2) { for (var i = 1; i < arguments.length; i++) add(el, arguments[i]); return; }
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(typeof arguments[i] === 'string' ? document.createTextNode(arguments[i]) : arguments[i]);
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function money(v) { v = v || 0; return v >= 1e6 ? '$' + (v / 1e6).toFixed(2) + 'M' : '$' + Math.round(v / 1000) + 'k'; }
  function full(v) { return '$' + Math.round(v || 0).toLocaleString('en-US'); }
  function pct(v) { return Math.round((v || 0) * 100) + '%'; }
  function day(iso) { if (!iso) return '–'; var d = new Date(iso.length === 10 ? iso + 'T12:00:00Z' : iso); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }); }
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }
  function api(path, body) {
    var o = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok && j.error) throw new Error(j.error); return j; }); });
  }
  function catTag(c, label) { return h('span', { class: 'cat-tag cat-' + c, text: label || c }); }
  function prob(claimed, real) {
    var bar = h('div', { class: 'pb' }), t = h('i', { class: 'pt' }), c = h('i', { class: 'pc', title: 'Claimed ' + pct(claimed) });
    t.style.width = pct(real); c.style.left = pct(claimed);
    add(bar, t, c);
    return h('div', { class: 'prob' }, h('span', { class: 'pv' }, h('s', { text: pct(claimed) }), ' → ', h('b', { text: pct(real) })), bar);
  }

  // ------------------------------------------------------------ shell
  function go(view) { closeDeal(); S.view = view; location.hash = view; render(); }
  function render() {
    Array.prototype.forEach.call(document.querySelectorAll('#nav button'), function (b) { b.classList.toggle('on', b.dataset.view === S.view); });
    var v = clear($('view'));
    if (!S.status || (S.status.analysing && !S.status.ready)) { add(v, h('div', { class: 'skeleton' }), h('div', { class: 'skeleton' })); return; }
    if (S.view === 'forecast') viewForecast(v); else if (S.view === 'deals') viewDeals(v); else if (S.view === 'stalled') viewStalled(v); else viewImport(v);
  }
  function renderStatus() {
    var st = S.status, m = clear($('mode'));
    m.className = 'mode ' + st.ai;
    add(m, h('b', {}, h('i'), st.ai === 'live' ? 'Claude: live' : st.ai === 'saved' ? 'Claude: saved example' : 'Claude: off'), (st.demo ? 'Demo · ' : '') + 'as of ' + st.as_of);
    $('period').textContent = st.period + ' forecast';
  }

  // ------------------------------------------------------------ forecast
  function viewForecast(v) {
    var sm = S.summary;
    if (!sm) { add(v, h('div', { class: 'skeleton' })); api('summary').then(function (j) { S.summary = j; render(); }); return; }
    if (!S.status.has_data) { add(v, h('div', { class: 'empty' }, h('h2', { text: 'No deals yet' }), h('p', { text: 'Connect HubSpot or Salesforce (read-only), or import a deals CSV.' }), h('button', { class: 'btn primary', text: 'Import & connect', onclick: function () { go('import'); } }))); return; }
    var f = sm.forecast, tgt = sm.target;
    add(v, h('div', { class: 'hero' },
      big('', 'Target', tgt ? full(tgt) : 'not set', sm.period),
      big('', 'Won so far', full(f.won), f.won_count + ' deal(s) closed won'),
      big('claim', 'Rep call (commit)', full(f.commit_call), 'best case ' + full(f.best_case_call)),
      big('truth', 'Evidence says (P50)', full(f.p50), 'likely range ' + money(f.p10) + ' – ' + money(f.p90)),
      big('gap', 'Gap to call', (f.p50 - f.commit_call >= 0 ? '+' : '−') + full(Math.abs(f.p50 - f.commit_call)), tgt ? (f.p50 >= tgt ? 'P50 clears the target' : full(tgt - f.p50) + ' short of target at P50') : '')));
    add(v, rangeCard(f, tgt));
    var left = h('div', { class: 'stack' }), right = h('div', { class: 'stack' });
    add(left, trendCard(sm), catsCard(f), ownersCard(sm));
    add(right, notesCard(sm), changesCard(sm), gapsCard(sm));
    add(v, h('div', { class: 'grid2' }, left, right));
  }
  function big(cls, l, val, sub) { return h('div', { class: 'big ' + cls }, h('div', { class: 'l', text: l }), h('div', { class: 'v', text: val }), h('div', { class: 's', text: sub })); }
  function rangeCard(f, tgt) {
    var max = Math.max(f.p90, f.best_case_call, tgt || 0) * 1.08, X = function (x) { return (100 * x / max) + '%'; };
    var track = h('div', { class: 'track' }, h('div', { class: 'rail' }));
    var band = h('div', { class: 'band' }); band.style.left = X(f.p10); band.style.width = 'calc(' + X(f.p90 - f.p10) + ')'; add(track, band);
    [[f.won, 'Won', 'var(--good)'], [f.p50, 'P50', 'var(--truth)'], [f.commit_call, 'Commit call', 'var(--accent)'], [tgt, 'Target', 'var(--text2)']].forEach(function (m, i) {
      if (!m[0]) return;
      var mk = h('div', { class: 'mk' }, h('span', { text: money(m[0]) }), h('em', { text: m[1] })); mk.style.left = X(m[0]); mk.style.background = m[2];
      mk.firstChild.style.color = m[2]; if (i % 2) mk.firstChild.style.top = '-2px';
      add(track, mk);
    });
    return h('div', { class: 'card range' }, h('h3', {}, 'Where the quarter lands', h('span', { class: 'r', text: 'shaded = P10 to P90 from 4,000 simulated outcomes' })), track);
  }
  function trendCard(sm) {
    var t = sm.trend, W = 760, H = 230, L = 52, B = 24, T = 12;
    var max = Math.max.apply(null, t.map(function (x) { return Math.max(x.p90, x.commit); }).concat([sm.target || 0])) * 1.08;
    var X = function (i) { return L + i * (W - L - 12) / (t.length - 1); }, Y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart' });
    [0.25, 0.5, 0.75, 1].forEach(function (g) { svg.appendChild(s('line', { x1: L, x2: W, y1: Y(max * g), y2: Y(max * g), class: 'g' })); svg.appendChild(s('text', { x: 2, y: Y(max * g) + 3, class: 'lbl' }, money(max * g))); });
    var top = t.map(function (x, i) { return X(i) + ' ' + Y(x.p90); }), bot = t.map(function (x, i) { return X(i) + ' ' + Y(x.p10); }).reverse();
    svg.appendChild(s('path', { d: 'M' + top.join('L') + 'L' + bot.join('L') + 'Z', class: 'band' }));
    if (sm.target) svg.appendChild(s('line', { x1: L, x2: W, y1: Y(sm.target), y2: Y(sm.target), class: 'tgt' }));
    svg.appendChild(s('path', { d: 'M' + t.map(function (x, i) { return X(i) + ' ' + Y(x.p50); }).join('L'), class: 'p50' }));
    svg.appendChild(s('path', { d: 'M' + t.map(function (x, i) { return X(i) + ' ' + Y(x.commit); }).join('L'), class: 'commit' }));
    t.forEach(function (x, i) {
      svg.appendChild(s('circle', { cx: X(i), cy: Y(x.p50), r: 3.5, fill: 'var(--truth)' }, s('title', {}, x.label + ': P50 ' + full(x.p50) + ', commit ' + full(x.commit))));
      svg.appendChild(s('text', { x: X(i) - 16, y: H - 6, class: 'lbl' }, x.label));
    });
    return h('div', { class: 'card' }, h('h3', {}, 'Forecast trend, 8 weeks', h('span', { class: 'r' },
      h('span', { class: 'legend' }, lg('var(--accent)', 'Rep commit call'), lg('var(--truth)', 'Evidence P50 (band P10–P90)'), sm.target ? lg('var(--text2)', 'Target') : null))), svg);
  }
  function lg(c, t) { var i = h('i'); i.style.background = c; return h('span', {}, i, t); }
  function catsCard(f) {
    var c = h('div', { class: 'card' }, h('h3', {}, 'By forecast call', h('span', { class: 'r' }, h('span', { class: 'legend' }, lg('var(--accent)', 'Claimed (amount × CRM %)'), lg('var(--truth)', 'Evidence (amount × real %)')))));
    var max = Math.max.apply(null, Object.keys(f.categories).map(function (k) { return f.categories[k].amount; }).concat([1]));
    var list = h('div', { class: 'cats' });
    Object.keys(f.categories).forEach(function (k) {
      var x = f.categories[k], b1 = h('div', { class: 'b c' }), b2 = h('div', { class: 'b t' });
      b1.style.width = (100 * x.claimed / max) + '%'; b2.style.width = (100 * x.truth / max) + '%';
      add(list, h('div', { class: 'cat' }, h('div', {}, catTag(k, x.label), h('div', { class: 'sub', text: x.count + ' deal(s) · ' + money(x.amount) })),
        h('div', { class: 'bars' }, b1, b2), h('div', { class: 'v' }, h('div', { text: full(x.claimed) }), h('div', { text: full(x.truth) }))));
    });
    add(c, list); return c;
  }
  function ownersCard(sm) {
    var t = h('table', { class: 't' }, h('thead', {}, h('tr', {}, h('th', { text: 'Owner' }), h('th', { class: 'r', text: 'Won' }), h('th', { class: 'r', text: 'Their call' }), h('th', { class: 'r', text: 'Evidence' }), h('th', { class: 'r', text: 'Gap' }))));
    var tb = h('tbody');
    sm.owners.forEach(function (o) {
      var gap = o.truth - o.call;
      add(tb, h('tr', { class: 'click', onclick: function () { S.owner = o.owner; go('deals'); } }, h('td', { class: 'dn', text: o.owner }), h('td', { class: 'r num', text: full(o.won) }),
        h('td', { class: 'r num', text: full(o.call) }), h('td', { class: 'r num', text: full(o.truth) }), h('td', { class: 'r num', text: (gap >= 0 ? '+' : '−') + full(Math.abs(gap)) })));
    });
    add(t, tb);
    return h('div', { class: 'card' }, h('h3', {}, 'By owner', h('span', { class: 'r', text: 'call = won + commit' })), t);
  }
  function notesCard(sm) {
    var n = sm.call_notes || {};
    var c = h('div', { class: 'card' }, h('h3', {}, 'Forecast call notes', h('span', { class: 'by' + (sm.notes_by_claude ? '' : ' rule'), text: sm.notes_by_claude ? 'Claude · checked' : 'Rule-based' })),
      h('p', { class: 'notes-h', text: n.headline || '' }));
    (n.points || []).forEach(function (p) { add(c, h('div', { class: 'point', text: p.text, onclick: function () { openDeal(p.deal_id); } })); });
    return c;
  }
  function changesCard(sm) {
    var c = h('div', { class: 'card' }, h('h3', {}, 'What changed this week', h('span', { class: 'r', text: sm.changes.length + ' change(s)' })));
    if (!sm.changes.length) add(c, h('div', { class: 'muted', text: 'Nothing moved in the last 7 days.' }));
    sm.changes.forEach(function (x) {
      add(c, h('div', { class: 'change', onclick: function () { openDeal(x.deal); } }, h('span', { class: 'k k-' + x.kind, text: x.kind }),
        h('div', {}, h('div', { class: 'dn', text: x.name }), h('div', { class: 'sub', text: x.text + ' · ' + day(x.when) + ' · ' + money(x.amount) }))));
    });
    return c;
  }
  function gapsCard(sm) {
    var c = h('div', { class: 'card' }, h('h3', {}, 'Biggest claimed-vs-evidence gaps'));
    sm.biggest_gaps.forEach(function (r) {
      add(c, h('div', { class: 'change', onclick: function () { openDeal(r.id); } }, catTag(r.category, r.category_label),
        h('div', { style: null }, h('div', { class: 'dn', text: r.name }), h('div', { class: 'sub', text: money(r.amount) + ' · ' + r.owner }), prob(r.claimed, r.real))));
    });
    return c;
  }

  // ------------------------------------------------------------ deals
  function viewDeals(v) {
    if (!S.deals) { add(v, h('div', { class: 'skeleton' })); api('deals').then(function (j) { S.deals = j.deals; render(); }); return; }
    var card = h('div', { class: 'card' }), tb = h('div', { class: 'toolbar' });
    [['all', 'All calls'], ['commit', 'Commit'], ['best_case', 'Best case'], ['pipeline', 'Pipeline']].forEach(function (c) {
      add(tb, h('button', { class: 'chip' + (S.cat === c[0] ? ' on' : ''), text: c[1], onclick: function () { S.cat = c[0]; render(); } }));
    });
    add(tb, h('button', { class: 'chip' + (S.period ? ' on' : ''), text: 'Closing this period', onclick: function () { S.period = !S.period; render(); } }));
    var owners = {}; S.deals.forEach(function (d) { owners[d.owner] = 1; });
    var sel = h('select', { class: 'sel', 'aria-label': 'Owner', onchange: function (e) { S.owner = e.target.value; render(); } }, h('option', { value: '', text: 'All owners' }));
    Object.keys(owners).sort().forEach(function (o) { var op = h('option', { value: o, text: o }); if (o === S.owner) op.selected = true; add(sel, op); });
    add(tb, sel);
    var q = h('input', { class: 'search', type: 'search', placeholder: 'Filter deals', value: S.q, 'aria-label': 'Filter deals' });
    q.addEventListener('input', function () { S.q = q.value; draw(); });
    add(tb, q); add(card, tb);
    var table = h('table', { class: 't' }, h('thead', {}, h('tr', {}, ['Deal', 'Call', 'Stage', 'Amount', 'Close', 'Claimed → real', 'Last buyer reply', 'Warning signs'].map(function (x, i) { return h('th', { class: i === 3 ? 'r' : '', text: x }); }))));
    var body = h('tbody'); add(table, body); add(card, table); add(v, card);
    function draw() {
      clear(body);
      var rows = S.deals.filter(function (d) {
        return (S.cat === 'all' || d.category === S.cat) && (!S.owner || d.owner === S.owner) && (!S.period || d.in_period) &&
          (!S.q || (d.name + ' ' + d.owner).toLowerCase().indexOf(S.q.toLowerCase()) >= 0);
      });
      rows.forEach(function (d) {
        add(body, h('tr', { class: 'click', tabindex: 0, onclick: function () { openDeal(d.id); }, onkeydown: function (e) { if (e.key === 'Enter') openDeal(d.id); } },
          h('td', {}, h('div', { class: 'dn', text: d.name }), h('div', { class: 'co', text: d.owner + ' · ' + d.id })),
          h('td', {}, catTag(d.category, d.category_label)), h('td', { text: d.stage }), h('td', { class: 'r num', text: full(d.amount) }),
          h('td', { class: 'num' }, day(d.close_date), d.slips ? h('span', { class: 'slip', title: 'Close date moved later', text: '↻' + d.slips }) : null),
          h('td', {}, prob(d.claimed, d.real)),
          h('td', { class: 'num', text: d.days_quiet === null ? 'never' : d.days_quiet + 'd ago' }),
          h('td', {}, d.signals.slice(0, 3).map(function (x) { return h('span', { class: 'sig' + (x.key === 'people' || x.key === 'next_step' ? ' w' : ''), title: x.detail, text: x.label }); }))));
      });
      if (!rows.length) add(body, h('tr', {}, h('td', { colspan: 8, class: 'muted', text: 'No deals match.' })));
    }
    draw();
  }

  // ------------------------------------------------------------ stalled
  function viewStalled(v) {
    if (!S.stalled) { add(v, h('div', { class: 'skeleton' })); api('stalled').then(function (j) { S.stalled = j.deals; render(); }); return; }
    if (!S.stalled.length) { add(v, h('div', { class: 'empty' }, h('h2', { text: 'Nothing has stalled' }), h('p', { text: 'Every open deal has heard from the buyer recently.' }))); return; }
    var g = h('div', { class: 'stall-grid' });
    S.stalled.forEach(function (d) {
      var r = d.revive || {};
      add(g, h('div', { class: 'card stall' },
        h('div', { class: 'top' }, h('div', {}, h('div', { class: 'dn', text: d.name }), h('div', { class: 'sub', text: d.owner + ' · ' + full(d.amount) + ' · ' + d.stage })),
          h('div', { class: 'q', title: 'days since the buyer last replied', text: d.days_quiet === null ? '–' : d.days_quiet + 'd' })),
        prob(d.claimed, d.real), h('p', { class: 'sub', text: d.next_action }),
        r.body ? h('div', {}, h('div', { class: 'sub', text: 'To ' + r.to + ' · ' + r.subject }), h('div', { class: 'draft', text: r.body }),
          h('div', { class: 'toolbar' }, h('button', { class: 'btn small', text: 'Copy draft', onclick: function () { copy('Subject: ' + r.subject + '\n\n' + r.body); } }),
            h('button', { class: 'btn small', text: 'Open deal', onclick: function () { openDeal(d.id); } }), h('span', { class: 'sub', text: 'Never sent automatically.' })))
          : h('div', { class: 'sub', text: 'No buyer email on record for a draft.' })));
    });
    add(v, g);
  }
  function copy(t) { if (navigator.clipboard) navigator.clipboard.writeText(t).then(function () { toast('Copied'); }); }

  // ------------------------------------------------------------ drawer
  var dealRequest = 0;
  function openDeal(id) {
    var request = ++dealRequest;
    api('deal/' + encodeURIComponent(id)).then(function (d) { if (request !== dealRequest) return; S.deal = d; drawDeal(); }).catch(function (e) { toast(e.message); });
  }
  function closeDeal() { dealRequest++; $('drawer').hidden = true; $('scrim').hidden = true; S.deal = null; }
  function drawDeal() {
    var d = S.deal, r = d.row, el = clear($('drawer'));
    el.hidden = false; $('scrim').hidden = false;
    add(el, h('div', { class: 'dh' }, h('div', {}, catTag(r.category, r.category_label), ' ', h('span', { class: 'sub', text: r.id + ' · ' + d.source }),
      h('h2', { text: r.name }), h('div', { class: 'sub', text: r.owner + ' · ' + r.stage + ' · close ' + day(r.close_date) })), h('button', { class: 'close', text: 'Close', onclick: closeDeal })));
    add(el, h('div', { class: 'dstats' }, stat(full(r.amount), 'amount'), stat(pct(r.claimed), 'claimed (CRM)'), stat(pct(r.real), 'evidence-based'),
      stat(full(r.amount * r.real), 'expected value')));
    var wf = h('div', { class: 'wf' }, h('div', { class: 'row' }, h('b', { text: 'Stage win rate' }), h('span', { class: 'm eq', text: pct(d.base) }), h('span', { class: 'd', text: 'How often your past deals that reached ' + r.stage + ' were won.' })));
    d.factors.forEach(function (f) {
      add(wf, h('div', { class: 'row' }, h('b', { text: f.label }), h('span', { class: 'm ' + (f.mult < 1 ? 'dn' : f.mult > 1 ? 'up' : 'eq'), text: '×' + f.mult }), h('span', { class: 'd', text: f.detail })));
    });
    add(wf, h('div', { class: 'row' }, h('b', { text: '= Real probability' }), h('span', { class: 'm', text: pct(r.real) }), h('span', { class: 'd', text: 'capped at 95%' })));
    add(el, h('div', { class: 'sect' }, h('h4', { text: 'Why the probability is what it is' }), wf));
    if (d.close_path.length > 1) add(el, h('div', { class: 'sect' }, h('h4', { text: 'Close date history' }), h('div', { class: 'path' },
      d.close_path.map(function (c, i) { return [i ? '→ ' : '', h('span', { class: i === d.close_path.length - 1 ? 'last' : '', text: day(c) })]; }))));
    var read = h('div', { class: 'sect' }, h('h4', {}, 'Deal read ', h('span', { class: 'by' + (d.by_claude ? '' : ' rule'), text: d.by_claude ? 'Claude · checked' : 'Rule-based' })), h('p', { text: d.read }));
    d.risks.forEach(function (x) { add(read, h('div', { class: 'risk' }, h('b', { text: x.text }), h('q', { text: x.quote }), h('span', { class: 'sub', text: x.who + ' · ' + x.when + ' · ' + x.activity_id }))); });
    if (d.next_action) add(read, h('p', {}, h('b', { text: 'Next action: ' }), d.next_action));
    add(el, read);
    if (d.revive && d.revive.body) add(el, h('div', { class: 'sect' }, h('h4', { text: 'Revive email (draft, never sent)' }), h('div', { class: 'sub', text: 'To ' + d.revive.to + ' · ' + d.revive.subject }),
      h('div', { class: 'draft', text: d.revive.body }), h('div', { class: 'toolbar' }, h('button', { class: 'btn small', text: 'Copy draft', onclick: function () { copy('Subject: ' + d.revive.subject + '\n\n' + d.revive.body); } }))));
    var flagged = {}; d.flagged.forEach(function (x) { flagged[x] = 1; });
    var acts = h('div', { class: 'sect' }, h('h4', { text: 'Activity (' + d.activity.length + ')' }));
    d.activity.forEach(function (a) {
      add(acts, h('div', { class: 'act ' + a.side }, h('div', { class: 'h' }, h('b', { text: a.who }), ' · ' + (a.side === 'buyer' ? 'buyer' : 'us') + ' · ' + a.kind + ' · ' + day(a.when) + ' · ' + a.id,
        flagged[a.id] ? h('span', { class: 'inj', text: 'AI instruction ignored' }) : null), h('div', { class: 'x', text: a.text })));
    });
    add(el, acts);
    el.focus && el.scrollTo(0, 0);
  }
  function stat(v, l) { return h('div', {}, h('b', { text: v }), h('span', { text: l })); }

  // ------------------------------------------------------------ import
  function viewImport(v) {
    var st = S.status;
    var imp = h('div', { class: 'card' }, h('h3', { text: 'Import deals (CSV)' }), h('p', { class: 'sub', text: 'deals.csv is required; activities.csv (emails and meetings with the buyer) makes the silence signal much better. Saved to my_data/ on this computer.' }));
    var input = h('input', { type: 'file', multiple: true, accept: '.csv', hidden: true });
    var drop = h('div', { class: 'drop', tabindex: 0 }, h('b', { text: 'Drop deals.csv / activities.csv here' }), h('div', { class: 'sub', text: 'or click to choose' }));
    drop.addEventListener('click', function () { input.click(); });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', function () { drop.classList.remove('over'); });
    drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); });
    input.addEventListener('change', function () { upload(input.files); });
    var files = h('div', { class: 'files' }, h('span', { class: 'sub', text: 'Templates: ' }));
    st.templates.forEach(function (t) { add(files, h('a', { href: '/templates/' + t, download: t, text: t })); });
    add(imp, drop, input, files);
    var conn = h('div', { class: 'card' }, h('h3', { text: 'CRM connections (read-only)' }));
    st.connections.forEach(function (c) { add(conn, h('div', { class: 'conn' }, h('div', {}, h('b', { text: c.name }), h('div', { class: 'sub', text: c.detail })), h('span', { class: 'st' + (c.connected ? ' on' : ''), text: c.connected ? 'Connected' : 'Not connected' }))); });
    var tok = h('input', { type: 'password', placeholder: 'HubSpot private app token (pat-...)', autocomplete: 'off', 'aria-label': 'HubSpot token' });
    add(conn, h('div', { class: 'field' }, tok, h('button', { class: 'btn', text: 'Connect HubSpot', onclick: function () { api('connect/hubspot', { token: tok.value }).then(function (j) { toast(j.detail); tok.value = ''; reload(); }); } })));
    var cid = h('input', { placeholder: 'Salesforce connected app Consumer Key', autocomplete: 'off', 'aria-label': 'Salesforce consumer key' });
    var login = h('input', { placeholder: 'https://login.salesforce.com', autocomplete: 'off', 'aria-label': 'Salesforce login URL' });
    add(conn, h('div', { class: 'field' }, cid, login), h('div', { class: 'field' }, h('button', { class: 'btn', text: 'Sign in to Salesforce', onclick: function () {
      api('connect/salesforce', { client_id: cid.value, login_url: login.value }).then(function (j) { toast(j.detail); });
    } }), h('button', { class: 'btn', text: 'Disconnect HubSpot', onclick: function () { api('disconnect/hubspot', {}).then(function (j) { toast(j.detail); reload(); }); } }),
      h('button', { class: 'btn', text: 'Disconnect Salesforce', onclick: function () { api('disconnect/salesforce', {}).then(function (j) { toast(j.detail); reload(); }); } })));
    if (st.sf_status) add(conn, h('p', { class: 'sub', text: st.sf_status }));
    add(conn, h('p', { class: 'sub', text: 'HubSpot: a private app with read scopes for deals, companies, contacts, owners, emails and meetings. Salesforce: a connected app with callback http://localhost:8768/callback; sign-in uses PKCE and only SELECT queries are run. Tokens stay on this computer (mode 600) and are never shown again.' }));
    var notes = h('div', { class: 'card' }, h('h3', { text: 'Run notes' }));
    (st.notes.length ? st.notes : ['No problems with the data.']).forEach(function (n) { add(notes, h('p', { class: 'sub', text: n })); });
    add(notes, h('p', { class: 'sub', text: st.ai_note }));
    if (st.usage) add(notes, h('p', { class: 'sub', text: 'Claude usage: ' + st.usage.calls + ' call(s), $' + st.usage.cost_usd + '.' }));
    add(v, h('div', { class: 'grid2' }, h('div', { class: 'stack' }, imp, notes), conn));
  }
  function upload(list) {
    var arr = Array.prototype.slice.call(list || []), out = {}, n = 0;
    arr.forEach(function (f) {
      var r = new FileReader();
      r.onload = function () { out[f.name.toLowerCase()] = String(r.result); if (++n === arr.length) api('import', { files: out }).then(function (j) { toast(j.detail); if (j.ok) setTimeout(reload, 1200); }); };
      r.readAsText(f);
    });
  }

  // ------------------------------------------------------------ ask
  function ask(q) {
    var p = clear($('ask-panel')); p.hidden = false;
    var box = h('div', { class: 'in' }, h('div', { class: 'sub', text: 'Asking: ' + q }));
    add(p, box);
    api('ask', { question: q }).then(function (r) {
      clear(box);
      add(box, h('div', { class: 'toolbar' }, h('span', { class: 'sub', text: q + ' · ' + (r.mode === 'claude' ? (r.saved ? 'Claude (saved example)' : 'Claude') : 'search') }),
        h('button', { class: 'btn small', text: 'Close', onclick: function () { p.hidden = true; } })), h('div', { class: 'a', text: r.answer }));
      (r.deals || []).forEach(function (d) { add(box, h('div', { class: 'change', onclick: function () { openDeal(d.id); } }, catTag(d.category, d.category_label), h('div', {}, h('div', { class: 'dn', text: d.name }), prob(d.claimed, d.real)))); });
    }).catch(function (e) { clear(box); add(box, e.message); });
  }

  // ------------------------------------------------------------ boot
  function reload() {
    S.summary = S.deals = S.stalled = null;
    api('status').then(function (st) {
      S.status = st; renderStatus();
      if (st.analysing) { render(); setTimeout(reload, 1500); return; }
      if (!st.has_data && S.view === 'forecast') S.view = 'import';
      api('stalled').then(function (j) { S.stalled = j.deals; $('nb-stalled').textContent = j.deals.length || ''; });
      render();
    });
  }
  function init() {
    var m = location.hash.match(/t=([A-Za-z0-9_\-]+)/);
    try { if (m) sessionStorage.setItem(TOKEN_KEY, m[1]); S.token = m ? m[1] : (sessionStorage.getItem(TOKEN_KEY) || ''); } catch (e) { S.token = m ? m[1] : ''; }
    var rest = location.hash.replace(/^#/, '').replace(/[?&]?t=[A-Za-z0-9_\-]+/, '').split('?')[0];
    var parts = rest.split('/');
    if (['forecast', 'deals', 'stalled', 'import'].indexOf(parts[0]) >= 0) S.view = parts[0];
    if (m) history.replaceState(null, '', location.pathname + '#' + (rest || 'forecast'));
    Array.prototype.forEach.call(document.querySelectorAll('#nav button'), function (b) { b.addEventListener('click', function () { go(b.dataset.view); }); });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); var q = $('ask-input').value.trim(); if (q) ask(q); });
    $('scrim').addEventListener('click', closeDeal);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeDeal(); $('ask-panel').hidden = true; }
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT') { e.preventDefault(); $('ask-input').focus(); }
    });
    if (!S.token) { add(clear($('view')), h('div', { class: 'empty' }, h('h2', { text: 'Open the link from the terminal' }), h('p', { text: 'It contains this session\'s private key.' }))); return; }
    render(); reload();
    if (parts[0] === 'deal' && parts[1]) openDeal(decodeURIComponent(parts[1]));
  }
  init();
})();
