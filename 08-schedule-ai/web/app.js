/* Schedule AI web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (h() uses text nodes); innerHTML is never used.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab,
 * and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'scheduleai.session';
  var DAY = 86400000;
  var S = { token: '', status: null, pid: null, plan: null, tab: 'gantt', zoom: 'week', links: true, critOnly: false,
            sel: null, sort: { key: 'es', dir: 1 }, collapsed: {}, brief: null, briefLoading: false, busy: false, epoch: 0, askSeq: 0, planSeq: 0 };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = String(v);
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
  function svg(tag, attrs) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    return el;
  }

  // ------------------------------------------------------------------ API
  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/api/' + path, opts).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
        return j;
      });
    });
  }
  function toast(msg, err) {
    var t = $('toast');
    t.textContent = msg; t.className = 'toast' + (err ? ' err' : '');
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.className = 'toast hidden'; }, err ? 6000 : 3500);
  }

  // ------------------------------------------------------------------ dates
  function pd(s) { var p = s.split('-'); return Date.UTC(+p[0], +p[1] - 1, +p[2]); }
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  function fd(s, withDay) {
    if (!s) return '–';
    var d = new Date(pd(s));
    return (withDay ? WD[d.getUTCDay()] + ' ' : '') + d.getUTCDate() + ' ' + MON[d.getUTCMonth()] + (withDay ? '' : ' ' + String(d.getUTCFullYear()).slice(2));
  }
  function wdDiff(a, b) { // signed working days a -> b (approximate, weekends only) for KPI deltas
    if (!a || !b) return 0;
    var s = pd(a), e = pd(b), sign = 1;
    if (e < s) { var t = s; s = e; e = t; sign = -1; }
    var n = 0;
    for (var x = s; x < e; x += DAY) { var g = new Date(x).getUTCDay(); if (g !== 0 && g !== 6) n++; }
    return sign * n;
  }
  function pct(v) { return v === null || v === undefined ? '–' : Math.round(v * 100) + '%'; }

  // ------------------------------------------------------------------ boot
  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || '');
    var tm = /[#&]tab=(\w+)/.exec(location.hash || ''), pm = /[#&]plan=([\w-]+)/.exec(location.hash || '');
    if (tm) S.tab = tm[1];
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    if (!S.token) { clear($('view')).appendChild(h('div', { class: 'empty' }, 'Open the link printed in the terminal (it contains this session\'s key).')); return; }
    wire();
    loadStatus().then(function () {
      var first = S.status.projects[0];
      if (pm && S.status.projects.some(function (p) { return p.id === pm[1]; })) first = { id: pm[1] };
      if (S.tab !== 'gantt') setTab(S.tab);
      if (first) selectPlan(first.id); else renderEmpty();
    }).catch(function (e) { toast(e.message, true); });
  }

  function loadStatus() {
    return api('GET', 'status').then(function (st) { S.status = st; renderSide(); renderBadge(); });
  }

  function wire() {
    $('btn-new').addEventListener('click', openNewPlan);
    $('btn-import').addEventListener('click', openImport);
    $('btn-export').addEventListener('click', function (e) { e.stopPropagation(); $('export-menu').classList.toggle('hidden'); });
    document.addEventListener('click', function () { $('export-menu').classList.add('hidden'); });
    Array.prototype.forEach.call($('export-menu').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () { doExport(b.getAttribute('data-fmt')); });
    });
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (b) {
      b.addEventListener('click', function () { setTab(b.getAttribute('data-tab')); });
    });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); ask($('ask-input').value); });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') { closeDrawer(); closeModal(); }
    });
  }

  function renderBadge() {
    var b = $('ai-badge'), ai = S.status.ai;
    b.className = 'badge ' + (ai === 'live' ? 'live' : ai === 'saved' ? 'saved' : '');
    b.textContent = ai === 'live' ? 'Claude live' : ai === 'saved' ? 'AI: saved example' : 'AI off · maths only';
    b.title = ai === 'live' ? 'Answers come from Claude, checked against the schedule.' : ai === 'saved' ? 'Demo: saved Claude answers, checked like live ones.' : 'No API key: the schedule maths and rule-based answers.';
  }

  function renderSide() {
    var list = clear($('plan-list'));
    S.status.projects.forEach(function (p) {
      var odds = p.odds;
      var col = { green: 'var(--accent)', amber: 'var(--amber)', red: 'var(--crit)', grey: 'var(--muted)' }[p.status];
      list.appendChild(h('button', { class: 'plan' + (p.id === S.pid ? ' on' : ''), onclick: function () { selectPlan(p.id); } },
        h('div', { class: 'pc' }, h('span', null, p.client || p.source || 'Plan'), p.scenario ? h('span', { style: 'color:var(--amber)' }, 'what-if') : null),
        h('div', { class: 'pn' }, p.name),
        h('div', { class: 'pm' }, h('span', { class: 'dot s-' + p.status }),
          h('span', null, p.target ? (pct(odds) + ' on time') : 'no target'),
          h('div', { class: 'oddsbar' }, h('i', { style: 'width:' + (odds === null ? 0 : Math.round(odds * 100)) + '%;background:' + col })),
          h('span', null, 'P85 ' + fd(p.golive_p85 || p.p85)))));
    });
    var qs = S.status.suggested_questions || [];
    if (qs.length) {
      list.appendChild(h('div', { class: 'side-label', style: 'padding-left:8px' }, 'Try asking'));
      qs.forEach(function (x) { list.appendChild(h('button', { class: 'plan', onclick: function () { if (S.pid !== x.plan) selectPlan(x.plan).then(function () { ask(x.question); }); else ask(x.question); } }, h('div', { class: 'pm' }, '“' + x.question + '”'))); });
    }
    var foot = clear($('side-foot'));
    foot.appendChild(h('div', null, S.status.demo ? 'Demo: Brightwork Studio (fictional)' : 'Your plans · my_data/plans'));
    (S.status.warnings || []).slice(0, 2).forEach(function (w) { foot.appendChild(h('div', { class: 'note' }, w)); });
  }

  function renderEmpty() {
    $('p-name').textContent = 'No plans yet';
    $('p-client').textContent = '';
    clear($('kpis'));
    clear($('view')).appendChild(h('div', { class: 'empty' }, h('p', null, 'Describe a project in plain English, or import a plan from Microsoft Project, a CSV or Jira.'),
      h('button', { class: 'btn primary', onclick: openNewPlan }, '+ New plan from brief'), ' ', h('button', { class: 'btn', onclick: openImport }, 'Import plan')));
  }

  function selectPlan(pid) {
    S.epoch++; S.askSeq++; S.planSeq++; S.pid = pid; S.plan = null; S.sel = null; S.brief = null; S.briefLoading = false; closeDrawer(); hideAnswer();
    renderSide(); clear($('kpis')); clear($('view')).appendChild(h('div', { class: 'empty' }, 'Loading plan…'));
    return loadPlan();
  }
  function loadPlan() {
    var seq = ++S.planSeq, epoch = S.epoch, pid = S.pid;
    return api('GET', 'plan/' + encodeURIComponent(pid)).then(function (v) { if (epoch === S.epoch && seq === S.planSeq) { S.plan = v; render(); } })
      .catch(function (e) { toast(e.message, true); });
  }
  function setPlan(v) { if (v.project.id !== S.pid) return; S.planSeq++; S.plan = v; render(); loadStatus(); }

  // ------------------------------------------------------------------ main render
  function task(id) { if (!S.plan) return null; return S.plan.tasks.find(function (t) { return t.id === id; }); }
  function goLive() {
    var ms = S.plan.milestones.filter(function (m) { return m.target; });
    return ms.length ? ms[ms.length - 1] : (S.plan.milestones[S.plan.milestones.length - 1] || null);
  }

  function render() {
    var v = S.plan, p = v.project;
    $('p-name').textContent = p.name;
    $('p-client').textContent = (p.client ? p.client + ' · ' : '') + (p.manager ? 'PM ' + p.manager + ' · ' : '') + 'status date ' + fd(p.status_date || v.today, true);
    renderKpis(); renderScenario(); renderTabTools(); renderView();
    if (S.sel) openDrawer(S.sel);
  }

  function kpi(k, val, d, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, val), h('div', { class: 'd' }, d || '')); }

  function deltaSpan(before, after) {
    var n = wdDiff(before, after);
    if (!before || n === 0) return null;
    return h('span', { class: n > 0 ? 'delta-up' : 'delta-down' }, (n > 0 ? ' +' : ' −') + Math.abs(n) + 'd');
  }

  function renderKpis() {
    var v = S.plan, g = goLive(), box = clear($('kpis'));
    var done = 0, total = 0;
    v.tasks.forEach(function (t) { total += t.duration; done += t.duration * t.done_pct / 100; });
    var scen = v.scenario.length > 0;
    if (g) {
      var oddsCls = g.odds === null ? '' : g.odds >= 0.7 ? 'good' : g.odds >= 0.4 ? 'warn' : 'bad';
      box.appendChild(kpi(g.name + ' target', g.target ? fd(g.target) : 'none', g.target ? 'committed date' : 'set one in the task panel'));
      box.appendChild(kpi('Planned (CPM)', fd(g.planned), h('span', null, 'zero-variance plan', scen ? deltaSpan(g.before_planned, g.planned) : null)));
      box.appendChild(kpi('P50', fd(g.p50), 'coin-flip date'));
      box.appendChild(kpi('P85', fd(g.p85), h('span', null, '85% modelled confidence', scen ? deltaSpan(g.before_p85, g.p85) : null), g.target && g.p85 > g.target ? 'bad' : 'good'));
      box.appendChild(kpi('Odds on target', pct(g.odds), scen && g.before_odds !== null ? 'was ' + pct(g.before_odds) : v.forecast.n + ' simulations', oddsCls));
    } else {
      box.appendChild(kpi('Planned finish', fd(v.finish), 'critical path'));
      box.appendChild(kpi('P50', fd(v.forecast.p50), 'coin-flip')); box.appendChild(kpi('P85', fd(v.forecast.p85), '85% modelled confidence'));
      box.appendChild(kpi('P95', fd(v.forecast.p95), '95% modelled confidence')); box.appendChild(kpi('Simulations', v.forecast.n, 'PERT estimates'));
    }
    box.appendChild(kpi('Critical tasks', v.critical_path.length, 'zero float', v.critical_path.length ? 'bad' : ''));
    box.appendChild(kpi('Progress', Math.round(100 * done / (total || 1)) + '%', v.tasks.length + ' tasks'));
  }

  function renderScenario() {
    var bar = $('scenario-bar'), v = S.plan;
    if (!v.scenario.length) { bar.classList.add('hidden'); return; }
    bar.classList.remove('hidden'); clear(bar);
    var g = goLive();
    var effect = g ? ('go-live P85 ' + fd(g.before_p85) + ' → ' + fd(g.p85) + (g.odds !== null ? ', odds ' + pct(g.before_odds) + ' → ' + pct(g.odds) : '')) : ('finish ' + fd(v.baseline.finish) + ' → ' + fd(v.finish));
    bar.appendChild(h('div', { class: 'sx' }, h('b', null, 'What-if scenario · ' + v.scenario.length + ' change' + (v.scenario.length > 1 ? 's' : '') + ': '),
      v.scenario.map(function (s) { return s.text; }).join(' · '), h('br'), h('span', { style: 'color:var(--text-2)' }, effect)));
    bar.appendChild(h('button', { class: 'btn small', onclick: function () { whatif([], false); } }, 'Discard'));
    bar.appendChild(h('button', { class: 'btn small primary', onclick: commit }, S.status.demo ? 'Apply to plan (this session)' : 'Apply to plan'));
  }

  function setTab(t) {
    S.tab = t;
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (b) { b.classList.toggle('on', b.getAttribute('data-tab') === t); });
    renderTabTools(); renderView();
  }

  function renderTabTools() {
    var box = clear($('tab-tools'));
    if (S.tab === 'gantt') {
      var seg = h('div', { class: 'seg' });
      [['day', 'Days'], ['week', 'Weeks'], ['month', 'Months']].forEach(function (z) {
        seg.appendChild(h('button', { class: S.zoom === z[0] ? 'on' : '', onclick: function () { S.zoom = z[0]; renderTabTools(); renderView(); } }, z[1]));
      });
      box.appendChild(seg);
      box.appendChild(toggle('Links', S.links, function (v) { S.links = v; renderView(); }));
      box.appendChild(toggle('Critical only', S.critOnly, function (v) { S.critOnly = v; renderView(); }));
    } else if (S.tab === 'grid') {
      box.appendChild(toggle('Critical only', S.critOnly, function (v) { S.critOnly = v; renderView(); }));
    }
  }
  function toggle(label, on, fn) {
    var cb = h('input', { type: 'checkbox' }); cb.checked = on;
    cb.addEventListener('change', function () { fn(cb.checked); });
    return h('label', { class: 'toggle' }, cb, label);
  }

  function renderView() {
    var view = clear($('view'));
    if (!S.plan) return;
    if (S.tab === 'gantt') view.appendChild(gantt());
    else if (S.tab === 'grid') view.appendChild(grid());
    else if (S.tab === 'risk') view.appendChild(risk());
    else view.appendChild(briefView());
  }

  // ------------------------------------------------------------------ Gantt
  function gantt() {
    var v = S.plan, px = { day: 22, week: 7, month: 2.6 }[S.zoom];
    var starts = v.tasks.map(function (t) { return pd(t.start); });
    var ends = v.tasks.map(function (t) { return pd(t.late_finish > t.finish ? t.late_finish : t.finish); });
    v.milestones.forEach(function (m) { ends.push(pd(m.p95)); if (m.target) ends.push(pd(m.target)); });
    var t0 = Math.min.apply(null, starts), t1 = Math.max.apply(null, ends);
    var d0 = new Date(t0); t0 = t0 - ((d0.getUTCDay() + 6) % 7) * DAY - 7 * DAY;
    t1 = t1 + 21 * DAY;
    var width = Math.round((t1 - t0) / DAY * px);
    function x(s) { return (pd(s) - t0) / DAY * px; }

    var root = h('div', { class: 'gantt' });
    // header scale
    var scale = h('div', { class: 'g-scale', style: 'width:' + width + 'px' });
    var cur = new Date(t0); cur.setUTCDate(1);
    for (var m = cur.getTime(); m < t1; ) {
      var dm = new Date(m), nx = Date.UTC(dm.getUTCFullYear(), dm.getUTCMonth() + 1, 1);
      var left = Math.max(0, (m - t0) / DAY * px);
      scale.appendChild(h('div', { class: 'g-month', style: 'left:' + left + 'px;width:' + ((nx - Math.max(m, t0)) / DAY * px) + 'px' }, MON[dm.getUTCMonth()] + ' ' + dm.getUTCFullYear()));
      m = nx;
    }
    if (S.zoom !== 'month') {
      for (var w = t0; w < t1; w += 7 * DAY) {
        var dw = new Date(w);
        scale.appendChild(h('div', { class: 'g-week', style: 'left:' + ((w - t0) / DAY * px) + 'px' }, S.zoom === 'day' ? (WD[1] + ' ' + dw.getUTCDate()) : String(dw.getUTCDate())));
      }
    }
    root.appendChild(h('div', { class: 'g-head' }, h('div', { class: 'g-left' }, h('span', null, 'ID'), h('span', null, 'Task'), h('span', { style: 'text-align:right;padding-right:10px' }, 'Days'), h('span', { style: 'text-align:right;padding-right:10px' }, 'Float')), scale));

    var gridBg = 'background-image:linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px);background-size:' + (7 * px) + 'px 100%;background-position:' + ((pd(v.tasks[0] ? v.tasks[0].start : v.today) - t0) % (7 * DAY) / DAY * px * 0) + 'px 0';
    var body = h('div', { class: 'g-body', style: 'position:relative' });
    var rows = [], rowIndex = {};
    var phaseOf = {};
    v.phases.forEach(function (ph) { phaseOf[ph.name] = ph; });
    var lastPhase = null;
    v.tasks.forEach(function (t) {
      if (S.critOnly && !t.critical) return;
      var ph = t.phase || 'Tasks';
      if (ph !== lastPhase) { rows.push({ phase: phaseOf[ph] || { name: ph } }); lastPhase = ph; }
      if (S.collapsed[ph]) return;
      rowIndex[t.id] = rows.length; rows.push({ task: t });
    });
    rows.forEach(function (r) {
      var track = h('div', { class: 'g-track', style: 'width:' + width + 'px;' + gridBg });
      var left, row;
      if (r.phase) {
        var ph = r.phase;
        left = h('div', { class: 'g-left', onclick: function () { S.collapsed[ph.name] = !S.collapsed[ph.name]; renderView(); } },
          h('span', { class: 'id' }, S.collapsed[ph.name] ? '▸' : '▾'), h('span', { class: 'nm' }, ph.name), h('span'), h('span'));
        if (ph.start) track.appendChild(h('div', { class: 'sumbar' + (ph.critical ? ' crit' : ''), style: 'left:' + x(ph.start) + 'px;width:' + Math.max(4, x(ph.finish) - x(ph.start) + px) + 'px' }));
        row = h('div', { class: 'g-row phase' }, left, track);
      } else {
        var t = r.task;
        left = h('div', { class: 'g-left', onclick: function () { openDrawer(t.id); } },
          h('span', { class: 'id' }, t.id), h('span', { class: 'nm', title: t.name }, t.name),
          h('span', { class: 'du' }, t.milestone ? '◆' : t.duration), h('span', { class: 'fl' }, t.done_pct >= 100 ? 'done' : (t.total_float ? t.total_float + 'd' : '0')));
        track.addEventListener('click', function () { openDrawer(t.id); });
        if (t.milestone) {
          var cls = 'diamond' + (t.done_pct >= 100 ? ' done' : t.critical ? ' crit' : '');
          track.appendChild(h('div', { class: cls, style: 'left:' + (x(t.finish) + px / 2 - 7) + 'px', title: t.name + ' · ' + fd(t.finish, true) }));
          var ms = v.milestones.find(function (m) { return m.id === t.id; });
          if (ms && t.done_pct < 100 && ms.p85 !== ms.planned) {
            track.appendChild(h('div', { class: 'diamond ghost', style: 'left:' + (x(ms.p85) + px / 2 - 7) + 'px', title: 'P85 ' + fd(ms.p85, true) }));
            track.appendChild(h('div', { class: 'lbl', style: 'left:' + (x(ms.p85) + px / 2 + 10) + 'px' }, 'P85 ' + fd(ms.p85)));
          }
          track.appendChild(h('div', { class: 'lbl', style: 'left:' + (x(t.finish) + px / 2 + 10 - (ms && ms.p85 !== ms.planned && t.done_pct < 100 ? 0 : 0)) + 'px;top:' + (ms && ms.p85 !== ms.planned && t.done_pct < 100 ? 18 : 6) + 'px' }, fd(t.finish)));
        } else {
          var bx = x(t.start), bw = Math.max(px * 0.8, x(t.finish) + px - bx);
          var bar = h('div', { class: 'bar' + (t.done_pct >= 100 ? ' done' : t.critical ? ' crit' : '') + (t.moved ? ' moved' : ''),
            style: 'left:' + bx + 'px;width:' + bw + 'px', title: t.name + '\n' + fd(t.start, true) + ' → ' + fd(t.finish, true) + (t.owner ? '\n' + t.owner : '') });
          if (t.done_pct > 0 && t.done_pct < 100) bar.appendChild(h('div', { class: 'prog', style: 'width:' + t.done_pct + '%' }));
          track.appendChild(bar);
          if (t.total_float > 0 && t.done_pct < 100 && t.late_finish > t.finish) {
            track.appendChild(h('div', { class: 'float', style: 'left:' + (bx + bw) + 'px;width:' + Math.max(0, x(t.late_finish) - x(t.finish)) + 'px', title: t.total_float + ' days of float' }));
          }
          if (S.zoom !== 'month' && t.owner) track.appendChild(h('div', { class: 'lbl', style: 'left:' + (bx + bw + 6 + (t.total_float > 0 && t.done_pct < 100 ? Math.max(0, x(t.late_finish) - x(t.finish)) : 0)) + 'px' }, t.owner));
        }
        row = h('div', { class: 'g-row' + (t.critical ? ' crit' : '') + (S.sel === t.id ? ' sel' : '') }, left, track);
      }
      body.appendChild(row);
    });
    // vertical lines
    var overlay = h('div', { style: 'position:absolute;top:0;bottom:0;left:420px;width:' + width + 'px;pointer-events:none' });
    overlay.appendChild(h('div', { class: 'vline today', style: 'left:' + x(v.project.status_date || v.today) + 'px' }, h('span', null, 'Status ' + fd(v.project.status_date || v.today))));
    var g = goLive();
    if (g && g.target) overlay.appendChild(h('div', { class: 'vline target', style: 'left:' + (x(g.target) + px) + 'px' }, h('span', null, 'Target ' + fd(g.target))));
    body.appendChild(overlay);
    // dependency links
    if (S.links) {
      var rowH = 30;
      var sv = svg('svg', { class: 'links', width: width, height: rows.length * rowH, style: 'left:420px' });
      v.tasks.forEach(function (t) {
        if (rowIndex[t.id] === undefined) return;
        t.preds.forEach(function (l) {
          var p = task(l.pred);
          if (!p || rowIndex[p.id] === undefined) return;
          var fromEnd = l.type === 'FS' || l.type === 'FF';
          var toEnd = l.type === 'FF' || l.type === 'SF';
          var x1 = fromEnd ? x(p.finish) + px : x(p.start);
          if (p.milestone) x1 = x(p.finish) + px / 2;
          var x2 = toEnd ? x(t.finish) + px : x(t.start);
          if (t.milestone) x2 = x(t.finish) + px / 2 - 7;
          var y1 = rowIndex[p.id] * rowH + 15, y2 = rowIndex[t.id] * rowH + 15;
          var mid = x1 + 6;
          var d = 'M' + x1 + ' ' + y1 + ' H' + mid + ' V' + (y2 - (y2 > y1 ? 0 : 0)) + ' H' + (x2 - 1);
          if (x2 < mid + 4) d = 'M' + x1 + ' ' + y1 + ' H' + mid + ' V' + (y1 + (y2 > y1 ? 13 : -13)) + ' H' + (x2 - 8) + ' V' + y2 + ' H' + (x2 - 1);
          sv.appendChild(svg('path', { d: d, class: (t.critical && p.critical) ? 'crit' : '' }));
          sv.appendChild(svg('path', { d: 'M' + (x2 - 5) + ' ' + (y2 - 3) + ' L' + (x2 - 1) + ' ' + y2 + ' L' + (x2 - 5) + ' ' + (y2 + 3), class: (t.critical && p.critical) ? 'crit' : '' }));
        });
      });
      body.appendChild(sv);
    }
    root.appendChild(body);
    setTimeout(function () { // scroll to the status date
      var view = $('view');
      if (view && view.scrollLeft === 0) view.scrollLeft = Math.max(0, x(v.project.status_date || v.today) - 260);
    }, 0);
    return root;
  }

  // ------------------------------------------------------------------ grid
  function grid() {
    var cols = [['id', 'ID'], ['name', 'Task'], ['phase', 'Phase'], ['owner', 'Owner'], ['duration', 'Days', 1], ['optimistic', 'Opt', 1], ['pessimistic', 'Pess', 1],
      ['start', 'Start'], ['finish', 'Finish'], ['total_float', 'Total float', 1], ['free_float', 'Free float', 1], ['criticality', 'Critical in', 1],
      ['preds', 'Predecessors'], ['variance', 'vs baseline', 1], ['done_pct', 'Done', 1]];
    var rows = S.plan.tasks.filter(function (t) { return !S.critOnly || t.critical; }).slice();
    var k = S.sort.key, dir = S.sort.dir;
    rows.sort(function (a, b) {
      var A = k === 'id' ? +a.id.replace(/\D/g, '') || a.id : a[k], B = k === 'id' ? +b.id.replace(/\D/g, '') || b.id : b[k];
      if (k === 'preds') { A = a.preds.length; B = b.preds.length; }
      if (A === null || A === undefined) A = -1e9; if (B === null || B === undefined) B = -1e9;
      return (A > B ? 1 : A < B ? -1 : 0) * dir;
    });
    var tbl = h('table', { class: 'grid' });
    var tr = h('tr');
    cols.forEach(function (c) {
      tr.appendChild(h('th', { class: c[2] ? 'num' : '', onclick: function () { S.sort = { key: c[0], dir: S.sort.key === c[0] ? -S.sort.dir : 1 }; renderView(); } },
        c[1] + (S.sort.key === c[0] ? (S.sort.dir > 0 ? ' ↑' : ' ↓') : '')));
    });
    tbl.appendChild(h('thead', null, tr));
    var tb = h('tbody');
    rows.forEach(function (t) {
      var status = t.done_pct >= 100 ? h('span', { class: 'pill done' }, 'done') : t.critical ? h('span', { class: 'pill crit' }, 'critical') : null;
      tb.appendChild(h('tr', { class: t.critical ? 'crit' : '', onclick: function () { openDrawer(t.id); } },
        h('td', null, h('span', { class: 'chip' + (t.critical ? ' crit' : '') }, t.id)),
        h('td', null, t.milestone ? '◆ ' : '', t.name, ' ', status),
        h('td', null, t.phase), h('td', null, t.owner),
        h('td', { class: 'num' }, t.duration), h('td', { class: 'num' }, t.optimistic), h('td', { class: 'num' }, t.pessimistic),
        h('td', null, fd(t.start, true)), h('td', null, fd(t.finish, true)),
        h('td', { class: 'num' }, t.done_pct >= 100 ? '–' : t.total_float), h('td', { class: 'num' }, t.done_pct >= 100 ? '–' : t.free_float),
        h('td', { class: 'num' }, t.done_pct >= 100 ? '–' : pct(t.criticality)),
        h('td', null, t.preds.map(function (l) { return l.pred + (l.type !== 'FS' || l.lag ? l.type + (l.lag ? (l.lag > 0 ? '+' : '') + l.lag : '') : ''); }).join(', ')),
        h('td', { class: 'num' }, t.variance === null ? '' : h('span', { class: t.variance > 0 ? 'delta-up' : t.variance < 0 ? 'delta-down' : '' }, (t.variance > 0 ? '+' : '') + t.variance + 'd')),
        h('td', { class: 'num' }, t.done_pct + '%')));
    });
    tbl.appendChild(tb);
    return tbl;
  }

  // ------------------------------------------------------------------ risk
  function risk() {
    var v = S.plan, wrap = h('div', { class: 'pad' }), g = goLive();
    var cols = h('div', { class: 'cols' });
    var left = h('div'), right = h('div');
    // histogram
    var hc = h('div', { class: 'card hist' }, h('h3', null, 'When will it really finish?'),
      h('div', { class: 'sub' }, v.forecast.n + ' simulated futures, each task drawn from its optimistic / most likely / pessimistic range. Bars: share finishing in each week.'));
    var W = 760, H = 220, hist = v.forecast.histogram;
    var sv = svg('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none' });
    if (hist.length) {
      var t0 = pd(hist[0][0]) - 14 * DAY, t1 = pd(hist[hist.length - 1][0]) + 14 * DAY;
      if (g && g.target) { t0 = Math.min(t0, pd(g.target) - 14 * DAY); t1 = Math.max(t1, pd(g.target) + 14 * DAY); }
      var maxv = Math.max.apply(null, hist.map(function (x) { return x[1]; }));
      var X = function (d) { return 20 + (d - t0) / (t1 - t0) * (W - 40); };
      var bw = Math.max(4, 7 * DAY / (t1 - t0) * (W - 40) - 3);
      hist.forEach(function (b) {
        var bh = b[1] / maxv * (H - 60);
        sv.appendChild(svg('rect', { x: X(pd(b[0])), y: H - 30 - bh, width: bw, height: bh, rx: 2, fill: 'rgba(52,211,153,0.55)' }));
      });
      var marks = [['P50', v.forecast.p50, '#a9b6c3'], ['P85', v.forecast.p85, '#fb7185'], ['Planned', v.finish, '#60a5fa']];
      marks.forEach(function (m, i) {
        var xx = X(pd(m[1]));
        sv.appendChild(svg('line', { x1: xx, x2: xx, y1: 18, y2: H - 30, stroke: m[2], 'stroke-width': 1.5, 'stroke-dasharray': '4 3' }));
        var tx = svg('text', { x: xx + 4, y: 14 + i * 12, fill: m[2], 'font-size': 11 }); tx.textContent = m[0] + ' ' + fd(m[1]); sv.appendChild(tx);
      });
      for (var mm = t0; mm < t1; mm += 14 * DAY) {
        var lt = svg('text', { x: X(mm), y: H - 10, fill: '#74828f', 'font-size': 10 }); lt.textContent = fd(new Date(mm).toISOString().slice(0, 10)); sv.appendChild(lt);
      }
    }
    hc.appendChild(sv);
    hc.appendChild(h('div', { class: 'sub', style: 'margin:8px 0 0' }, 'Whole-plan finish (including any hypercare after go-live). P50 ' + fd(v.forecast.p50, true) + ' · P85 ' + fd(v.forecast.p85, true) + ' · P95 ' + fd(v.forecast.p95, true) + '.'));
    left.appendChild(hc);
    // milestones table
    var mt = h('table', { class: 'ms' }, h('thead', null, h('tr', null, ['Milestone', 'Planned', 'P50', 'P85', 'P95', 'Target', 'Odds'].map(function (c) { return h('th', null, c); }))));
    var mb = h('tbody');
    v.milestones.forEach(function (m) {
      mb.appendChild(h('tr', { onclick: function () { openDrawer(m.id); }, style: 'cursor:pointer' }, h('td', null, h('span', { class: 'chip' }, m.id), m.name), h('td', null, fd(m.planned)),
        h('td', null, fd(m.p50)), h('td', null, fd(m.p85)), h('td', null, fd(m.p95)), h('td', null, m.target ? fd(m.target) : '–'),
        h('td', { style: 'font-weight:700;color:' + (m.odds === null ? 'var(--muted)' : m.odds >= 0.7 ? 'var(--accent)' : m.odds >= 0.4 ? 'var(--amber)' : 'var(--crit)') }, pct(m.odds))));
    });
    mt.appendChild(mb);
    left.appendChild(h('div', { class: 'card' }, h('h3', null, 'Milestones'), h('div', { class: 'sub' }, 'Planned = the critical-path date if every estimate is right. P85 = 85 in 100 simulated futures land on or before it.'), mt));
    // criticality
    var cc = h('div', { class: 'card' }, h('h3', null, 'What drives the date'), h('div', { class: 'sub' }, 'Criticality index: the share of simulated futures in which each task was on the critical path.'));
    v.tasks.filter(function (t) { return !t.milestone && t.done_pct < 100; }).sort(function (a, b) { return b.criticality - a.criticality; }).slice(0, 10).forEach(function (t) {
      cc.appendChild(h('div', { class: 'crow', onclick: function () { openDrawer(t.id); } }, h('span', { class: 'chip' + (t.critical ? ' crit' : '') }, t.id),
        h('span', { style: 'white-space:nowrap;overflow:hidden;text-overflow:ellipsis' }, t.name), h('div', { class: 'cb' }, h('i', { style: 'width:' + Math.round(t.criticality * 100) + '%' })), h('span', { style: 'text-align:right' }, pct(t.criticality))));
    });
    right.appendChild(cc);
    // suggestions
    var sc = h('div', { class: 'card' }, h('h3', null, 'Recovery options'), h('div', { class: 'sub' }, 'Code tried shortening each critical task by a quarter and overlapping each critical hand-off, then re-ran the plan. Best first.'));
    if (!v.suggestions.length) sc.appendChild(h('div', { class: 'sub' }, 'Nothing on the critical path can be shortened or overlapped.'));
    v.suggestions.forEach(function (c) {
      sc.appendChild(h('div', { class: 'opt' }, h('div', { class: 'ot' }, h('div', null, c.title), h('div', { class: 'oh' }, c.how + ' New finish ' + fd(c.new_finish) + ', P85 ' + fd(c.p85) + '.')),
        h('div', { class: 'save' }, '−' + c.days_saved + 'd'), h('button', { class: 'btn small', onclick: function () { whatif(c.edits, true); } }, 'Try it')));
    });
    right.appendChild(sc);
    cols.appendChild(left); cols.appendChild(right); wrap.appendChild(cols);
    return wrap;
  }

  // ------------------------------------------------------------------ brief
  function briefView() {
    var wrap = h('div', { class: 'pad brief' });
    if (!S.brief) {
      wrap.appendChild(h('div', { class: 'card' }, h('span', { class: 'spin' }), ' Writing the schedule brief…'));
      if (!S.briefLoading) {
        S.briefLoading = true;
        var pid = S.pid, epoch = S.epoch;
        api('GET', 'brief/' + encodeURIComponent(pid)).then(function (b) { if (epoch !== S.epoch) return; S.briefLoading = false; if (pid === S.pid) { S.brief = b; if (S.tab === 'brief') renderView(); } })
          .catch(function (e) { if (epoch !== S.epoch) return; S.briefLoading = false; toast(e.message, true); });
      }
      return wrap;
    }
    var b = S.brief;
    var mode = { claude: 'Written by Claude, every number checked against the schedule', saved: 'Saved Claude example (demo), checked like a live answer', rules: 'Computed summary (no Claude)' }[b.mode];
    var card = h('div', { class: 'card' }, h('div', { class: 'eyebrow' }, mode), h('div', { class: 'headline' }, b.headline), h('p', null, b.summary));
    if (b.note) card.appendChild(h('div', { class: 'note' }, b.note));
    if (S.plan.scenario.length) card.appendChild(h('div', { class: 'note' }, 'This brief describes the plan without your what-if changes.'));
    if (S.status.ai === 'live') card.appendChild(h('button', { class: 'btn small', onclick: function () {
      var epoch = S.epoch; S.brief = null; S.briefLoading = true; renderView(); api('POST', 'brief/' + encodeURIComponent(S.pid), {}).then(function (x) { if (epoch !== S.epoch) return; S.briefLoading = false; S.brief = x; renderView(); }).catch(function (e) { if (epoch !== S.epoch) return; S.briefLoading = false; toast(e.message, true); });
    } }, 'Regenerate'));
    wrap.appendChild(card);
    var cols = h('div', { class: 'cols' });
    var l = h('div'), r = h('div');
    l.appendChild(h('div', { class: 'card' }, h('h3', null, 'The critical path'), h('p', null, linkify(b.critical_path)),
      h('div', null, S.plan.critical_path.map(function (id) { return h('span', { class: 'chip crit', onclick: function () { openDrawer(id); } }, id); }))));
    var rc = h('div', { class: 'card' }, h('h3', null, 'Risks'));
    (b.risks || []).forEach(function (x) {
      var t = task(x.task_id);
      rc.appendChild(h('div', { class: 'risk-item' }, h('span', { class: 'chip crit', onclick: function () { openDrawer(x.task_id); } }, x.task_id), ' ', h('b', null, t ? t.name : ''),
        h('div', { style: 'color:var(--text-2);margin-top:4px' }, x.why), x.quote ? h('div', { class: 'quote' }, '“' + x.quote + '”') : null));
    });
    l.appendChild(rc);
    var oc = h('div', { class: 'card' }, h('h3', null, 'Recommended'));
    (b.recommendations || []).forEach(function (x) {
      var c = S.plan.suggestions.find(function (s) { return s.id === x.option_id; });
      oc.appendChild(h('div', { class: 'opt' }, h('div', { class: 'ot' }, h('div', null, c ? c.title : x.option_id), h('div', { class: 'oh' }, x.why)),
        c ? h('div', { class: 'save' }, '−' + c.days_saved + 'd') : null, c ? h('button', { class: 'btn small', onclick: function () { whatif(c.edits, true); } }, 'Try it') : null));
    });
    r.appendChild(oc);
    if ((b.talking_points || []).length) r.appendChild(h('div', { class: 'card' }, h('h3', null, 'For the next client call'), h('ul', { class: 'tp' }, b.talking_points.map(function (t) { return h('li', null, t); }))));
    if ((b.trace || []).length) r.appendChild(h('div', { class: 'card' }, h('h3', null, 'What Claude checked'), h('div', { class: 'trace' }, b.trace.map(function (t) { return t.tool + '(' + JSON.stringify(t.input) + ')\n'; }).join(''))));
    cols.appendChild(l); cols.appendChild(r); wrap.appendChild(cols);
    return wrap;
  }
  function linkify(text) {
    var out = [], re = /\b(T\d+|[A-Z][A-Z0-9]{1,9}-\d+)\b/g, last = 0, m;
    text = text || '';
    while ((m = re.exec(text))) {
      out.push(text.slice(last, m.index));
      var id = m[1];
      if (task(id)) out.push(h('span', { class: 'chip', onclick: (function (i) { return function () { openDrawer(i); }; })(id) }, id)); else out.push(id);
      last = m.index + id.length;
    }
    out.push(text.slice(last));
    return out;
  }

  // ------------------------------------------------------------------ drawer
  function openDrawer(id) {
    var t = task(id);
    if (!t) return;
    S.sel = id;
    var d = clear($('drawer'));
    $('drawer').classList.remove('hidden'); $('app').classList.add('with-drawer');
    d.appendChild(h('div', { style: 'display:flex;justify-content:space-between;align-items:center' },
      h('span', { class: 'chip' + (t.critical ? ' crit' : '') }, t.id + (t.critical ? ' · critical' : '')), h('button', { class: 'btn small ghost', onclick: closeDrawer }, 'Close')));
    d.appendChild(h('h2', null, t.name));
    d.appendChild(h('div', { style: 'color:var(--muted);font-size:12px' }, (t.phase || '') + (t.owner ? ' · ' + t.owner : '')));
    d.appendChild(h('div', { class: 'dl' },
      dl('Start', fd(t.start, true)), dl('Finish', fd(t.finish, true)), dl('Total float', t.done_pct >= 100 ? '–' : t.total_float + ' days'),
      dl('Free float', t.done_pct >= 100 ? '–' : t.free_float + ' days'), dl('Critical in', t.done_pct >= 100 ? '–' : pct(t.criticality) + ' of runs'),
      dl('Late finish', fd(t.late_finish, true)), t.target ? dl('Target', fd(t.target, true)) : null, t.baseline_finish ? dl('Baseline', fd(t.baseline_finish, true)) : null));
    var ml = h('input', { type: 'number', min: 0, step: 0.5, value: t.duration }), op = h('input', { type: 'number', min: 0, step: 0.5, value: t.optimistic }),
      pe = h('input', { type: 'number', min: 0, step: 0.5, value: t.pessimistic }), pr = h('input', { type: 'number', min: 0, max: 100, step: 5, value: t.done_pct });
    if (!t.milestone) {
      d.appendChild(h('div', { class: 'section-t' }, 'Estimate (working days)'));
      d.appendChild(h('div', { class: 'field' }, h('div', null, h('label', null, 'Optimistic'), op), h('div', null, h('label', null, 'Most likely'), ml), h('div', null, h('label', null, 'Pessimistic'), pe)));
      d.appendChild(h('div', { class: 'field' }, h('div', null, h('label', null, 'Done %'), pr), h('div'), h('div')));
    }
    d.appendChild(h('div', { class: 'section-t' }, 'Waits on'));
    var removed = {};
    t.preds.forEach(function (l) {
      var p = task(l.pred);
      var row = h('div', { class: 'link-row' }, h('span', { class: 'chip', onclick: function () { openDrawer(l.pred); } }, l.pred), h('span', null, p ? p.name : ''),
        h('span', { style: 'color:var(--muted);font-size:12px' }, l.type + (l.lag ? (l.lag > 0 ? '+' : '') + l.lag + 'd' : '')),
        h('button', { class: 'x', title: 'Remove this link (what-if)', onclick: function () { removed[l.pred] = !removed[l.pred]; row.style.opacity = removed[l.pred] ? 0.35 : 1; } }, '×'));
      d.appendChild(row);
    });
    if (!t.preds.length) d.appendChild(h('div', { style: 'color:var(--muted);font-size:13px' }, 'Nothing: it can start at the project start.'));
    var sel = h('select', null, h('option', { value: '' }, 'Add a predecessor…'));
    S.plan.tasks.forEach(function (o) { if (o.id !== t.id) sel.appendChild(h('option', { value: o.id }, o.id + ' ' + o.name)); });
    var typ = h('select', null, ['FS', 'SS', 'FF', 'SF'].map(function (x) { return h('option', { value: x }, x); }));
    var lag = h('input', { type: 'number', value: 0, step: 1, title: 'lag in working days' });
    d.appendChild(h('div', { class: 'add-link' }, sel, typ, lag, h('span')));
    if (t.successors.length) {
      d.appendChild(h('div', { class: 'section-t' }, 'Feeds into'));
      d.appendChild(h('div', null, t.successors.map(function (s) { return h('span', { class: 'chip', onclick: function () { openDrawer(s); } }, s + ' ' + (task(s) ? task(s).name : '')); })));
    }
    if (t.notes) { d.appendChild(h('div', { class: 'section-t' }, 'Notes')); d.appendChild(h('div', { class: 'notes' }, t.notes)); }
    if (t.basis) { d.appendChild(h('div', { class: 'section-t' }, 'From the brief')); d.appendChild(h('div', { class: 'quote' }, '“' + t.basis + '”')); }
    d.appendChild(h('div', { class: 'drawer-actions' }, h('button', { class: 'btn primary', onclick: function () {
      var edits = [];
      if (!t.milestone) {
        var nm = +ml.value, no = +op.value, np = +pe.value;
        if (nm !== t.duration || no !== t.optimistic || np !== t.pessimistic) edits.push({ op: 'duration', task: t.id, value: nm, optimistic: Math.min(no, nm), pessimistic: Math.max(np, nm) });
        if (+pr.value !== t.done_pct) edits.push({ op: 'progress', task: t.id, value: +pr.value });
      }
      Object.keys(removed).forEach(function (k) { if (removed[k]) edits.push({ op: 'remove_link', task: t.id, pred: k }); });
      if (sel.value) edits.push({ op: 'add_link', task: t.id, pred: sel.value, type: typ.value, lag: +lag.value || 0 });
      if (!edits.length) { toast('Change an estimate or a link first.'); return; }
      whatif(edits, true);
    } }, 'Run what-if'), h('button', { class: 'btn ghost', onclick: function () { ask('What if ' + t.id + ' takes 5 days longer?'); } }, 'Ask: +5 days?')));
    if (S.tab === 'gantt') renderView();
  }
  function dl(k, v) { return h('div', null, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v)); }
  function closeDrawer() {
    S.sel = null; $('drawer').classList.add('hidden'); $('app').classList.remove('with-drawer');
    if (S.plan && S.tab === 'gantt') renderView();
  }

  // ------------------------------------------------------------------ actions
  function whatif(edits, append) {
    var epoch = S.epoch;
    return api('POST', 'whatif/' + encodeURIComponent(S.pid), { edits: edits, append: append }).then(function (v) {
      if (epoch !== S.epoch) return;
      S.planSeq++; S.plan = v; render(); renderSide();
      if (edits.length) toast('What-if applied. The plan above shows the scenario; Discard to go back.');
      loadStatus();
    }).catch(function (e) { toast(e.message, true); });
  }
  function commit() {
    var epoch = S.epoch;
    api('POST', 'commit/' + encodeURIComponent(S.pid), {}).then(function (v) { if (epoch !== S.epoch) return; S.epoch++; hideAnswer(); S.briefLoading = false; S.brief = null; setPlan(v); toast('Applied to the plan.'); })
      .catch(function (e) { toast(e.message, true); });
  }
  function doExport(fmt) {
    api('POST', 'export/' + encodeURIComponent(S.pid) + '/' + fmt, {}).then(function (r) {
      var a = h('a', { href: r.url, download: '' }); document.body.appendChild(a); a.click(); a.remove();
      toast('Exported to ' + r.file);
    }).catch(function (e) { toast(e.message, true); });
  }
  function hideAnswer() { $('answer').classList.add('hidden'); }
  function ask(q) {
    q = (q || '').trim();
    if (!q || !S.pid) return;
    var epoch = S.epoch, seq = ++S.askSeq;
    $('ask-input').value = q;
    var box = clear($('answer')); box.classList.remove('hidden');
    box.appendChild(h('div', { class: 'a-body' }, h('span', { class: 'spin' }), ' Thinking about “' + q + '”…'));
    api('POST', 'ask', { plan: S.pid, question: q }).then(function (r) {
      if (epoch !== S.epoch || seq !== S.askSeq) return;
      clear(box);
      var meta = { claude: 'Claude, checked against the schedule', saved: 'Saved Claude example (demo)', rules: 'Computed by the schedule engine' }[r.mode] || '';
      var body = h('div', { class: 'a-body' }, h('div', null, linkify(r.answer)),
        h('div', null, (r.task_ids || []).map(function (id) { return h('span', { class: 'chip', onclick: function () { openDrawer(id); } }, id); })),
        h('div', { class: 'a-meta' }, meta + (r.note ? ' · ' + r.note : '')));
      box.appendChild(body);
      if (r.what_if) box.appendChild(h('button', { class: 'btn small primary', onclick: function () { whatif(r.what_if, true); hideAnswer(); } }, 'Show on the plan'));
      box.appendChild(h('button', { class: 'btn small ghost', onclick: hideAnswer }, '×'));
    }).catch(function (e) { if (epoch !== S.epoch || seq !== S.askSeq) return; clear(box).appendChild(h('div', { class: 'a-body' }, e.message)); });
  }

  // ------------------------------------------------------------------ modals
  function closeModal() { $('modal').classList.add('hidden'); clear($('modal')); }
  function modal(content) {
    var m = clear($('modal')); m.classList.remove('hidden');
    var dlg = h('div', { class: 'dialog' }, content);
    m.appendChild(dlg);
    m.onclick = function (e) { if (e.target === m) closeModal(); };
    return dlg;
  }
  function openNewPlan() {
    var name = h('input', { type: 'text', placeholder: 'Plan name, e.g. Member app' }), client = h('input', { type: 'text', placeholder: 'Client' });
    var start = h('input', { type: 'date', value: (S.plan && S.plan.today) || new Date().toISOString().slice(0, 10) });
    var brief = h('textarea', { rows: 12, placeholder: 'Describe the project in plain English: what it is, the features (one per line with a dash), systems to integrate, data to migrate, and any deadline.' });
    if (S.status && S.status.demo_brief) { brief.value = S.status.demo_brief; name.value = 'Member app'; client.value = 'Copperline Fitness'; }
    var go = h('button', { class: 'btn primary' }, 'Build the plan');
    go.addEventListener('click', function () {
      go.disabled = true; go.textContent = 'Building…';
      api('POST', 'generate', { brief: brief.value, name: name.value, client: client.value, start: start.value }).then(function (r) {
        closeModal();
        toast('Plan built: ' + r.tasks + ' tasks (' + ({ claude: 'Claude', saved: 'saved Claude example', rules: 'rule-based template' }[r.mode]) + ').' + (r.notes.length ? ' ' + r.notes[0] : ''));
        return loadStatus().then(function () { selectPlan(r.id); });
      }).catch(function (e) { go.disabled = false; go.textContent = 'Build the plan'; toast(e.message, true); });
    });
    modal([h('h2', null, 'New plan from a brief'),
      h('div', { class: 'sub' }, 'Write it the way you would brief a planner. You get a work breakdown with three-point estimates and dependencies, scheduled on the critical path and simulated. ' +
        (S.status.ai === 'live' ? 'Claude drafts it; code checks every link and estimate.' : S.status.ai === 'saved' ? 'Demo: the example brief uses a saved Claude plan; other text uses the rule-based template.' : 'Without a key, the rule-based template is used.')),
      h('div', { class: 'row2' }, h('div', null, h('span', { class: 'lab' }, 'Plan name'), name), h('div', null, h('span', { class: 'lab' }, 'Client'), client), h('div', null, h('span', { class: 'lab' }, 'Start'), start)),
      h('span', { class: 'lab' }, 'Brief'), brief,
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Cancel'), go)]);
    brief.focus();
  }
  function openImport() {
    var file = h('input', { type: 'file', accept: '.csv,.json,.xml' });
    var status = h('div', { class: 'sub' });
    file.addEventListener('change', function () {
      var f = file.files[0];
      if (!f) return;
      if (f.size > 1800000) { toast('That file is too large (limit about 1.8 MB).', true); return; }
      var rd = new FileReader();
      rd.onload = function () {
        status.textContent = 'Importing…';
        api('POST', 'import', { filename: f.name, content: String(rd.result) }).then(function (r) {
          closeModal(); toast('Imported ' + r.tasks + ' tasks from ' + r.source + '.');
          return loadStatus().then(function () { selectPlan(r.id); });
        }).catch(function (e) { status.textContent = ''; toast(e.message, true); });
      };
      rd.readAsText(f);
    });
    var jira = h('button', { class: 'btn' }, S.status.demo ? 'Import from Jira (demo fixture)' : 'Import from Jira' + (S.status.jira.project ? ' (' + S.status.jira.project + ')' : ''));
    if (!S.status.jira.configured) { jira.disabled = true; jira.title = 'Add [connector:jira] to settings.ini and JIRA_API_TOKEN to .env'; }
    jira.addEventListener('click', function () {
      jira.disabled = true; jira.textContent = 'Reading Jira (read-only)…';
      api('POST', 'import/jira', {}).then(function (r) {
        closeModal(); toast('Imported ' + r.tasks + ' issues from ' + r.source + '.');
        return loadStatus().then(function () { selectPlan(r.id); });
      }).catch(function (e) { jira.disabled = false; toast(e.message, true); });
    });
    modal([h('h2', null, 'Import a plan'),
      h('div', { class: 'sub' }, 'Microsoft Project MSPDI XML (native Primavera XML/XER is unsupported), a CSV, or this tool\'s JSON. Files are imported locally. With live Claude enabled, plan context is sent to Anthropic when generating a brief or answer.'),
      h('div', { class: 'drop' }, file, h('div', { style: 'margin-top:10px;font-size:12px' }, 'Templates: ', h('a', { href: '/templates/tasks_template.csv', style: 'color:var(--accent)' }, 'tasks_template.csv'), ' · ',
        h('a', { href: '/templates/plan_template.json', style: 'color:var(--accent)' }, 'plan_template.json'))), status,
      h('div', { class: 'section-t' }, 'Or read from Jira'),
      h('div', { class: 'sub' }, 'Epics become phases, issues become tasks (estimate or story points), and "is blocked by" links become dependencies. Read-only: nothing in Jira is changed.'),
      jira, h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Close'))]);
  }

  boot();
})();
