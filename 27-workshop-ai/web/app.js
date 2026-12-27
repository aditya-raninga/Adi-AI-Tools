/* Workshop AI web UI: an infinite canvas of sticky notes. Vanilla JS, no dependencies.
 * Safety: every string from the API is inserted as text (h() / textContent), never as HTML. Notes are other people's text.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'workshop.session';
  var CL = ['#9b8cff', '#ff9fb8', '#6fdc9a', '#ffc46b', '#7cc4ff', '#ff8f6b', '#c3b9ff', '#5fe0d0'];
  var S = { token: '', status: null, boards: [], cur: null, b: null, scale: 0.6, tx: 20, ty: 20, mode: 'move', voter: '', tab: 'ai',
            sel: {}, timer: { left: 0, run: false, h: null }, fitted: false, loadSerial: 0 };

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
  function pos(el, x, y, w, hh) { el.style.left = x + 'px'; el.style.top = y + 'px'; if (w) el.style.width = w + 'px'; if (hh) el.style.height = hh + 'px'; }
  function toast(m, err) { var t = h('div', { class: 'toast' + (err ? ' err' : ''), text: m }); $('toasts').appendChild(t); setTimeout(function () { t.remove(); }, err ? 7000 : 4000); }
  function readHash() {
    var tok = '';
    window.location.hash.replace(/^#/, '').split('&').forEach(function (p) {
      var i = p.indexOf('='); if (i < 0) return;
      var k = p.slice(0, i), v = decodeURIComponent(p.slice(i + 1));
      if (k === 't') tok = v; if (k === 'b') S.cur = v; if (k === 'tab') S.tab = v; if (k === 'mode') S.mode = v;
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
      return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status)); return d; });
    }, function () { throw new Error('Cannot reach Workshop AI. Is run.py still running?'); });
  }
  function bpath(x) { return '/api/board/' + encodeURIComponent(S.cur) + (x ? '/' + x : ''); }

  // ------------------------------------------------------------------ loading
  function loadAll() {
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/boards')]).then(function (r) {
      S.status = r[0]; S.boards = r[1].boards;
      if (!S.cur || !S.boards.some(function (b) { return b.id === S.cur; })) S.cur = S.boards.length ? S.boards[0].id : null;
      renderSide();
      return loadBoard();
    }).catch(function (e) { toast(e.message, true); });
  }
  function loadBoard() {
    if (!S.cur) { $('b-title').textContent = 'Create your first workshop'; return Promise.resolve(); }
    var requested = S.cur, serial = ++S.loadSerial;
    if (!S.b || S.b.id !== requested) {
      document.querySelector('.stage').inert = true;
      document.querySelector('.panel').inert = true;
    }
    return api('GET', bpath()).then(function (b) {
      if (S.cur !== requested || serial !== S.loadSerial) return;
      var changed = !S.b || S.b.id !== b.id;
      S.b = b;
      if (changed) { S.fitted = false; S.voter = b.participants.length ? b.participants[0].name : ''; resetTimer(); }
      render();
      if (!S.fitted) { fit(); S.fitted = true; }
      document.querySelector('.stage').inert = false;
      document.querySelector('.panel').inert = false;
    }).catch(function (e) { toast(e.message, true); });
  }
  function refreshSide() { return api('GET', '/api/boards').then(function (r) { S.boards = r.boards; renderSide(); }); }

  // ------------------------------------------------------------------ chrome
  function renderSide() {
    $('team').textContent = S.status.team;
    $('ai-pill').textContent = S.status.ai === 'live' ? 'Claude: live' : S.status.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude: off (rules)';
    $('btn-reset').hidden = !S.status.demo;
    var box = clear($('boards'));
    S.boards.forEach(function (b) {
      box.appendChild(h('button', { class: 'bcard' + (b.id === S.cur ? ' on' : ''), type: 'button', onclick: function () { S.cur = b.id; S.sel = {}; renderSide(); loadBoard(); } },
        h('div', { class: 't', text: b.title }), h('div', { class: 'm', text: (b.client ? b.client + ' · ' : '') + b.date }),
        h('div', { class: 'm', text: b.notes + ' notes · ' + b.clusters + ' clusters · ' + b.votes + ' votes · ' + b.actions + ' actions' }),
        h('span', { class: 'tpl', text: b.template_name })));
    });
  }
  function render() {
    var b = S.b;
    $('b-meta').textContent = b.template_info.name + (b.client ? ' · ' + b.client : '') + ' · ' + b.date + ' · ' + b.participants.length + ' people';
    $('b-title').textContent = b.title;
    var st = clear($('steps'));
    b.template_info.stages.forEach(function (s, i) {
      st.appendChild(h('li', { class: i === b.stage ? 'on' : i < b.stage ? 'done' : '', title: s[2], text: (i + 1) + '. ' + s[0],
        onclick: function () { var bid = S.cur; api('POST', bpath('stage'), { stage: i }).then(function () { if (S.cur === bid) { S.b.stage = i; resetTimer(); render(); } }); } }));
    });
    var vs = clear($('voter'));
    b.participants.forEach(function (p) { vs.appendChild(h('option', { value: p.name, text: p.name, selected: p.name === S.voter })); });
    $('votes-left').textContent = S.voter ? (b.votes_left[S.voter] + ' dots left') : '';
    document.querySelectorAll('#mode button').forEach(function (x) { x.classList.toggle('on', x.dataset.mode === S.mode); });
    $('wrap').classList.toggle('vote-mode', S.mode === 'vote');
    renderWorld(); renderPanel();
  }

  // ------------------------------------------------------------------ canvas
  function applyView() {
    $('world').style.transform = 'translate(' + S.tx + 'px,' + S.ty + 'px) scale(' + S.scale + ')';
    $('z-v').textContent = Math.round(S.scale * 100) + '%';
  }
  function bounds() {
    var x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    S.b.frames.forEach(function (f) { x0 = Math.min(x0, f.x); y0 = Math.min(y0, f.y); x1 = Math.max(x1, f.x + f.w); y1 = Math.max(y1, f.y + f.h); });
    S.b.notes.forEach(function (n) { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x + 170); y1 = Math.max(y1, n.y + 112); });
    return [x0, y0, x1, y1];
  }
  function fit() {
    var w = $('wrap'), bd = bounds();
    var sc = Math.min((w.clientWidth - 40) / (bd[2] - bd[0]), (w.clientHeight - 60) / (bd[3] - bd[1]));
    S.scale = Math.max(0.2, Math.min(1.2, sc));
    S.tx = 20 - bd[0] * S.scale + Math.max(0, (w.clientWidth - 40 - (bd[2] - bd[0]) * S.scale) / 2);
    S.ty = 20 - bd[1] * S.scale;
    applyView();
  }
  function zoomAt(f, cx, cy) {
    var ns = Math.max(0.2, Math.min(2, S.scale * f));
    S.tx = cx - (cx - S.tx) * ns / S.scale; S.ty = cy - (cy - S.ty) * ns / S.scale; S.scale = ns; applyView();
  }
  function renderWorld() {
    var w = clear($('world')), b = S.b;
    b.frames.forEach(function (f) {
      var el = h('div', { class: 'frame' + (b.template_info.problem.indexOf(f.id) >= 0 ? ' problem' : '') },
        h('div', { class: 'frame-h' }, h('b', null, h('span', { class: 'frame-dot c-' + f.color }), f.title), h('span', { text: f.hint })));
      pos(el, f.x, f.y, f.w, f.h); w.appendChild(el);
    });
    var notes = {};
    b.notes.forEach(function (n) { notes[n.id] = n; });
    b.ranked.forEach(function (c, i) {
      var mem = c.note_ids.map(function (id) { return notes[id]; }).filter(Boolean);
      if (!mem.length) return;
      var x0 = Math.min.apply(null, mem.map(function (n) { return n.x; })) - 10, y0 = Math.min.apply(null, mem.map(function (n) { return n.y; })) - 22;
      var x1 = Math.max.apply(null, mem.map(function (n) { return n.x + 170; })) + 10, y1 = Math.max.apply(null, mem.map(function (n) { return n.y + 112; })) + 10;
      var col = CL[b.clusters.findIndex(function (x) { return x.id === c.id; }) % CL.length];
      var tag = h('div', { class: 'cluster-tag' }, c.label, h('span', { class: 'v', text: c.votes ? '● ' + c.votes : '' }));
      tag.style.background = col;
      var el = h('div', { class: 'cluster' }, tag);
      el.style.borderColor = col; el.style.background = col.replace(')', '') + '14';
      el.style.backgroundColor = 'transparent';
      pos(el, x0, y0, x1 - x0, y1 - y0); w.appendChild(el);
    });
    b.notes.forEach(function (n) { w.appendChild(noteEl(n)); });
    applyView();
  }
  function noteEl(n) {
    var dots = h('span', { class: 'dots' });
    for (var i = 0; i < Math.min(n.total, 8); i++) dots.appendChild(h('span', { class: 'dot' }));
    var el = h('div', { class: 'note c-' + n.color + (S.sel[n.id] ? ' sel' : ''), 'data-id': n.id, title: n.flags.length ? 'Flagged: contains text aimed at an AI. Treated as data only.' : n.text },
      h('div', { class: 'tx', text: n.text }), h('div', { class: 'ft' }, h('span', { text: n.author }), dots),
      n.flags.length ? h('span', { class: 'warn', text: '!' }) : null);
    pos(el, n.x, n.y);
    el.addEventListener('pointerdown', function (e) { noteDown(e, n, el); });
    el.addEventListener('dblclick', function (e) { e.stopPropagation(); editNote(n, el); });
    return el;
  }
  function noteDown(e, n, el) {
    e.stopPropagation();
    if (e.button !== 0 || el.querySelector('textarea')) return;
    if (S.mode === 'vote') {
      api('POST', bpath('vote'), { note_id: n.id, voter: S.voter, delta: e.shiftKey ? -1 : 1 }).then(loadBoard).then(refreshSide).catch(function (er) { toast(er.message, true); });
      return;
    }
    var sx = e.clientX, sy = e.clientY, ox = n.x, oy = n.y, moved = false;
    el.setPointerCapture(e.pointerId);
    function mv(ev) {
      var dx = (ev.clientX - sx) / S.scale, dy = (ev.clientY - sy) / S.scale;
      if (Math.abs(dx) + Math.abs(dy) > 3) { moved = true; el.classList.add('dragging'); }
      pos(el, Math.round(ox + dx), Math.round(oy + dy));
    }
    function up(ev) {
      el.removeEventListener('pointermove', mv); el.removeEventListener('pointerup', up);
      el.classList.remove('dragging');
      if (moved) {
        api('POST', bpath('note'), { id: n.id, x: Math.round(ox + (ev.clientX - sx) / S.scale), y: Math.round(oy + (ev.clientY - sy) / S.scale) }).then(loadBoard);
      } else { S.sel = {}; S.sel[n.id] = true; renderWorld(); }
    }
    el.addEventListener('pointermove', mv); el.addEventListener('pointerup', up);
  }
  function editNote(n, el) {
    var tx = el.querySelector('.tx');
    var ta = h('textarea', { maxlength: '280' }); ta.value = n.text;
    tx.replaceWith(ta); ta.focus(); ta.select();
    ta.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
    ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ta.blur(); } if (e.key === 'Escape') { ta.value = n.text; ta.blur(); } });
    ta.addEventListener('blur', function () {
      var v = ta.value.trim();
      if (!v) { api('POST', bpath('note'), { id: n.id, delete: true }).then(loadBoard).then(refreshSide); return; }
      if (v !== n.text) api('POST', bpath('note'), { id: n.id, text: v }).then(loadBoard); else renderWorld();
    });
  }
  function worldPoint(cx, cy) { var r = $('wrap').getBoundingClientRect(); return [(cx - r.left - S.tx) / S.scale, (cy - r.top - S.ty) / S.scale]; }
  function newNoteAt(x, y) {
    api('POST', bpath('note'), { text: 'New note', author: S.voter, x: Math.round(x - 85), y: Math.round(y - 56) }).then(function (r) {
      return loadBoard().then(refreshSide).then(function () {
        var el = document.querySelector('.note[data-id="' + r.id + '"]');
        var n = S.b.notes.filter(function (x) { return x.id === r.id; })[0];
        if (el && n) editNote(n, el);
      });
    }).catch(function (e) { toast(e.message, true); });
  }
  function wireCanvas() {
    var wrap = $('wrap'), pan = null;
    wrap.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      pan = { x: e.clientX, y: e.clientY, tx: S.tx, ty: S.ty }; wrap.classList.add('panning'); wrap.setPointerCapture(e.pointerId);
      if (Object.keys(S.sel).length) { S.sel = {}; renderWorld(); }
    });
    wrap.addEventListener('pointermove', function (e) { if (!pan) return; S.tx = pan.tx + e.clientX - pan.x; S.ty = pan.ty + e.clientY - pan.y; applyView(); });
    wrap.addEventListener('pointerup', function () { pan = null; wrap.classList.remove('panning'); });
    wrap.addEventListener('wheel', function (e) {
      e.preventDefault(); var r = wrap.getBoundingClientRect();
      zoomAt(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    wrap.addEventListener('dblclick', function (e) { if (S.b && !e.target.closest('.note')) { var p = worldPoint(e.clientX, e.clientY); newNoteAt(p[0], p[1]); } });
    $('z-in').addEventListener('click', function () { zoomAt(1.2, $('wrap').clientWidth / 2, $('wrap').clientHeight / 2); });
    $('z-out').addEventListener('click', function () { zoomAt(1 / 1.2, $('wrap').clientWidth / 2, $('wrap').clientHeight / 2); });
    $('z-fit').addEventListener('click', fit);
  }
  function focusNotes(ids) {
    S.sel = {}; ids.forEach(function (i) { S.sel[i] = true; });
    var mem = S.b.notes.filter(function (n) { return S.sel[n.id]; });
    if (mem.length) {
      var cx = mem.reduce(function (a, n) { return a + n.x + 85; }, 0) / mem.length, cy = mem.reduce(function (a, n) { return a + n.y + 56; }, 0) / mem.length;
      S.scale = Math.max(S.scale, 0.75);
      S.tx = $('wrap').clientWidth / 2 - cx * S.scale; S.ty = $('wrap').clientHeight / 2 - cy * S.scale;
    }
    renderWorld();
  }

  // ------------------------------------------------------------------ timer
  function resetTimer() {
    clearInterval(S.timer.h); S.timer.run = false;
    var st = S.b ? S.b.template_info.stages[S.b.stage] : null;
    S.timer.left = (st ? st[1] : 5) * 60; showTimer();
  }
  function showTimer() {
    var m = Math.floor(Math.abs(S.timer.left) / 60), s = Math.abs(S.timer.left) % 60;
    $('timer-v').textContent = (S.timer.left < 0 ? '+' : '') + (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
    $('timer').className = 'timer' + (S.timer.run ? ' run' : '') + (S.timer.left <= 0 ? ' out' : '');
  }
  function toggleTimer() {
    if (S.timer.run) { clearInterval(S.timer.h); S.timer.run = false; showTimer(); return; }
    S.timer.run = true; S.timer.h = setInterval(function () { S.timer.left -= 1; showTimer(); }, 1000); showTimer();
  }

  // ------------------------------------------------------------------ panel
  function renderPanel() {
    document.querySelectorAll('#ptabs button').forEach(function (x) { x.classList.toggle('on', x.dataset.tab === S.tab); });
    document.querySelectorAll('.pbody').forEach(function (p) { p.hidden = p.dataset.pane !== S.tab; });
    var b = S.b, f = clear($('facil')), fa = b.facilitation;
    if (!fa) f.appendChild(h('div', { class: 'empty', text: 'Ask the facilitator what the room is saying, or cluster the notes first.' }));
    else {
      f.appendChild(h('div', { class: 'sec', text: 'What the room is saying' }));
      (fa.observations || []).forEach(function (o) {
        var refs = h('div', { class: 'refs' });
        (o.note_ids || []).forEach(function (id) { refs.appendChild(h('button', { class: 'ref', type: 'button', text: id, onclick: function () { focusNotes([id]); } })); });
        f.appendChild(h('div', { class: 'obs' }, o.text, refs));
      });
      if ((fa.questions || []).length) f.appendChild(h('div', { class: 'sec', text: 'Ask the room' }));
      (fa.questions || []).forEach(function (q) { f.appendChild(h('div', { class: 'q', text: q })); });
      if ((fa.gaps || []).length) f.appendChild(h('div', { class: 'sec', text: 'Nobody has mentioned' }));
      (fa.gaps || []).forEach(function (g) { f.appendChild(h('div', { class: 'gap', text: g })); });
      if (fa.next_step) f.appendChild(h('div', { class: 'next' }, h('b', { text: 'Next: ' }), fa.next_step));
      f.appendChild(h('div', { class: 'by', text: 'By ' + fa.by + (fa.note ? ' · ' + fa.note : '') }));
    }
    var c = clear($('clusters'));
    if (!b.ranked.length) c.appendChild(h('div', { class: 'empty', text: 'No clusters yet. Use "Cluster notes" on the Facilitator tab, or drag notes together.' }));
    else c.appendChild(h('div', { class: 'muted', text: 'Ranked by votes (counted in code). Highlighted clusters must leave the room with an action.' }));
    b.ranked.forEach(function (x) {
      var pri = b.priority.indexOf(x.id) >= 0;
      c.appendChild(h('div', { class: 'crow' + (pri ? ' pri' : ''), onclick: function () { focusNotes(x.note_ids); } },
        h('span', { class: 'rk', text: '#' + x.rank }),
        h('div', null, h('div', { class: 'lb' }, x.label, pri ? h('span', { class: 'badge', text: 'priority' }) : null),
          h('div', { class: 'sm', text: x.summary }), h('div', { class: 'by', text: x.size + ' notes · ' + frameName(x.frame) + ' · by ' + x.by })),
        h('div', { class: 'vv' }, String(x.votes), h('small', { text: 'votes' }))));
    });
    var a = clear($('actions'));
    if (!b.actions.length) a.appendChild(h('div', { class: 'empty', text: 'No actions yet. Draft them from the top-voted clusters; every one gets a real owner and date.' }));
    b.actions.forEach(function (x) {
      var owner = h('select', { 'aria-label': 'Owner', onchange: function () { api('POST', bpath('action'), { id: x.id, owner: this.value }).then(loadBoard); } });
      b.participants.map(function (p) { return p.name; }).concat(['to be agreed']).forEach(function (n) { owner.appendChild(h('option', { value: n, text: n, selected: n === x.owner })); });
      var cb = h('input', { type: 'checkbox', checked: x.status === 'done', 'aria-label': 'Done', onchange: function () {
        api('POST', bpath('action'), { id: x.id, status: this.checked ? 'done' : 'open' }).then(loadBoard); } });
      var refs = h('span');
      x.note_ids.forEach(function (id) { refs.appendChild(h('button', { class: 'ref', type: 'button', text: id, onclick: function () { focusNotes([id]); } })); });
      a.appendChild(h('div', { class: 'act' + (x.status === 'done' ? ' done' : '') }, h('div', { class: 'at' }, cb, h('span', { text: x.title })),
        h('div', { class: 'ac', text: x.acceptance }),
        h('div', { class: 'meta' }, owner, h('span', { class: 'due', text: 'due ' + x.due }), refs,
          h('button', { class: 'link', type: 'button', text: 'Remove', onclick: function () { api('POST', bpath('action'), { id: x.id, delete: true }).then(loadBoard).then(refreshSide); } }))));
    });
    if (b.actions.length) a.appendChild(h('div', { class: 'row-end' }, h('button', { class: 'btn', type: 'button', text: 'Export as Jira import CSV', onclick: function () { download('backlog.csv'); } })));
  }
  function frameName(id) { var f = S.b.frames.filter(function (x) { return x.id === id; })[0]; return f ? f.title : 'no frame'; }
  function run(kind, btn, label) {
    var bid = S.cur;
    btn.disabled = true; var old = btn.textContent; btn.textContent = label;
    return api('POST', bpath(kind), {}).then(function (r) {
      if (S.cur !== bid) return refreshSide();
      if (kind === 'cluster') toast(r.clusters + ' clusters by ' + r.by + '. Notes tidied into groups.');
      if (kind === 'actions') { toast(r.actions + ' actions drafted by ' + r.by + '.'); S.tab = 'actions'; }
      if (r.note) toast(r.note, true);
      return loadBoard().then(refreshSide);
    }).catch(function (e) { toast(e.message, true); }).then(function () { btn.disabled = false; btn.textContent = old; });
  }
  function download(kind) {
    api('GET', bpath('export/' + kind)).then(function (r) {
      var url = URL.createObjectURL(new Blob([r.content], { type: r.mime }));
      var a = h('a', { href: url, download: r.filename }); document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000); toast('Saved ' + r.filename + '.');
    }).catch(function (e) { toast(e.message, true); });
  }

  // ------------------------------------------------------------------ modals
  function modal(nodes) { add(clear($('modal-body')), nodes); $('modal').hidden = false; }
  function closeModal() { $('modal').hidden = true; }
  function newBoardModal() {
    var chosen = 'retro', grid = h('div', { class: 'tplgrid' });
    Object.keys(S.status.templates).forEach(function (k) {
      var t = S.status.templates[k];
      grid.appendChild(h('button', { class: 'tplc' + (k === chosen ? ' on' : ''), type: 'button', 'data-k': k, onclick: function () {
        chosen = k; grid.querySelectorAll('.tplc').forEach(function (x) { x.classList.toggle('on', x.dataset.k === k); }); } },
        h('b', { text: t.name }), h('small', { text: t.frames.join(' · ') })));
    });
    var title = h('input', { placeholder: 'e.g. Sprint 14 retro' }), client = h('input', { placeholder: 'Client or project' });
    var day = h('input', { type: 'date' }); day.value = new Date().toISOString().slice(0, 10);
    var ppl = h('input', { placeholder: 'Names, separated by commas' });
    modal([h('h2', { text: 'New workshop' }), h('div', { class: 'form' }, grid, h('label', null, 'Title', title), h('label', null, 'Client', client),
      h('label', null, 'Date', day), h('label', null, 'Participants', ppl)),
      h('div', { class: 'row-end' }, h('button', { class: 'btn primary', type: 'button', text: 'Create board', onclick: function () {
        api('POST', '/api/boards', { template: chosen, title: title.value, client: client.value, date: day.value, participants: ppl.value })
          .then(function (r) { closeModal(); S.cur = r.id; loadAll(); toast('Board created. Double-click anywhere to add a note.'); })
          .catch(function (e) { toast(e.message, true); });
      } }))]);
  }
  function importModal() {
    var ta = h('textarea', { rows: '8', placeholder: 'frame,text,author\nDidn\'t go well,Deploys were slow,Sam' });
    var file = h('input', { type: 'file', accept: '.csv,.json' });
    file.addEventListener('change', function () { var f = file.files[0]; if (!f) return; var rd = new FileReader(); rd.onload = function () { ta.value = rd.result; }; rd.readAsText(f); });
    var js = h('p', { class: 'muted' });
    modal([h('h2', { text: 'Bring notes onto this board' }),
      h('p', { class: 'muted' }, 'CSV with columns frame (title or F1, F2...), text, author; or a JSON list. ', h('a', { href: '/templates/notes_template.csv', text: 'Download the template' }), '.'),
      file, ta,
      h('div', { class: 'row-end' },
        h('button', { class: 'btn', type: 'button', text: 'Add last sprint from Jira (read-only)', onclick: function () {
          api('POST', bpath('jira'), {}).then(function (r) { js.textContent = r.detail; if (r.ok) { loadBoard(); refreshSide(); } }); } }),
        h('button', { class: 'btn primary', type: 'button', text: 'Import notes', onclick: function () {
          var t = ta.value.trim(); if (!t) return toast('Paste or choose a file first.', true);
          api('POST', bpath('import'), { format: /^[\[{]/.test(t) ? 'json' : 'csv', text: t }).then(function (r) {
            toast('Added ' + r.added + ' notes.'); (r.errors || []).slice(0, 2).forEach(function (x) { toast(x, true); }); closeModal(); loadBoard(); refreshSide();
          }).catch(function (e) { toast(e.message, true); });
        } })), js, jiraForm()]);
  }
  function jiraForm() {
    var c = (S.status.connections || [])[0] || {};
    var site = h('input', { placeholder: 'youragency.atlassian.net' }); site.value = c.site || '';
    var email = h('input', { placeholder: 'you@youragency.com' }), tok = h('input', { type: 'password', autocomplete: 'off' });
    var jql = h('input'); jql.value = c.jql || '';
    var out = h('p', { class: 'muted', text: c.connected ? 'Jira connected: ' + c.site : 'Jira is not connected. It only reads issues; the token goes to .env.' });
    return h('details', null, h('summary', { class: 'muted', text: 'Connect Jira' }), h('div', { class: 'form' }, h('label', null, 'Site', site), h('label', null, 'Email', email),
      h('label', null, 'API token', tok), h('label', null, 'Search (JQL)', jql)),
      h('div', { class: 'row-end' }, h('button', { class: 'btn', type: 'button', text: 'Connect', onclick: function () {
        api('POST', '/api/connect/jira', { fields: { site: site.value, email: email.value, JIRA_API_TOKEN: tok.value, jql: jql.value } })
          .then(function (r) { out.textContent = r.detail; tok.value = ''; });
      } })), out);
  }

  // ------------------------------------------------------------------ wiring
  function wire() {
    wireCanvas();
    $('btn-new').addEventListener('click', newBoardModal);
    $('btn-import').addEventListener('click', function () { if (S.b) importModal(); });
    $('btn-reset').addEventListener('click', function () { api('POST', '/api/reset', {}).then(function () { S.fitted = false; S.b = null; toast('Demo reset.'); loadAll(); }); });
    $('timer').addEventListener('click', toggleTimer);
    $('voter').addEventListener('change', function () { S.voter = this.value; render(); });
    document.querySelectorAll('#mode button').forEach(function (x) { x.addEventListener('click', function () { S.mode = x.dataset.mode; render(); }); });
    document.querySelectorAll('#ptabs button').forEach(function (x) { x.addEventListener('click', function () { S.tab = x.dataset.tab; renderPanel(); }); });
    $('btn-cluster').addEventListener('click', function () { run('cluster', this, 'Clustering…'); });
    $('btn-facilitate').addEventListener('click', function () { run('facilitate', this, 'Reading the board…'); });
    $('btn-actions').addEventListener('click', function () { run('actions', this, 'Drafting…'); });
    $('btn-tidy').addEventListener('click', function () { api('POST', bpath('tidy'), {}).then(loadBoard); });
    $('btn-addnote').addEventListener('click', function () {
      var w = $('wrap'); var p = worldPoint(w.getBoundingClientRect().left + w.clientWidth / 2, w.getBoundingClientRect().top + w.clientHeight / 2); newNoteAt(p[0], p[1]);
    });
    $('btn-export').addEventListener('click', function (e) { e.stopPropagation(); $('export-menu').hidden = !$('export-menu').hidden; });
    document.querySelectorAll('[data-export]').forEach(function (x) { x.addEventListener('click', function () { $('export-menu').hidden = true; download(x.dataset.export); }); });
    document.addEventListener('click', function (e) { if (!$('export-menu').contains(e.target)) $('export-menu').hidden = true; });
    $('modal').addEventListener('click', function (e) { if (e.target === $('modal') || e.target.hasAttribute('data-close')) closeModal(); });
    document.addEventListener('keydown', function (e) {
      if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT') return;
      if (!S.b || S.b.id !== S.cur) return;
      if (e.key === 'Escape') closeModal();
      if (e.key === 'v') { S.mode = S.mode === 'vote' ? 'move' : 'vote'; render(); }
      if (e.key === 'n' && S.b) $('btn-addnote').click();
      if (e.key === 'f' && S.b) fit();
      if ((e.key === 'Delete' || e.key === 'Backspace') && Object.keys(S.sel).length === 1) {
        api('POST', bpath('note'), { id: Object.keys(S.sel)[0], delete: true }).then(function () { S.sel = {}; return loadBoard(); }).then(refreshSide);
      }
    });
    window.addEventListener('resize', function () { if (S.b) fit(); });
  }

  S.token = readHash();
  wire();
  if (!S.token) toast('Open the link printed by run.py (it carries the session key).', true);
  else loadAll();
})();
