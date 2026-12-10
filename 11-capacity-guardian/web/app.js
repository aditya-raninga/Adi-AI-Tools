/* Capacity Guardian web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (h() builds text nodes); innerHTML is never used.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab,
 * and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'capacityguardian.session';
  var S = { token: '', status: null, b: null, tab: 'grid', role: 'all', after: false, mode: 'pct', sel: null, picked: {}, brief: null, briefLoading: false };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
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
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function toast(m, err) { var t = $('toast'); t.textContent = m; t.className = 'toast' + (err ? ' err' : ''); clearTimeout(toast._t); toast._t = setTimeout(function () { t.className = 'toast hidden'; }, err ? 6000 : 3500); }
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function pd(s) { var p = s.split('-'); return new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])); }
  function fd(s) { if (!s) return '–'; var d = pd(s); return d.getUTCDate() + ' ' + MON[d.getUTCMonth()]; }
  function addDays(s, n) { var d = pd(s); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
  function heat(p) {
    if (p === null || p === undefined) return 'transparent';
    if (p > 100.5) return 'rgba(239,68,68,' + Math.min(0.95, 0.55 + (p - 100) / 120) + ')';
    if (p >= 90) return 'rgba(249,115,22,0.75)';
    if (p >= 70) return 'rgba(34,197,94,' + (0.35 + (p - 70) / 80) + ')';
    if (p >= 1) return 'rgba(59,130,246,' + (0.18 + p / 160) + ')';
    return 'rgba(255,255,255,0.03)';
  }
  function proj(id) { return S.b.projects.find(function (p) { return p.id === id; }) || { name: id, color: '#64748b', client: '' }; }
  function person(id) { return S.b.people.find(function (p) { return p.id === id; }); }

  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || ''), tm = /[#&]tab=(\w+)/.exec(location.hash || '');
    if (tm) S.tab = tm[1];
    if (/[#&]after=1/.test(location.hash || '')) S.after = true;
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    if (!S.token) { $('view').appendChild(h('div', { class: 'pad' }, 'Open the link printed in the terminal (it contains this session\'s key).')); return; }
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); ask($('ask-input').value); });
    $('btn-add').addEventListener('click', function () { bookingForm(null, null); });
    $('btn-undo').addEventListener('click', function () { api('POST', 'undo', {}).then(function () { toast('Undone.'); reload(); }); });
    $('btn-export').addEventListener('click', function () { api('POST', 'export', {}).then(function (r) { var a = h('a', { href: r.url, download: '' }); document.body.appendChild(a); a.click(); a.remove(); toast('Exported to ' + r.file); }).catch(function (e) { toast(e.message, true); }); });
    $('btn-import').addEventListener('click', openImport);
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (b) { b.addEventListener('click', function () { setTab(b.getAttribute('data-tab')); }); });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') { closeDrawer(); closeModal(); }
    });
    api('GET', 'status').then(function (st) { S.status = st; badge(); return reload(); }).catch(function (e) { toast(e.message, true); });
  }
  function badge() {
    var b = $('ai-badge'), ai = S.status.ai;
    b.className = 'badge ' + (ai === 'live' ? 'live' : ai === 'saved' ? 'saved' : '');
    b.textContent = ai === 'live' ? 'Claude live' : ai === 'saved' ? 'AI: saved example' : 'AI off · maths only';
  }
  function reload() {
    return api('GET', 'board').then(function (b) { S.b = b; S.brief = null; render(); });
  }
  function setTab(t) {
    S.tab = t;
    Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (x) { x.classList.toggle('on', x.getAttribute('data-tab') === t); });
    render();
  }

  function render() {
    var b = S.b;
    setTab0();
    $('t-name').textContent = b.team;
    $('t-sub').textContent = (S.status.demo ? 'Demo · ' : '') + b.people.length + ' people · ' + b.projects.length + ' projects · ' + b.weeks.length + ' weeks from ' + fd(b.weeks[0].start);
    $('btn-undo').disabled = !b.can_undo;
    renderSide(); renderKpis(); renderTools(); renderView();
  }
  function setTab0() { Array.prototype.forEach.call($('tabs').querySelectorAll('button[data-tab]'), function (x) { x.classList.toggle('on', x.getAttribute('data-tab') === S.tab); }); }

  function renderSide() {
    var roles = ['all'].concat(Array.from(new Set(S.b.people.map(function (p) { return p.role; }))));
    var box = clear($('roles'));
    roles.forEach(function (r) { box.appendChild(h('button', { class: 'rolechip' + (S.role === r ? ' on' : ''), onclick: function () { S.role = r; render(); } }, r === 'all' ? 'Everyone' : r)); });
    var al = clear($('alerts'));
    if (!S.b.alerts.length) al.appendChild(h('div', { style: 'color:var(--muted);font-size:12px;padding:4px 8px' }, 'No alerts.'));
    S.b.alerts.forEach(function (a) {
      var p = person(a.person);
      var title = { overload: 'Over capacity', time_off: 'Booked on days off', bench: 'Spare capacity' }[a.kind];
      al.appendChild(h('button', { class: 'alert ' + a.kind, onclick: function () { S.tab = 'grid'; render(); openCell(a.person, Math.max(0, S.b.weeks.findIndex(function (w) { return w.start === (a.worst_week || a.weeks[0]); }))); } },
        h('b', null, (p ? p.name : a.person) + ' · ' + title), a.text));
    });
    var foot = clear($('side-foot'));
    foot.appendChild(h('div', null, S.status.demo ? 'Demo: Brightwork Studio (fictional). Changes last for this session.' : 'Saved in my_data/team.json'));
    (S.status.suggested_questions || []).forEach(function (q) { foot.appendChild(h('span', { class: 'chip', onclick: function () { ask(q); } }, q)); });
  }

  function kpi(k, v, d, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v), h('div', { class: 'd' }, d)); }
  function renderKpis() {
    var b = S.b, box = clear($('kpis')), w0 = b.weeks[0], w1 = b.weeks[1] || w0;
    var over = b.alerts.filter(function (a) { return a.kind === 'overload'; }).length;
    var spare = 0, tent = 0;
    b.people.forEach(function (p) { p.cells.slice(0, 4).forEach(function (c) { spare += Math.max(0, c.capacity - c.booked); }); p.cells.forEach(function (c) { tent += c.tentative; }); });
    box.appendChild(kpi('Team this week', (w0.pct === null ? '–' : Math.round(w0.pct) + '%'), Math.round(w0.booked) + ' of ' + Math.round(w0.capacity) + ' hours booked', w0.pct > 100 ? 'bad' : w0.pct > 85 ? 'warn' : 'good'));
    box.appendChild(kpi('Next week', (w1.pct === null ? '–' : Math.round(w1.pct) + '%'), Math.round(w1.booked) + ' of ' + Math.round(w1.capacity) + ' hours'));
    box.appendChild(kpi('Over capacity', over + ' people', 'at least one week above ' + b.threshold + '%', over ? 'bad' : 'good'));
    box.appendChild(kpi('Hours over the limit', Math.round(b.rebalance.before_over) + ' → ' + Math.round(b.rebalance.after_over), 'before → after the rebalance', b.rebalance.after_over > 0 ? 'warn' : 'good'));
    box.appendChild(kpi('Spare, next 4 weeks', Math.round(spare) + ' h', Math.round(tent) + ' h tentative bookings'));
  }
  function renderTools() {
    var box = clear($('tab-tools'));
    if (S.tab === 'grid') {
      var cb = h('input', { type: 'checkbox' }); cb.checked = S.after; cb.addEventListener('change', function () { S.after = cb.checked; renderView(); });
      var cm = h('input', { type: 'checkbox' }); cm.checked = S.mode === 'hours'; cm.addEventListener('change', function () { S.mode = cm.checked ? 'hours' : 'pct'; renderView(); });
      box.appendChild(h('label', { class: 'toggle' }, cb, 'After rebalance'));
      box.appendChild(h('label', { class: 'toggle' }, cm, 'Show hours'));
      box.appendChild(h('span', { class: 'legend' }, h('span', null, h('i', { style: 'background:rgba(59,130,246,.55)' }), 'under 70%'), h('span', null, h('i', { style: 'background:rgba(34,197,94,.75)' }), 'healthy'),
        h('span', null, h('i', { style: 'background:rgba(249,115,22,.75)' }), '90%+'), h('span', null, h('i', { style: 'background:rgba(239,68,68,.85)' }), 'over')));
    }
  }
  function renderView() {
    var v = clear($('view'));
    if (S.tab === 'grid') v.appendChild(grid());
    else if (S.tab === 'projects') v.appendChild(projects());
    else if (S.tab === 'rebalance') v.appendChild(rebalanceView());
    else v.appendChild(briefView());
  }

  // ------------------------------------------------------------------ heat grid
  function grid() {
    var b = S.b, tbl = h('table', { class: 'heat' });
    var head = h('tr', null, h('th', { class: 'who' }, 'Person'));
    b.weeks.forEach(function (w) { head.appendChild(h('th', null, 'w/c ' + fd(w.start), h('span', { class: 'tp' }, w.pct === null ? '' : Math.round(w.pct) + '% team'))); });
    tbl.appendChild(h('thead', null, head));
    var tb = h('tbody'), lastRole = null;
    b.people.filter(function (p) { return S.role === 'all' || p.role === S.role; }).slice().sort(function (a, c) { return a.role < c.role ? -1 : a.role > c.role ? 1 : 0; }).forEach(function (p) {
      if (p.role !== lastRole) { lastRole = p.role; tb.appendChild(h('tr', { class: 'grp' }, h('td', { colspan: b.weeks.length + 1 }, p.role))); }
      var tr = h('tr', null, h('td', { class: 'who', onclick: function () { openCell(p.id, null); } }, h('b', null, p.name), h('span', null, p.weekly_hours + 'h/wk' + (p.skills.length ? ' · also ' + p.skills.join(', ') : ''))));
      p.cells.forEach(function (c, i) {
        var pct = S.after ? c.after_pct : c.pct;
        var off = c.capacity <= 0;
        var cell = h('div', { class: 'cell' + (off && c.booked <= 0 ? ' off' : '') + (S.sel && S.sel.p === p.id && S.sel.w === i ? ' sel' : ''), style: off && c.booked <= 0 ? '' : 'background:' + heat(pct),
          title: p.name + ', w/c ' + fd(b.weeks[i].start) + '\n' + c.booked + 'h booked of ' + c.capacity + 'h' + (c.off.length ? '\nOff: ' + c.off.join(', ') : ''),
          onclick: function () { openCell(p.id, i); } });
        if (off && c.booked <= 0) cell.appendChild(h('span', { class: 'h' }, 'off'));
        else {
          cell.appendChild(h('span', { class: 'p' }, S.mode === 'hours' ? Math.round(S.after ? (pct || 0) * c.capacity / 100 : c.booked) + 'h' : (pct === null ? '!' : (pct >= 999 ? 'off' : Math.round(pct) + '%'))));
          cell.appendChild(h('span', { class: 'h' }, S.mode === 'hours' ? 'of ' + Math.round(c.capacity) : Math.round(c.booked) + '/' + Math.round(c.capacity) + 'h'));
          var strip = h('div', { class: 'strip' }), tot = c.booked || 1;
          Object.keys(c.by_project).forEach(function (k) { strip.appendChild(h('i', { style: 'width:' + (100 * c.by_project[k] / tot) + '%;background:' + proj(k).color })); });
          cell.appendChild(strip);
        }
        if (c.conflict > 0) cell.appendChild(h('span', { class: 'flag', title: 'Booked on days off' }, '⚠'));
        if (c.tentative > 0) cell.appendChild(h('span', { class: 'tent', title: c.tentative + 'h tentative' }));
        tr.appendChild(h('td', null, cell));
      });
      tb.appendChild(tr);
    });
    var tot = h('tr', { class: 'total' }, h('td', { class: 'who' }, 'Team'));
    b.weeks.forEach(function (w) { tot.appendChild(h('td', null, Math.round(w.booked) + ' / ' + Math.round(w.capacity) + 'h')); });
    tb.appendChild(tot);
    tbl.appendChild(tb);
    return tbl;
  }

  // ------------------------------------------------------------------ projects
  function projects() {
    var b = S.b, wrap = h('div', { class: 'pad' });
    var card = h('div', { class: 'card' }, h('h3', null, 'Demand by project'), h('div', { class: 'sub' }, 'Hours booked per week. Tentative work is included; hover a bar for the number.'));
    var max = 1;
    Object.keys(b.demand).forEach(function (k) { b.demand[k].forEach(function (x) { if (x > max) max = x; }); });
    var tbl = h('table', { class: 'plain' });
    var hr = h('tr', null, h('th', null, 'Project'), h('th', null, 'Client'), h('th', null, 'Due'));
    b.weeks.forEach(function (w) { hr.appendChild(h('th', null, fd(w.start))); });
    hr.appendChild(h('th', null, 'Total'));
    tbl.appendChild(h('thead', null, hr));
    var tb = h('tbody');
    b.projects.forEach(function (p) {
      var row = b.demand[p.id] || [], total = row.reduce(function (a, x) { return a + x; }, 0);
      var tr = h('tr', null, h('td', null, h('span', { class: 'sw', style: 'background:' + p.color }), p.name, p.priority === 'high' ? h('span', { class: 'pill high' }, 'high') : null,
        p.tentative ? h('span', { class: 'pill' }, 'tentative') : null, p.flexible ? h('span', { class: 'pill' }, 'flexible') : null), h('td', null, p.client || 'Internal'), h('td', null, p.deadline ? fd(p.deadline) : ''));
      row.forEach(function (x) { tr.appendChild(h('td', null, x > 0 ? h('div', { class: 'bar', title: x + 'h', style: 'background:' + p.color + ';opacity:' + (0.35 + 0.65 * x / max) }, Math.round(x)) : '')); });
      tr.appendChild(h('td', { style: 'font-weight:700' }, Math.round(total) + 'h'));
      tb.appendChild(tr);
    });
    tbl.appendChild(tb); card.appendChild(tbl); wrap.appendChild(card);
    return wrap;
  }

  // ------------------------------------------------------------------ rebalance
  function moveText(m) {
    var g = person(m.person), r = person(m.to), p = proj(m.project);
    if (m.kind === 'reassign') return [m.hours + 'h of ' + p.name + ': ' + (g ? g.name : m.person) + ' → ' + (r ? r.name : m.to)];
    if (m.kind === 'delay') return [m.hours + 'h of ' + p.name + ' for ' + (g ? g.name : '') + ': w/c ' + fd(m.week) + ' → w/c ' + fd(m.to_week)];
    return [m.hours + 'h for ' + (g ? g.name : '') + ' on ' + p.name + ' still need outside help'];
  }
  function rebalanceView() {
    var b = S.b, rb = b.rebalance, wrap = h('div', { class: 'pad' });
    var notes = {};
    if (S.brief) (S.brief.moves || []).forEach(function (x) { notes[x.move_id] = x; });
    var applicable = rb.moves.filter(function (m) { return m.kind !== 'help'; });
    var card = h('div', { class: 'card' }, h('h3', null, 'Rebalance plan'),
      h('div', { class: 'sub' }, 'An exact min-cost flow, week by week: hand work to someone who can do the role (cheapest if they are already on the project), push flexible work later, and only then outside help. Moves under the smallest-move setting are skipped.'),
      h('div', { class: 'bigdelta' }, h('div', null, h('div', { class: 'n', style: 'color:var(--over)' }, Math.round(rb.before_over) + 'h'), h('div', { class: 'sub' }, 'over the limit now')),
        h('div', { class: 'n', style: 'color:var(--muted)' }, '→'), h('div', null, h('div', { class: 'n', style: 'color:' + (rb.after_over ? 'var(--accent)' : 'var(--ok)') }, Math.round(rb.after_over) + 'h'), h('div', { class: 'sub' }, 'after these moves')),
        h('div', { style: 'margin-left:auto;display:flex;gap:8px' },
          h('button', { class: 'btn', onclick: function () { accept(Object.keys(S.picked).filter(function (k) { return S.picked[k]; })); } }, 'Apply selected'),
          h('button', { class: 'btn primary', onclick: function () { accept(applicable.map(function (m) { return m.id; })); } }, 'Apply all ' + applicable.length))));
    if (!rb.moves.length) card.appendChild(h('div', { class: 'sub' }, 'Nobody is over the limit: nothing to move.'));
    rb.moves.forEach(function (m) {
      var cb = h('input', { type: 'checkbox', disabled: m.kind === 'help' }); cb.checked = !!S.picked[m.id];
      cb.addEventListener('change', function () { S.picked[m.id] = cb.checked; });
      var n = notes[m.id];
      card.appendChild(h('div', { class: 'move' }, cb, h('span', { class: 'mid' }, m.id + '\nw/c ' + fd(m.week)),
        h('div', null, h('div', null, h('span', { class: 'kind ' + m.kind }, m.kind), moveText(m)), h('div', { class: 'why' }, n ? n.note : m.why),
          n && n.message ? h('div', { class: 'msg' }, 'Draft message: ' + n.message) : null),
        h('div', { class: 'hrs' }, m.hours + 'h')));
    });
    wrap.appendChild(card);
    if (!S.brief) loadBrief();
    return wrap;
  }
  function accept(ids) {
    if (!ids.length) { toast('Tick at least one move.'); return; }
    api('POST', 'accept', { moves: ids }).then(function (r) { S.picked = {}; toast(r.applied + ' move(s) applied to the bookings. Undo is in the top bar.'); reload(); }).catch(function (e) { toast(e.message, true); });
  }

  // ------------------------------------------------------------------ brief
  function loadBrief() {
    if (S.briefLoading) return;
    S.briefLoading = true;
    api('GET', 'brief').then(function (x) { S.brief = x; S.briefLoading = false; if (S.tab === 'brief' || S.tab === 'rebalance') renderView(); }).catch(function (e) { S.briefLoading = false; toast(e.message, true); });
  }
  function briefView() {
    var wrap = h('div', { class: 'pad brief' });
    if (!S.brief) { loadBrief(); wrap.appendChild(h('div', { class: 'card' }, h('span', { class: 'spin' }), ' Writing the capacity brief…')); return wrap; }
    var b = S.brief;
    var mode = { claude: 'Written by Claude, every number checked against the grid', saved: 'Saved Claude example (demo), checked like a live answer', rules: 'Computed summary (no Claude)' }[b.mode];
    var c = h('div', { class: 'card' }, h('div', { class: 'eyebrow' }, mode), h('div', { class: 'headline' }, b.headline), h('p', null, b.summary));
    if (b.note) c.appendChild(h('div', { class: 'note' }, b.note));
    wrap.appendChild(c);
    var cols = h('div', { class: 'cols' });
    var mv = h('div', { class: 'card' }, h('h3', null, 'The moves that matter'));
    (b.moves || []).forEach(function (x) {
      var m = S.b.rebalance.moves.find(function (y) { return y.id === x.move_id; });
      mv.appendChild(h('div', { class: 'move', style: 'grid-template-columns:54px 1fr' }, h('span', { class: 'mid' }, x.move_id),
        h('div', null, m ? h('div', null, h('span', { class: 'kind ' + m.kind }, m.kind), moveText(m)) : null, h('div', { class: 'why' }, x.note), x.message ? h('div', { class: 'msg' }, 'Draft (not sent): ' + x.message) : null)));
    });
    var rk = h('div', { class: 'card' }, h('h3', null, 'What the moves do not fix'));
    (b.risks || []).forEach(function (r) { rk.appendChild(h('p', null, r)); });
    if (!(b.risks || []).length) rk.appendChild(h('p', null, 'Nothing flagged.'));
    cols.appendChild(mv); cols.appendChild(rk); wrap.appendChild(cols);
    return wrap;
  }

  // ------------------------------------------------------------------ drawer
  function closeDrawer() { S.sel = null; $('drawer').classList.add('hidden'); $('app').classList.remove('with-drawer'); if (S.b && S.tab === 'grid') renderView(); }
  function openCell(pid, wi) {
    var p = person(pid); if (!p) return;
    S.sel = wi === null ? null : { p: pid, w: wi };
    var d = clear($('drawer')); $('drawer').classList.remove('hidden'); $('app').classList.add('with-drawer');
    d.appendChild(h('div', { style: 'display:flex;justify-content:space-between' }, h('span', { class: 'chip' }, p.role), h('button', { class: 'btn small ghost', onclick: closeDrawer }, 'Close')));
    d.appendChild(h('h2', null, p.name));
    d.appendChild(h('div', { style: 'color:var(--muted);font-size:12px' }, p.weekly_hours + ' hours a week' + (p.skills.length ? ' · can also cover ' + p.skills.join(', ') : '') + (p.email ? ' · ' + p.email : '')));
    var weekStart = wi === null ? null : S.b.weeks[wi].start, weekEnd = weekStart ? addDays(weekStart, 6) : null;
    if (wi !== null) {
      var c = p.cells[wi];
      d.appendChild(h('div', { class: 'section-t' }, 'Week of ' + fd(weekStart)));
      d.appendChild(h('div', { style: 'font-size:22px;font-weight:800' }, (c.capacity > 0 ? Math.round(c.pct) + '%' : 'Off'), h('span', { style: 'font-size:13px;color:var(--muted);font-weight:500' }, '  ' + c.booked + 'h booked of ' + c.capacity + 'h')));
      if (c.off.length) d.appendChild(h('div', { class: 'note' }, 'Off: ' + c.off.join(', ') + (c.conflict ? ' · ' + c.conflict + 'h booked on days off' : '')));
      Object.keys(c.by_project).forEach(function (k) { d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'sw', style: 'background:' + proj(k).color }), h('span', { class: 'grow' }, proj(k).name), h('b', null, c.by_project[k] + 'h'))); });
    }
    d.appendChild(h('div', { class: 'section-t' }, weekStart ? 'Bookings that week' : 'All bookings'));
    S.b.allocations.filter(function (a) { return a.person === pid && (!weekStart || (a.start <= weekEnd && a.end >= weekStart)); }).forEach(function (a) {
      var pr = proj(a.project);
      d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'sw', style: 'background:' + pr.color }),
        h('div', { class: 'grow' }, h('div', null, pr.name + (a.tentative ? ' (tentative)' : '')), h('div', { class: 'sub' }, fd(a.start) + ' – ' + fd(a.end) + ' · ' + a.hours_per_day + 'h/day' + (a.note ? ' · ' + a.note : ''))),
        h('button', { class: 'btn small', onclick: function () { bookingForm(a, null); } }, 'Edit'),
        h('button', { class: 'btn small danger', onclick: function () { api('POST', 'allocation/' + encodeURIComponent(a.id) + '/delete', {}).then(function () { toast('Booking removed.'); reload().then(function () { openCell(pid, wi); }); }).catch(function (e) { toast(e.message, true); }); } }, '×')));
    });
    var offs = S.b.time_off.filter(function (o) { return o.person === pid; });
    if (offs.length) { d.appendChild(h('div', { class: 'section-t' }, 'Time off')); offs.forEach(function (o) { d.appendChild(h('div', { class: 'alloc' }, h('span', { class: 'grow' }, o.reason), h('span', { class: 'sub' }, fd(o.start) + ' – ' + fd(o.end)))); }); }
    d.appendChild(h('div', { style: 'display:flex;gap:8px;margin-top:16px' },
      h('button', { class: 'btn primary', onclick: function () { bookingForm(null, { person: pid, start: weekStart, end: weekStart ? addDays(weekStart, 4) : null }); } }, '+ Booking'),
      h('button', { class: 'btn', onclick: function () { timeOffForm(pid, weekStart); } }, '+ Time off')));
    if (S.tab === 'grid') renderView();
  }

  // ------------------------------------------------------------------ forms
  function closeModal() { $('modal').classList.add('hidden'); clear($('modal')); }
  function modal(content) { var m = clear($('modal')); m.classList.remove('hidden'); m.appendChild(h('div', { class: 'dialog' }, content)); m.onclick = function (e) { if (e.target === m) closeModal(); }; }
  function sel(options, value) { var s = h('select'); options.forEach(function (o) { var op = h('option', { value: o[0] }, o[1]); if (o[0] === value) op.selected = true; s.appendChild(op); }); return s; }
  function bookingForm(a, preset) {
    preset = preset || {};
    var ps = sel(S.b.people.map(function (p) { return [p.id, p.name + ' (' + p.role + ')']; }), a ? a.person : preset.person);
    var pj = sel(S.b.projects.map(function (p) { return [p.id, p.name + (p.client ? ' · ' + p.client : '')]; }), a ? a.project : null);
    var st = h('input', { type: 'date', value: a ? a.start : (preset.start || S.b.weeks[0].start) }), en = h('input', { type: 'date', value: a ? a.end : (preset.end || addDays(S.b.weeks[0].start, 11)) });
    var hp = h('input', { type: 'number', min: 0.5, max: 16, step: 0.5, value: a ? a.hours_per_day : 4 });
    var tn = h('input', { type: 'checkbox' }); tn.checked = a ? a.tentative : false;
    var nt = h('input', { type: 'text', value: a ? a.note : '', placeholder: 'Optional note' });
    var go = h('button', { class: 'btn primary' }, a ? 'Save booking' : 'Add booking');
    go.addEventListener('click', function () {
      api('POST', 'allocation', { id: a ? a.id : '', person: ps.value, project: pj.value, start: st.value, end: en.value, hours_per_day: +hp.value, tentative: tn.checked, note: nt.value })
        .then(function () { closeModal(); toast('Saved. Alerts and the rebalance are updated.'); reload().then(function () { openCell(ps.value, null); }); }).catch(function (e) { toast(e.message, true); });
    });
    modal([h('h2', null, a ? 'Edit booking' : 'New booking'), h('div', { class: 'sub' }, 'Hours per working day between the two dates. Public holidays are skipped; days off still count, so a clash shows up.'),
      h('div', { class: 'form' }, h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Person'), ps), h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Project'), pj),
        h('div', null, h('span', { class: 'lab' }, 'Start'), st), h('div', null, h('span', { class: 'lab' }, 'End'), en), h('div', null, h('span', { class: 'lab' }, 'Hours per day'), hp),
        h('label', { class: 'toggle', style: 'margin-top:18px' }, tn, 'Tentative'), h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Note'), nt)),
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Cancel'), go)]);
  }
  function timeOffForm(pid, weekStart) {
    var st = h('input', { type: 'date', value: weekStart || S.b.weeks[0].start }), en = h('input', { type: 'date', value: weekStart ? addDays(weekStart, 4) : S.b.weeks[0].start });
    var rs = h('input', { type: 'text', value: 'Leave' });
    var go = h('button', { class: 'btn primary' }, 'Add time off');
    go.addEventListener('click', function () { api('POST', 'timeoff', { person: pid, start: st.value, end: en.value, reason: rs.value }).then(function () { closeModal(); reload().then(function () { openCell(pid, null); }); }).catch(function (e) { toast(e.message, true); }); });
    modal([h('h2', null, 'Time off for ' + person(pid).name), h('div', { class: 'form' }, h('div', null, h('span', { class: 'lab' }, 'From'), st), h('div', null, h('span', { class: 'lab' }, 'To'), en), h('div', { class: 'full' }, h('span', { class: 'lab' }, 'Reason'), rs)),
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Cancel'), go)]);
  }
  function openImport() {
    var kind = sel([['allocations', 'Bookings (allocations.csv)'], ['people', 'People (people.csv)'], ['projects', 'Projects (projects.csv)'], ['time_off', 'Time off (time_off.csv)'], ['team', 'Whole team (JSON from this tool)']], 'allocations');
    var file = h('input', { type: 'file', accept: '.csv,.json' });
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return;
      var rd = new FileReader();
      rd.onload = function () { api('POST', 'import', { kind: kind.value, content: String(rd.result) }).then(function (r) { closeModal(); toast('Imported ' + r.added + ' row(s).' + (r.notes.length ? ' ' + r.notes[0] : '')); reload(); }).catch(function (e) { toast(e.message, true); }); };
      rd.readAsText(f);
    });
    var fl = h('button', { class: 'btn', disabled: !S.status.float.configured }, S.status.demo ? 'Import from Float (demo recording)' : 'Import from Float (read-only)');
    fl.addEventListener('click', function () { fl.disabled = true; api('POST', 'import/float', {}).then(function (r) { closeModal(); toast('Read ' + r.people + ' people, ' + r.projects + ' projects and ' + r.allocations + ' bookings from Float.'); reload(); }).catch(function (e) { fl.disabled = false; toast(e.message, true); }); });
    modal([h('h2', null, 'Import'), h('div', { class: 'sub' }, 'CSV templates: ', ['people', 'projects', 'allocations', 'time_off'].map(function (k) { return h('a', { href: '/templates/' + k + '_template.csv', style: 'color:var(--accent);margin-right:8px' }, k); })),
      h('div', { class: 'form' }, h('div', { class: 'full' }, h('span', { class: 'lab' }, 'What is in the file'), kind), h('div', { class: 'full' }, file)),
      h('div', { class: 'section-t' }, 'Or read your Float schedule'), h('div', { class: 'sub' }, 'Replaces the team with people, projects, scheduled tasks and time off from Float. GET requests only: nothing in Float changes.'), fl,
      h('div', { class: 'dialog-actions' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Close'))]);
  }

  function ask(q) {
    q = (q || '').trim(); if (!q) return;
    $('ask-input').value = q;
    var box = clear($('answer')); box.classList.remove('hidden');
    box.appendChild(h('div', { class: 'a-body' }, h('span', { class: 'spin' }), ' Checking the grid…'));
    api('POST', 'ask', { question: q }).then(function (r) {
      clear(box);
      var meta = { claude: 'Claude, checked against the grid', saved: 'Saved Claude example (demo)', rules: 'Computed from the grid' }[r.mode] || '';
      box.appendChild(h('div', { class: 'a-body' }, h('div', null, r.answer), h('div', null, (r.people || []).map(function (n) {
        var p = S.b.people.find(function (x) { return x.name === n; });
        return h('span', { class: 'chip', onclick: function () { if (p) openCell(p.id, null); } }, n);
      })), h('div', { class: 'a-meta' }, meta + (r.note ? ' · ' + r.note : ''))));
      box.appendChild(h('button', { class: 'btn small ghost', onclick: function () { box.classList.add('hidden'); } }, '×'));
    }).catch(function (e) { clear(box).appendChild(h('div', null, e.message)); });
  }

  boot();
})();
