/* Project OS web UI. Vanilla JS, no dependencies. Every API string is inserted as text (never innerHTML).
 * The session token comes from the URL fragment (#t=...) and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'projectos.session';
  var AV = ['#ff9f80', '#7fb0ff', '#7ee0b0', '#c9a0ff', '#ffd36e', '#6fdde0', '#ff8fb1', '#b6e36a'];
  var S = { token: '', status: null, view: 'home', board: null, tab: 'table', q: '', dash: null, collapsed: {}, gen: null, genBusy: false, gapsOnly: false, epoch: 0 };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v; else if (k === 'style') el.setAttribute('style', v);
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(m, err) { var t = h('div', { class: 'toast' + (err ? ' err' : '') }, m); $('toasts').appendChild(t); setTimeout(function () { t.remove(); }, 3500); }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }
  function people() { return S.status ? S.status.people : []; }
  function person(id) { return people().filter(function (p) { return p.id === id; })[0]; }
  function avatar(id) {
    var p = person(id); if (!p) return h('span', { class: 'av', style: 'background:var(--panel2);color:var(--dim)' }, '–');
    var i = people().indexOf(p);
    return h('span', { class: 'av', title: p.name, style: 'background:' + AV[i % AV.length] }, p.name.split(/\s+/).map(function (w) { return w[0]; }).join('').slice(0, 2).toUpperCase());
  }
  function today() { return (S.status && S.status.today) || new Date().toISOString().slice(0, 10); }
  function fmt(d) { return d ? new Date(d + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : ''; }
  function boardColor(i) { return ['#ff7a59', '#5e9cf5', '#4cc38a', '#b07ee8', '#f2b33d', '#3cc4c4', '#e88f4f'][i % 7]; }
  function statusCol(b) { return b.columns.filter(function (c) { return c.type === 'status'; })[0]; }
  function colorOf(col, v) { return (col.colors && col.colors[v]) || '#9aa3b2'; }
  function isDone(v) { return ['done', 'complete', 'completed', 'launched', 'live', 'approved', 'closed', 'delivered', 'signed off'].indexOf(String(v || '').toLowerCase()) >= 0; }

  // ------------------------------------------------------------------ shell
  function loadStatus() {
    return api('GET', 'status').then(function (s) { S.status = s; s.today = s.today || null; renderShell(); });
  }
  function renderShell() {
    var s = S.status;
    $('wsName').textContent = s.workspace + (s.demo ? ' · demo' : '');
    clear($('aiBadge')).appendChild(h('span', { class: 'badge ' + (s.ai === 'live' ? 'live' : s.ai === 'saved' ? 'saved' : '') },
      s.ai === 'live' ? '● Claude on' : s.ai === 'saved' ? '● Saved Claude answers' : '○ Built-in generator'));
    $('bellDot').hidden = !s.unread;
    var r = clear($('rail'));
    r.appendChild(h('a', { class: S.view === 'home' ? 'on' : '', onclick: function () { go('home'); } }, h('span', null, '⌂'), h('span', { class: 't' }, 'Dashboard')));
    r.appendChild(h('div', { class: 'h' }, 'Boards'));
    s.boards.forEach(function (b, i) {
      r.appendChild(h('a', { class: S.view === b.id ? 'on' : '', onclick: function () { go(b.id); } }, h('span', { class: 'sw', style: 'background:' + boardColor(i) }),
        h('span', { class: 't' }, b.name), b.overdue ? h('span', { class: 'n bad', title: 'overdue' }, String(b.overdue)) : h('span', { class: 'n' }, b.pct + '%')));
    });
    r.appendChild(h('a', { onclick: openNewBoard }, h('span', null, '+'), h('span', { class: 't' }, 'New board')));
    r.appendChild(h('div', { class: 'h' }, 'Data'));
    r.appendChild(h('a', { class: S.view === 'import' ? 'on' : '', onclick: function () { go('import'); } }, h('span', null, '⇅'), h('span', { class: 't' }, 'Import from Jira or CSV')));
    var foot = h('div', { class: 'foot' }, 'Automations run locally. Enabled Jira sync sends linked issue edits to Jira. Exports are files you upload yourself.');
    if (s.injection_flags && s.injection_flags.length) foot.appendChild(h('div', { style: 'margin-top:8px' }, h('span', { class: 'badge warn' }, '⚠ ' + s.injection_flags.length + ' imported item(s) contain AI instructions')));
    r.appendChild(foot);
  }
  function go(v) { var changed = S.view !== v; S.epoch++; S.view = v; if (changed) { S.tab = 'table'; S.q = ''; S.gapsOnly = false; } S.board = null; renderShell(); render(); $('main').scrollTop = 0; }
  function render() {
    if (S.view === 'home') return renderHome();
    if (S.view === 'import') return renderImport();
    var view = S.view, epoch = ++S.epoch;
    api('GET', 'board/' + encodeURIComponent(view)).then(function (b) { if (S.view !== view || S.epoch !== epoch) return; S.board = b; renderBoard(); }).catch(function (e) { if (S.view !== view || S.epoch !== epoch) return; toast(e.message, true); go('home'); });
  }
  function refresh() { return loadStatus().then(render); }

  // ------------------------------------------------------------------ dashboard
  function renderHome() {
    var m = clear($('main'));
    m.appendChild(h('div', { class: 'head' }, h('h1', null, 'Dashboard'), h('p', { class: 'desc' }, 'Every board, every person, everything late. Computed on this computer from your boards.')));
    var body = h('div', { class: 'body', style: 'padding-top:16px' }); m.appendChild(body);
    api('GET', 'dashboard').then(function (d) {
      var t = d.totals;
      body.appendChild(h('div', { class: 'cards' }, kpi(t.boards + ' boards', t.items + ' items'), kpi(Math.round(100 * t.done / Math.max(1, t.items)) + '%', 'of items done'),
        kpi(String(t.stuck), 'stuck', t.stuck ? 'var(--bad)' : ''), kpi(String(t.overdue), 'overdue', t.overdue ? 'var(--bad)' : ''),
        kpi(String(t.automations), 'automations live'), kpi(String(t.rule_runs), 'automation runs logged'),
        kpi(String(S.status.unread), 'unread notifications'), kpi(String(people().length), 'people on the team')));
      var two = h('div', { class: 'two' }); body.appendChild(two);
      var left = h('div', { class: 'cards', style: 'grid-template-columns:1fr 1fr;align-content:start' });
      d.boards.forEach(function (b, i) {
        var bv = S.status.boards[i];
        left.appendChild(h('div', { class: 'card bcard', onclick: function () { go(b.id); } }, h('h3', null, h('span', { class: 'sw', style: 'width:10px;height:10px;border-radius:3px;display:inline-block;background:' + boardColor(i) }), b.name),
          h('div', { class: 'cl' }, (b.client || 'Internal') + ' · ' + b.items + ' items'),
          h('div', { class: 'meter' }, h('span', { style: 'width:' + b.pct + '%;background:var(--ok)' }), h('span', { style: 'width:' + Math.round(100 * b.stuck / Math.max(1, b.items)) + '%;background:var(--bad)' })),
          h('div', { class: 'chips' }, h('span', { class: 'chip' }, b.pct + '% done'), b.stuck ? h('span', { class: 'chip bad' }, b.stuck + ' stuck') : null,
            b.overdue ? h('span', { class: 'chip bad' }, b.overdue + ' overdue') : null, h('span', { class: 'chip' }, '⚡ ' + b.automations + ' automations'))));
      });
      var act = h('div', { class: 'card', style: 'grid-column:1 / -1' }, h('h3', null, '⚡ Automation activity', h('span', { class: 'r' }, 'latest first')));
      if (!d.recent.length) act.appendChild(h('div', { class: 'empty', style: 'padding:14px' }, 'No automation has run yet.'));
      d.recent.forEach(function (x) { act.appendChild(h('div', { class: 'li' }, h('span', { style: 'color:var(--accent)' }, '⚡'), h('div', { class: 'grow' }, h('div', null, x.item_name + ': ' + x.result), h('div', { class: 'sub' }, x.board_name + ' · ' + x.rule_text)))); });
      left.appendChild(act);
      two.appendChild(left);
      var right = h('div', null);
      var wl = h('div', { class: 'card' }, h('h3', null, 'Workload', h('span', { class: 'r' }, 'open · overdue · done')));
      var max = Math.max.apply(null, d.workload.map(function (w) { return w.open + w.done; }).concat([1]));
      d.workload.forEach(function (w) {
        wl.appendChild(h('div', { class: 'wl' }, h('span', { style: 'display:flex;gap:8px;align-items:center' }, avatar(w.id), w.name.split(' ')[0]),
          h('div', { class: 'bars' }, h('span', { style: 'width:' + 100 * (w.open - w.overdue) / max + '%;background:var(--info)' }), h('span', { style: 'width:' + 100 * w.overdue / max + '%;background:var(--bad)' }),
            h('span', { style: 'width:' + 100 * w.done / max + '%;background:var(--ok);opacity:.55' })),
          h('span', { style: 'color:var(--muted);font-size:12px;text-align:right' }, w.open + ' open')));
      });
      right.appendChild(wl);
      var od = h('div', { class: 'card', style: 'margin-top:14px' }, h('h3', null, 'Overdue', h('span', { class: 'r' }, String(d.overdue.length))));
      if (!d.overdue.length) od.appendChild(h('div', { class: 'empty', style: 'padding:14px' }, 'Nothing overdue.'));
      d.overdue.slice(0, 8).forEach(function (o) {
        od.appendChild(h('div', { class: 'li' }, avatar(o.owner), h('div', { class: 'grow' }, h('div', null, o.name), h('div', { class: 'sub' }, o.board_name + ' · ' + o.status)),
          h('span', { class: 'late' }, o.days + 'd late')));
      });
      right.appendChild(od);
      var gaps = d.accountability_gaps || [], audit = h('div', { class: 'card accountability-audit', style: 'margin-top:14px' }, h('h3', null, 'Accountability gaps', h('span', { class: 'r' }, String(gaps.length))));
      if (!gaps.length) audit.appendChild(h('p', { class: 'desc' }, 'Every task has an Accountable person through a task assignment or matching RACI row.'));
      gaps.slice(0, 10).forEach(function (gap) {
        audit.appendChild(h('button', { class: 'btn', style: 'display:block;text-align:left;width:100%;margin:6px 0', onclick: function () { go(gap.board); S.gapsOnly = true; } }, gap.name + ' · ' + gap.board_name));
      });
      if (gaps.length > 10) audit.appendChild(h('p', { class: 'sub' }, 'Showing 10 of ' + gaps.length + '. Open a board to review all tasks.'));
      right.appendChild(audit);
      two.appendChild(right);
    });
  }
  function kpi(v, l, color) { return h('div', { class: 'card kpi' }, h('div', { class: 'v', style: color ? 'color:' + color : null }, v), h('div', { class: 'l' }, l)); }

  // ------------------------------------------------------------------ board
  function renderBoard() {
    var b = S.board, m = clear($('main'));
    var tabs = [['table', '▤ Table'], ['kanban', '▥ Kanban'], ['timeline', '≡ Timeline'], ['automations', '⚡ Automations (' + b.automations.length + ')'], ['raci', '◫ RACI']];
    m.appendChild(h('div', { class: 'head' }, h('h1', null, b.name, b.client ? h('span', { class: 'badge' }, b.client) : null,
      b.source === 'jira_sync' ? h('span', { class: 'badge' }, 'Jira two-way sync') : b.source === 'jira' ? h('span', { class: 'badge' }, 'Jira snapshot') : null),
      b.description ? h('p', { class: 'desc' }, b.description) : null,
      h('div', { class: 'tabs' }, tabs.map(function (t) { return h('button', { class: S.tab === t[0] ? 'on' : '', onclick: function () { S.tab = t[0]; renderBoard(); } }, t[1]); }))));
    var tools = h('div', { class: 'tools' });
    if (S.tab === 'table' || S.tab === 'kanban' || S.tab === 'timeline') {
      var q = h('input', { type: 'search', placeholder: 'Search items…', value: S.q });
      q.addEventListener('input', function () { S.q = q.value; renderBody(); });
      tools.appendChild(q);
      var gapsOnly = h('input', { type: 'checkbox', style: 'width:auto', 'aria-label': 'Only accountability gaps' });
      gapsOnly.checked = S.gapsOnly;
      gapsOnly.addEventListener('change', function () { S.gapsOnly = gapsOnly.checked; renderBody(); });
      tools.appendChild(h('label', { style: 'display:flex;gap:6px;align-items:center;font-size:12px' }, gapsOnly, 'Only accountability gaps'));
    }
    tools.appendChild(h('span', { class: 'sp' }));
    var sum = b.summary;
    tools.appendChild(h('span', { class: 'chips' }, h('span', { class: 'chip' }, sum.pct + '% done'), sum.stuck ? h('span', { class: 'chip bad' }, sum.stuck + ' stuck') : null,
      sum.overdue ? h('span', { class: 'chip bad' }, sum.overdue + ' overdue') : null));
    tools.appendChild(h('span', { id: 'accountabilityCount', class: 'chip' + (sum.accountability_gaps ? ' bad' : '') }, sum.accountability_gaps + ' accountability gap' + (sum.accountability_gaps === 1 ? '' : 's')));
    tools.appendChild(h('button', { class: 'btn', onclick: runCheck, title: 'Fire date-based automations now' }, '⚡ Run daily check'));
    var ex = h('select', { class: 'btn', 'aria-label': 'Export' }, h('option', { value: '' }, '⇩ Export…'), h('option', { value: 'board_csv' }, 'Board CSV'),
      h('option', { value: 'jira_csv' }, 'Jira CSV importer'), h('option', { value: 'asana_csv' }, 'Asana CSV importer'), h('option', { value: 'json' }, 'Full board JSON'));
    ex.addEventListener('change', function () { if (ex.value) doExport(ex.value); ex.value = ''; });
    tools.appendChild(ex);
    m.appendChild(tools);
    if (b.jira_sync) m.appendChild(syncPanel(b));
    m.appendChild(h('div', { class: 'body', id: 'boardBody' }));
    renderBody();
  }
  function syncPanel(b) {
    var cfg = b.jira_sync, wrap = h('div', { class: 'card sync-panel', style: 'margin:12px 26px' });
    var issues = Object.keys(cfg.issues || {}), conflicts = 0;
    issues.forEach(function (key) { conflicts += Object.keys(cfg.issues[key].conflicts || {}).length; });
    wrap.appendChild(h('h3', null, 'Jira sync: ' + (cfg.enabled ? 'On' : 'Paused')));
    wrap.appendChild(h('p', { class: 'desc' }, cfg.site + ' · ' + issues.length + (issues.length === 1 ? ' linked issue' : ' linked issues') + ' · polls every 30 seconds while running. Last poll: ' + (cfg.last_run || 'waiting') + '.'));
    wrap.appendChild(h('p', { class: 'sub' }, 'Two-way: name, status, owner, due date and priority. New local tasks, groups and RACI stay local. No Jira creation or deletion.'));
    function control(body) { api('POST', 'sync/board/' + b.id, body).then(function () { toast('Sync settings updated'); if (S.view === b.id) render(); }).catch(function (e) { toast(e.message, true); }); }
    wrap.appendChild(h('div', { class: 'row' }, h('button', { class: 'btn', disabled: !cfg.enabled, onclick: function () { control({ run: true }); } }, 'Sync now'),
      h('button', { class: 'btn', onclick: function () { control({ enabled: !cfg.enabled }); } }, cfg.enabled ? 'Pause sync' : 'Resume sync'),
      h('span', { class: conflicts ? 'badge warn' : 'badge' }, conflicts + (conflicts === 1 ? ' conflict' : ' conflicts'))));
    if (cfg.error) wrap.appendChild(h('p', { class: 'result err' }, cfg.error));
    issues.forEach(function (key) {
      var issue = cfg.issues[key];
      if (issue.error) wrap.appendChild(h('p', { class: 'result err' }, key + ': ' + issue.error));
      Object.keys(issue.conflicts || {}).forEach(function (field) {
        var c = issue.conflicts[field];
        wrap.appendChild(h('div', { class: 'sync-conflict result err' },
          h('p', null, key + ' / ' + field + ': local ' + JSON.stringify(c.local) + ' · Jira ' + JSON.stringify(c.jira)),
          h('button', { class: 'btn', onclick: function () { control({ key: key, field: field, resolve: 'local' }); } }, 'Keep local'),
          h('button', { class: 'btn', onclick: function () { control({ key: key, field: field, resolve: 'jira' }); } }, 'Use Jira')));
      });
    });
    return wrap;
  }
  function renderBody() {
    var count = $('accountabilityCount');
    if (count) { count.textContent = S.board.summary.accountability_gaps + ' accountability gap' + (S.board.summary.accountability_gaps === 1 ? '' : 's'); count.className = 'chip' + (S.board.summary.accountability_gaps ? ' bad' : ''); }
    var el = clear($('boardBody'));
    if (S.tab === 'table') return renderTable(el);
    if (S.tab === 'kanban') return renderKanban(el);
    if (S.tab === 'timeline') return renderTimeline(el);
    if (S.tab === 'automations') return renderAutomations(el);
    if (S.tab === 'raci') return renderRaci(el);
  }
  function visibleItems() {
    var q = S.q.toLowerCase();
    return S.board.items.filter(function (i) { return (!q || i.name.toLowerCase().indexOf(q) >= 0) && (!S.gapsOnly || (i.accountability && i.accountability.issue)); });
  }
  function setVal(item, col, value) {
    var bid = S.board.id, epoch = S.epoch, before = S.board.log.length;
    return api('POST', 'item/' + bid + '/' + item.id, { column: col, value: value }).then(function (r) {
      if (S.view !== bid || S.epoch !== epoch) { loadStatus(); return; }
      S.board = r.board; renderBody(); loadStatus();
      if (r.board.log.length > before) toast('⚡ ' + r.board.log[0].rule_text + ' → ' + r.board.log[0].result);
    }).catch(function (e) { toast(e.message, true); if (S.view === bid && S.epoch === epoch) renderBody(); });
  }
  function accountableControl(item) {
    var a = item.accountability, inherited = !Object.prototype.hasOwnProperty.call(item, 'accountable');
    var who = a.person ? ((person(a.person) || {}).name || a.person) : 'unassigned';
    var select = h('select', { class: 'btn', 'aria-label': 'Accountable for ' + item.name, title: a.detail },
      h('option', { value: '__inherit__' }, 'Use RACI' + (inherited ? ' (' + who + ')' : '')),
      h('option', { value: '' }, 'Unassigned'), people().map(function (p) { return h('option', { value: p.id }, p.name); }));
    if (!inherited && item.accountable && !person(item.accountable)) select.appendChild(h('option', { value: '__invalid__', disabled: true }, 'Invalid assignment'));
    select.value = inherited ? '__inherit__' : item.accountable ? (person(item.accountable) ? item.accountable : '__invalid__') : '';
    select.addEventListener('change', function () {
      var bid = S.board.id, epoch = S.epoch;
      var body = select.value === '__inherit__' ? { inherit: true } : { person: select.value || null };
      api('POST', 'accountability/' + bid + '/' + item.id, body).then(function (r) {
        if (S.view !== bid || S.epoch !== epoch) { loadStatus(); return; }
        S.board = r.board; renderBody(); loadStatus();
      }).catch(function (e) { toast(e.message, true); if (S.view === bid && S.epoch === epoch) renderBody(); });
    });
    return h('div', { 'data-accountability-source': a.source, style: 'display:flex;flex-direction:column;gap:4px;padding:4px' }, select,
      h('span', { class: a.issue ? 'late' : 'sub', title: a.detail }, a.issue ? 'Needs Accountable' : a.source === 'task' ? 'Task assignment' : a.source === 'raci_task' ? 'From task RACI' : 'From group RACI'));
  }
  function cellFor(item, c) {
    var v = item.values[c.id];
    if (c.id === 'jira_key' && item.jira_key && S.board.jira_sync) return h('a', { href: 'https://' + S.board.jira_sync.site + '/browse/' + encodeURIComponent(item.jira_key), target: '_blank', rel: 'noopener noreferrer' }, item.jira_key);
    if (c.type === 'status' || c.type === 'dropdown') {
      var s = h('select', { class: 'pill' + (v ? '' : ' empty'), style: v ? 'background:' + (c.type === 'status' ? colorOf(c, v) : 'var(--panel2);color:var(--text)') : null, 'aria-label': c.title },
        h('option', { value: '' }, '–'), c.options.map(function (o) { return h('option', { value: o }, o); }));
      s.value = v || '';
      s.addEventListener('change', function () { setVal(item, c.id, s.value || null); });
      return s;
    }
    if (c.type === 'person') {
      var wrap = h('div', { style: 'position:relative;display:grid;place-items:center;height:37px' }, avatar(v));
      var ps = h('select', { class: 'person', 'aria-label': c.title, style: 'position:absolute;inset:0;opacity:0' }, h('option', { value: '' }, 'Unassigned'), people().map(function (p) { return h('option', { value: p.id }, p.name); }));
      ps.value = v || '';
      ps.addEventListener('change', function () { setVal(item, c.id, ps.value || null); });
      wrap.appendChild(ps); return wrap;
    }
    var late = c.type === 'date' && v && v < today() && !isDone(item.values[(statusCol(S.board) || {}).id]);
    var inp = h('input', { class: 'cell-in' + (late ? ' late' : ''), type: c.type === 'date' ? 'date' : c.type === 'number' ? 'number' : 'text', value: v === undefined || v === null ? '' : v, 'aria-label': c.title });
    inp.addEventListener('change', function () { setVal(item, c.id, inp.value === '' ? null : inp.value); });
    return inp;
  }
  function renderTable(el) {
    var b = S.board, items = visibleItems();
    b.groups.forEach(function (g) {
      var gi = items.filter(function (i) { return i.group === g.id; });
      var key = b.id + g.id;
      var sec = h('div', { class: 'grp' }, h('div', { class: 'grp-h', style: 'color:' + g.color, onclick: function () { S.collapsed[key] = !S.collapsed[key]; renderBody(); } },
        S.collapsed[key] ? '▸' : '▾', g.title, h('span', { class: 'cnt' }, gi.length + ' items')));
      el.appendChild(sec);
      if (S.collapsed[key]) return;
      var cols = [h('col', { style: 'width:28%' }), h('col', { style: 'width:190px' })].concat(b.columns.map(function (c) { return h('col', { style: 'width:' + (c.type === 'text' ? 18 : c.type === 'person' ? 7 : 11) + '%' }); }));
      var tbl = h('table', { class: 'tbl' }, h('colgroup', null, cols), h('thead', null, h('tr', null, h('th', null, 'Item'), h('th', null, 'Accountable'), b.columns.map(function (c) { return h('th', null, c.title); }))));
      var tb = h('tbody');
      gi.forEach(function (it) {
        var name = h('input', { class: 'cell-in name-in', value: it.name, 'aria-label': 'Item name' });
        name.addEventListener('change', function () { setVal(it, 'name', name.value); });
        var del = h('button', { class: 'del', hidden: !!it.jira_key, title: 'Delete item', onclick: function () {
          if (!confirm('Delete “' + it.name + '”?')) return;
          api('POST', 'item/' + b.id + '/' + it.id, { delete: true }).then(function (r) { S.board = r.board; renderBody(); loadStatus(); });
        } }, '✕');
        tb.appendChild(h('tr', null, h('td', { style: 'border-left-color:' + g.color }, h('div', { style: 'display:flex' }, name, del)), h('td', null, accountableControl(it)), b.columns.map(function (c) { return h('td', null, cellFor(it, c)); })));
      });
      var addIn = h('input', { placeholder: '+ Add item' });
      addIn.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' || !addIn.value.trim()) return;
        api('POST', 'item/' + b.id, { name: addIn.value, group: g.title }).then(function () { toast('Item added'); render(); loadStatus(); }).catch(function (er) { toast(er.message, true); });
      });
      tb.appendChild(h('tr', { class: 'add-row' }, h('td', { style: 'border-left-color:' + g.color, colspan: String(b.columns.length + 2) }, addIn)));
      tbl.appendChild(tb); sec.appendChild(tbl);
    });
  }
  function renderKanban(el) {
    var b = S.board, sc = statusCol(b);
    if (!sc) { el.appendChild(h('div', { class: 'empty' }, 'This board has no status column.')); return; }
    var oc = b.columns.filter(function (c) { return c.type === 'person'; })[0], dc = b.columns.filter(function (c) { return c.type === 'date'; })[0];
    var k = h('div', { class: 'kan' });
    sc.options.forEach(function (opt) {
      var items = visibleItems().filter(function (i) { return (i.values[sc.id] || sc.options[0]) === opt; });
      var body = h('div', { class: 'kcol-b' });
      var col = h('div', { class: 'kcol' }, h('div', { class: 'kcol-h', style: 'background:' + colorOf(sc, opt) }, opt, h('span', null, String(items.length))), body);
      col.addEventListener('dragover', function (e) { e.preventDefault(); col.classList.add('drop'); });
      col.addEventListener('dragleave', function () { col.classList.remove('drop'); });
      col.addEventListener('drop', function (e) { e.preventDefault(); col.classList.remove('drop'); var id = e.dataTransfer.getData('text/plain'); var it = b.items.filter(function (x) { return x.id === id; })[0]; if (it) setVal(it, sc.id, opt); });
      items.forEach(function (it) {
        var g = b.groups.filter(function (x) { return x.id === it.group; })[0];
        var due = dc ? it.values[dc.id] : null;
        var card = h('div', { class: 'kcard', draggable: 'true' }, h('div', { class: 'g', style: 'color:' + (g ? g.color : '') }, g ? g.title : ''), h('div', null, it.name), it.accountability.issue ? h('span', { class: 'chip bad' }, 'Needs Accountable') : null,
          h('div', { class: 'm' }, oc ? avatar(it.values[oc.id]) : null, due ? h('span', { class: due < today() && !isDone(opt) ? 'late' : '' }, fmt(due)) : null));
        card.addEventListener('dragstart', function (e) { e.dataTransfer.setData('text/plain', it.id); });
        body.appendChild(card);
      });
      k.appendChild(col);
    });
    el.appendChild(k);
  }
  function renderTimeline(el) {
    var b = S.board, sc = statusCol(b), dc = b.columns.filter(function (c) { return c.type === 'date'; })[0];
    if (!dc) { el.appendChild(h('div', { class: 'empty' }, 'Add a date column to see the timeline.')); return; }
    var dates = b.items.map(function (i) { return i.values[dc.id]; }).filter(Boolean).sort();
    if (!dates.length) { el.appendChild(h('div', { class: 'empty' }, 'No dates yet.')); return; }
    var start = new Date(dates[0] + 'T12:00:00'); start.setDate(start.getDate() - ((start.getDay() + 6) % 7) - 7);
    var end = new Date(dates[dates.length - 1] + 'T12:00:00'); end.setDate(end.getDate() + 14);
    var span = (end - start) / 86400000, W = 1100;
    function x(d) { return (new Date(d + 'T12:00:00') - start) / 86400000 / span * W; }
    var tl = h('div', { class: 'tl' }), grid = 'grid-template-columns:280px ' + W + 'px';
    var head = h('div', { class: 'tl-track tl-head' });
    for (var d = new Date(start); d < end; d.setDate(d.getDate() + 7)) {
      var iso = d.toISOString().slice(0, 10);
      head.appendChild(h('div', { class: 'tl-wk', style: 'left:' + x(iso) + 'px' }, fmt(iso)));
    }
    head.appendChild(h('div', { class: 'tl-today', style: 'left:' + x(today()) + 'px' }));
    tl.appendChild(h('div', { class: 'tl-row', style: grid }, h('div', { class: 'tl-name', style: 'color:var(--muted);font-size:11.5px' }, 'Item (bar = 5 days up to the date)'), head));
    b.groups.forEach(function (g) {
      var gi = visibleItems().filter(function (i) { return i.group === g.id && i.values[dc.id]; });
      if (!gi.length) return;
      tl.appendChild(h('div', { class: 'tl-grp', style: 'color:' + g.color }, g.title));
      gi.sort(function (a, c) { return a.values[dc.id] < c.values[dc.id] ? -1 : 1; }).forEach(function (it) {
        var v = it.values[dc.id], st = sc ? it.values[sc.id] : '';
        var track = h('div', { class: 'tl-track' }, h('div', { class: 'tl-today', style: 'left:' + x(today()) + 'px;opacity:.35' }),
          h('div', { class: 'tl-bar', title: st + ' · ' + fmt(v), style: 'left:' + (x(v) - 5 / span * W) + 'px;width:' + (5 / span * W) + 'px;background:' + (sc ? colorOf(sc, st) : 'var(--info)') }));
        tl.appendChild(h('div', { class: 'tl-row', style: grid }, h('div', { class: 'tl-name' }, it.name, it.accountability.issue ? h('span', { class: 'late' }, ' · Needs Accountable') : null), track));
      });
    });
    el.appendChild(tl);
  }
  function renderAutomations(el) {
    var b = S.board;
    el.appendChild(builder());
    b.automations.forEach(function (r) {
      var sw = h('button', { class: 'switch' + (r.enabled ? ' on' : ''), title: r.enabled ? 'On' : 'Off', onclick: function () {
        api('POST', 'automation/' + b.id, { rule: r.id, enabled: !r.enabled }).then(function () { render(); });
      } });
      el.appendChild(h('div', { class: 'rule' }, h('span', { class: 'bolt' }, '⚡'), h('span', { class: 'txt' }, r.text), h('span', { class: 'runs' }, 'ran ' + (r.runs || 0) + '×'), sw));
    });
    var log = h('div', { class: 'card', style: 'margin-top:16px' }, h('h3', null, 'Automation log', h('span', { class: 'r' }, 'latest first')));
    if (!b.log.length) log.appendChild(h('div', { class: 'empty', style: 'padding:14px' }, 'No automation has run yet.'));
    b.log.slice(0, 25).forEach(function (x) { log.appendChild(h('div', { class: 'li' }, h('span', null, '⚡'), h('div', { class: 'grow' }, h('div', null, x.item_name + ': ' + x.result), h('div', { class: 'sub' }, x.rule_text)))); });
    el.appendChild(log);
  }
  function builder() {
    var b = S.board, wrap = h('div', { class: 'builder' }, h('b', null, 'New automation:'));
    function sel(opts, label) { var s = h('select', { 'aria-label': label }, opts.map(function (o) { return h('option', { value: o[0] }, o[1]); })); return s; }
    var cols = function (t) { return b.columns.filter(function (c) { return c.type === t; }); };
    var trig = sel([['status_change', 'When status changes to'], ['date_arrived', 'When date arrives'], ['person_assigned', 'When someone is assigned'], ['item_created', 'When an item is created in']], 'Trigger');
    var tcol = h('select'), tto = h('select');
    var act = sel([['set_status', 'then set'], ['move_to_group', 'then move to group'], ['notify', 'then notify'], ['assign', 'then assign'], ['set_date', 'then set date to today +']], 'Action');
    var acol = h('select'), aval = h('select'), msg = h('input', { placeholder: 'message, e.g. {item} needs you', style: 'width:220px' }), days = h('input', { type: 'number', value: '3', style: 'width:70px' });
    function fillTrig() {
      clear(tcol); clear(tto);
      var t = trig.value;
      if (t === 'item_created') { b.groups.forEach(function (g) { tto.appendChild(h('option', { value: g.title }, g.title)); }); tcol.hidden = true; tto.hidden = false; return; }
      tcol.hidden = false;
      cols(t === 'status_change' ? 'status' : t === 'date_arrived' ? 'date' : 'person').forEach(function (c) { tcol.appendChild(h('option', { value: c.title }, c.title)); });
      tto.hidden = t !== 'status_change';
      var c = b.columns.filter(function (x) { return x.title === tcol.value; })[0];
      if (c && c.options) c.options.forEach(function (o) { tto.appendChild(h('option', { value: o }, o)); });
    }
    function fillAct() {
      clear(acol); clear(aval); var a = act.value;
      acol.hidden = aval.hidden = msg.hidden = days.hidden = true;
      if (a === 'set_status') { cols('status').forEach(function (c) { acol.appendChild(h('option', { value: c.title }, c.title)); }); acol.hidden = aval.hidden = false; var c = b.columns.filter(function (x) { return x.title === acol.value; })[0]; (c ? c.options : []).forEach(function (o) { aval.appendChild(h('option', { value: o }, o)); }); }
      if (a === 'move_to_group') { b.groups.forEach(function (g) { aval.appendChild(h('option', { value: g.title }, g.title)); }); aval.hidden = false; }
      if (a === 'notify' || a === 'assign') { if (a === 'notify') aval.appendChild(h('option', { value: 'owner' }, 'the item owner')); people().forEach(function (p) { aval.appendChild(h('option', { value: p.id }, p.name)); }); aval.hidden = false; msg.hidden = a !== 'notify'; }
      if (a === 'set_date') { cols('date').forEach(function (c) { acol.appendChild(h('option', { value: c.title }, c.title)); }); acol.hidden = days.hidden = false; }
    }
    trig.addEventListener('change', fillTrig); tcol.addEventListener('change', fillTrig); act.addEventListener('change', fillAct); acol.addEventListener('change', function () { var v = acol.value; fillAct(); acol.value = v; });
    fillTrig(); fillAct();
    var addBtn = h('button', { class: 'btn primary', onclick: function () {
      var t = trig.value, a = act.value, owner = cols('person')[0];
      var when = { type: t, column: t === 'item_created' ? null : tcol.value, to: t === 'status_change' ? tto.value : null, group: t === 'item_created' ? tto.value : null };
      var then = { type: a };
      if (a === 'set_status') { then.column = acol.value; then.value = aval.value; }
      if (a === 'move_to_group') then.group = aval.value;
      if (a === 'notify') { then.person = aval.value; then.column = aval.value === 'owner' && owner ? owner.title : null; then.message = msg.value || '{item} on {board} needs attention.'; }
      if (a === 'assign') { then.person = aval.value; then.column = owner ? owner.title : null; }
      if (a === 'set_date') { then.column = acol.value; then.days = parseInt(days.value || '0', 10); }
      api('POST', 'automation/' + b.id, { when: when, then: then }).then(function () { toast('Automation added'); render(); }).catch(function (e) { toast(e.message, true); });
    } }, 'Add');
    add(wrap, [trig, tcol, tto, act, acol, aval, msg, days, addBtn]);
    return wrap;
  }
  function renderRaci(el) {
    var b = S.board;
    var audit = h('div', { class: 'card task-accountability', style: 'margin-bottom:20px' }, h('h3', null, 'Task accountability'),
      h('p', { class: 'desc' }, 'Every task is checked, including completed and imported tasks. Assign a person here, explicitly leave a gap, or inherit from an exactly matching task/group RACI deliverable.'));
    var at = h('table', { class: 'tbl' }, h('thead', null, h('tr', null, h('th', null, 'Task'), h('th', null, 'Accountable')))), ab = h('tbody');
    b.items.forEach(function (it) { ab.appendChild(h('tr', { 'data-accountability-issue': it.accountability.issue || '' }, h('td', null, it.name), h('td', null, accountableControl(it)))); });
    at.appendChild(ab); audit.appendChild(at); el.appendChild(audit);
    el.appendChild(h('div', { class: 'legend' }, h('span', null, h('b', { class: 'role-R' }, 'R'), ' Responsible: does the work'), h('span', null, h('b', { class: 'role-A' }, 'A'), ' Accountable: one per row, signs it off'),
      h('span', null, h('b', { class: 'role-C' }, 'C'), ' Consulted'), h('span', null, h('b', { class: 'role-I' }, 'I'), ' Informed'), h('span', null, 'Click a cell to cycle.')));
    if (!b.raci.length) { el.appendChild(h('div', { class: 'empty' }, 'No RACI for this board.')); return; }
    var order = ['-', 'R', 'A', 'C', 'I'];
    var t = h('table', { class: 'raci' }, h('thead', null, h('tr', null, h('th', null, 'Deliverable'), people().map(function (p) { return h('th', null, h('div', { style: 'display:flex;flex-direction:column;align-items:center;gap:4px' }, avatar(p.id), p.name.split(' ')[0])); }))));
    var tb = h('tbody');
    b.raci.forEach(function (row, ri) {
      tb.appendChild(h('tr', null, h('td', null, row.deliverable), people().map(function (p) {
        var role = row.A === p.id ? 'A' : (row.R || []).indexOf(p.id) >= 0 ? 'R' : (row.C || []).indexOf(p.id) >= 0 ? 'C' : (row.I || []).indexOf(p.id) >= 0 ? 'I' : '-';
        return h('td', { class: 'c role-' + role, onclick: function () {
          var next = order[(order.indexOf(role) + 1) % order.length];
          api('POST', 'raci/' + b.id, { row: ri, role: next, person: p.id }).then(render).catch(function (e) { toast(e.message, true); });
        } }, role === '-' ? '' : role);
      })));
    });
    t.appendChild(tb); el.appendChild(t);
  }
  function runCheck() {
    api('POST', 'check', {}).then(function (r) { toast(r.fired.length ? '⚡ ' + r.fired.length + ' automation(s) ran' : 'Daily check: nothing new to do'); refresh(); });
  }
  function doExport(fmtName) {
    api('POST', 'export', { board: S.board.id, format: fmtName }).then(function (r) {
      toast('Exported ' + r.file); var a = h('a', { href: r.url, download: r.file }); document.body.appendChild(a); a.click(); a.remove();
    }).catch(function (e) { toast(e.message, true); });
  }

  // ------------------------------------------------------------------ new board
  function openNewBoard(prefill) {
    var m = clear($('modal'));
    var ta = h('textarea', { placeholder: 'How do you run projects? Stages, approvals, what you track, what should happen automatically…' });
    ta.value = typeof prefill === 'string' ? prefill : (S.status.demo_prompt || '');
    var name = h('input', { type: 'text', placeholder: 'Board name (optional)' });
    var client = h('input', { type: 'text', placeholder: 'Client (optional)' });
    var prev = h('div');
    var genBtn = h('button', { class: 'btn primary', onclick: function () {
      genBtn.disabled = true; clear(prev).appendChild(h('div', { class: 'preview' }, h('span', { class: 'spinner' }), ' Designing your board…'));
      api('POST', 'generate', { description: ta.value, name: name.value }).then(function (r) {
        genBtn.disabled = false;
        if (!r.ok) { clear(prev).appendChild(h('div', { class: 'result err' }, r.detail)); return; }
        showPreview(prev, r, client);
      }).catch(function (e) { genBtn.disabled = false; toast(e.message, true); });
    } }, '✦ Generate board');
    var tpls = h('div', { class: 'tpls' }, S.status.templates.map(function (t) {
      return h('div', { class: 'tpl', onclick: function () {
        api('POST', 'board', { template: t.id, client: client.value }).then(function (r) { closeModal(); toast('Board created from ' + t.name); loadStatus().then(function () { go(r.board); }); }).catch(function (e) { toast(e.message, true); });
      } }, h('b', null, t.name), h('span', null, t.description));
    }));
    m.appendChild(h('div', { class: 'modal', role: 'dialog' }, h('h2', null, 'New board'), h('p', { class: 'sub' }, 'Describe your way of running projects and get a board with stages, columns, automations and RACI. You review it before it is created.'),
      ta, h('div', { class: 'row' }, h('div', { style: 'flex:1' }, name), h('div', { style: 'flex:1' }, client), genBtn), prev,
      h('h2', { style: 'margin-top:20px;font-size:14px' }, 'Or start from a template'), h('div', { style: 'height:8px' }), tpls,
      h('div', { class: 'row', style: 'justify-content:flex-end' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Close'))));
    m.hidden = false; m.onclick = function (e) { if (e.target === m) closeModal(); };
  }
  function showPreview(prev, r, client) {
    var s = r.spec, el = clear(prev);
    var by = { live: 'Designed by Claude, checked by Project OS', saved: 'Saved Claude answer (demo), checked by Project OS', rules: 'Built-in generator (no Claude)' }[r.mode];
    var names = {}; people().forEach(function (p) { names[p.id] = p.name.split(' ')[0]; });
    var box = h('div', { class: 'preview' }, h('div', { style: 'display:flex;gap:10px;align-items:center;margin-bottom:10px' }, h('b', { style: 'font-size:15px' }, s.name), h('span', { class: 'badge ' + (r.mode === 'rules' ? '' : r.mode === 'live' ? 'live' : 'saved') }, by)),
      r.note ? h('div', { class: 'result err', style: 'margin:0 0 10px' }, r.note) : null,
      h('div', { class: 'grid3' },
        h('div', null, h('h4', null, 'Groups (stages)'), h('ul', null, s.groups.map(function (g) { return h('li', null, g.title + ' · ' + s.items.filter(function (i) { return i.group === g.title; }).length + ' items'); }))),
        h('div', null, h('h4', null, 'Columns'), h('ul', null, s.columns.map(function (c) { return h('li', null, c.title + ' ', h('span', { style: 'color:var(--dim)' }, '(' + c.type + (c.options && c.options.length ? ': ' + c.options.join(', ') : '') + ')')); }))),
        h('div', null, h('h4', null, 'Automations'), h('ul', null, s.automations.map(function (a) { return h('li', null, ruleText(a, names)); })),
          h('h4', { style: 'margin-top:10px' }, 'RACI'), h('ul', null, (s.raci || []).map(function (x) { return h('li', null, x.deliverable + ': R ' + x.R.map(function (p) { return names[p] || p; }).join(', ') + ' · A ' + (names[x.A] || x.A)); })))),
      h('div', { class: 'row', style: 'justify-content:flex-end' }, h('button', { class: 'btn primary', onclick: function () {
        api('POST', 'board', { spec: s, source: r.mode === 'rules' ? 'generated' : 'claude', client: client.value }).then(function (res) { closeModal(); toast('Board created'); loadStatus().then(function () { go(res.board); }); })
          .catch(function (e) { toast(e.message, true); });
      } }, 'Create this board')));
    el.appendChild(box);
  }
  function ruleText(a, names) {
    var w = a.when, t = a.then;
    var wt = w.type === 'status_change' ? 'When ' + w.column + ' → ' + (w.to || 'any') : w.type === 'date_arrived' ? 'When ' + w.column + ' arrives' : w.type === 'item_created' ? 'When an item is created' + (w.group ? ' in ' + w.group : '') : 'When someone is assigned';
    var tt = t.type === 'set_status' ? 'set ' + t.column + ' to ' + t.value : t.type === 'move_to_group' ? 'move to ' + t.group : t.type === 'notify' ? 'notify ' + (t.person === 'owner' ? 'the owner' : names[t.person] || t.person) : t.type === 'assign' ? 'assign ' + (names[t.person] || t.person) : 'set ' + t.column + ' to today + ' + t.days + 'd';
    return wt + ', ' + tt;
  }
  function closeModal() { $('modal').hidden = true; clear($('modal')); }

  // ------------------------------------------------------------------ import
  function renderImport() {
    var m = clear($('main'));
    m.appendChild(h('div', { class: 'head' }, h('h1', null, 'Import'), h('p', { class: 'desc' }, 'Connect Jira for live two-way sync, import a one-time snapshot, or bring in CSV rows.')));
    var body = h('div', { class: 'body', style: 'padding-top:16px' }); m.appendChild(body);
    var two = h('div', { class: 'two' }); body.appendChild(two);
    var j = S.status.jira || {};
    var site = h('input', { type: 'text', value: j.site || '', placeholder: 'youragency.atlassian.net' }), email = h('input', { type: 'text', value: j.email || '', placeholder: 'you@youragency.com' });
    var token = h('input', { type: 'password', placeholder: j.token_saved ? 'Saved (leave blank to keep)' : 'Jira API token' }), jql = h('input', { type: 'text', placeholder: 'project = KES AND statusCategory != Done' });
    var mode = h('select', { 'aria-label': 'Jira connection mode' }, h('option', { value: 'sync' }, 'Live two-way sync'), h('option', { value: 'snapshot' }, 'One-time read-only snapshot'));
    if (S.status.demo) mode.value = 'snapshot';
    var bname = h('input', { type: 'text', placeholder: 'Board name' }), res = h('div', { class: 'result' });
    function show(r) { res.className = 'result ' + (r.ok ? 'ok' : 'err'); res.textContent = r.detail; if (r.ok) loadStatus(); }
    two.appendChild(h('div', { class: 'card' }, h('h3', null, 'Connect Jira'),
      h('p', { class: 'desc' }, 'Live sync reads Jira and sends linked issue edits back every 30 seconds while this app runs. Only enable it for a project you are allowed to update. The demo disables live connections.'), mode,
      h('div', { class: 'form' }, h('label', null, 'Jira site', site), h('label', null, 'Your Jira email', email), h('label', null, 'API token (saved to .env, never shown)', token), h('label', null, 'JQL query', jql), h('label', null, 'Board name', bname)),
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: function () { res.textContent = 'Reading from Jira…'; api('POST', mode.value === 'sync' ? 'sync/connect' : 'import/jira', { site: site.value, email: email.value, token: token.value, jql: jql.value, name: bname.value }).then(show).catch(function (e) { show({ ok: false, detail: e.message }); }); } }, 'Connect Jira'),
        S.status.demo ? h('button', { class: 'btn', onclick: function () { api('POST', 'import/sample', {}).then(show); } }, 'Import the sample Jira export (demo)') : null), res));
    var bsel = h('select', { class: 'btn' }, S.status.boards.map(function (b) { return h('option', { value: b.id }, b.name); }));
    var file = h('input', { type: 'file', accept: '.csv' }), fres = h('div', { class: 'result' });
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return; var rd = new FileReader();
      rd.onload = function () { api('POST', 'import/csv', { board: bsel.value, content: String(rd.result) }).then(function (r) { fres.className = 'result ' + (r.ok ? 'ok' : 'err'); fres.textContent = r.detail; loadStatus(); }); };
      rd.readAsText(f);
    });
    two.appendChild(h('div', { class: 'card' }, h('h3', null, 'CSV → existing board'), h('p', { class: 'desc', style: 'color:var(--muted)' }, 'A Name column, an optional Group column, and any other columns (matched by title; new ones become text columns).'),
      h('div', { class: 'row' }, bsel, file), h('p', null, h('a', { href: '/templates/board_import_template.csv', download: 'board_import_template.csv', style: 'color:var(--accent)' }, 'Download the CSV template')), fres));
  }

  // ------------------------------------------------------------------ notifications
  function closeDrawer() { $('drawer').classList.remove('open'); $('drawer').setAttribute('aria-hidden', 'true'); }
  function openDrawer() {
    var d = $('drawer');
    api('GET', 'notifications').then(function (r) {
      clear(d).appendChild(h('div', { class: 'dh' }, h('b', null, 'Notifications'), h('button', { class: 'btn ghost', onclick: function () { api('POST', 'notifications/read', {}).then(function () { loadStatus(); openDrawer(); }); } }, 'Mark all read'),
        h('button', { class: 'btn ghost', onclick: function () { closeDrawer(); } }, '✕')));
      var b = h('div', { class: 'db' });
      if (!r.notifications.length) b.appendChild(h('div', { class: 'empty' }, 'No notifications yet. Automations post here.'));
      r.notifications.forEach(function (n) {
        b.appendChild(h('div', { class: 'note' + (n.read ? '' : ' unread'), style: 'cursor:pointer', onclick: function () { closeDrawer(); go(n.board); } },
          h('div', { style: 'display:flex;gap:8px;align-items:center' }, avatar(n.person), h('span', null, n.text)), h('div', { class: 'sub' }, 'For ' + ((person(n.person) || {}).name || n.person) + ' · ' + n.board_name)));
      });
      d.appendChild(b); d.classList.add('open'); d.setAttribute('aria-hidden', 'false');
    });
  }

  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeModal(); closeDrawer(); } });
  $('newBoardBtn').addEventListener('click', function () { openNewBoard(); });
  $('bellBtn').addEventListener('click', function () { if ($('drawer').classList.contains('open')) closeDrawer(); else openDrawer(); });

  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || ''), v = /[#&]v=([a-z0-9_:-]+)/.exec(location.hash || ''), tb = /[#&]tab=([a-z]+)/.exec(location.hash || '');
    var nb = /[#&]new=1/.test(location.hash || '');
    try { if (m) { S.token = m[1]; sessionStorage.setItem(TOKEN_KEY, S.token); history.replaceState(null, '', location.pathname); } else S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (err) { if (m) S.token = m[1]; }
    if (!S.token) { clear($('main')).appendChild(h('div', { class: 'empty' }, 'Open Project OS from the link printed in your terminal (it contains this session\'s key).')); return; }
    loadStatus().then(function () {
      if (v) { S.view = v[1] === 'first' ? (S.status.boards[0] || {}).id || 'home' : v[1]; }
      if (tb) S.tab = tb[1];
      renderShell(); render();
      if (nb) openNewBoard();
    }).catch(function (e) { clear($('main')).appendChild(h('div', { class: 'empty' }, 'Could not reach Project OS: ' + e.message)); });
  }
  setInterval(function () {
    if (!S.board || !S.board.jira_sync || S.view !== S.board.id || !$('modal').hidden || $('drawer').classList.contains('open')) return;
    var active = document.activeElement;
    if (active && /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName)) return;
    var view = S.view, epoch = S.epoch;
    api('GET', 'board/' + view).then(function (b) {
      if (S.view !== view || S.epoch !== epoch) return;
      var activeNow = document.activeElement;
      if (activeNow && /^(INPUT|SELECT|TEXTAREA)$/.test(activeNow.tagName)) return;
      S.board = b; loadStatus().then(function () { if (S.view === view && S.epoch === epoch) renderBoard(); });
    }).catch(function (e) { toast(e.message, true); });
  }, 4000);
  boot();
})();
