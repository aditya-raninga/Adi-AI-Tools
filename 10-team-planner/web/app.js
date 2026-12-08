/* Team Planner web UI. Vanilla JS, no dependencies. API strings are inserted as text only (never innerHTML).
 * The session token comes from the URL fragment (#t=...) and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'planner.session';
  var AV = ['#ffb38a', '#7fb0ff', '#7ee0b0', '#c9a0ff', '#ffd36e', '#6fdde0', '#ff8fb1', '#b6e36a'];
  var DAY0 = 8, DAY1 = 18, HPX = 52;
  var captureSeq = 0;
  var S = { token: '', status: null, data: null, view: 'team', person: null, weekOffset: 0, filter: 'risk' };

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
  function toast(m, err, list) {
    var t = h('div', { class: 'toast' + (err ? ' err' : '') }, m, list && list.length ? h('ul', null, list.map(function (x) { return h('li', null, x); })) : null);
    $('toasts').appendChild(t); setTimeout(function () { t.remove(); }, list && list.length ? 7000 : 3500);
  }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }
  function people() { return S.status.people; }
  function person(id) { return people().filter(function (p) { return p.id === id; })[0]; }
  function project(id) { return S.status.projects.filter(function (p) { return p.id === id; })[0]; }
  function task(id) { return S.data.tasks.filter(function (t) { return t.id === id; })[0]; }
  function info(id) { return S.data.plan.tasks[id]; }
  function avatar(id) {
    var p = person(id); if (!p) return h('span', { class: 'av' }, '?');
    return h('span', { class: 'av', title: p.name, style: 'background:' + AV[people().indexOf(p) % AV.length] }, p.name.split(/\s+/).map(function (w) { return w[0]; }).join('').slice(0, 2).toUpperCase());
  }
  function D(iso) { return new Date(iso.length <= 10 ? iso + 'T00:00' : iso); }
  function iso(d) { var p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }
  function fmtDay(s) { return s ? D(s).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) : '–'; }
  function fmtTime(s) { return s ? D(s).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) : ''; }
  function hrs(m) { return Math.round(m / 6) / 10 + 'h'; }
  function statusOf(t) { return t.status === 'done' ? 'done' : (info(t.id) || {}).status || 'on_track'; }
  var LABEL = { late: 'Late', unscheduled: 'Won\'t fit', at_risk: 'At risk', on_track: 'On track', done: 'Done' };
  function stBadge(s) { return h('span', { class: 'st ' + s }, LABEL[s] || s); }
  function color(t) { var p = project(t.project); return p ? p.color : '#9aa3b2'; }

  // ------------------------------------------------------------------ load
  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'plan')]).then(function (r) { S.status = r[0]; S.data = r[1]; render(); });
  }
  function afterChange(r, msg) {
    var lines = [];
    if (r && r.diff) {
      r.diff.status_changes.forEach(function (c) { var t = task(c.task); lines.push(c.task + ' ' + (t ? t.title : '') + ': ' + (LABEL[c.from] || c.from || 'new') + ' → ' + (LABEL[c.to] || c.to)); });
    }
    return load().then(function () {
      closeDrawer();
      var moved = r && r.diff ? r.diff.moved.length : 0;
      toast((msg || 'Replanned') + ' · ' + moved + ' task' + (moved === 1 ? '' : 's') + ' moved', false, lines);
    });
  }
  function render() {
    var s = S.status;
    $('wsName').textContent = s.workspace + (s.demo ? ' · demo' : '');
    clear($('aiBadge')).appendChild(h('span', { class: 'badge ' + (s.ai === 'live' ? 'live' : s.ai === 'saved' ? 'saved' : '') }, s.ai === 'live' ? '● Claude on' : s.ai === 'saved' ? '● Saved Claude answers' : '○ Rules only'));
    renderSide(); renderTop(); renderCal();
  }

  // ------------------------------------------------------------------ side: briefing + tasks
  function renderSide() {
    var side = clear($('side')), d = S.data, c = d.plan.counts;
    side.appendChild(h('div', { class: 'kpis' }, kpi(String((c.late || 0) + (c.unscheduled || 0)), 'late', 'var(--bad)'), kpi(String(c.at_risk || 0), 'at risk', 'var(--warn)'),
      kpi(String(c.on_track || 0), 'on track', 'var(--ok)'), kpi(String(d.plan.blocks.length), 'blocks planned')));
    var b = d.brief || { headline: '', risks: [], moves: [] };
    var mode = { live: 'Claude, checked', saved: 'Saved Claude answer (demo)', rules: 'Built-in rules' }[d.brief_mode] || '';
    var card = h('div', { class: 'card' }, h('h3', null, '✦ This week', h('span', { class: 'r' }, mode)), h('div', { class: 'headline' }, b.headline));
    if (S.status.injection_flags.length) card.appendChild(h('div', { class: 'warnbox', style: 'margin-top:8px' }, '⚠ A calendar invite contains text aimed at an AI (“' + S.status.injection_flags[0].phrase + '”). It is treated as data only.'));
    b.risks.forEach(function (r) {
      var t = task(r.task); if (!t) return;
      card.appendChild(h('div', { class: 'risk' }, h('div', { class: 't', onclick: function () { openTask(t.id); } }, stBadge(statusOf(t)), t.id + ' ' + t.title),
        h('div', { class: 'why' }, r.why), h('div', { class: 'sug' }, '→ ' + r.suggestion)));
    });
    b.moves.forEach(function (m) {
      var t = task(m.task), p = person(m.to_person); if (!t || !p) return;
      card.appendChild(h('div', { class: 'move' }, avatar(p.id), h('span', null, 'Move ' + t.id + ' to ' + p.name), h('button', { class: 'btn sm primary', onclick: function () {
        api('POST', 'move', { task: m.task, to_person: m.to_person }).then(function (r) { afterChange(r, t.id + ' is now ' + p.name.split(' ')[0] + '\'s: ' + LABEL[r.task_status.before] + ' → ' + LABEL[r.task_status.after]); })
          .catch(function (e) { toast(e.message, true); });
      } }, 'Apply')));
    });
    if (S.status.ai === 'live') card.appendChild(h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn sm', onclick: askClaude }, '✦ Ask Claude for a fresh briefing')));
    if (d.brief_problems && d.brief_problems.length) card.appendChild(h('div', { class: 'facts', style: 'margin-top:6px' }, 'Claude\'s answer failed the checks, so the rules briefing is shown.'));
    side.appendChild(card);
    var tl = h('div', { class: 'card' });
    var seg = h('div', { class: 'seg', style: 'margin-left:auto' }, [['risk', 'Needs attention'], ['all', 'All open'], ['done', 'Done']].map(function (f) {
      return h('button', { class: S.filter === f[0] ? 'on' : '', onclick: function () { S.filter = f[0]; renderSide(); } }, f[1]);
    }));
    tl.appendChild(h('h3', null, 'Tasks', seg));
    var list = d.tasks.filter(function (t) {
      var s = statusOf(t);
      if (S.filter === 'done') return s === 'done';
      if (s === 'done') return false;
      return S.filter === 'all' || s !== 'on_track';
    }).sort(function (a, c) { var o = { late: 0, unscheduled: 0, at_risk: 1, on_track: 2, done: 3 }; return (o[statusOf(a)] - o[statusOf(c)]) || ((a.deadline || '9') < (c.deadline || '9') ? -1 : (a.deadline || '9') > (c.deadline || '9') ? 1 : 0); });
    if (!list.length) tl.appendChild(h('div', { class: 'empty' }, S.filter === 'risk' ? 'Everything is on track.' : 'Nothing here.'));
    list.forEach(function (t) {
      var i = info(t.id) || {};
      tl.appendChild(h('div', { class: 'task', onclick: function () { openTask(t.id); } }, avatar(t.assignee),
        h('div', { style: 'min-width:0' }, h('div', { class: 'ti' }, h('span', { style: 'display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:6px;background:' + color(t) }), t.title),
          h('div', { class: 'sub' }, t.id + ' · ' + hrs(t.estimate_min - t.done_min) + ' left' + (t.deadline ? ' · due ' + fmtDay(t.deadline) : '') + (i.end ? ' · done ' + fmtDay(i.end) + ' ' + fmtTime(i.end) : '')),
          h('div', { class: 'prog' }, h('span', { style: 'width:' + Math.min(100, Math.round(100 * t.done_min / t.estimate_min)) + '%' }))),
        stBadge(statusOf(t))));
    });
    side.appendChild(tl);
  }
  function kpi(v, l, col) { return h('div', { class: 'kpi' }, h('div', { class: 'v', style: 'color:' + col }, v), h('div', { class: 'l' }, l)); }
  function askClaude() {
    api('POST', 'brief', {}).then(function (r) { S.data.brief = r.brief; S.data.brief_mode = r.brief_mode; S.data.brief_problems = r.brief_problems; renderSide(); });
  }

  // ------------------------------------------------------------------ calendar
  function weekStart() { var d = D(S.data.week_start); d.setDate(d.getDate() + 7 * S.weekOffset); return d; }
  function days() { var out = [], d = weekStart(); for (var i = 0; i < 5; i++) { var x = new Date(d); x.setDate(d.getDate() + i); out.push(iso(x)); } return out; }
  function renderTop() {
    var top = clear($('calTop')), ds = days();
    top.appendChild(h('h2', null, fmtDay(ds[0]).replace(/^\w+,? /, '') + ' – ' + fmtDay(ds[4]).replace(/^\w+,? /, '')));
    top.appendChild(h('div', { class: 'seg' }, h('button', { onclick: function () { S.weekOffset--; renderTop(); renderCal(); } }, '‹'),
      h('button', { class: S.weekOffset === 0 ? 'on' : '', onclick: function () { S.weekOffset = 0; renderTop(); renderCal(); } }, 'This week'),
      h('button', { onclick: function () { S.weekOffset++; renderTop(); renderCal(); } }, '›')));
    top.appendChild(h('button', { class: 'chipp' + (S.view === 'team' ? ' on' : ''), style: 'padding-left:9px', onclick: function () { S.view = 'team'; renderTop(); renderCal(); } }, 'Whole team'));
    people().forEach(function (p) {
      top.appendChild(h('button', { class: 'chipp' + (S.view === 'person' && S.person === p.id ? ' on' : ''), onclick: function () { S.view = 'person'; S.person = p.id; renderTop(); renderCal(); } }, avatar(p.id), p.name.split(' ')[0]));
    });
  }
  function itemsFor(pid, day) {
    var out = [];
    S.data.events.forEach(function (e) { if (e.person === pid && e.start.slice(0, 10) === day) out.push({ kind: 'ev', start: e.start, end: e.end, title: e.title, ev: e }); });
    S.data.plan.blocks.forEach(function (b) { if (b.person === pid && b.start.slice(0, 10) === day) out.push({ kind: 'task', start: b.start, end: b.end, task: task(b.task), b: b }); });
    return out;
  }
  function frac(s) { var d = D(s); return (d.getHours() + d.getMinutes() / 60 - DAY0) / (DAY1 - DAY0); }
  function renderCal() {
    var cal = clear($('cal')), ds = days(), now = D(S.status.now), todayIso = iso(now);
    if (S.view === 'team') {
      var g = h('div', { class: 'team', style: 'grid-template-columns:200px repeat(5, minmax(160px, 1fr))' });
      g.appendChild(h('div', { class: 'thead', style: 'position:sticky;left:0;z-index:4' }, 'Person · load this week'));
      ds.forEach(function (d) { g.appendChild(h('div', { class: 'thead' + (d === todayIso ? ' today' : '') }, fmtDay(d) + ' · 8–18')); });
      people().forEach(function (p) {
        var pl = S.data.plan.people[p.id] || {}, load = pl.week_load_pct || 0;
        g.appendChild(h('div', { class: 'tname', onclick: function () { S.view = 'person'; S.person = p.id; renderTop(); renderCal(); } }, avatar(p.id),
          h('div', null, h('div', { class: 'nm' }, p.name), h('div', { class: 'ld' }, load + '% of free time booked' + (pl.late ? ' · ' + pl.late + ' late' : '')),
            h('div', { class: 'loadbar' }, h('span', { style: 'width:' + Math.min(100, load) + '%;background:' + (load > 90 ? 'var(--bad)' : load > 75 ? 'var(--warn)' : 'var(--ok)') })))));
        ds.forEach(function (d) {
          var cell = h('div', { class: 'tcell' });
          itemsFor(p.id, d).forEach(function (it) {
            var l = Math.max(0, frac(it.start)), w = Math.max(0.012, Math.min(1, frac(it.end)) - l);
            if (it.kind === 'ev') {
              var flag = (S.status.injection_flags || []).length && it.ev.source === 'ics' && /instruction/i.test(it.title);
              cell.appendChild(h('div', { class: 'blk ev' + (flag ? ' flag' : ''), title: fmtTime(it.start) + '–' + fmtTime(it.end) + ' ' + it.title, style: 'left:' + (l * 100) + '%;width:' + (w * 100) + '%;top:6px;height:20px' }, it.title));
            } else {
              var st = statusOf(it.task);
              cell.appendChild(h('div', { class: 'blk ' + st, title: it.task.id + ' ' + it.task.title + ' · ' + fmtTime(it.start) + '–' + fmtTime(it.end), onclick: function () { openTask(it.task.id); },
                style: 'left:' + (l * 100) + '%;width:' + (w * 100) + '%;top:30px;height:36px;background:' + color(it.task) }, it.task.title));
            }
          });
          if (d === todayIso) { var f = frac(S.status.now); if (f > 0 && f < 1) cell.appendChild(h('div', { class: 'nowline', style: 'left:' + (f * 100) + '%' })); }
          g.appendChild(cell);
        });
      });
      cal.appendChild(g);
      return;
    }
    var pid = S.person, wk = h('div', { class: 'week' }), H = (DAY1 - DAY0) * HPX;
    wk.appendChild(h('div', { class: 'wh' }));
    ds.forEach(function (d) { var x = D(d); wk.appendChild(h('div', { class: 'wh' + (d === todayIso ? ' today' : '') }, x.toLocaleDateString(undefined, { weekday: 'short' }), h('b', null, String(x.getDate())))); });
    var hours = h('div', { class: 'hours', style: 'height:' + H + 'px' });
    for (var hh = DAY0; hh < DAY1; hh++) hours.appendChild(h('div', { style: 'top:' + (hh - DAY0) * HPX + 'px' }, (hh > 12 ? hh - 12 : hh) + (hh >= 12 ? 'pm' : 'am')));
    wk.appendChild(hours);
    ds.forEach(function (d) {
      var col = h('div', { class: 'daycol', style: 'height:' + H + 'px' });
      itemsFor(pid, d).forEach(function (it) {
        var top = Math.max(0, frac(it.start)) * H, ht = Math.max(16, (Math.min(1, frac(it.end)) - Math.max(0, frac(it.start))) * H - 2);
        if (it.kind === 'ev') col.appendChild(h('div', { class: 'wblk ev', style: 'top:' + top + 'px;height:' + ht + 'px' }, it.title, h('small', null, fmtTime(it.start) + '–' + fmtTime(it.end))));
        else col.appendChild(h('div', { class: 'wblk ' + statusOf(it.task), onclick: function () { openTask(it.task.id); }, style: 'top:' + top + 'px;height:' + ht + 'px;background:' + color(it.task) },
          it.task.id + ' ' + it.task.title, h('small', null, fmtTime(it.start) + '–' + fmtTime(it.end) + (it.task.deadline ? ' · due ' + fmtDay(it.task.deadline) : ''))));
      });
      if (d === todayIso) { var f = frac(S.status.now); if (f > 0 && f < 1) col.appendChild(h('div', { class: 'nowline', style: 'top:' + f * H + 'px;left:0;right:0;width:auto;height:2px;bottom:auto' })); }
      wk.appendChild(col);
    });
    cal.appendChild(wk);
    setTimeout(function () { cal.scrollTop = HPX * 0.5; }, 0);
  }

  // ------------------------------------------------------------------ task drawer
  function openTask(id) {
    var t = task(id), i = info(id) || {}, d = $('drawer');
    if (!t) return;
    var st = statusOf(t);
    clear(d).appendChild(h('div', { class: 'dh' }, stBadge(st), h('b', null, t.id + ' ' + t.title), h('button', { class: 'btn ghost', onclick: closeDrawer }, '✕')));
    var body = h('div', { class: 'db' });
    body.appendChild(h('div', { class: 'facts' }, h('div', null, 'Planned: ', h('b', null, i.start ? fmtDay(i.start) + ' ' + fmtTime(i.start) + ' → ' + fmtDay(i.end) + ' ' + fmtTime(i.end) : 'not placed')),
      h('div', null, 'In ', h('b', null, String(i.blocks || 0)), ' block(s) · ', h('b', null, hrs(t.estimate_min - t.done_min)), ' left of ', h('b', null, hrs(t.estimate_min)),
        i.slack_min !== null && i.slack_min !== undefined ? ' · slack ' : '', i.slack_min !== null && i.slack_min !== undefined ? h('b', null, hrs(i.slack_min)) : ''),
      i.unplaced_min ? h('div', { style: 'color:var(--bad)' }, hrs(i.unplaced_min) + ' do not fit in the next ' + S.status.settings.horizon_days + ' days.') : null,
      t.depends_on.length ? h('div', null, 'Waits for: ' + t.depends_on.join(', ')) : null));
    function act(path, body2, msg) { api('POST', 'task/' + t.id + '/' + path, body2 || {}).then(function (r) { closeDrawer(); afterChange(r, msg); }).catch(function (e) { toast(e.message, true); }); }
    if (t.status === 'open') {
      body.appendChild(h('div', { class: 'row' }, h('button', { class: 'btn', onclick: function () { act('progress', { minutes: 60 }, 'Logged 1h on ' + t.id); } }, '+1h done'),
        h('button', { class: 'btn', onclick: function () { act('slip', { minutes: 120 }, t.id + ' needs 2h more'); } }, 'Slipped: +2h'),
        h('button', { class: 'btn', onclick: function () { act('slip', { minutes: 480 }, t.id + ' needs a day more'); } }, 'Slipped: +1 day'),
        h('button', { class: 'btn primary', onclick: function () { act('done', {}, t.id + ' done'); } }, '✓ Done')));
    } else body.appendChild(h('button', { class: 'btn', onclick: function () { act('reopen', {}, t.id + ' reopened'); } }, 'Reopen'));
    var asg = h('select', null, people().map(function (p) { return h('option', { value: p.id }, p.name); })); asg.value = t.assignee;
    var pri = h('select', null, [[1, 'ASAP'], [2, 'High'], [3, 'Medium'], [4, 'Low']].map(function (x) { return h('option', { value: String(x[0]) }, x[1]); })); pri.value = String(t.priority);
    var dl = h('input', { type: 'date', value: t.deadline || '' }), nb = h('input', { type: 'date', value: t.earliest || '' });
    var est = h('input', { type: 'number', min: '0.25', step: '0.25', value: String(t.estimate_min / 60) });
    var prj = h('select', null, h('option', { value: '' }, 'No project'), S.status.projects.map(function (p) { return h('option', { value: p.id }, p.name); })); prj.value = t.project || '';
    body.appendChild(h('div', { class: 'grid2' }, h('label', null, 'Assignee', asg), h('label', null, 'Priority', pri), h('label', null, 'Deadline', dl), h('label', null, 'Not before', nb),
      h('label', null, 'Estimate (hours)', est), h('label', null, 'Project', prj)));
    body.appendChild(h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: function () {
      api('POST', 'task/' + t.id, { fields: { assignee: asg.value, priority: Number(pri.value), deadline: dl.value || null, earliest: nb.value || null,
        estimate_min: Math.round(Number(est.value) * 60), project: prj.value || null } }).then(function (r) { closeDrawer(); afterChange(r, t.id + ' saved'); }).catch(function (e) { toast(e.message, true); });
    } }, 'Save and replan')));
    d.appendChild(body); d.classList.add('open'); d.setAttribute('aria-hidden', 'false');
  }
  function closeDrawer() { $('drawer').classList.remove('open'); $('drawer').setAttribute('aria-hidden', 'true'); }

  // ------------------------------------------------------------------ quick add
  function quickAdd() {
    var text = $('quick').value.trim(); if (!text) return;
    var seq = ++captureSeq;
    api('POST', 'capture', { text: text }).then(function (r) {
      if (seq !== captureSeq) return;
      var f = r.fields, m = clear($('modal'));
      var title = h('input', { value: f.title || '', style: 'width:100%' });
      var asg = h('select', null, h('option', { value: '' }, 'Who?'), people().map(function (p) { return h('option', { value: p.id }, p.name); })); asg.value = f.assignee || '';
      var est = h('input', { type: 'number', step: '0.25', value: f.estimate_min ? String(f.estimate_min / 60) : '', placeholder: 'hours' });
      var dl = h('input', { type: 'date', value: f.deadline || '' });
      var pri = h('select', null, [[1, 'ASAP'], [2, 'High'], [3, 'Medium'], [4, 'Low']].map(function (x) { return h('option', { value: String(x[0]) }, x[1]); })); pri.value = String(f.priority || 3);
      var prj = h('select', null, h('option', { value: '' }, 'No project'), S.status.projects.map(function (p) { return h('option', { value: p.id }, p.name); })); prj.value = f.project || '';
      var res = h('div', { class: 'result err' }, (r.problems || []).join(' · '));
      m.appendChild(h('div', { class: 'modal db', style: 'padding:18px 20px' }, h('h2', null, 'New task ', h('span', { class: 'badge ' + (r.mode === 'live' ? 'live' : '') }, r.mode === 'live' ? 'read by Claude' : 'read by built-in rules')),
        h('label', null, 'Title', title), h('div', { class: 'grid2' }, h('label', null, 'Assignee', asg), h('label', null, 'Estimate (hours)', est), h('label', null, 'Deadline', dl), h('label', null, 'Priority', pri), h('label', null, 'Project', prj)),
        res, h('div', { class: 'row', style: 'justify-content:flex-end' }, h('button', { class: 'btn ghost', onclick: closeModal }, 'Cancel'), h('button', { class: 'btn primary', onclick: function () {
          var fields = { title: title.value, assignee: asg.value, estimate_min: Math.round(Number(est.value || 0) * 60), priority: Number(pri.value), deadline: dl.value || null, project: prj.value || null };
          api('POST', 'task', { fields: fields }).then(function (out) { closeModal(); $('quick').value = ''; afterChange(out, 'Added ' + out.task.id + ' and replanned'); }).catch(function (e) { res.textContent = e.message; });
        } }, 'Schedule it'))));
      m.hidden = false; m.onclick = function (e) { if (e.target === m) closeModal(); };
    }).catch(function (e) { toast(e.message, true); });
  }
  function closeModal() { captureSeq++; $('modal').hidden = true; clear($('modal')); }

  // ------------------------------------------------------------------ calendars and files
  function openIO() {
    var d = clear($('drawer'));
    d.appendChild(h('div', { class: 'dh' }, h('b', null, 'Calendars & files'), h('button', { class: 'btn ghost', onclick: closeDrawer }, '✕')));
    var body = h('div', { class: 'db' });
    var who = h('select', null, people().map(function (p) { return h('option', { value: p.id }, p.name); }));
    var res = h('div', { class: 'result' });
    function show(r) { res.className = 'result ' + (r.ok ? 'ok' : 'err'); res.textContent = r.detail; if (r.ok && r.diff) load(); }
    var ics = h('input', { type: 'file', accept: '.ics,text/calendar' });
    ics.addEventListener('change', function () { var f = ics.files[0]; if (!f) return; var rd = new FileReader(); rd.onload = function () { api('POST', 'import/ics', { person: who.value, content: String(rd.result) }).then(show); }; rd.readAsText(f); });
    body.appendChild(h('div', { class: 'card' }, h('h3', null, 'Calendar (read-only)'), h('label', null, 'Whose calendar?', who),
      h('label', null, 'Import an .ics file (Google, Outlook and Apple Calendar can all export one)', ics),
      S.status.demo ? h('button', { class: 'btn', onclick: function () { api('POST', 'import/sample', {}).then(show); } }, 'Import Tom\'s sample calendar (demo)') : null,
      h('div', { class: 'row' }, h('button', { class: 'btn', onclick: function () { api('POST', 'google/connect', {}).then(function (r) { show(r); if (r.ok) window.open(r.url, '_blank', 'noopener'); }); } }, 'Sign in to Google Calendar'),
        h('button', { class: 'btn', onclick: function () { api('POST', 'google/sync', { person: who.value }).then(show); } }, 'Sync from Google')),
      h('div', { class: 'facts' }, 'Busy events block time; free and cancelled ones are skipped. Team Planner never changes your calendar.'), res));
    var csvIn = h('input', { type: 'file', accept: '.csv' }), cres = h('div', { class: 'result' });
    csvIn.addEventListener('change', function () { var f = csvIn.files[0]; if (!f) return; var rd = new FileReader(); rd.onload = function () { api('POST', 'import/csv', { content: String(rd.result) }).then(function (r) { cres.className = 'result ' + (r.ok ? 'ok' : 'err'); cres.textContent = r.detail; load(); }); }; rd.readAsText(f); });
    body.appendChild(h('div', { class: 'card' }, h('h3', null, 'Tasks from a spreadsheet'), csvIn, h('a', { href: '/templates/tasks_template.csv', download: 'tasks_template.csv', style: 'color:var(--accent);font-size:12.5px' }, 'Download the CSV template'), cres));
    var ex = h('select', null, h('option', { value: '' }, 'Whole team'), people().map(function (p) { return h('option', { value: p.id }, p.name); }));
    function exp(fmt) { api('POST', 'export', { format: fmt, person: ex.value }).then(function (r) { var a = h('a', { href: r.url, download: r.file }); document.body.appendChild(a); a.click(); a.remove(); toast('Exported ' + r.blocks + ' blocks'); }); }
    body.appendChild(h('div', { class: 'card' }, h('h3', null, 'Export the plan'), h('label', null, 'For', ex), h('div', { class: 'row' }, h('button', { class: 'btn', onclick: function () { exp('ics'); } }, '⇩ .ics (add to your calendar)'), h('button', { class: 'btn', onclick: function () { exp('csv'); } }, '⇩ CSV')),
      h('div', { class: 'facts' }, 'You import the .ics yourself; Team Planner never writes to a calendar.')));
    d.appendChild(body); d.classList.add('open'); d.setAttribute('aria-hidden', 'false');
  }

  $('quick').addEventListener('keydown', function (e) { if (e.key === 'Enter') quickAdd(); });
  $('quickBtn').addEventListener('click', quickAdd);
  $('replanBtn').addEventListener('click', function () { api('POST', 'replan', {}).then(function (r) { afterChange(r, 'Replanned from now'); }); });
  $('ioBtn').addEventListener('click', openIO);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeDrawer(); closeModal(); } });

  function boot() {
    var m = /[#&]t=([A-Za-z0-9_\-]+)/.exec(location.hash || ''), pv = /[#&]p=([a-z0-9_-]+)/.exec(location.hash || ''), tk = /[#&]task=([A-Za-z0-9-]+)/.exec(location.hash || '');
    try { if (m) { S.token = m[1]; sessionStorage.setItem(TOKEN_KEY, S.token); history.replaceState(null, '', location.pathname); } else S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (err) { if (m) S.token = m[1]; }
    if (!S.token) { $('cal').appendChild(h('div', { class: 'empty' }, 'Open Team Planner from the link printed in your terminal (it contains this session\'s key).')); return; }
    if (pv) { S.view = 'person'; S.person = pv[1]; }
    load().then(function () { if (tk) openTask(tk[1]); }).catch(function (e) { $('cal').appendChild(h('div', { class: 'empty' }, 'Could not reach Team Planner: ' + e.message)); });
  }
  boot();
})();
