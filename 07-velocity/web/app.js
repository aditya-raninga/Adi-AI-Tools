/* Velocity web UI. Vanilla JS, no dependencies, works offline against the local server.
 * Every string from the API is inserted as text (h() / textContent); innerHTML is never used with data.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and is
 * sent as X-Session-Token on every /api call.
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'velocity.session';
  var STATUS_ORDER = ['triage', 'in_progress', 'in_review', 'todo', 'backlog', 'done', 'canceled'];
  var STATUS_LABEL = { triage: 'Triage', backlog: 'Backlog', todo: 'Todo', in_progress: 'In Progress', in_review: 'In Review', done: 'Done', canceled: 'Canceled' };
  var STATUS_COLOR = { triage: 'var(--s-triage)', backlog: 'var(--s-backlog)', todo: 'var(--s-todo)', in_progress: 'var(--s-progress)',
    in_review: 'var(--s-review)', done: 'var(--s-done)', canceled: 'var(--s-cancel)' };
  var PRI_LABEL = { 0: 'No priority', 1: 'Urgent', 2: 'High', 3: 'Medium', 4: 'Low' };
  var AV_COLORS = ['#36d39a', '#7fb0ff', '#ffaa4c', '#c78bff', '#ff8fa3', '#5fd4e8', '#e8d55f', '#9ee06b'];
  var PROJ_COLORS = ['#5fb4ff', '#ff8fa3', '#c78bff', '#36d39a', '#ffaa4c', '#5fd4e8', '#e8d55f', '#9ee06b'];
  var isMac = /Mac|iPhone|iPad/.test(navigator.platform || '');

  var S = {
    token: '', status: null, ws: null, issues: [], view: 'active', layout: 'list', filters: { assignee: '', priority: '', project: '', label: '', q: '' },
    selected: 0, visible: [], detailId: null, detail: null, cycles: null, projects: null, grooming: null, collapsed: { canceled: true },
    pal: { open: false, items: [], idx: 0, result: null, busy: false }, gPending: false, lastPlan: null
  };

  // ------------------------------------------------------------------ helpers
  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (k) {
        var v = props[k];
        if (v === null || v === undefined || v === false) return;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'style') el.setAttribute('style', v);
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      });
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function svg(tag, attrs) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.keys(attrs || {}).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]);
    return el;
  }
  function toast(msg, err) {
    var t = h('div', { class: 'toast' + (err ? ' err' : '') }, msg);
    $('toasts').appendChild(t);
    setTimeout(function () { t.remove(); }, 3600);
  }
  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/api/' + path, opts).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }
  function person(id) { return (S.ws && S.ws.people.filter(function (p) { return p.id === id; })[0]) || null; }
  function project(id) { return (S.ws && S.ws.projects.filter(function (p) { return p.id === id; })[0]) || null; }
  function cycle(id) { return (S.ws && S.ws.cycles.filter(function (c) { return c.id === id; })[0]) || null; }
  function projColor(id) { var i = S.ws ? S.ws.projects.map(function (p) { return p.id; }).indexOf(id) : 0; return PROJ_COLORS[(i < 0 ? 0 : i) % PROJ_COLORS.length]; }
  function initials(name) { return (name || '?').split(/\s+/).map(function (w) { return w[0]; }).join('').slice(0, 2).toUpperCase(); }
  function avatar(pid) {
    var p = person(pid);
    if (!p) return h('span', { class: 'av none', title: 'Unassigned' }, '·');
    var i = S.ws.people.indexOf(p);
    return h('span', { class: 'av', title: p.name, style: 'background:' + AV_COLORS[i % AV_COLORS.length] }, initials(p.name));
  }
  function fmtDay(iso) {
    if (!iso) return '';
    var d = new Date(iso.slice(0, 10) + 'T12:00:00');
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }
  function today() { return S.ws ? S.ws.today : new Date().toISOString().slice(0, 10); }
  function ago(iso) {
    if (!iso) return '';
    var days = Math.round((new Date(today() + 'T12:00:00') - new Date(iso.slice(0, 10) + 'T12:00:00')) / 86400000);
    return days <= 0 ? 'today' : days === 1 ? 'yesterday' : days + 'd ago';
  }

  function statusIcon(st, size) {
    size = size || 14;
    var c = STATUS_COLOR[st] || 'var(--muted)';
    var s = svg('svg', { width: size, height: size, viewBox: '0 0 16 16', class: 'pri' });
    if (st === 'triage') {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 6, fill: 'none', stroke: c, 'stroke-width': 1.6, 'stroke-dasharray': '2 2' }));
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 2, fill: c }));
    } else if (st === 'backlog') {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 6, fill: 'none', stroke: c, 'stroke-width': 1.6, 'stroke-dasharray': '1.5 2.2' }));
    } else if (st === 'todo') {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 6, fill: 'none', stroke: c, 'stroke-width': 1.6 }));
    } else if (st === 'in_progress' || st === 'in_review') {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 6, fill: 'none', stroke: c, 'stroke-width': 1.6 }));
      var frac = st === 'in_progress' ? 0.5 : 0.75, a = frac * 2 * Math.PI;
      var x = 8 + 3.6 * Math.sin(a), y = 8 - 3.6 * Math.cos(a);
      s.appendChild(svg('path', { d: 'M8 8 L8 4.4 A3.6 3.6 0 ' + (frac > 0.5 ? 1 : 0) + ' 1 ' + x.toFixed(2) + ' ' + y.toFixed(2) + ' Z', fill: c }));
    } else if (st === 'done') {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 7, fill: c }));
      s.appendChild(svg('path', { d: 'M5 8.2l2 2 4-4.2', fill: 'none', stroke: '#06140e', 'stroke-width': 1.8, 'stroke-linecap': 'round' }));
    } else {
      s.appendChild(svg('circle', { cx: 8, cy: 8, r: 7, fill: c }));
      s.appendChild(svg('path', { d: 'M5.5 5.5l5 5M10.5 5.5l-5 5', stroke: '#0c0e12', 'stroke-width': 1.6 }));
    }
    var w = h('span', { class: 'pri', title: STATUS_LABEL[st] }); w.appendChild(s); return w;
  }
  function priIcon(p) {
    var s = svg('svg', { width: 16, height: 16, viewBox: '0 0 16 16' });
    if (p === 1) {
      s.appendChild(svg('rect', { x: 1.5, y: 1.5, width: 13, height: 13, rx: 3, fill: 'var(--urgent)' }));
      s.appendChild(svg('rect', { x: 7.2, y: 4, width: 1.6, height: 5.2, rx: .8, fill: '#fff' }));
      s.appendChild(svg('circle', { cx: 8, cy: 11.3, r: 1, fill: '#fff' }));
    } else if (p === 0) {
      [3, 7, 11].forEach(function (x) { s.appendChild(svg('rect', { x: x, y: 7.3, width: 2.2, height: 1.4, rx: .6, fill: 'var(--dim)' })); });
    } else {
      var lit = { 2: 3, 3: 2, 4: 1 }[p];
      [[2, 9, 4], [6.5, 6, 7], [11, 3, 10]].forEach(function (b, i) {
        s.appendChild(svg('rect', { x: b[0], y: b[1], width: 3, height: b[2] + 1, rx: 1, fill: i < lit ? 'var(--muted)' : 'var(--border2)' }));
      });
    }
    var w = h('span', { class: 'pri', title: PRI_LABEL[p] }); w.appendChild(s); return w;
  }

  // ------------------------------------------------------------------ data
  function loadAll() {
    return Promise.all([api('GET', 'status'), api('GET', 'workspace'), api('GET', 'issues')]).then(function (r) {
      S.status = r[0]; S.ws = r[1]; S.issues = r[2].issues;
      renderSide(); render();
    });
  }
  function refreshIssues() {
    return Promise.all([api('GET', 'issues'), api('GET', 'status'), api('GET', 'workspace')]).then(function (r) {
      S.issues = r[0].issues; S.status = r[1]; S.ws = r[2]; S.cycles = null; S.projects = null; S.grooming = S.grooming && S.grooming.ai ? S.grooming : null;
      renderSide(); render();
      if (S.detailId) openDetail(S.detailId, true);
    });
  }

  // ------------------------------------------------------------------ sidebar
  var VIEWS = [
    { id: 'inbox', label: 'Triage inbox', icon: '◎', key: 'i' },
    { id: 'mine', label: 'My issues', icon: '◉', key: 'm' },
    { id: 'active', label: 'Active cycle', icon: '↻', key: 'c' },
    { id: 'backlog', label: 'Backlog', icon: '≡', key: 'b' },
    { id: 'all', label: 'All issues', icon: '▤', key: 'a' }
  ];
  var PAGES = [
    { id: 'cycles', label: 'Cycles', icon: '◔', key: 'y' },
    { id: 'projects', label: 'Projects', icon: '◆', key: 'p' },
    { id: 'grooming', label: 'AI grooming', icon: '✦', key: 'r' },
    { id: 'io', label: 'Import & export', icon: '⇅', key: 'e' }
  ];
  function viewCount(id) { return issuesFor(id, true).filter(function (i) { return i.status !== 'done' && i.status !== 'canceled'; }).length; }
  function renderSide() {
    $('wsName').textContent = S.ws.name;
    $('wsSub').textContent = S.status.demo ? 'Demo workspace' : (S.issues.length + ' issues');
    $('cmdkKey').textContent = isMac ? '⌘K' : 'Ctrl K';
    var nav = clear($('nav'));
    function link(v) {
      var n = v.count !== undefined ? v.count : null;
      return h('a', { class: S.view === v.id ? 'on' : '', onclick: function () { go(v.id); }, title: 'g then ' + v.key },
        h('span', { class: 'ni' }, v.icon), v.label, n !== null ? h('span', { class: 'n' + (v.hot && n ? ' hot' : '') }, String(n)) : null);
    }
    VIEWS.forEach(function (v) { nav.appendChild(link({ id: v.id, label: v.label, icon: v.icon, key: v.key, count: viewCount(v.id), hot: v.id === 'inbox' })); });
    nav.appendChild(h('div', { class: 'nav-h' }, 'Workspace'));
    PAGES.forEach(function (v) { nav.appendChild(link(v)); });
    nav.appendChild(h('div', { class: 'nav-h' }, 'Projects'));
    S.ws.projects.forEach(function (p) {
      var open = S.issues.filter(function (i) { return i.project === p.id && i.status !== 'done' && i.status !== 'canceled'; }).length;
      nav.appendChild(h('a', { class: S.view === 'project:' + p.id ? 'on' : '', onclick: function () { go('project:' + p.id); } },
        h('span', { class: 'dot', style: 'background:' + projColor(p.id) }), h('span', { style: 'white-space:nowrap;overflow:hidden;text-overflow:ellipsis' }, p.client || p.name),
        h('span', { class: 'n' }, String(open))));
    });
    var foot = clear($('sideFoot'));
    var mode = S.status.ai;
    foot.appendChild(h('div', null, h('span', { class: 'badge ' + (mode === 'live' ? 'live' : mode === 'saved' ? 'saved' : '') },
      mode === 'live' ? '● Claude on' : mode === 'saved' ? '● Saved Claude answers' : '○ Rules only (no Claude)')));
    if (S.status.injection_flags && S.status.injection_flags.length) {
      foot.appendChild(h('div', null, h('span', { class: 'badge warn', title: 'Text in these issues tries to instruct an AI. It is treated as data only.' },
        '⚠ ' + S.status.injection_flags.length + ' injection attempt' + (S.status.injection_flags.length > 1 ? 's' : '') + ' flagged')));
    }
    foot.appendChild(h('div', null, 'Press ', h('kbd', null, '?'), ' for shortcuts'));
  }

  // ------------------------------------------------------------------ filtering
  function issuesFor(view, ignoreFilters) {
    var act = S.ws.active_cycle;
    var list = S.issues.filter(function (i) {
      if (view === 'inbox') return i.status === 'triage';
      if (view === 'mine') return i.assignee === S.ws.you && i.status !== 'canceled';
      if (view === 'active') return i.cycle === act && act;
      if (view === 'backlog') return i.status === 'backlog' || (i.status === 'todo' && i.cycle !== act);
      if (view && view.indexOf('project:') === 0) return i.project === view.slice(8);
      return true;
    });
    if (ignoreFilters) return list;
    var f = S.filters;
    return list.filter(function (i) {
      if (f.assignee && (f.assignee === '_none' ? i.assignee : i.assignee !== f.assignee)) return false;
      if (f.priority !== '' && String(i.priority) !== f.priority) return false;
      if (f.project && i.project !== f.project) return false;
      if (f.label && (i.labels || []).indexOf(f.label) < 0) return false;
      if (f.q) {
        var hay = (i.id + ' ' + i.title + ' ' + (i.labels || []).join(' ')).toLowerCase();
        if (f.q.toLowerCase().split(/\s+/).some(function (w) { return w && hay.indexOf(w) < 0; })) return false;
      }
      return true;
    });
  }
  function sortIssues(list) {
    return list.slice().sort(function (a, b) {
      var pa = a.priority || 9, pb = b.priority || 9;
      if (pa !== pb) return pa - pb;
      return b.number - a.number;
    });
  }

  // ------------------------------------------------------------------ main render
  function isListView(v) { return ['inbox', 'mine', 'active', 'backlog', 'all'].indexOf(v) >= 0 || v.indexOf('project:') === 0; }
  function go(v) {
    closeDetail();
    S.view = v; S.selected = 0;
    if (v === 'inbox') S.layout = 'list';
    renderSide(); render();
    $('content').scrollTop = 0;
  }
  function render() {
    var titleEl = $('viewTitle'), sub = $('viewSub'), right = clear($('topRight'));
    clear($('filters'));
    var content = clear($('content'));
    if (isListView(S.view)) {
      var title = { inbox: 'Triage inbox', mine: 'My issues', active: 'Active cycle', backlog: 'Backlog', all: 'All issues' }[S.view];
      var proj = S.view.indexOf('project:') === 0 ? project(S.view.slice(8)) : null;
      titleEl.textContent = proj ? proj.name : title;
      var ac = cycle(S.ws.active_cycle);
      sub.textContent = proj ? (proj.client + (proj.target ? ' · target ' + fmtDay(proj.target) : '')) :
        S.view === 'active' && ac ? ac.name + ' · ' + fmtDay(ac.start) + ' – ' + fmtDay(ac.end) :
        S.view === 'inbox' ? 'New requests from clients and the team. Accept, merge or decline.' : '';
      var seg = h('div', { class: 'seg' },
        h('button', { class: S.layout === 'list' ? 'on' : '', onclick: function () { S.layout = 'list'; render(); }, title: 'List (v)' }, '☰ List'),
        h('button', { class: S.layout === 'board' ? 'on' : '', onclick: function () { S.layout = 'board'; render(); }, title: 'Board (v)' }, '▥ Board'));
      right.appendChild(seg);
      right.appendChild(h('button', { class: 'btn primary', onclick: function () { openCreate(); } }, '+ New issue ', h('kbd', null, 'C')));
      renderFilters();
      var list = sortIssues(issuesFor(S.view));
      S.visible = [];
      if (S.layout === 'board') renderBoard(content, list); else renderList(content, list);
      if (!list.length) content.appendChild(h('div', { class: 'empty' }, h('b', null, S.view === 'inbox' ? 'Inbox zero' : 'Nothing here'),
        S.view === 'inbox' ? 'Every request has been triaged.' : 'Try clearing the filters, or press C to add an issue.'));
      highlight();
      return;
    }
    right.appendChild(h('button', { class: 'btn', onclick: openPalette }, '⌕ Command ', h('kbd', null, isMac ? '⌘K' : 'Ctrl K')));
    if (S.view === 'cycles') return renderCycles(content, titleEl, sub);
    if (S.view === 'projects') return renderProjects(content, titleEl, sub);
    if (S.view === 'grooming') return renderGrooming(content, titleEl, sub);
    if (S.view === 'io') return renderIO(content, titleEl, sub);
  }

  function renderFilters() {
    var f = S.filters, el = $('filters');
    function sel(key, label, opts) {
      var s = h('select', { onchange: function () { f[key] = s.value; render(); }, 'aria-label': label },
        h('option', { value: '' }, label + ': any'), opts.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
      s.value = f[key];
      return s;
    }
    el.appendChild(sel('assignee', 'Assignee', [['_none', 'Unassigned']].concat(S.ws.people.map(function (p) { return [p.id, p.name]; }))));
    el.appendChild(sel('priority', 'Priority', [1, 2, 3, 4, 0].map(function (p) { return [String(p), PRI_LABEL[p]]; })));
    if (S.view.indexOf('project:') !== 0) el.appendChild(sel('project', 'Project', S.ws.projects.map(function (p) { return [p.id, p.client || p.name]; })));
    el.appendChild(sel('label', 'Label', S.ws.labels.map(function (l) { return [l, l]; })));
    var q = h('input', { id: 'filterQ', placeholder: 'Filter…  ( / )', value: f.q, oninput: function () { f.q = q.value; renderMainOnly(); } });
    el.appendChild(q);
    if (f.assignee || f.priority || f.project || f.label || f.q) {
      el.appendChild(h('button', { class: 'chip on', onclick: function () { S.filters = { assignee: '', priority: '', project: '', label: '', q: '' }; render(); } }, '✕ Clear'));
    }
    var n = issuesFor(S.view).length;
    el.appendChild(h('span', { style: 'margin-left:auto;color:var(--dim);font-size:12px' }, n + ' issue' + (n === 1 ? '' : 's')));
  }
  function renderMainOnly() {
    var content = clear($('content'));
    var list = sortIssues(issuesFor(S.view));
    S.visible = [];
    if (S.layout === 'board') renderBoard(content, list); else renderList(content, list);
    highlight();
  }

  function issueMeta(i, compact) {
    var bits = [];
    if (i.flagged) bits.push(h('span', { class: 'flag', title: 'Contains text aimed at an AI' }, '⚠'));
    if (!compact) (i.labels || []).slice(0, 2).forEach(function (l) { bits.push(h('span', { class: 'tag' }, h('i', { style: 'background:' + (l === 'bug' ? 'var(--urgent)' : l === 'client-request' ? 'var(--s-triage)' : 'var(--dim)') }), l)); });
    var p = project(i.project);
    if (p && !compact && S.view.indexOf('project:') !== 0) bits.push(h('span', { class: 'tag' }, h('i', { style: 'background:' + projColor(p.id) }), p.client ? p.client.split(' ')[0] : p.name));
    if (i.due) {
      var late = i.due < today() && i.status !== 'done' && i.status !== 'canceled';
      bits.push(h('span', { class: 'due' + (late ? ' late' : ''), title: 'Due ' + i.due }, (late ? '⚑ ' : '') + fmtDay(i.due)));
    }
    if (!i.has_acceptance && (i.status === 'todo' || i.status === 'backlog' || i.status === 'triage') && i.type !== 'chore') bits.push(h('span', { class: 'tag', title: 'No acceptance criteria yet' }, 'no AC'));
    bits.push(h('span', { class: 'est', title: 'Estimate (points)' }, i.estimate === null || i.estimate === undefined ? '–' : String(i.estimate)));
    bits.push(avatar(i.assignee));
    return bits;
  }
  function flagged() { var m = {}; (S.status.injection_flags || []).forEach(function (f) { m[f.issue] = 1; }); return m; }

  function renderList(content, list) {
    var fl = flagged();
    var order = S.view === 'inbox' ? ['triage'] : STATUS_ORDER.filter(function (s) { return s !== 'triage' || S.view !== 'backlog'; });
    order.forEach(function (st) {
      var items = list.filter(function (i) { return i.status === st; });
      if (!items.length) return;
      var collapsed = S.collapsed[st] && S.view !== 'mine';
      var pts = items.reduce(function (a, i) { return a + (i.estimate || 0); }, 0);
      content.appendChild(h('div', { class: 'group-h', onclick: function () { S.collapsed[st] = !S.collapsed[st]; renderMainOnly(); } },
        h('span', null, collapsed ? '▸' : '▾'), statusIcon(st), STATUS_LABEL[st], h('span', { class: 'n' }, String(items.length) + (pts ? ' · ' + pts + ' pts' : '')),
        h('span', { class: 'add', title: 'New issue in ' + STATUS_LABEL[st], onclick: function (e) { e.stopPropagation(); openCreate({ status: st }); } }, '+')));
      if (collapsed) return;
      items.forEach(function (i) {
        i.flagged = !!fl[i.id];
        var idx = S.visible.length;
        S.visible.push(i.id);
        content.appendChild(h('div', { class: 'row', 'data-idx': idx, onclick: function () { S.selected = idx; highlight(); openDetail(i.id); } },
          priIcon(i.priority), h('span', { class: 'id' }, i.id), statusIcon(i.status), h('span', { class: 'title' }, i.title),
          h('span', { class: 'meta' }, issueMeta(i))));
      });
    });
  }

  function renderBoard(content, list) {
    var fl = flagged();
    var board = h('div', { class: 'board' });
    var cols = S.view === 'inbox' ? ['triage'] : ['triage', 'backlog', 'todo', 'in_progress', 'in_review', 'done'];
    cols.forEach(function (st) {
      var items = list.filter(function (i) { return i.status === st; });
      if (st === 'triage' && !items.length && S.view !== 'inbox') return;
      var body = h('div', { class: 'col-b' });
      var col = h('div', { class: 'col', 'data-status': st }, h('div', { class: 'col-h' }, statusIcon(st), STATUS_LABEL[st], h('span', { class: 'n' }, String(items.length))), body);
      col.addEventListener('dragover', function (e) { e.preventDefault(); col.classList.add('drop'); });
      col.addEventListener('dragleave', function () { col.classList.remove('drop'); });
      col.addEventListener('drop', function (e) {
        e.preventDefault(); col.classList.remove('drop');
        var id = e.dataTransfer.getData('text/plain');
        if (id) updateIssue(id, { status: st }, id + ' → ' + STATUS_LABEL[st]);
      });
      items.forEach(function (i) {
        i.flagged = !!fl[i.id];
        var idx = S.visible.length;
        S.visible.push(i.id);
        var p = project(i.project);
        var card = h('div', { class: 'card', draggable: 'true', 'data-idx': idx, onclick: function () { S.selected = idx; highlight(); openDetail(i.id); } },
          h('div', { class: 'top-line' }, priIcon(i.priority), i.id, avatar(i.assignee)),
          h('div', { class: 't' }, i.title),
          h('div', { class: 'b-line' }, p ? h('span', { class: 'tag' }, h('i', { style: 'background:' + projColor(p.id) }), p.client ? p.client.split(' ')[0] : p.name) : null,
            i.due ? h('span', { class: 'due' + (i.due < today() && st !== 'done' ? ' late' : '') }, fmtDay(i.due)) : null,
            i.estimate !== null && i.estimate !== undefined ? h('span', { class: 'tag' }, i.estimate + ' pts') : null,
            i.flagged ? h('span', { class: 'flag' }, '⚠') : null));
        card.addEventListener('dragstart', function (e) { e.dataTransfer.setData('text/plain', i.id); });
        body.appendChild(card);
      });
      board.appendChild(col);
    });
    content.appendChild(board);
  }

  function highlight() {
    var els = document.querySelectorAll('[data-idx]');
    for (var k = 0; k < els.length; k++) els[k].classList.toggle('sel', Number(els[k].getAttribute('data-idx')) === S.selected);
    var cur = document.querySelector('[data-idx="' + S.selected + '"]');
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
  }

  // ------------------------------------------------------------------ issue detail
  function openDetail(id, quiet) {
    S.detailId = id;
    S.detailRequest = (S.detailRequest || 0) + 1;
    var request = S.detailRequest;
    api('GET', 'issue/' + encodeURIComponent(id)).then(function (d) {
      if (S.detailId !== id || S.detailRequest !== request) return;
      S.detail = d; renderDetail();
      var el = $('detail'); el.classList.add('open'); el.setAttribute('aria-hidden', 'false');
    }).catch(function (e) { if (S.detailId === id && S.detailRequest === request && !quiet) toast(e.message, true); });
  }
  function closeDetail() {
    S.detailId = null; S.detail = null;
    var el = $('detail'); el.classList.remove('open'); el.setAttribute('aria-hidden', 'true');
  }
  function updateIssue(id, fields, msg) {
    return api('POST', 'issue/' + encodeURIComponent(id), { fields: fields }).then(function () {
      if (msg) toast(msg);
      return refreshIssues();
    }).catch(function (e) { toast(e.message, true); });
  }
  function renderDetail() {
    var d = S.detail, el = clear($('detail'));
    var p = project(d.project);
    el.appendChild(h('div', { class: 'd-head' }, p ? h('span', { class: 'tag' }, h('i', { style: 'background:' + projColor(p.id) }), p.name) : null,
      h('span', { class: 'id' }, d.id), d.external_key ? h('span', { class: 'tag', title: 'Imported from Jira (read-only copy)' }, 'Jira ' + d.external_key) : null,
      h('span', null, 'via ' + (d.source || 'app')), h('button', { class: 'btn ghost x', onclick: closeDetail, title: 'Close (Esc)' }, '✕')));
    var main = h('div', { class: 'd-main' });
    if (d.flags && d.flags.length) main.appendChild(h('div', { class: 'warnbox' }, '⚠ This issue contains text aimed at an AI assistant (“' + d.flags[0] +
      '”). Velocity treats it as data only. Review suggestions carefully; automated checks cannot catch every injection attempt.'));
    var title = h('input', { class: 'd-title', value: d.title, 'aria-label': 'Title' });
    title.addEventListener('change', function () { if (title.value.trim() && title.value !== d.title) updateIssue(d.id, { title: title.value }, 'Title saved'); });
    var desc = h('textarea', { class: 'd-desc', placeholder: 'Add a description… (acceptance criteria as “- [ ] …”)' });
    desc.value = d.description || '';
    desc.addEventListener('change', function () { updateIssue(d.id, { description: desc.value }, 'Description saved'); });
    main.appendChild(title); main.appendChild(desc);
    if (!d.has_acceptance && d.type !== 'chore') main.appendChild(h('div', { class: 'note', style: 'margin-top:6px' }, 'No acceptance criteria yet. ',
      h('a', { href: '#', onclick: function (e) { e.preventDefault(); closeDetail(); go('grooming'); } }, 'Draft them in AI grooming →')));
    if (d.relations && d.relations.length) {
      main.appendChild(h('div', { class: 'sec-h' }, 'Relations'));
      d.relations.forEach(function (r) {
        var other = S.issues.filter(function (x) { return x.id === r.id; })[0];
        main.appendChild(h('div', { class: 'rel', onclick: function () { openDetail(r.id); } },
          h('span', { class: 'kind' }, r.type.replace('_', ' ')), other ? statusIcon(other.status) : null, h('span', { class: 'rid' }, r.id), other ? other.title : ''));
      });
    }
    main.appendChild(h('div', { class: 'sec-h' }, 'Activity'));
    var events = (d.history || []).map(function (x) { return { at: x.at, kind: 'h', x: x }; })
      .concat((d.comments || []).map(function (c) { return { at: c.at, kind: 'c', x: c }; }))
      .sort(function (a, b) { return a.at < b.at ? -1 : 1; });
    events.forEach(function (e) {
      if (e.kind === 'c') {
        var who = person(e.x.author);
        main.appendChild(h('div', { class: 'cmt' }, h('div', { class: 'who' }, avatar(e.x.author), h('b', null, who ? who.name : e.x.author), ago(e.x.at)), h('div', { class: 'body' }, e.x.body)));
      } else {
        var x = e.x, wp = person(x.who), whoName = wp ? wp.name : x.who;
        var what = x.field === 'created' ? 'created the issue' : x.field === 'relation' ? 'linked ' + x.to :
          x.field === 'status' ? 'moved from ' + (STATUS_LABEL[x.from] || x.from) + ' to ' + (STATUS_LABEL[x.to] || x.to) :
          x.field === 'priority' ? 'set priority to ' + PRI_LABEL[x.to] :
          x.field === 'assignee' ? 'assigned to ' + ((person(x.to) || {}).name || 'nobody') :
          x.field === 'description' ? 'edited the description' : 'changed ' + x.field + (x.to !== null && typeof x.to !== 'object' ? ' to ' + x.to : '');
        main.appendChild(h('div', { class: 'act' }, h('span', null, '•'), h('span', null, h('b', null, whoName || 'Someone'), ' ' + what), h('span', { style: 'margin-left:auto' }, ago(x.at))));
      }
    });
    var ta = h('textarea', { placeholder: 'Leave a comment…  (Ctrl/⌘ + Enter)' });
    function send() {
      if (!ta.value.trim()) return;
      api('POST', 'issue/' + encodeURIComponent(d.id) + '/comment', { body: ta.value }).then(function () { ta.value = ''; openDetail(d.id); refreshIssues(); })
        .catch(function (e) { toast(e.message, true); });
    }
    ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } });
    main.appendChild(h('div', { class: 'cmt-in' }, ta, h('button', { class: 'btn', onclick: send }, 'Comment')));

    var props = h('div', { class: 'd-props' });
    function sel(label, key, opts, val) {
      var s = h('select', { 'aria-label': label }, opts.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
      s.value = val === null || val === undefined ? '' : String(val);
      s.addEventListener('change', function () {
        var f = {}; f[key] = key === 'priority' ? Number(s.value) : (s.value || null);
        updateIssue(d.id, f, label + ' updated');
      });
      props.appendChild(h('div', null, h('label', null, label), s));
    }
    sel('Status', 'status', Object.keys(STATUS_LABEL).map(function (k) { return [k, STATUS_LABEL[k]]; }), d.status);
    sel('Priority', 'priority', [0, 1, 2, 3, 4].map(function (k) { return [String(k), PRI_LABEL[k]]; }), d.priority);
    sel('Assignee', 'assignee', [['', 'Unassigned']].concat(S.ws.people.map(function (p) { return [p.id, p.name]; })), d.assignee);
    sel('Type', 'type', S.ws.types.map(function (t) { return [t, t[0].toUpperCase() + t.slice(1)]; }), d.type);
    sel('Project', 'project', [['', 'No project']].concat(S.ws.projects.map(function (p) { return [p.id, p.name]; })), d.project);
    sel('Cycle', 'cycle', [['', 'No cycle']].concat(S.ws.cycles.map(function (c) { return [c.id, c.name + (c.id === S.ws.active_cycle ? ' (active)' : '')]; })), d.cycle);
    var est = h('input', { type: 'number', min: 0, max: 100, step: 1, value: d.estimate === null || d.estimate === undefined ? '' : d.estimate });
    est.addEventListener('change', function () { updateIssue(d.id, { estimate: est.value === '' ? null : Number(est.value) }, 'Estimate updated'); });
    props.appendChild(h('div', null, h('label', null, 'Estimate (points)'), est));
    var due = h('input', { type: 'date', value: d.due || '' });
    due.addEventListener('change', function () { updateIssue(d.id, { due: due.value || null }, 'Due date updated'); });
    props.appendChild(h('div', null, h('label', null, 'Due'), due));
    var labs = h('input', { value: (d.labels || []).join(', '), placeholder: 'comma, separated' });
    labs.addEventListener('change', function () { updateIssue(d.id, { labels: labs.value.split(',') }, 'Labels updated'); });
    props.appendChild(h('div', null, h('label', null, 'Labels'), labs));
    props.appendChild(h('div', { class: 'note', style: 'font-size:11.5px;margin-top:8px' }, 'Created ' + fmtDay(d.created) + ' · updated ' + ago(d.updated)));
    if (d.status === 'triage') {
      props.appendChild(h('button', { class: 'btn primary', onclick: function () { updateIssue(d.id, { status: 'todo' }, d.id + ' accepted into Todo'); } }, '✓ Accept'));
      props.appendChild(h('button', { class: 'btn', onclick: function () { updateIssue(d.id, { status: 'canceled' }, d.id + ' declined'); } }, 'Decline'));
    }
    el.appendChild(h('div', { class: 'd-body' }, main, props));
  }

  // ------------------------------------------------------------------ create
  function openCreate(defaults) {
    defaults = defaults || {};
    var m = clear($('modal'));
    var title = h('input', { class: 'big', placeholder: 'Issue title' });
    var desc = h('textarea', { placeholder: 'Description, steps to reproduce, acceptance criteria (“- [ ] …”)' });
    function s(opts, val, label) { var x = h('select', { 'aria-label': label }, opts.map(function (o) { return h('option', { value: o[0] }, o[1]); })); x.value = val; return x; }
    var st = s(Object.keys(STATUS_LABEL).map(function (k) { return [k, STATUS_LABEL[k]]; }), defaults.status || (S.view === 'active' ? 'todo' : 'backlog'), 'Status');
    var pr = s([0, 1, 2, 3, 4].map(function (k) { return [String(k), PRI_LABEL[k]]; }), '0', 'Priority');
    var asg = s([['', 'Unassigned']].concat(S.ws.people.map(function (p) { return [p.id, p.name]; })), S.filters.assignee && S.filters.assignee !== '_none' ? S.filters.assignee : '', 'Assignee');
    var ty = s(S.ws.types.map(function (t) { return [t, t]; }), 'feature', 'Type');
    var pj = s([['', 'No project']].concat(S.ws.projects.map(function (p) { return [p.id, p.name]; })), S.view.indexOf('project:') === 0 ? S.view.slice(8) : '', 'Project');
    var cy = s([['', 'No cycle']].concat(S.ws.cycles.map(function (c) { return [c.id, c.name]; })), S.view === 'active' ? (S.ws.active_cycle || '') : '', 'Cycle');
    var est = h('input', { type: 'number', min: 0, max: 100, placeholder: 'Points', style: 'width:80px' });
    function submit() {
      if (!title.value.trim()) { title.focus(); return; }
      var f = { title: title.value, description: desc.value, status: st.value, priority: Number(pr.value), type: ty.value, assignee: asg.value || null,
        project: pj.value || null, cycle: cy.value || null, estimate: est.value === '' ? null : Number(est.value) };
      api('POST', 'issue', { fields: f }).then(function (r) { closeModal(); toast('Created ' + r.issue.id); refreshIssues().then(function () { openDetail(r.issue.id); }); })
        .catch(function (e) { toast(e.message, true); });
    }
    var box = h('div', { class: 'modal', role: 'dialog' }, h('h2', null, 'New issue'), title, desc,
      h('div', { class: 'props' }, st, pr, ty, asg, pj, cy, est),
      h('div', { class: 'foot' }, h('span', { class: 'hint' }, 'Tip: ', h('kbd', null, isMac ? '⌘K' : 'Ctrl K'), ' and type “new bug: …, urgent, assign Priya”'),
        h('button', { class: 'btn', onclick: closeModal }, 'Cancel'), h('button', { class: 'btn primary', onclick: submit }, 'Create issue')));
    box.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); } });
    title.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); submit(); } });
    m.appendChild(box); m.hidden = false;
    m.onclick = function (e) { if (e.target === m) closeModal(); };
    setTimeout(function () { title.focus(); }, 10);
  }
  function closeModal() { $('modal').hidden = true; clear($('modal')); }
  function showHelp() {
    var m = clear($('modal'));
    var rows = [['⌘/Ctrl K', 'Command bar'], ['C', 'New issue'], ['/', 'Filter'], ['J / K', 'Next / previous'], ['Enter', 'Open issue'], ['Esc', 'Close'],
      ['S', 'Set status of selected'], ['A', 'Assign selected'], ['P', 'Set priority of selected'], ['V', 'List / board'],
      ['G then I', 'Triage inbox'], ['G then M', 'My issues'], ['G then C', 'Active cycle'], ['G then B', 'Backlog'], ['G then A', 'All issues'],
      ['G then Y', 'Cycles'], ['G then P', 'Projects'], ['G then R', 'AI grooming'], ['G then E', 'Import & export'], ['?', 'This help']];
    m.appendChild(h('div', { class: 'modal' }, h('h2', null, 'Keyboard shortcuts'),
      h('div', { class: 'help-grid' }, rows.map(function (r) { return h('div', null, h('span', null, r[1]), h('kbd', null, r[0])); })),
      h('div', { class: 'foot', style: 'margin-top:14px' }, h('button', { class: 'btn', onclick: closeModal }, 'Close'))));
    m.hidden = false; m.onclick = function (e) { if (e.target === m) closeModal(); };
  }

  // ------------------------------------------------------------------ command palette
  var SUGGEST = [
    'plan the kestrel safari fix: a repro task for tom and the fix for priya, both in this cycle',
    'triage the copperline double charge: urgent, give it to marcus and pull it into this cycle',
    'new bug for Kestrel: proof photos upload sideways on Android, high, assign Priya, due friday',
    'what is blocked this cycle?',
    'show urgent bugs'
  ];
  function staticCommands() {
    var cmds = [];
    VIEWS.concat(PAGES).forEach(function (v) { cmds.push({ icon: v.icon, label: 'Go to ' + v.label, hint: 'G ' + v.key.toUpperCase(), run: function () { closePalette(); go(v.id); } }); });
    cmds.push({ icon: '+', label: 'Create new issue', hint: 'C', run: function () { closePalette(); openCreate(); } });
    cmds.push({ icon: '✦', label: 'Run AI grooming', run: function () { closePalette(); go('grooming'); runGroomAI(); } });
    cmds.push({ icon: '⇩', label: 'Export for Jira import (CSV)', run: function () { closePalette(); doExport('jira_csv'); } });
    cmds.push({ icon: '▥', label: 'Toggle list / board', hint: 'V', run: function () { closePalette(); S.layout = S.layout === 'list' ? 'board' : 'list'; render(); } });
    S.ws.projects.forEach(function (p) { cmds.push({ icon: '◆', label: 'Open project ' + p.name, run: function () { closePalette(); go('project:' + p.id); } }); });
    return cmds;
  }
  function openPalette(prefill) {
    S.pal = { open: true, items: [], idx: 0, result: null, busy: false };
    $('palette').hidden = false;
    var inp = $('palInput');
    inp.value = typeof prefill === 'string' ? prefill : '';
    $('palMode').textContent = '';
    renderPalette();
    setTimeout(function () { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }, 10);
  }
  function closePalette() { S.pal.open = false; $('palette').hidden = true; }
  function renderPalette() {
    var body = clear($('palBody')), q = $('palInput').value.trim(), items = [];
    if (S.pal.busy) { body.appendChild(h('div', { class: 'plan' }, h('span', { class: 'spinner' }), ' Working it out…')); return; }
    if (S.pal.result) return renderPlan(body, S.pal.result);
    if (q) items.push({ icon: '›', label: 'Run: “' + q + '”', hint: 'Enter', ask: q });
    var low = q.toLowerCase();
    var cmds = staticCommands().filter(function (c) { return !low || c.label.toLowerCase().indexOf(low) >= 0; });
    var issues = !q ? [] : S.issues.filter(function (i) { return (i.id + ' ' + i.title).toLowerCase().indexOf(low) >= 0; }).slice(0, 6)
      .map(function (i) { return { icon: '•', label: i.id + '  ' + i.title, status: i.status, run: function () { closePalette(); openDetail(i.id); } }; });
    var sugg = q ? [] : SUGGEST.map(function (s) { return { icon: '✦', label: s, ask: s, sugg: true }; });
    S.pal.items = items.concat(issues, sugg, cmds.slice(0, q ? 8 : 6));
    if (S.pal.idx >= S.pal.items.length) S.pal.idx = 0;
    var lastGroup = '';
    S.pal.items.forEach(function (it, n) {
      var grp = it.ask && !it.sugg ? '' : it.sugg ? 'Try in plain English' : it.status ? 'Issues' : 'Commands';
      if (grp && grp !== lastGroup) { body.appendChild(h('div', { class: 'pal-h' }, grp)); lastGroup = grp; }
      body.appendChild(h('div', { class: 'pal-item' + (n === S.pal.idx ? ' on' : ''), onclick: function () { S.pal.idx = n; runPalItem(); }, onmousemove: function () { if (S.pal.idx !== n) { S.pal.idx = n; renderPalette(); } } },
        it.status ? statusIcon(it.status) : h('span', { class: 'pi' }, it.icon), h('span', null, it.label), it.hint ? h('span', { class: 'k' }, it.hint) : null));
    });
  }
  function runPalItem() {
    var it = S.pal.items[S.pal.idx];
    if (!it) return;
    if (it.ask) return ask(it.ask);
    it.run();
  }
  function ask(text) {
    $('palInput').value = text;
    var palette = S.pal;
    S.pal.busy = true; renderPalette();
    api('POST', 'command', { text: text }).then(function (r) {
      if (S.pal !== palette || !palette.open) return;
      S.pal.busy = false; S.pal.result = r;
      $('palMode').textContent = '';
      $('palMode').appendChild(h('span', { class: 'badge ' + (r.mode === 'live' ? 'live' : r.mode === 'saved' ? 'saved' : '') },
        r.mode === 'live' ? 'Claude' : r.mode === 'saved' ? 'Saved Claude answer' : 'Built-in rules'));
      renderPalette();
    }).catch(function (e) { if (S.pal !== palette || !palette.open) return; S.pal.busy = false; toast(e.message, true); renderPalette(); });
  }
  function renderPlan(body, r) {
    var box = h('div', { class: 'plan' }, h('div', { class: 'reply' }, r.reply || ''));
    if (r.ops && r.ops.length) {
      box.appendChild(h('div', { class: 'pal-h', style: 'padding-left:0' }, 'Proposed changes (nothing changes until you apply)'));
      (r.steps || []).forEach(function (s, n) { box.appendChild(h('div', { class: 'step' }, h('span', { class: 'num' }, String(n + 1)), h('span', null, s))); });
    }
    if (r.problems && r.problems.length) box.appendChild(h('div', { class: 'problems' }, r.problems.map(function (p) { return h('div', null, '✕ ' + p); })));
    if (r.results && r.results.length) {
      r.results.forEach(function (x) {
        box.appendChild(h('div', { class: 'pal-item', onclick: function () { closePalette(); openDetail(x.id); } }, statusIcon(x.status), priIcon(x.priority),
          h('span', { style: 'font-family:var(--mono);color:var(--dim);font-size:12px' }, x.id), h('span', null, x.title), h('span', { class: 'k' }, (person(x.assignee) || {}).name || '')));
      });
    }
    var acts = h('div', { class: 'acts' });
    if (r.ops && r.ops.length && !(r.problems && r.problems.length)) {
      acts.appendChild(h('button', { class: 'btn primary', onclick: applyPlan }, 'Apply ' + r.ops.length + ' change' + (r.ops.length > 1 ? 's' : '') + ' ', h('kbd', null, isMac ? '⌘↵' : 'Ctrl ↵')));
    }
    acts.appendChild(h('button', { class: 'btn', onclick: function () { S.pal.result = null; $('palMode').textContent = ''; renderPalette(); $('palInput').focus(); } }, 'Edit'));
    acts.appendChild(h('button', { class: 'btn ghost', onclick: closePalette }, 'Close'));
    box.appendChild(acts);
    if (r.trace && r.trace.length) box.appendChild(h('div', { class: 'trace' }, 'Agent steps: ' + r.trace.map(function (t) { return t.tool + (t.error ? ' (rejected)' : ''); }).join(' → ')));
    body.appendChild(box);
  }
  function applyPlan() {
    var r = S.pal.result;
    if (!r || !r.ops || !r.ops.length) return;
    api('POST', 'apply', { ops: r.ops }).then(function (res) {
      if (!res.ok) { r.problems = res.problems; renderPalette(); return; }
      closePalette();
      toast('Applied: ' + res.touched.join(', '));
      refreshIssues().then(function () { if (res.touched.length) openDetail(res.touched[res.touched.length - 1]); });
    }).catch(function (e) { toast(e.message, true); });
  }

  // ------------------------------------------------------------------ cycles
  function renderCycles(content, titleEl, sub) {
    titleEl.textContent = 'Cycles';
    sub.textContent = 'Two-week cycles. Progress and forecast are computed from your own history.';
    if (!S.cycles) { api('GET', 'cycles').then(function (r) { S.cycles = r.cycles; if (S.view === 'cycles') render(); }); content.appendChild(h('div', { class: 'empty' }, h('span', { class: 'spinner' }))); return; }
    var pad = h('div', { class: 'pad' });
    var act = S.cycles.filter(function (c) { return c.state === 'active'; })[0];
    if (act) {
      var f = act.forecast || {};
      pad.appendChild(h('div', { class: 'grid c4' },
        stat(act.done + ' / ' + act.scope, 'points done in ' + act.name, act.done_issues + ' of ' + act.issues + ' issues'),
        stat(act.velocity !== null ? String(act.velocity) : '–', 'velocity (points per cycle)', 'average of the last 3 cycles'),
        stat(f.expected_pct !== undefined ? f.expected_pct + '%' : '–', 'forecast done by ' + fmtDay(act.end), f.working_days_left + ' working days left'),
        stat(f.spill_points !== undefined ? String(f.spill_points) : '–', 'points likely to spill over', act.unestimated + ' unestimated (counted as 1)')));
      var ch = h('div', { class: 'panel chart', style: 'margin-top:14px' }, h('h3', null, act.name + ' burn-up', h('span', { class: 'r' }, fmtDay(act.start) + ' – ' + fmtDay(act.end))));
      ch.appendChild(burnup(act));
      ch.appendChild(h('div', { class: 'legend' }, h('span', null, h('i', { style: 'background:var(--muted)' }), 'Scope'), h('span', null, h('i', { style: 'background:var(--accent)' }), 'Done'),
        h('span', null, h('i', { style: 'background:var(--warn)' }), 'Forecast at current velocity')));
      ch.appendChild(h('p', { class: 'note' + (f.at_risk ? ' risk' : '') }, f.note || ''));
      pad.appendChild(ch);
    }
    var list = h('div', { class: 'panel', style: 'margin-top:14px' }, h('h3', null, 'All cycles'));
    S.cycles.slice().reverse().forEach(function (c) {
      var pct = c.scope ? Math.round(100 * c.done / c.scope) : 0;
      list.appendChild(h('div', { class: 'cyc-row' }, h('b', null, c.name), h('span', { class: 'note' }, fmtDay(c.start) + ' – ' + fmtDay(c.end)),
        h('div', { class: 'bar' }, h('span', { style: 'width:' + pct + '%' })), h('span', null, c.done + ' / ' + c.scope + ' pts'),
        h('span', { class: 'health ' + (c.state === 'active' ? 'at_risk' : c.state === 'completed' ? 'on_track' : '') }, c.state)));
    });
    pad.appendChild(list);
    content.appendChild(pad);
  }
  function stat(v, l, sub) { return h('div', { class: 'panel stat' }, h('div', { class: 'v' }, v), h('div', { class: 'l' }, l), sub ? h('div', { class: 'l', style: 'color:var(--dim)' }, sub) : null); }
  function burnup(c) {
    var W = 900, H = 240, P = 34;
    var start = new Date(c.start + 'T12:00:00'), end = new Date(c.end + 'T12:00:00');
    var days = Math.round((end - start) / 86400000) + 1;
    var maxY = Math.max(c.scope, 1) * 1.1;
    function X(i) { return P + (W - 2 * P) * i / (days - 1); }
    function Y(v) { return H - P + 4 - (H - 2 * P) * v / maxY; }
    var s = svg('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none' });
    for (var g = 0; g <= 4; g++) {
      var v = Math.round(maxY * g / 4);
      s.appendChild(svg('line', { x1: P, x2: W - P, y1: Y(v), y2: Y(v), stroke: 'var(--border)', 'stroke-width': 1 }));
      var t = svg('text', { x: 4, y: Y(v) + 4, fill: 'var(--dim)', 'font-size': 11 }); t.textContent = v; s.appendChild(t);
    }
    var series = c.series || [];
    function path(key) { return series.map(function (p, i) { return (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(p[key]).toFixed(1); }).join(' '); }
    if (series.length) {
      s.appendChild(svg('path', { d: path('scope'), fill: 'none', stroke: 'var(--muted)', 'stroke-width': 2 }));
      var area = path('done') + ' L' + X(series.length - 1).toFixed(1) + ' ' + Y(0) + ' L' + X(0) + ' ' + Y(0) + ' Z';
      s.appendChild(svg('path', { d: area, fill: 'var(--accent-soft)' }));
      s.appendChild(svg('path', { d: path('done'), fill: 'none', stroke: 'var(--accent)', 'stroke-width': 2.5 }));
      var last = series[series.length - 1];
      if (c.forecast) {
        s.appendChild(svg('path', { d: 'M' + X(series.length - 1) + ' ' + Y(last.done) + ' L' + X(days - 1) + ' ' + Y(c.forecast.expected_done_at_end), fill: 'none', stroke: 'var(--warn)', 'stroke-width': 2, 'stroke-dasharray': '6 5' }));
        s.appendChild(svg('circle', { cx: X(days - 1), cy: Y(c.forecast.expected_done_at_end), r: 4, fill: 'var(--warn)' }));
      }
      s.appendChild(svg('line', { x1: X(series.length - 1), x2: X(series.length - 1), y1: P - 10, y2: H - P + 4, stroke: 'var(--dim)', 'stroke-dasharray': '2 3' }));
      var tt = svg('text', { x: X(series.length - 1) + 5, y: P - 2, fill: 'var(--muted)', 'font-size': 11 }); tt.textContent = 'today'; s.appendChild(tt);
    }
    [0, days - 1].forEach(function (i) {
      var d = new Date(start.getTime() + i * 86400000);
      var lab = svg('text', { x: X(i) - (i ? 30 : 0), y: H - 6, fill: 'var(--dim)', 'font-size': 11 }); lab.textContent = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }); s.appendChild(lab);
    });
    return s;
  }

  // ------------------------------------------------------------------ projects
  function renderProjects(content, titleEl, sub) {
    titleEl.textContent = 'Projects';
    sub.textContent = 'Health compares work done with time used before each target date.';
    if (!S.projects) { api('GET', 'projects').then(function (r) { S.projects = r.projects; if (S.view === 'projects') render(); }); return; }
    var pad = h('div', { class: 'pad' }), panel = h('div', { class: 'panel', style: 'padding:0' });
    panel.appendChild(h('div', { class: 'prj', style: 'cursor:default;color:var(--dim);font-size:11.5px;text-transform:uppercase' }, h('span', null, 'Project'), h('span', null, 'Progress'),
      h('span', null, 'Health'), h('span', null, 'Target'), h('span', null, 'Lead'), h('span', null, 'Open')));
    S.projects.forEach(function (p) {
      var lead = person(p.lead);
      panel.appendChild(h('div', { class: 'prj', onclick: function () { go('project:' + p.id); } },
        h('div', null, h('div', { class: 'nm' }, h('span', { class: 'dot', style: 'display:inline-block;width:8px;height:8px;border-radius:3px;margin-right:8px;background:' + projColor(p.id) }), p.name), h('div', { class: 'cl' }, p.client)),
        h('div', null, h('div', { class: 'bar', title: p.pct + '% done, ' + p.time_used_pct + '% of the time used' }, h('span', { style: 'width:' + p.pct + '%' }), h('span', { class: 'time', style: 'width:' + p.time_used_pct + '%' })),
          h('div', { class: 'cl', style: 'margin-top:4px' }, p.pct + '% done · ' + p.time_used_pct + '% of time used')),
        h('span', null, h('span', { class: 'health ' + p.health }, p.health.replace('_', ' '))),
        h('span', null, p.target ? fmtDay(p.target) : '–'), h('span', null, lead ? lead.name : '–'),
        h('span', null, p.open + (p.urgent_open ? ' (' + p.urgent_open + ' urgent)' : ''))));
    });
    pad.appendChild(panel); content.appendChild(pad);
  }

  // ------------------------------------------------------------------ grooming
  function loadGrooming() { return api('GET', 'grooming').then(function (r) { S.grooming = r; if (S.view === 'grooming') render(); }); }
  function runGroomAI() {
    S.groomBusy = true; if (S.view === 'grooming') render();
    api('POST', 'grooming/ai', {}).then(function (r) { S.groomBusy = false; S.grooming = r; render(); toast(r.ai_mode === 'off' ? 'Claude is off: showing the code checks only' : 'Grooming suggestions ready'); })
      .catch(function (e) { S.groomBusy = false; toast(e.message, true); render(); });
  }
  function renderGrooming(content, titleEl, sub) {
    titleEl.textContent = 'AI grooming';
    sub.textContent = 'The code finds the problems; Claude explains duplicates and drafts acceptance criteria. You decide.';
    if (!S.grooming) { loadGrooming(); content.appendChild(h('div', { class: 'empty' }, h('span', { class: 'spinner' }))); return; }
    var g = S.grooming, c = g.checks, aiAns = g.ai;
    if (!aiAns && S.status.ai === 'saved' && !S.groomAuto) { S.groomAuto = true; runGroomAI(); }
    var right = $('topRight');
    right.insertBefore(h('button', { class: 'btn primary', onclick: runGroomAI, disabled: S.groomBusy ? 'true' : null },
      S.groomBusy ? h('span', { class: 'spinner' }) : '✦', S.groomBusy ? ' Thinking…' : ' Run AI grooming'), right.firstChild);
    var pad = h('div', { class: 'pad' });
    pad.appendChild(h('div', { class: 'grid c4' }, stat(String(c.duplicates.length), 'likely duplicates'), stat(String(c.missing_acceptance.length), 'missing acceptance criteria'),
      stat(String(c.stale.length + c.blocked.length), 'stale or blocked'), stat(String(c.overdue.length + c.unassigned_high.length), 'overdue or unowned urgent work')));
    if (aiAns && aiAns.summary) pad.appendChild(h('div', { class: 'panel', style: 'margin-top:14px' }, h('h3', null, '✦ Summary', h('span', { class: 'r src' }, g.ai_mode === 'saved' ? 'Saved Claude answer (demo)' : 'Claude, checked')), h('div', null, aiAns.summary)));
    if (g.ai_problems && g.ai_problems.length) pad.appendChild(h('div', { class: 'warnbox', style: 'margin-top:14px' }, 'Claude\'s answer failed the checks twice, so only the code checks are shown: ' + g.ai_problems.slice(0, 3).join('; ')));
    var cols = h('div', { class: 'grid c2', style: 'margin-top:14px' });
    var dupP = h('div', { class: 'panel' }, h('h3', null, 'Duplicates', h('span', { class: 'r' }, 'similarity computed in code')));
    if (!c.duplicates.length) dupP.appendChild(h('div', { class: 'note' }, 'No likely duplicates.'));
    c.duplicates.forEach(function (d) {
      var why = aiAns && (aiAns.duplicates || []).filter(function (x) { return (x.keep === d.keep && x.close === d.close) || (x.keep === d.close && x.close === d.keep); })[0];
      var keep = why ? why.keep : d.keep, close = why ? why.close : d.close;
      dupP.appendChild(h('div', { class: 'dup' }, h('div', { class: 'pair' },
        h('div', null, h('span', { class: 'gitem-id id', style: 'font-family:var(--mono);color:var(--dim);margin-right:8px;cursor:pointer', onclick: function () { openDetail(keep); } }, keep), titleOf(keep), h('span', { class: 'tag', style: 'margin-left:8px' }, 'keep')),
        h('div', null, h('span', { style: 'font-family:var(--mono);color:var(--dim);margin-right:8px;cursor:pointer', onclick: function () { openDetail(close); } }, close), titleOf(close), h('span', { class: 'tag', style: 'margin-left:8px' }, 'close'))),
        why ? h('div', { class: 'why' }, '✦ ' + why.reason) : h('div', { class: 'why' }, aiAns ? 'Claude did not confirm this pair: check it yourself.' : 'Run AI grooming for an explanation.'),
        h('div', { class: 'acts' }, h('span', { class: 'score' }, Math.round(d.score * 100) + '% similar'),
          h('button', { class: 'btn', onclick: function () {
            api('POST', 'grooming/accept', { kind: 'duplicate', keep: keep, close: close }).then(function () { toast(close + ' closed as a duplicate of ' + keep); S.grooming = null; refreshIssues(); })
              .catch(function (e) { toast(e.message, true); });
          } }, 'Merge into ' + keep))));
    });
    cols.appendChild(dupP);
    var acP = h('div', { class: 'panel' }, h('h3', null, 'Missing acceptance criteria', h('span', { class: 'r' }, c.missing_acceptance.length + ' issues')));
    var drafts = {};
    ((aiAns && aiAns.acceptance) || []).forEach(function (a) { drafts[a.id] = a.criteria; });
    c.missing_acceptance.slice().sort(function (a, b) { return (drafts[b.id] ? 1 : 0) - (drafts[a.id] ? 1 : 0); }).slice(0, 14).forEach(function (m) {
      var crit = drafts[m.id];
      var box = h('div', { class: 'ac' }, h('div', null, h('span', { style: 'font-family:var(--mono);color:var(--dim);margin-right:8px;cursor:pointer', onclick: function () { openDetail(m.id); } }, m.id), m.title,
        h('span', { class: 'tag', style: 'margin-left:8px' }, STATUS_LABEL[m.status])));
      if (crit) {
        box.appendChild(h('ul', null, crit.map(function (x) { return h('li', null, x); })));
        box.appendChild(h('div', { class: 'acts', style: 'display:flex;gap:8px;align-items:center' }, h('span', { class: 'src' }, g.ai_mode === 'saved' ? '✦ Saved Claude draft' : '✦ Claude draft, grounded in the issue text'),
          h('button', { class: 'btn', style: 'margin-left:auto', onclick: function () {
            api('POST', 'grooming/accept', { kind: 'acceptance', id: m.id, criteria: crit }).then(function () { toast('Criteria added to ' + m.id); S.grooming = null; refreshIssues(); })
              .catch(function (e) { toast(e.message, true); });
          } }, 'Add to issue')));
      }
      acP.appendChild(box);
    });
    cols.appendChild(acP);
    pad.appendChild(cols);
    var other = h('div', { class: 'grid c2', style: 'margin-top:14px' });
    function listPanel(title, rows, fmt) {
      var p = h('div', { class: 'panel' }, h('h3', null, title, h('span', { class: 'r' }, String(rows.length))));
      if (!rows.length) p.appendChild(h('div', { class: 'note' }, 'None.'));
      rows.forEach(function (r) { p.appendChild(h('div', { class: 'gitem' }, h('span', { class: 'id', onclick: function () { openDetail(r.id); } }, r.id), h('span', { class: 'grow' }, r.title), h('span', { class: 'note' }, fmt(r)))); });
      return p;
    }
    other.appendChild(listPanel('Stale in progress', c.stale, function (r) { return r.days + ' working days quiet · ' + ((person(r.assignee) || {}).name || ''); }));
    other.appendChild(listPanel('Blocked', c.blocked, function (r) { return 'by ' + r.blocked_by.join(', '); }));
    other.appendChild(listPanel('Overdue', c.overdue, function (r) { return r.days + ' days late'; }));
    other.appendChild(listPanel('Urgent or high, nobody assigned', c.unassigned_high, function (r) { return PRI_LABEL[r.priority]; }));
    other.appendChild(listPanel('Planned but unestimated', c.unestimated, function (r) { return (cycle(r.cycle) || {}).name || ''; }));
    pad.appendChild(other);
    content.appendChild(pad);
  }
  function titleOf(id) { var i = S.issues.filter(function (x) { return x.id === id; })[0]; return i ? i.title : ''; }

  // ------------------------------------------------------------------ import / export
  function doExport(fmt, scope) {
    api('POST', 'export', { format: fmt, scope: scope || 'all' }).then(function (r) {
      toast('Exported ' + r.issues + ' issues: ' + r.file);
      var a = h('a', { href: r.url, download: r.file }); document.body.appendChild(a); a.click(); a.remove();
    }).catch(function (e) { toast(e.message, true); });
  }
  function renderIO(content, titleEl, sub) {
    titleEl.textContent = 'Import & export';
    sub.textContent = 'Jira is read-only: Velocity copies issues in and never writes back. Exports are files you upload yourself.';
    var pad = h('div', { class: 'pad' }), cols = h('div', { class: 'grid c2' });
    var j = S.status.jira || {};
    var site = h('input', { value: j.site || '', placeholder: 'youragency.atlassian.net' }), email = h('input', { value: j.email || '', placeholder: 'you@youragency.com' });
    var token = h('input', { type: 'password', placeholder: j.token_saved ? 'Saved (leave blank to keep)' : 'Jira API token', autocomplete: 'off' });
    var jql = h('input', { value: j.jql || '', placeholder: 'project = KES AND statusCategory != Done' });
    var res = h('div', { class: 'result' });
    function showRes(r) {
      res.className = 'result ' + (r.ok ? 'ok' : 'err');
      res.textContent = r.detail + (r.counts ? ' Created ' + r.counts.created + ', refreshed ' + r.counts.updated + ', ' + r.counts.people_added + ' people, ' + r.counts.projects_added + ' projects, ' + r.counts.cycles_added + ' cycles added.' : '');
      if (r.ok) refreshIssues();
    }
    var jiraP = h('div', { class: 'panel' }, h('h3', null, 'Import from Jira (read-only)'),
      h('div', { class: 'form' }, h('label', null, 'Jira site', site), h('label', null, 'Your Jira email', email), h('label', null, 'API token (saved to .env, never shown again)', token),
        h('label', null, 'JQL query', jql)),
      h('div', { style: 'display:flex;gap:8px;margin-top:12px;flex-wrap:wrap' },
        h('button', { class: 'btn primary', onclick: function () {
          res.className = 'result'; res.textContent = 'Reading from Jira…';
          api('POST', 'import/jira', { site: site.value, email: email.value, token: token.value, jql: jql.value }).then(function (r) { token.value = ''; showRes(r); }).catch(function (e) { showRes({ ok: false, detail: e.message }); });
        } }, 'Import issues'),
        S.status.demo ? h('button', { class: 'btn', onclick: function () { api('POST', 'import/sample', {}).then(showRes).catch(function (e) { showRes({ ok: false, detail: e.message }); }); } }, 'Import the sample Jira export (demo)') : null),
      h('p', { class: 'note' }, 'Velocity runs one JQL search with GET requests only. It cannot create, edit, move or comment on anything in Jira. Get a token at id.atlassian.com > Security > API tokens.'), res);
    cols.appendChild(jiraP);
    var fres = h('div', { class: 'result' });
    var file = h('input', { type: 'file', accept: '.csv,.json', style: 'display:none' });
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return;
      var rd = new FileReader();
      rd.onload = function () {
        api('POST', 'import/file', { name: f.name, content: String(rd.result) }).then(function (r) {
          fres.className = 'result ' + (r.ok ? 'ok' : 'err'); fres.textContent = r.detail; if (r.ok) refreshIssues();
        }).catch(function (e) { fres.className = 'result err'; fres.textContent = e.message; });
      };
      rd.readAsText(f);
    });
    var fileP = h('div', { class: 'panel' }, h('h3', null, 'Import a file'),
      h('div', { class: 'drop-zone', onclick: function () { file.click(); } }, h('div', { style: 'font-size:22px' }, '⇪'), 'Choose a CSV (Velocity template or a Jira CSV export) or a Jira JSON export'), file,
      h('p', { class: 'note' }, 'Template: ', h('a', { href: '/templates/velocity_issues_template.csv', download: 'velocity_issues_template.csv' }, 'velocity_issues_template.csv')), fres);
    cols.appendChild(fileP);
    pad.appendChild(cols);
    var exp = h('div', { class: 'panel', style: 'margin-top:14px' }, h('h3', null, 'Export'),
      h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' },
        h('button', { class: 'btn primary', onclick: function () { doExport('jira_csv'); } }, '⇩ CSV for Jira import'),
        h('button', { class: 'btn', onclick: function () { doExport('jira_csv', 'open'); } }, '⇩ Open issues only (Jira CSV)'),
        h('button', { class: 'btn', onclick: function () { doExport('csv'); } }, '⇩ Velocity CSV'),
        h('button', { class: 'btn', onclick: function () { doExport('json'); } }, '⇩ Full workspace (JSON)')),
      h('p', { class: 'note' }, 'The Jira CSV uses Jira\'s importer columns (Summary, Issue Type, Status, Priority, Assignee, repeated Labels, Story Points, Sprint, Component/s and link columns). In Jira: Settings > System > External System Import > CSV.'));
    pad.appendChild(exp);
    content.appendChild(pad);
  }

  // ------------------------------------------------------------------ keyboard
  function typing(e) { var t = e.target; return t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable); }
  document.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); if (S.pal.open) closePalette(); else openPalette(); return; }
    if (S.pal.open) {
      if (e.key === 'Escape') { e.preventDefault(); if (S.pal.result) { S.pal.result = null; $('palMode').textContent = ''; renderPalette(); } else closePalette(); return; }
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); applyPlan(); return; }
      if (S.pal.result) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); S.pal.idx = Math.min(S.pal.items.length - 1, S.pal.idx + 1); renderPalette(); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); S.pal.idx = Math.max(0, S.pal.idx - 1); renderPalette(); return; }
      if (e.key === 'Enter') { e.preventDefault(); runPalItem(); return; }
      return;
    }
    if (!$('modal').hidden) { if (e.key === 'Escape') closeModal(); return; }
    if (e.key === 'Escape') { if (typing(e)) { e.target.blur(); return; } if (S.detailId) closeDetail(); return; }
    if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
    var k = e.key;
    if (S.gPending) {
      S.gPending = false;
      var all = VIEWS.concat(PAGES).filter(function (v) { return v.key === k.toLowerCase(); })[0];
      if (all) { e.preventDefault(); go(all.id); }
      return;
    }
    var selId = S.visible[S.selected];
    if (k === 'g') { S.gPending = true; setTimeout(function () { S.gPending = false; }, 1200); return; }
    if (k === 'c') { e.preventDefault(); openCreate(); return; }
    if (k === '?') { showHelp(); return; }
    if (k === '/') { var q = $('filterQ'); if (q) { e.preventDefault(); q.focus(); } return; }
    if (k === 'v' && isListView(S.view)) { S.layout = S.layout === 'list' ? 'board' : 'list'; render(); return; }
    if (k === 'j' || k === 'ArrowDown') { if (S.visible.length) { e.preventDefault(); S.selected = Math.min(S.visible.length - 1, S.selected + 1); highlight(); if (S.detailId) openDetail(S.visible[S.selected]); } return; }
    if (k === 'k' || k === 'ArrowUp') { if (S.visible.length) { e.preventDefault(); S.selected = Math.max(0, S.selected - 1); highlight(); if (S.detailId) openDetail(S.visible[S.selected]); } return; }
    if (k === 'Enter' && selId) { openDetail(selId); return; }
    if (selId && k === 's') { e.preventDefault(); openPalette('move ' + selId + ' to '); return; }
    if (selId && k === 'a') { e.preventDefault(); openPalette('assign ' + selId + ' to '); return; }
    if (selId && k === 'p') { e.preventDefault(); openPalette('set priority of ' + selId + ' to '); return; }
  });
  $('palInput').addEventListener('input', function () { S.pal.result = null; S.pal.idx = 0; $('palMode').textContent = ''; renderPalette(); });
  $('palette').addEventListener('click', function (e) { if (e.target === $('palette')) closePalette(); });
  $('cmdkBtn').addEventListener('click', function () { openPalette(); });

  // ------------------------------------------------------------------ boot
  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || '');
    try {
      if (m) { S.token = m[1]; sessionStorage.setItem(TOKEN_KEY, S.token); }
      else S.token = sessionStorage.getItem(TOKEN_KEY) || '';
    } catch (err) { if (m) S.token = m[1]; }
    if (!S.token) {
      clear($('content')).appendChild(h('div', { class: 'empty' }, h('b', null, 'Open Velocity from the link in your terminal'), 'The link contains this session\'s private key.'));
      return;
    }
    var vm = /[#&]v=([a-z:-]+)/.exec(location.hash || '') || /[?&]v=([a-z:-]+)/.exec(location.search || '');
    var om = /[#&]open=([A-Za-z0-9-]+)/.exec(location.hash || '');
    var pm = /[#&]ask=([^&]+)/.exec(location.hash || '');
    if (vm) S.view = vm[1];
    try { if (m) history.replaceState(null, '', location.pathname); } catch (err) { /* ignore */ }
    loadAll().then(function () {
      if (om) openDetail(om[1]);
      if (pm) { openPalette(); ask(decodeURIComponent(pm[1])); }
    }).catch(function (e) {
      clear($('content')).appendChild(h('div', { class: 'empty' }, h('b', null, 'Could not reach Velocity'), e.message + '. Restart it with python3 run.py and use the new link.'));
    });
  }
  boot();
})();
