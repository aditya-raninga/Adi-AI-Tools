/* Account Health web UI. Vanilla JS, no dependencies.
 * Safety: every string from the API goes in through textContent (h()); innerHTML is never used.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab only,
 * and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'account-health.session';
  var S = { token: '', view: 'portfolio', status: null, portfolio: null, account: null, accountId: null, tab: 'overview',
    filter: 'all', csm: '', q: '', sort: 'priority', alerts: null, plays: null, feedFilter: 'all', highlight: null };
  var COLORS = { Healthy: 'var(--good)', Watch: 'var(--warn)', 'At risk': 'var(--bad)', Unknown: 'var(--muted)' };
  var ROLE_COLORS = { sponsor: '#f6c453', champion: '#b197fc', user: '#5ec8ff', finance: '#3ddc97', blocker: '#ff6b7d', unknown: '#8e87a3' };
  var PART_SHORT = { engagement: 'Eng', sentiment: 'Sent', support: 'Sup', financial: 'Fin', relationship: 'Rel' };
  var SVGNS = 'http://www.w3.org/2000/svg';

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
    if (arguments.length > 2) { for (var i = 1; i < arguments.length; i++) add(el, arguments[i]); return; }
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    if (typeof c === 'string' || typeof c === 'number') { el.appendChild(document.createTextNode(String(c))); return; }
    el.appendChild(c);
  }
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(typeof arguments[i] === 'string' ? document.createTextNode(arguments[i]) : arguments[i]);
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function money(v) { v = v || 0; return v >= 1e6 ? '$' + (v / 1e6).toFixed(1) + 'M' : v >= 1000 ? '$' + Math.round(v / 1000) + 'k' : '$' + Math.round(v); }
  function fmt(v) { return v === null || v === undefined ? '–' : String(Math.round(v)); }
  function day(iso) { if (!iso) return ''; var d = new Date(iso); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }); }
  function stCls(st) { return 'st-' + String(st || 'Unknown').replace(' ', '-'); }
  function healthColor(v) { return v === null || v === undefined ? 'var(--muted)' : v >= 70 ? 'var(--good)' : v >= 50 ? 'var(--warn)' : 'var(--bad)'; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }

  function api(path, body) {
    var opt = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    return fetch('/api/' + path, opt).then(function (r) {
      return r.json().then(function (j) { if (!r.ok && j && j.error) throw new Error(j.error); return j; });
    });
  }

  // ------------------------------------------------------------ charts
  function spark(values, w, hgt, color) {
    var pts = values.map(function (v, i) { return v === null ? null : [i * (w - 4) / Math.max(1, values.length - 1) + 2, hgt - 3 - (v / 100) * (hgt - 6)]; });
    var svg = s('svg', { viewBox: '0 0 ' + w + ' ' + hgt, class: 'spark', preserveAspectRatio: 'none' });
    var d = '', started = false;
    pts.forEach(function (p) { if (!p) return; d += (started ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); started = true; });
    if (d) svg.appendChild(s('path', { d: d, fill: 'none', stroke: color || 'var(--accent)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    var last = pts.filter(Boolean).pop();
    if (last) svg.appendChild(s('circle', { cx: last[0], cy: last[1], r: 2.8, fill: color || 'var(--accent)' }));
    return svg;
  }
  function lineChart(values, labels) {
    var W = 330, H = 170, L = 26, B = 22, T = 10;
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'chart' });
    [40, 60, 80, 100].forEach(function (g) {
      var y = T + (H - T - B) * (1 - g / 100);
      svg.appendChild(s('line', { x1: L, x2: W, y1: y, y2: y, class: 'grid-l' }));
      svg.appendChild(s('text', { x: 2, y: y + 3, class: 'lbl' }, String(g)));
    });
    var pts = values.map(function (v, i) { return [L + i * (W - L - 8) / Math.max(1, values.length - 1), T + (H - T - B) * (1 - (v || 0) / 100)]; });
    var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + p[0] + ' ' + p[1]; }).join('');
    svg.appendChild(s('path', { d: d + 'L' + pts[pts.length - 1][0] + ' ' + (H - B) + 'L' + L + ' ' + (H - B) + 'Z', class: 'ar' }));
    svg.appendChild(s('path', { d: d, class: 'ln' }));
    pts.forEach(function (p, i) {
      svg.appendChild(s('circle', { cx: p[0], cy: p[1], r: 3.5, class: 'pt' }, s('title', {}, labels[i] + ': ' + fmt(values[i]))));
      if (i % 2 === values.length % 2 || i === values.length - 1) svg.appendChild(s('text', { x: p[0] - 14, y: H - 5, class: 'lbl' }, labels[i]));
    });
    return svg;
  }
  function ring(score, baseline, status) {
    var r = 46, c = 2 * Math.PI * r, v = score || 0;
    var svg = s('svg', { viewBox: '0 0 112 112', class: 'ring' });
    svg.appendChild(s('circle', { cx: 56, cy: 56, r: r, class: 'bgc' }));
    var fg = s('circle', { cx: 56, cy: 56, r: r, class: 'fg', stroke: COLORS[status] || 'var(--accent)', 'stroke-dasharray': c, 'stroke-dashoffset': c });
    svg.appendChild(fg);
    requestAnimationFrame(function () { requestAnimationFrame(function () { fg.setAttribute('stroke-dashoffset', c * (1 - v / 100)); }); });
    if (baseline !== null && baseline !== undefined) {
      var a = (baseline / 100) * 2 * Math.PI - Math.PI / 2;
      svg.appendChild(s('line', { x1: 56 + 38 * Math.cos(a), y1: 56 + 38 * Math.sin(a), x2: 56 + 54 * Math.cos(a), y2: 56 + 54 * Math.sin(a), class: 'base' },
        s('title', {}, 'Own baseline: ' + fmt(baseline))));
    }
    svg.appendChild(s('text', { x: 56, y: 60 }, fmt(score)));
    svg.appendChild(s('text', { x: 56, y: 76, class: 'sub' }, 'of 100'));
    return svg;
  }
  function delta(ch) {
    if (ch === null || ch === undefined) return h('span', { class: 'delta flat', text: 'new' });
    var r = Math.round(ch), cls = r <= -3 ? 'dn' : r >= 3 ? 'up' : 'flat';
    return h('span', { class: 'delta ' + cls, title: 'Change against this account\'s own 4-week baseline', text: (r > 0 ? '▲ +' : r < 0 ? '▼ ' : '● ') + r });
  }

  // ------------------------------------------------------------ shell
  function setNav() {
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (b) {
      b.classList.toggle('on', b.dataset.view === S.view || (S.view === 'account' && b.dataset.view === 'portfolio'));
    });
  }
  function crumbs() {
    var c = clear($('crumbs'));
    var names = { portfolio: 'Portfolio', alerts: 'Churn alerts', plays: 'Save plays', import: 'Import & connect' };
    if (S.view === 'account' && S.account) {
      add(c, h('button', { text: 'Portfolio', onclick: function () { go('portfolio'); } }));
      add(c, h('span', { class: 'muted', text: '/' }));
      add(c, h('span', { text: S.account.row.name }));
    } else add(c, names[S.view] || '');
  }
  function renderStatus() {
    var st = S.status; if (!st) return;
    var chip = clear($('ai-chip'));
    chip.className = 'ai-chip ' + st.ai;
    add(chip, h('b', {}, h('span', { class: 'dot' }), st.ai === 'live' ? 'Claude: live' : st.ai === 'saved' ? 'Claude: saved example' : 'Claude: off'));
    add(chip, h('span', { text: st.ai === 'live' ? 'Scores by code, writing by Claude.' : st.ai === 'saved' ? 'Demo answers, same checks as live.' : 'Rule-based summaries.' }));
    $('asof').textContent = (st.demo ? 'Demo data · ' : '') + 'As of ' + st.as_of;
  }
  function go(view, id, tab) {
    S.view = view;
    if (view === 'account') { S.accountId = id; S.tab = tab || 'overview'; }
    location.hash = view === 'account' ? 'account/' + id + (tab ? '/' + tab : '') : view;
    render();
  }
  function render() {
    setNav(); crumbs();
    var v = clear($('view'));
    if (!S.status) { add(v, h('div', { class: 'skeleton' }), h('div', { class: 'skeleton' })); return; }
    if (S.status.analysing && !S.status.ready) { add(v, h('div', { class: 'empty' }, h('h2', { text: 'Scoring your accounts…' }), h('p', { text: 'This takes a few seconds; Claude reads each account when a key is set.' }))); return; }
    if (S.view === 'portfolio') return viewPortfolio(v);
    if (S.view === 'account') return viewAccount(v);
    if (S.view === 'alerts') return viewAlerts(v);
    if (S.view === 'plays') return viewPlays(v);
    if (S.view === 'import') return viewImport(v);
  }

  // ------------------------------------------------------------ portfolio
  function viewPortfolio(v) {
    var p = S.portfolio;
    if (!p) { add(v, h('div', { class: 'skeleton' })); loadPortfolio(); return; }
    if (!p.rows.length) {
      add(v, h('div', { class: 'empty' }, h('h2', { text: 'No accounts yet' }), h('p', { text: 'Import your accounts (CSV or JSON) or connect Slack to see their health.' }),
        h('button', { class: 'btn primary', text: 'Import accounts', onclick: function () { go('import'); } })));
      return;
    }
    var k = p.kpis;
    add(v, h('div', { class: 'kpis' },
      kpi('Accounts', k.accounts, k.healthy + ' healthy · ' + k.watch + ' watch', ''),
      kpi('Annual revenue', money(k.arr), 'across the portfolio', ''),
      kpi('Revenue at risk', money(k.arr_at_risk), k.at_risk + ' account(s) at risk', k.arr_at_risk ? 'bad' : 'good'),
      kpi('On watch', money(k.arr_watch), k.watch + ' account(s)', k.arr_watch ? 'warn' : ''),
      kpi('Average health', fmt(k.avg_health), 'revenue-weighted trend below', k.avg_health >= 70 ? 'good' : 'warn'),
      kpi('Renewals ≤ 90 days', k.renewals_90, money(k.renewal_arr_90) + ' up for renewal', k.renewals_90 ? 'warn' : '')));
    add(v, h('div', { class: 'digest', text: p.digest }));
    var left = h('div', { class: 'card' });
    var counts = { all: p.rows.length };
    p.rows.forEach(function (r) { counts[r.status] = (counts[r.status] || 0) + 1; });
    var tb = h('div', { class: 'toolbar' });
    ['all', 'At risk', 'Watch', 'Healthy'].forEach(function (f) {
      add(tb, h('button', { class: 'chip' + (S.filter === f ? ' on' : ''), onclick: function () { S.filter = f; render(); } }, f === 'all' ? 'All' : f, h('span', { class: 'c', text: counts[f] || 0 })));
    });
    var sel = h('select', { class: 'sel', 'aria-label': 'Filter by CSM', onchange: function (e) { S.csm = e.target.value; render(); } }, h('option', { value: '', text: 'All owners' }));
    p.csms.forEach(function (c) { var o = h('option', { value: c, text: c }); if (S.csm === c) o.selected = true; add(sel, o); });
    add(tb, sel);
    var search = h('input', { class: 'search', type: 'search', placeholder: 'Filter accounts', value: S.q, 'aria-label': 'Filter accounts' });
    search.addEventListener('input', function (e) { S.q = e.target.value; drawRows(); });
    add(tb, search);
    add(left, tb);
    var table = h('table', { class: 'accts' });
    var cols = [['name', 'Account'], ['score', 'Health'], ['trend', '8 weeks'], ['parts', 'Parts'], ['arr', 'ARR'], ['renewal', 'Renewal'], ['alerts', 'Alerts']];
    var thead = h('tr');
    cols.forEach(function (c) { add(thead, h('th', { text: c[1] + (S.sort === c[0] ? ' ↓' : ''), onclick: function () { S.sort = c[0]; drawRows(); } })); });
    add(table, h('thead', {}, thead));
    var tbody = h('tbody');
    add(table, tbody);
    add(left, table);
    function drawRows() {
      clear(tbody);
      var rows = p.rows.filter(function (r) {
        return (S.filter === 'all' || r.status === S.filter) && (!S.csm || r.csm === S.csm) && (!S.q || r.name.toLowerCase().indexOf(S.q.toLowerCase()) >= 0);
      });
      var key = S.sort;
      rows.sort(function (a, b) {
        if (key === 'name') return a.name.localeCompare(b.name);
        if (key === 'score' || key === 'trend' || key === 'parts') return (a.score || 0) - (b.score || 0);
        if (key === 'arr') return b.arr - a.arr;
        if (key === 'renewal') return (a.days_to_renewal === null ? 9999 : a.days_to_renewal) - (b.days_to_renewal === null ? 9999 : b.days_to_renewal);
        if (key === 'alerts') return b.alerts - a.alerts;
        return b.priority - a.priority;
      });
      rows.forEach(function (r) {
        var parts = h('div', { class: 'parts-mini' });
        Object.keys(PART_SHORT).forEach(function (pk) {
          var val = r.parts[pk];
          var bar = h('i'); bar.style.height = (val === null ? 0 : Math.max(8, val)) + '%'; bar.style.background = healthColor(val);
          add(parts, h('span', { title: pk + ': ' + (val === null ? 'not measured' : Math.round(val)) }, bar));
        });
        var tr = h('tr', { class: 'row', tabindex: 0, onclick: function () { go('account', r.id); }, onkeydown: function (e) { if (e.key === 'Enter') go('account', r.id); } },
          h('td', {}, h('div', { class: 'acc-name', text: r.name }), h('div', { class: 'acc-sub', text: (r.segment ? r.segment + ' · ' : '') + (r.csm || 'Unassigned') })),
          h('td', {}, h('div', { class: 'scorecell' }, h('span', { class: 'score-pill ' + stCls(r.status), text: fmt(r.score) }),
            h('div', {}, h('span', { class: 'status ' + stCls(r.status), text: r.status }), h('div', {}, delta(r.change), h('span', { class: 'muted', text: ' vs ' + fmt(r.baseline) }))))),
          h('td', {}, spark(r.trend, 110, 30, COLORS[r.status])),
          h('td', {}, parts),
          h('td', { class: 'num', text: money(r.arr) }),
          h('td', {}, h('div', { class: 'num', text: r.days_to_renewal === null ? '–' : r.days_to_renewal + 'd' }), h('div', { class: 'acc-sub', text: day(r.renewal) })),
          h('td', {}, r.alerts ? h('span', { class: 'flag' + (r.high_alerts ? '' : ' med'), text: '⚠ ' + r.alerts + (r.high_alerts ? ' (' + r.high_alerts + ' high)' : '') }) : h('span', { class: 'muted', text: '–' }),
            r.top_play ? h('div', { class: 'acc-sub', text: '→ ' + r.top_play }) : null));
        add(tbody, tr);
      });
      if (!rows.length) add(tbody, h('tr', {}, h('td', { colspan: 7, class: 'muted', text: 'No accounts match.' })));
    }
    drawRows();
    var right = h('div', { class: 'grid' },
      h('div', { class: 'card' }, h('h3', {}, 'Portfolio health', h('span', { class: 'right', text: 'revenue-weighted' })), lineChart(p.trend, p.trend_labels)),
      (function () {
        var c = h('div', { class: 'card' }, h('h3', {}, 'Renewals in 90 days'));
        var l = h('div', { class: 'renew-list' });
        if (!p.renewals.length) add(l, h('div', { class: 'muted', text: 'None in the next 90 days.' }));
        p.renewals.forEach(function (r) {
          add(l, h('div', { class: 'renew', onclick: function () { go('account', r.id); } }, h('span', { class: 'score-pill ' + stCls(r.status), text: fmt(r.score) }),
            h('div', {}, h('div', { class: 'acc-name', text: r.name }), h('div', { class: 'acc-sub', text: money(r.arr) + ' · ' + day(r.renewal) })),
            h('div', { class: 'd' }, h('b', { text: r.days_to_renewal }), 'days')));
        });
        add(c, l); return c;
      })());
    add(v, h('div', { class: 'two' }, left, right));
  }
  function kpi(l, v, sub, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'l', text: l }), h('div', { class: 'v num', text: v }), h('div', { class: 's', text: sub })); }

  // ------------------------------------------------------------ account
  function viewAccount(v) {
    if (!S.account || S.account.row.id !== S.accountId) {
      add(v, h('div', { class: 'skeleton' }));
      var requestedId = S.accountId;
      api('account/' + encodeURIComponent(requestedId)).then(function (a) {
        if (S.view !== 'account' || S.accountId !== requestedId) return;
        S.account = a; render();
      }).catch(function (e) { if (S.view === 'account' && S.accountId === requestedId) { toast(e.message); go('portfolio'); } });
      return;
    }
    var a = S.account, r = a.row;
    add(v, h('div', { class: 'card acc-head' }, ring(r.score, r.baseline, r.status),
      h('div', {}, h('div', {}, h('span', { class: 'status ' + stCls(r.status), text: r.status }), ' ', delta(r.change), h('span', { class: 'muted', text: ' against its own baseline of ' + fmt(r.baseline) })),
        h('h1', { class: 'acc-title', text: r.name }),
        h('div', { class: 'facts' }, fact('ARR', money(r.arr)), fact('Renewal', r.renewal ? day(r.renewal) + ' (' + r.days_to_renewal + ' days)' : 'Unknown'),
          fact('Owner', r.csm || 'Unassigned'), fact('Segment', r.segment || '–'), fact('Last client contact', r.last_contact ? day(r.last_contact) : 'None'),
          fact('Typical reply', a.reply_hours === null ? '–' : (a.reply_hours < 48 ? Math.round(a.reply_hours) + ' h' : (a.reply_hours / 24).toFixed(1) + ' days')))),
      h('div', {}, spark(r.trend, 180, 60, COLORS[r.status]), h('div', { class: 'acc-sub', text: '8-week health trend' }))));
    var tabs = h('div', { class: 'tabs', role: 'tablist' });
    [['overview', 'Overview', ''], ['people', 'Relationship map', a.people.length], ['timeline', 'Timeline', a.timeline.length], ['plays', 'Save plays', a.plays.length]].forEach(function (t) {
      add(tabs, h('button', { class: 'tab' + (S.tab === t[0] ? ' on' : ''), role: 'tab', onclick: function () { S.tab = t[0]; S.highlight = null; render(); } }, t[1], t[2] !== '' ? h('span', { class: 'c', text: t[2] }) : null));
    });
    add(v, tabs);
    if (S.tab === 'overview') tabOverview(v, a);
    else if (S.tab === 'people') tabPeople(v, a);
    else if (S.tab === 'timeline') tabTimeline(v, a);
    else tabPlays(v, a);
  }
  function fact(l, v) { return h('div', {}, h('b', { text: l }), v); }
  function openEvent(id) { S.tab = 'timeline'; S.feedFilter = 'all'; S.highlight = id; render(); }

  function tabOverview(v, a) {
    var sum = h('div', { class: 'card' }, h('h3', {}, 'Health summary', h('span', { class: 'by' + (a.by_claude ? '' : ' rule'), text: a.by_claude ? 'Claude · checked' : 'Rule-based' })),
      h('p', { class: 'summary', text: a.summary }));
    if (a.risks.length) {
      add(sum, h('h3', { text: 'Risks, with the client\'s own words' }));
      a.risks.forEach(function (rk) {
        add(sum, h('div', { class: 'risk' }, h('div', { class: 't', text: rk.text }),
          h('blockquote', { title: 'Open in the timeline', onclick: function () { openEvent(rk.event_id); }, text: '“' + rk.quote + '”' }),
          h('div', { class: 'm', text: rk.who + ' · ' + rk.when + ' · ' + rk.event_id })));
      });
    }
    if (a.flagged_events.length) add(sum, h('div', { class: 'banner info', text: 'Prompt-injection guard: ' + a.flagged_events.length + ' message(s) contain instructions aimed at an AI (' + a.flagged_events.join(', ') + '). They were treated as data only and cannot change the score.' }));
    var al = h('div', { class: 'card' }, h('h3', {}, 'Churn alerts', h('span', { class: 'right', text: a.alerts.length ? a.alerts.length + ' open' : 'none' })));
    if (!a.alerts.length) add(al, h('div', { class: 'banner ok', text: 'No churn signals. This account is at or above its own normal.' }));
    a.alerts.forEach(function (x) {
      add(al, h('div', { class: 'alert-row' }, h('span', { class: 'sev ' + x.severity, text: x.severity }),
        h('div', {}, h('div', { class: 't', text: x.title }), h('div', { class: 'd', text: x.detail }),
          x.evidence.length ? h('button', { class: 'btn small ghost', text: 'Show evidence', onclick: function () { openEvent(x.evidence[0]); } }) : null)));
    });
    var parts = h('div', { class: 'card' }, h('h3', {}, 'Score breakdown', h('span', { class: 'right', text: 'this week · 8-week trend' })));
    a.parts.forEach(function (p) {
      var bar = h('i'); bar.style.width = (p.health === null ? 0 : p.health) + '%'; bar.style.background = healthColor(p.health);
      add(parts, h('div', { class: 'part' }, h('b', { text: p.label }), h('div', { class: 'bar' }, bar), h('span', { class: 'num', text: p.health === null ? 'n/a' : fmt(p.health) }),
        spark(p.history, 90, 24, healthColor(p.health)), h('div', { class: 'why', text: p.reason })));
    });
    add(v, h('div', { class: 'ov' }, h('div', { class: 'grid' }, sum, parts), h('div', { class: 'grid' }, al, draftCard(a))));
  }

  function draftCard(a) {
    var c = h('div', { class: 'card' }, h('h3', {}, 'Suggested outreach', h('span', { class: 'by' + (a.by_claude ? '' : ' rule'), text: a.by_claude ? 'Claude draft' : 'Template' })));
    var d = a.draft || {};
    if (!d.body) { add(c, h('div', { class: 'muted', text: 'No outreach needed this week.' })); return c; }
    add(c, h('div', { class: 'draft-h', text: 'To: ' + (d.to || '') + ' · Subject: ' + d.subject }));
    add(c, h('div', { class: 'draft', text: d.body }));
    add(c, h('div', { class: 'row-btns' },
      h('button', { class: 'btn small', text: 'Copy draft', onclick: function () { copy('Subject: ' + d.subject + '\n\n' + d.body); } }),
      h('span', { class: 'muted', text: 'Never sent automatically. Copy it into your email when you are ready.' })));
    if (a.play_reason) add(c, h('div', { class: 'acc-sub', text: 'Play: ' + a.play_reason }));
    return c;
  }
  function copy(text) {
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { toast('Copied to clipboard'); }, function () { toast('Copy failed'); });
  }

  function tabPeople(v, a) {
    var ppl = a.people;
    var st = a.alerts.filter(function (x) { return x.kind === 'single-threaded' || x.kind.indexOf('leaving') >= 0 || x.kind === 'exec-dark'; });
    var left = h('div', { class: 'card' });
    st.forEach(function (x) { add(left, h('div', { class: 'banner bad' }, h('b', { text: x.title + '. ' }), x.detail)); });
    if (!st.length) add(left, h('div', { class: 'banner ok', text: 'Multi-threaded: contact is spread across several people, including a senior sponsor.' }));
    var W = 640, H = 440, cx = W / 2, cy = H / 2;
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'map', role: 'img', 'aria-label': 'Relationship map' });
    var n = ppl.length;
    var max = Math.max.apply(null, ppl.map(function (p) { return p.touches_90; }).concat([1]));
    ppl.forEach(function (p, i) {
      var ang = -Math.PI / 2 + i * 2 * Math.PI / Math.max(n, 1);
      var R = 150 + (p.senior ? -10 : 20);
      var x = cx + R * Math.cos(ang) * 1.35, y = cy + R * Math.sin(ang);
      var rad = 16 + 22 * (p.touches_90 / max);
      svg.appendChild(s('line', { x1: cx, y1: cy, x2: x, y2: y, class: 'edge', 'stroke-width': 1 + 10 * p.share, 'stroke-opacity': p.touches_30 ? 0.9 : 0.35 }));
      var g = s('g', {});
      var col = ROLE_COLORS[p.role] || ROLE_COLORS.unknown;
      var node = s('circle', { cx: x, cy: y, r: rad, class: 'node' + (p.days_since === null || p.days_since > 30 ? ' dark' : ''), fill: col, 'fill-opacity': 0.22, stroke: p.leaving ? 'var(--bad)' : col });
      node.appendChild(s('title', {}, p.name + ' · ' + p.touches_30 + ' touches in 30 days · ' + Math.round(p.share * 100) + '% of contact'));
      g.appendChild(node);
      g.appendChild(s('text', { x: x, y: y + 4, class: 'nm' }, initials(p.name)));
      g.appendChild(s('text', { x: x, y: y + rad + 15, class: 'nm' }, p.name + (p.leaving ? ' (leaving)' : '')));
      g.appendChild(s('text', { x: x, y: y + rad + 29, class: 'tl' }, (p.title || p.role) + (p.senior ? ' ★' : '')));
      svg.appendChild(g);
    });
    svg.appendChild(s('circle', { cx: cx, cy: cy, r: 44, class: 'core' }));
    svg.appendChild(s('text', { x: cx, y: cy + 4, class: 'core-t' }, initials(a.row.name)));
    add(left, svg);
    var lg = h('div', { class: 'legend' });
    ['sponsor', 'champion', 'user', 'finance'].forEach(function (r) { var i = h('i'); i.style.background = ROLE_COLORS[r]; add(lg, h('span', {}, i, r)); });
    add(lg, h('span', { text: 'Size = contact in 90 days · line = share of last 30 days · dashed = quiet 30+ days · red ring = leaving · ★ senior' }));
    add(left, lg);
    var right = h('div', { class: 'card' }, h('h3', { text: 'People' }));
    var t = h('table', { class: 'ppl' }, h('thead', {}, h('tr', {}, h('th', { text: 'Person' }), h('th', { text: 'Role' }), h('th', { text: '30 days' }), h('th', { text: 'Last' }))));
    var tb = h('tbody');
    ppl.forEach(function (p) {
      var role = h('span', { class: 'role', text: p.role }); role.style.background = (ROLE_COLORS[p.role] || '#888') + '33'; role.style.color = ROLE_COLORS[p.role];
      var sh = h('i'); sh.style.width = Math.round(p.share * 100) + '%';
      add(tb, h('tr', {}, h('td', {}, h('div', { class: 'acc-name', text: p.name }), h('div', { class: 'acc-sub', text: p.title }), p.leaving ? h('div', { class: 'flag', text: '“' + p.leaving + '”' }) : null),
        h('td', {}, role), h('td', {}, h('span', { class: 'share' }, sh), h('span', { class: 'num', text: ' ' + Math.round(p.share * 100) + '%' })),
        h('td', { class: 'num', text: p.days_since === null ? 'never' : p.days_since + 'd ago' })));
    });
    add(t, tb); add(right, t);
    add(right, h('p', { class: 'acc-sub', text: 'Only people at the client are mapped. Roles come from your contacts list; the map counts their messages and meetings.' }));
    add(v, h('div', { class: 'relmap' }, left, right));
  }
  function initials(n) { return String(n).replace('Dr. ', '').split(/\s+/).map(function (w) { return w[0]; }).join('').slice(0, 3).toUpperCase(); }

  function tabTimeline(v, a) {
    var tb = h('div', { class: 'toolbar' });
    [['all', 'Everything'], ['client', 'Client'], ['team', 'Your team'], ['ticket', 'Tickets'], ['invoice', 'Invoices']].forEach(function (f) {
      add(tb, h('button', { class: 'chip' + (S.feedFilter === f[0] ? ' on' : ''), text: f[1], onclick: function () { S.feedFilter = f[0]; S.highlight = null; render(); } }));
    });
    var card = h('div', { class: 'card' }, tb);
    var feed = h('div', { class: 'feed' });
    var flagged = {}; a.flagged_events.forEach(function (x) { flagged[x] = 1; });
    var target = null;
    a.timeline.forEach(function (e) {
      var f = S.feedFilter;
      if (f === 'client' && !(e.side === 'client' && e.kind !== 'ticket')) return;
      if (f === 'team' && !(e.side === 'team' && e.kind !== 'invoice')) return;
      if ((f === 'ticket' || f === 'invoice') && e.kind !== f) return;
      var cls = 'ev ' + (e.kind === 'ticket' || e.kind === 'invoice' ? e.kind : e.side) + (e.tone === 'negative' ? ' neg' : '') + (S.highlight === e.id ? ' hl' : '');
      var el = h('div', { class: cls, id: 'ev-' + e.id },
        h('div', { class: 'h' }, h('b', { text: e.who }), h('span', { text: e.kind }), h('span', { text: day(e.when) }), h('span', { class: 'num', text: e.id }),
          e.tone === 'negative' ? h('span', { class: 'tag neg', text: 'negative tone' }) : e.tone === 'positive' ? h('span', { class: 'tag pos', text: 'positive' }) : null,
          e.status ? h('span', { class: 'tag' + (e.status === 'overdue' || e.status === 'open' ? ' neg' : ''), text: e.status }) : null,
          flagged[e.id] ? h('span', { class: 'tag inj', text: 'AI instruction ignored' }) : null),
        e.subject ? h('div', { class: 's', text: e.subject }) : null,
        h('div', { class: 'x', text: e.text }));
      if (S.highlight === e.id) target = el;
      add(feed, el);
    });
    add(card, feed); add(v, card);
    if (target) setTimeout(function () { target.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, 60);
  }

  function tabPlays(v, a) {
    var left = h('div', { class: 'card' }, h('h3', {}, 'Recommended save plays', h('span', { class: 'right', text: 'chosen by rules from the alerts' })));
    if (!a.plays.length) add(left, h('div', { class: 'banner ok', text: 'No save play needed. Keep the regular rhythm going.' }));
    a.plays.forEach(function (p, i) {
      var key = a.row.id + ':' + p.id;
      var active = a.active_plays[key];
      var card = h('div', { class: 'play' + (p.id === a.play_id ? ' rec' : '') },
        h('div', { class: 'n' }, p.name, p.id === a.play_id ? h('span', { class: 'by', text: a.by_claude ? 'Claude\'s pick' : 'Top pick' }) : null),
        h('div', { class: 'g', text: p.goal }), h('div', { class: 'why', text: 'Triggered by: ' + p.triggered_by.join('; ') }));
      if (active) add(card, stepsList(key, active, function () { reloadAccount(); }));
      else add(card, h('div', { class: 'row-btns' }, h('button', { class: 'btn small primary', text: 'Start play', onclick: function () {
        api('plays/start', { account: a.row.id, play: p.id }).then(function () { toast('Play started: ' + p.name); reloadAccount(); refreshBadges(); });
      } }), h('span', { class: 'muted', text: p.steps.length + ' steps' })));
      add(left, card);
    });
    add(v, h('div', { class: 'ov' }, left, draftCard(a)));
  }
  function stepsList(key, play, after) {
    var done = play.steps.filter(function (x) { return x.done; }).length;
    var bar = h('i'); bar.style.width = Math.round(100 * done / play.steps.length) + '%';
    var ul = h('ul', { class: 'steps' });
    play.steps.forEach(function (st, i) {
      var cb = h('input', { type: 'checkbox', 'aria-label': st.text });
      cb.checked = st.done;
      cb.addEventListener('change', function () { api('plays/step', { key: key, step: i, done: cb.checked }).then(function () { after(); refreshBadges(); }); });
      add(ul, h('li', { class: st.done ? 'done' : '' }, cb, h('span', { text: st.text }), h('span', { class: 'due', text: 'due ' + day(st.due + 'T12:00:00Z') })));
    });
    return h('div', {}, h('div', { class: 'acc-sub', text: (play.status === 'done' ? 'Done' : 'In progress') + ' · ' + done + '/' + play.steps.length + ' steps · owner ' + (play.owner || 'you') }),
      h('div', { class: 'prog' }, bar), ul);
  }
  function reloadAccount() { api('account/' + encodeURIComponent(S.accountId)).then(function (a) { S.account = a; render(); }); }

  // ------------------------------------------------------------ alerts
  function viewAlerts(v) {
    if (!S.alerts) { add(v, h('div', { class: 'skeleton' })); api('alerts').then(function (j) { S.alerts = j.alerts; render(); }); return; }
    var card = h('div', { class: 'card alerts-list' }, h('h3', {}, 'Churn alerts', h('span', { class: 'right', text: S.alerts.length + ' open · worst and largest first' })));
    if (!S.alerts.length) add(card, h('div', { class: 'banner ok', text: 'No churn alerts. Every account is at or above its own normal.' }));
    S.alerts.forEach(function (x) {
      add(card, h('div', { class: 'alert-row', tabindex: 0, onclick: function () { go('account', x.account); } }, h('span', { class: 'sev ' + x.severity, text: x.severity }),
        h('div', {}, h('div', { class: 'acc', text: x.account_name + ' · ' + x.status + ' ' + fmt(x.score) }), h('div', { class: 't', text: x.title }), h('div', { class: 'd', text: x.detail })),
        h('div', { class: 'arr' }, h('div', { class: 'num', text: money(x.arr) }), x.csm)));
    });
    add(v, card);
  }

  // ------------------------------------------------------------ plays board
  function viewPlays(v) {
    if (!S.plays) { add(v, h('div', { class: 'skeleton' })); api('plays').then(function (j) { S.plays = j; render(); }); return; }
    var P = S.plays;
    var active = P.active.filter(function (p) { return p.status === 'active'; });
    var done = P.active.filter(function (p) { return p.status !== 'active'; });
    function col(title, items, fn) { var c = h('div', { class: 'col' }, h('h4', {}, title, h('span', { text: items.length }))); items.forEach(function (x) { add(c, fn(x)); }); return c; }
    add(v, h('div', { class: 'board' },
      col('Suggested', P.suggested, function (x) {
        return h('div', { class: 'pcard' }, h('div', { class: 'a', text: x.account_name, onclick: function () { go('account', x.account, 'plays'); } }),
          h('div', { class: 'n', text: x.name }), h('div', { class: 'w', text: x.triggered_by.join('; ') }),
          h('div', { class: 'row-btns' }, h('button', { class: 'btn small primary', text: 'Start', onclick: function () {
            api('plays/start', { account: x.account, play: x.id }).then(function () { toast('Play started'); S.plays = null; render(); refreshBadges(); });
          } }), h('span', { class: 'status ' + stCls(x.status), text: x.status + ' ' + fmt(x.score) })));
      }),
      col('In progress', active, playCard),
      col('Done or dropped', done, playCard)));
  }
  function playCard(p) {
    var c = h('div', { class: 'pcard' }, h('div', { class: 'a', text: p.account_name, onclick: function () { go('account', p.account, 'plays'); } }), h('div', { class: 'n', text: p.name }),
      stepsList(p.key, p, function () { S.plays = null; render(); }));
    add(c, h('div', { class: 'row-btns' }, p.status === 'active'
      ? h('button', { class: 'btn small ghost', text: 'Drop play', onclick: function () { api('plays/status', { key: p.key, status: 'dropped' }).then(function () { S.plays = null; render(); refreshBadges(); }); } })
      : h('button', { class: 'btn small ghost', text: 'Reopen', onclick: function () { api('plays/status', { key: p.key, status: 'active' }).then(function () { S.plays = null; render(); refreshBadges(); }); } })));
    return c;
  }

  // ------------------------------------------------------------ import & connect
  function viewImport(v) {
    var st = S.status;
    var imp = h('div', { class: 'card' }, h('h3', { text: 'Import your accounts' }),
      h('p', { class: 'muted', text: 'Drop CSV files named like the templates (accounts.csv is required; contacts, events, invoices and tickets are optional), or one data.json. Files are saved to my_data/ on this computer only.' }));
    var input = h('input', { type: 'file', multiple: true, accept: '.csv,.json', hidden: true });
    var drop = h('div', { class: 'drop', tabindex: 0 }, h('b', { text: 'Drop files here' }), h('div', { class: 'muted', text: 'or click to choose' }));
    drop.addEventListener('click', function () { input.click(); });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', function () { drop.classList.remove('over'); });
    drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); });
    input.addEventListener('change', function () { upload(input.files); });
    add(imp, drop, input);
    var files = h('div', { class: 'files' }, h('span', { class: 'muted', text: 'Templates:' }));
    (st.templates || []).forEach(function (t) { add(files, h('a', { href: '/templates/' + t, download: t, text: t })); });
    add(imp, files);
    var conn = h('div', { class: 'card' }, h('h3', { text: 'Connections (read-only)' }));
    st.connections.forEach(function (c) {
      add(conn, h('div', { class: 'conn' }, h('div', {}, h('b', { text: c.name }), h('div', { class: 'acc-sub', text: c.detail })), h('span', { class: 'st' + (c.connected ? ' on' : ''), text: c.connected ? 'Connected' : 'Not connected' })));
    });
    var tok = h('input', { type: 'password', placeholder: 'Slack bot token (xoxb-...)', autocomplete: 'off', 'aria-label': 'Slack token' });
    add(conn, h('div', { class: 'field' }, tok, h('button', { class: 'btn', text: 'Connect Slack', onclick: function () {
      api('connect/slack', { token: tok.value }).then(function (j) { toast(j.detail); tok.value = ''; loadStatus(); });
    } }), h('button', { class: 'btn ghost', text: 'Disconnect', onclick: function () { api('disconnect/slack', {}).then(function (j) { toast(j.detail); loadStatus(); }); } })));
    add(conn, h('p', { class: 'acc-sub', text: 'Slack: give each account a slack_channel in accounts.csv (a shared Slack Connect channel). The app only reads channel history; it never posts. The token is saved to .env with owner-only permissions and is never shown again.' }));
    var notes = h('div', { class: 'card' }, h('h3', { text: 'Run notes' }));
    var ul = h('ul', { class: 'notes' });
    (st.notes.length ? st.notes : ['No problems with the data.']).forEach(function (n) { add(ul, h('li', { text: n })); });
    add(notes, ul);
    if (st.usage) add(notes, h('p', { class: 'acc-sub', text: 'Claude usage: ' + st.usage.calls + ' call(s), $' + st.usage.cost_usd + ', cache hit rate ' + Math.round(st.usage.cache_hit_rate * 100) + '%.' }));
    add(notes, h('p', { class: 'acc-sub', text: st.ai_note }));
    add(v, h('div', { class: 'ov' }, h('div', { class: 'grid' }, imp, notes), conn));
  }
  function upload(list) {
    var arr = Array.prototype.slice.call(list || []);
    if (!arr.length) return;
    var out = {}, n = 0;
    arr.forEach(function (f) {
      var r = new FileReader();
      r.onload = function () {
        out[f.name.toLowerCase()] = String(r.result); n++;
        if (n === arr.length) api('import', { files: out }).then(function (j) { toast(j.detail); if (j.ok) setTimeout(reloadAll, 1200); }).catch(function (e) { toast(e.message); });
      };
      r.readAsText(f);
    });
  }

  // ------------------------------------------------------------ ask
  function ask(q) {
    var p = $('ask-panel');
    var request = (ask.request || 0) + 1; ask.request = request;
    p.hidden = false; clear(p);
    add(p, h('div', { class: 'q', text: 'Asking…' }), h('div', { class: 'a', text: q }));
    api('ask', { question: q }).then(function (r) {
      if (ask.request !== request || p.hidden) return;
      clear(p);
      add(p, h('div', { class: 'q' }, q, ' · ', r.mode === 'claude' ? (r.saved ? 'Claude (saved example)' : 'Claude') : 'keyword search',
        h('button', { class: 'btn small ghost', text: 'Close', onclick: function () { p.hidden = true; } })));
      add(p, h('div', { class: 'a', text: r.answer }));
      var c = h('div', { class: 'cites' });
      (r.citations || []).forEach(function (x) {
        add(c, h('button', { class: 'cite', onclick: function () { p.hidden = true; S.highlight = x.id; S.accountId = x.account_id; S.view = 'account'; S.tab = 'timeline'; S.feedFilter = 'all'; if (!S.account || S.account.row.id !== x.account_id) S.account = null; render(); } },
          h('div', { class: 'meta', text: x.id + ' · ' + x.account + ' · ' + x.who + ' · ' + x.when }), h('div', { class: 'txt', text: x.text })));
      });
      add(p, c);
    }).catch(function (e) { if (ask.request !== request || p.hidden) return; clear(p); add(p, h('div', { class: 'a', text: e.message })); });
  }

  // ------------------------------------------------------------ loading
  function loadStatus() { return api('status').then(function (st) { S.status = st; renderStatus(); return st; }); }
  function loadPortfolio() { return api('portfolio').then(function (p) { S.portfolio = p; render(); }); }
  function refreshBadges() {
    api('alerts').then(function (j) { S.alerts = j.alerts; var hi = j.alerts.filter(function (x) { return x.severity === 'high'; }).length; $('nb-alerts').textContent = hi || ''; });
    api('plays').then(function (j) { S.plays = j; var b = $('nb-plays'); b.className = 'badge soft'; b.textContent = j.active.filter(function (x) { return x.status === 'active'; }).length || ''; });
  }
  function reloadAll() {
    S.portfolio = null; S.account = null; S.alerts = null; S.plays = null;
    loadStatus().then(function (st) {
      if (st.analysing) { render(); setTimeout(reloadAll, 1500); return; }
      if (!st.has_data && S.view === 'portfolio') S.view = 'import';
      refreshBadges(); render();
    });
  }
  function fromHash() {
    var hsh = location.hash.replace(/^#/, '');
    if (hsh.indexOf('t=') === 0) return;
    var parts = hsh.split('?')[0].split('/');
    if (parts[0] === 'account' && parts[1]) { S.view = 'account'; S.accountId = decodeURIComponent(parts[1]); S.tab = parts[2] || 'overview'; }
    else if (['portfolio', 'alerts', 'plays', 'import'].indexOf(parts[0]) >= 0) S.view = parts[0];
  }

  function init() {
    var m = location.hash.match(/t=([A-Za-z0-9_\-]+)/);
    try {
      if (m) { sessionStorage.setItem(TOKEN_KEY, m[1]); }
      S.token = m ? m[1] : (sessionStorage.getItem(TOKEN_KEY) || '');
    } catch (e) { S.token = m ? m[1] : ''; }
    if (m) history.replaceState(null, '', location.pathname + '#' + (location.hash.replace(/^#/, '').replace(/[?&]?t=[A-Za-z0-9_\-]+/, '') || 'portfolio'));
    fromHash();
    window.addEventListener('hashchange', function () { var before = S.view + S.accountId + S.tab; fromHash(); if (before !== S.view + S.accountId + S.tab) render(); });
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (b) { b.addEventListener('click', function () { go(b.dataset.view); }); });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); var q = $('ask-input').value.trim(); if (q) ask(q); });
    $('btn-refresh').addEventListener('click', function () { api('refresh', {}).then(function () { toast('Re-scoring every account…'); setTimeout(reloadAll, 800); }); });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') $('ask-panel').hidden = true;
    });
    if (!S.token) { add(clear($('view')), h('div', { class: 'empty' }, h('h2', { text: 'Open the link from the terminal' }), h('p', { text: 'It contains this session\'s private key (#t=...).' }))); return; }
    render();
    reloadAll();
  }
  init();
})();
