/* Minutes web UI. Vanilla JS, no dependencies, works offline against the local server.
 * Safety: every string from the API is inserted as text (never innerHTML); transcripts are other people's words.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab and sent as
 * X-Session-Token on every /api call. Exports are downloaded as files for you to import; nothing is ever sent.
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'minutes.session';
  var S = { token: '', status: null, meetings: [], current: null, m: null, tab: 'notes', enhancedView: true, rail: 'jira', saveTimer: null,
            rec: null, recOn: false, speaker: 'Me', hl: null, pendingNotes: {}, savingNotes: Promise.resolve(), enhancing: false };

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
  function icon(name) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('class', 'ic'); s.setAttribute('aria-hidden', 'true');
    var u = document.createElementNS('http://www.w3.org/2000/svg', 'use'); u.setAttribute('href', '#i-' + name); s.appendChild(u); return s;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('show'); }, 2600); }
  function initials(n) { return (n || '?').split(/\s+/).map(function (p) { return p[0]; }).join('').slice(0, 2).toUpperCase(); }
  function fmtDate(iso, long) {
    if (!iso) return '';
    var d = new Date(iso.slice(0, 10) + 'T12:00:00');
    return d.toLocaleDateString('en-GB', long ? { weekday: 'long', day: 'numeric', month: 'long' } : { weekday: 'short', day: 'numeric', month: 'short' });
  }
  function mmss(s) { s = Math.floor(s || 0); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); }
  function copy(text, what) {
    (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(function () { toast(what + ' copied'); }, function () { toast('Copy failed'); });
  }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  function download(name, type, content) {
    var url = URL.createObjectURL(new Blob([content], { type: type + ';charset=utf-8' }));
    var a = h('a', { href: url, download: name }); document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    toast('Downloaded ' + name);
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    var hp = new URLSearchParams(location.hash.slice(1));
    S.token = hp.get('t') || sessionStorage.getItem(TOKEN_KEY) || '';
    if (S.token) sessionStorage.setItem(TOKEN_KEY, S.token);
    if (hp.get('t')) history.replaceState(null, '', location.pathname);
    if (!S.token) { clear($('doc')).appendChild(h('div', { class: 'empty' }, h('div', { class: 'big', text: 'Open the link printed in the terminal' }), 'It contains this session’s private key.')); return; }
    $('askbar').addEventListener('click', openAsk);
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openAsk(); }
      if (e.key === 'Escape') $('modal').hidden = true;
    });
    Promise.all([api('GET', 'status'), api('GET', 'meetings')]).then(function (r) {
      S.status = r[0]; S.meetings = r[1].meetings;
      renderTop();
      var want = hp.get('m') || (S.meetings[0] || {}).id;
      if (hp.get('rail')) S.rail = hp.get('rail');
      if (want) open(want, hp.get('enhance') === '1'); else { renderSide(); renderDoc(); renderRail(); }
      if (hp.get('ask')) { openAsk(); runAsk(hp.get('ask')); }
    }).catch(function (e) { toast(e.message); });
  }

  function renderTop() {
    var st = S.status, r = clear($('top-right'));
    var ai = { live: ['Claude live', 'ai'], saved: ['Claude: saved demo answers', 'ai'], off: ['Claude off: rule-based', ''] }[st.ai] || ['', ''];
    r.appendChild(h('span', { class: 'chip ' + ai[1], text: ai[0] }));
    if (st.demo) r.appendChild(h('span', { class: 'chip', text: (st.company || '') + ' · demo' }));
    r.appendChild(h('button', { class: 'btn primary', type: 'button', onclick: function () { newMeeting(); } }, icon('plus'), 'New meeting'));
  }

  // ------------------------------------------------------------------ sidebar
  function renderSide() {
    var side = clear($('side')), st = S.status || {};
    if ((st.upcoming || []).length) {
      side.appendChild(h('div', { class: 'sect' }, icon('cal'), 'Coming up', h('span', { class: 'sp' }),
        h('button', { class: 'btn sm ghost', type: 'button', title: 'Import a calendar (.ics)', onclick: importCalendar }, icon('upload'))));
      st.upcoming.forEach(function (e) {
        side.appendChild(h('button', { class: 'event', type: 'button', title: 'Start notes for this meeting', onclick: function () {
          newMeeting({ title: e.title, date: e.when.slice(0, 10), time: e.when.slice(11, 16), attendees: e.attendees.join(', ') });
        } }, h('span', { class: 'when', text: fmtDate(e.when).replace(/^\w+ /, '') + '\n' + e.when.slice(11, 16) }),
        h('span', null, h('div', { class: 't', text: e.title }), h('div', { class: 'a', text: e.attendees.join(', ') }))));
      });
    } else {
      side.appendChild(h('div', { class: 'sect' }, icon('cal'), 'Calendar', h('span', { class: 'sp' }),
        h('button', { class: 'btn sm ghost', type: 'button', onclick: importCalendar }, 'Import .ics')));
    }
    var groups = {};
    S.meetings.forEach(function (m) { (groups[m.date] = groups[m.date] || []).push(m); });
    Object.keys(groups).sort().reverse().forEach(function (d) {
      side.appendChild(h('div', { class: 'sect', text: fmtDate(d) }));
      groups[d].forEach(function (m) {
        var badge = m.enhanced ? (m.stale ? h('span', { class: 'chip warn', text: 'notes changed' }) : h('span', { class: 'chip ai', text: 'Enhanced' }))
          : (m.has_notes ? h('span', { class: 'chip', text: 'Notes' }) : null);
        side.appendChild(h('button', { class: 'mtg' + (S.current === m.id ? ' on' : ''), type: 'button', onclick: function () { open(m.id); } },
          h('div', { class: 't', text: m.title }),
          h('div', { class: 'm' }, h('span', { class: 'dot' + (m.enhanced ? (m.stale ? ' stale' : ' on') : '') }), (m.time ? m.time + ' · ' : '') + (m.account || 'Internal'),
            badge, m.actions ? h('span', { class: 'chip', text: m.actions + ' actions' }) : null, m.source && m.source !== 'added here' && m.source.indexOf('.') < 0 ? h('span', { class: 'chip info', text: m.source }) : null)));
      });
    });
    if (!S.meetings.length) side.appendChild(h('div', { class: 'empty', text: 'No meetings yet. Press New meeting, or put transcripts in my_data/transcripts/.' }));
  }

  // ------------------------------------------------------------------ meeting
  function open(id, doEnhance) {
    if (S.recOn) stopRec();
    S.current = id; S.tab = 'notes'; S.hl = null;
    flushNotes().then(function () { return api('GET', 'meeting/' + encodeURIComponent(id)); }).then(function (m) {
      if (S.current !== id) return;
      S.m = m; S.enhancedView = !!m.enhanced;
      renderSide(); renderDoc(); renderRail();
      if (doEnhance && !m.enhanced) enhance();
    }).catch(function (e) { toast(e.message); });
  }
  function refreshList() { return api('GET', 'meetings').then(function (r) { S.meetings = r.meetings; renderSide(); }); }

  function renderDoc() {
    var doc = clear($('doc')), m = S.m;
    if (!m) { doc.appendChild(h('div', { class: 'empty' }, h('div', { class: 'big', text: 'Pick a meeting' }))); return; }
    var inner = h('div', { class: 'doc-inner' });
    inner.appendChild(h('h1', { text: m.title }));
    var ppl = h('span', { class: 'people' });
    (m.attendees || []).forEach(function (a) { ppl.appendChild(h('span', { class: 'av' + (m.sides[a] === 'them' ? ' them' : ''), title: a, text: initials(a) })); });
    inner.appendChild(h('div', { class: 'meta' }, h('span', { text: fmtDate(m.date, true) + (m.time ? ', ' + m.time : '') }), ppl,
      h('span', { text: (m.attendees || []).join(', ') }), m.account ? h('span', { class: 'chip', text: m.account }) : null,
      m.source ? h('span', { class: 'chip', text: 'from ' + m.source }) : null));
    var tb = h('div', { class: 'toolbar' });
    var tabs = h('div', { class: 'tabs' });
    [['notes', 'Notes'], ['transcript', 'Transcript (' + (m.transcript || []).length + ')']].forEach(function (t) {
      tabs.appendChild(h('button', { type: 'button', class: S.tab === t[0] ? 'on' : '', text: t[1], onclick: function () { S.tab = t[0]; renderDoc(); } }));
    });
    tb.appendChild(tabs); tb.appendChild(h('span', { class: 'sp' }));
    if (m.source === 'added here') {
      tb.appendChild(S.recOn ? h('button', { class: 'btn sm', type: 'button', onclick: stopRec }, h('span', { class: 'rec', text: 'Transcribing' }))
        : h('button', { class: 'btn sm', type: 'button', onclick: startRec, title: 'Live transcription with your browser’s speech recognition' }, icon('mic'), 'Transcribe'));
    }
    if (S.tab === 'notes') {
      if (m.enhanced) {
        var sw = h('button', { class: 'switch' + (S.enhancedView ? ' on' : ''), type: 'button', onclick: function () { S.enhancedView = !S.enhancedView; renderDoc(); } },
          h('span', { class: 'tr' }), S.enhancedView ? 'Enhanced' : 'My notes');
        tb.appendChild(sw);
      }
      tb.appendChild(h('button', { class: 'btn primary sm', type: 'button', onclick: enhance, id: 'btn-enh' }, icon('spark'), m.enhanced ? (m.stale ? 'Enhance again' : 'Re-enhance') : 'Enhance'));
    }
    inner.appendChild(tb);
    if (S.tab === 'transcript') inner.appendChild(transcriptView(m));
    else if (m.enhanced && S.enhancedView) inner.appendChild(enhancedView(m));
    else inner.appendChild(editor(m));
    doc.appendChild(inner);
    if (S.hl !== null) { var el = doc.querySelector('[data-n="' + S.hl + '"]'); if (el) el.scrollIntoView({ block: 'center' }); }
  }

  function editor(m) {
    var wrap = h('div');
    if (!m.enhanced && (m.transcript || []).length) {
      wrap.appendChild(h('div', { class: 'cta' }, icon('spark'), h('p', { text: 'Jot what matters to you, in your own shorthand. Enhance keeps every line you wrote and fills in the rest from the ' +
        m.transcript.length + '-line transcript: decisions, owners and dates, Jira drafts and RAID updates.' }),
        h('button', { class: 'btn primary', type: 'button', onclick: enhance }, icon('spark'), 'Enhance notes')));
    }
    var ta = h('textarea', { class: 'notes-edit', placeholder: 'Write rough notes here…\n\nHeadings end with a colon:\n- bullets underneath', 'aria-label': 'Your notes' });
    ta.value = m.notes || '';
    ta.addEventListener('input', function () {
      m.notes = ta.value; S.pendingNotes[m.id] = ta.value; clearTimeout(S.saveTimer);
      S.saveTimer = setTimeout(function () { flushNotes().then(refreshList).catch(function (e) { toast('Notes could not be saved: ' + e.message); }); }, 600);
    });
    wrap.appendChild(ta);
    return wrap;
  }

  function enhancedView(m) {
    var e = m.enhanced, box = h('div', { class: 'enh' });
    var by = { claude: 'Claude', saved: 'Claude (saved demo answer)', rules: 'the rule-based fallback' }[m.enhanced_by] || m.enhanced_by;
    box.appendChild(h('div', { class: 'legend' }, h('span', null, h('b', { text: 'Bright' }), ' = your notes'), h('span', null, h('i', { text: 'Soft' }), ' = filled in from the transcript'),
      h('span', { text: 'Enhanced by ' + by + (m.stale ? ' · your notes changed since' : '') })));
    (e.sections || []).forEach(function (s) {
      box.appendChild(h('h2', { text: s.heading }));
      var ul = h('ul');
      s.bullets.forEach(function (b) {
        ul.appendChild(h('li', { class: b.source === 'transcript' ? 'ai' : '' }, b.text, b.ref ? refBtn(b.ref) : null));
      });
      box.appendChild(ul);
    });
    if ((e.decisions || []).length) {
      var d = h('div', { class: 'block' }, h('h3', { text: 'Decisions' }));
      e.decisions.forEach(function (x) { d.appendChild(h('div', { class: 'dec' }, h('div', null, x.text, refBtn(x.ref)), h('div', { class: 'muted', style: 'font-size:12.5px;font-style:italic', text: '“' + x.quote + '”' }))); });
      box.appendChild(d);
    }
    var a = h('div', { class: 'block' }, h('h3', { text: 'Action items' }));
    (e.actions || []).forEach(function (x) {
      a.appendChild(h('div', { class: 'act' }, h('span', { class: 'box' }), h('div', { class: 'w' }, h('span', { class: 'owner', text: x.owner }), ' — ', x.what, refBtn(x.ref),
        h('div', { class: 'q', text: '“' + x.quote + '”' })), h('span', { class: 'due', text: x.due ? fmtDate(x.due) : 'no date' })));
    });
    if (!(e.actions || []).length) a.appendChild(h('div', { class: 'muted', text: 'No promises or tasks were found.' }));
    box.appendChild(a);
    return box;
  }
  function refBtn(ref) {
    if (!ref) return null;
    return h('button', { class: 'ref', type: 'button', text: ref, title: 'Show this line in the transcript', onclick: function () { S.tab = 'transcript'; S.hl = parseInt(ref.slice(1), 10); renderDoc(); } });
  }
  function transcriptView(m) {
    var box = h('div');
    if (!(m.transcript || []).length) box.appendChild(h('div', { class: 'empty', text: 'No transcript yet.' }));
    (m.transcript || []).forEach(function (l) {
      box.appendChild(h('div', { class: 'tline ' + (m.sides[l.speaker] || 'them') + (S.hl === l.n ? ' lit' : ''), 'data-n': l.n },
        h('span', { class: 'ts', text: 'L' + l.n + ' ' + mmss(l.t) }), h('div', null, h('div', { class: 'sp', text: l.speaker }), h('div', { text: l.text }))));
    });
    return box;
  }

  function flushNotes() {
    clearTimeout(S.saveTimer);
    var pending = S.pendingNotes; S.pendingNotes = {};
    S.savingNotes = S.savingNotes.catch(function () {}).then(function () {
      return Object.keys(pending).reduce(function (chain, id) {
        return chain.then(function () { return api('POST', 'meeting/' + id + '/notes', { notes: pending[id] }).catch(function (e) {
          if (!(id in S.pendingNotes)) S.pendingNotes[id] = pending[id];
          throw e;
        }); });
      }, Promise.resolve());
    });
    return S.savingNotes;
  }

  function enhance() {
    if (S.enhancing || !S.m) return;
    var mid = S.m.id; S.enhancing = true;
    var b = $('btn-enh'); if (b) { b.disabled = true; b.lastChild.textContent = 'Enhancing…'; }
    flushNotes().then(function () { return api('POST', 'meeting/' + mid + '/enhance', {}); }).then(function (m) {
      if (S.current !== mid) { refreshList(); return; }
      S.m = m; S.enhancedView = true; S.tab = 'notes'; renderDoc(); renderRail(); refreshList();
      toast('Enhanced: ' + m.enhanced.actions.length + ' actions, ' + m.enhanced.raid.length + ' RAID updates, ' + m.jira.length + ' Jira drafts');
    }).catch(function (e) { toast(e.message); if (S.current === mid) renderDoc(); }).finally(function () { S.enhancing = false; });
  }

  // ------------------------------------------------------------------ right rail
  function renderRail() {
    var rail = clear($('rail')), m = S.m;
    var e = m && m.enhanced;
    var tabs = h('div', { class: 'rtabs' });
    [['jira', 'ticket', 'Jira', e ? m.jira.length : 0], ['raid', 'shield', 'RAID', e ? e.raid.length : 0], ['email', 'mail', 'Follow-up', null]].forEach(function (t) {
      tabs.appendChild(h('button', { type: 'button', class: S.rail === t[0] ? 'on' : '', onclick: function () { S.rail = t[0]; renderRail(); } }, icon(t[1]), t[2],
        t[3] !== null ? h('span', { class: 'n', text: String(t[3]) }) : null));
    });
    rail.appendChild(tabs);
    var body = h('div', { class: 'rbody' });
    if (!e) {
      body.appendChild(h('div', { class: 'empty' }, h('div', { class: 'big', text: 'Nothing yet' }), 'Press Enhance: draft Jira tickets, RAID log updates and a follow-up email appear here.'));
    } else if (S.rail === 'jira') {
      body.appendChild(h('div', { class: 'rhead' }, h('p', { text: 'Drafts for our side’s action items, in project ' + (S.status.jira_project || '') + '. Untick any you don’t want, then export and import into Jira. Nothing is created for you.' }),
        h('button', { class: 'btn sm', type: 'button', onclick: function () { exp('jira.csv'); } }, icon('download'), 'Jira CSV'),
        h('button', { class: 'btn sm', type: 'button', onclick: function () { exp('jira.json'); } }, icon('download'), 'JSON')));
      if (!m.jira.length) body.appendChild(h('div', { class: 'muted', text: 'No actions for our side in this meeting.' }));
      m.jira.forEach(function (t) {
        body.appendChild(item(t.key, t.accepted, [h('span', { class: 'chip ' + (t.issue_type === 'Bug' ? 'bad' : 'info'), text: t.issue_type }), h('span', { class: 'key', text: t.project + ' · ' + t.key })],
          t.summary, (t.assignee ? 'Assignee: ' + t.assignee : 'Unassigned') + (t.due ? ' · due ' + fmtDate(t.due) : '') + ' · ' + t.labels.join(', ')));
      });
    } else if (S.rail === 'raid') {
      body.appendChild(h('div', { class: 'rhead' }, h('p', { text: 'Against your RAID log (' + S.status.raid_items + ' items). Accepted changes go into the updated log you export.' }),
        h('button', { class: 'btn sm', type: 'button', onclick: function () { exp('raid.csv'); } }, icon('download'), 'Updated RAID log (CSV)')));
      e.raid.forEach(function (r) {
        var tag = r.op === 'new' ? h('span', { class: 'chip good', text: 'New' }) : h('span', { class: 'chip warn', text: 'Update ' + r.id });
        var rating = r.rating ? h('span', { class: 'chip ' + (r.rating === 'High' ? 'bad' : ''), text: r.rating }) : null;
        body.appendChild(item(r.uid, r.accepted, [tag, h('span', { class: 'chip', text: r.type }), rating], r.title, (r.owner ? 'Owner: ' + r.owner : '') + (r.note ? ' · ' + r.note : ''), r.quote, r.ref));
      });
      if (!e.raid.length) body.appendChild(h('div', { class: 'muted', text: 'No risks, assumptions, issues or dependencies came up.' }));
    } else {
      var fu = e.follow_up || {};
      body.appendChild(h('div', { class: 'rhead' }, h('p', { text: 'A draft for you to send from your own email. Minutes never sends anything.' }),
        h('button', { class: 'btn sm', type: 'button', onclick: function () { copy(fu.body || '', 'Email'); } }, icon('copy'), 'Copy email'),
        h('button', { class: 'btn sm', type: 'button', onclick: function () { exp('notes.md'); } }, icon('download'), 'Notes (.md)')));
      body.appendChild(h('div', { class: 'email' }, h('div', { class: 'muted', style: 'font-size:13px', text: 'Subject: ' + (fu.subject || '') }), h('pre', { text: fu.body || '' })));
    }
    rail.appendChild(body);
  }
  function item(uid, accepted, chips, title, sub, quote, ref) {
    var cb = h('input', { type: 'checkbox', 'aria-label': 'Include' });
    cb.checked = accepted !== false;
    var el = h('div', { class: 'item' + (cb.checked ? '' : ' off') }, cb, h('div', { class: 'b' }, h('div', { class: 'r1' }, chips), h('div', { class: 'tt', text: title }),
      sub ? h('div', { class: 'sub', text: sub }) : null, quote ? h('div', { class: 'qt' }, '“' + quote + '”', ref ? refBtn(ref) : null) : null));
    cb.addEventListener('change', function () {
      el.classList.toggle('off', !cb.checked);
      api('POST', 'meeting/' + S.m.id + '/accept', { uid: uid, accepted: cb.checked }).then(function () { return api('GET', 'meeting/' + S.m.id); }).then(function (m) { S.m = m; });
    });
    return el;
  }
  function exp(kind) {
    api('GET', 'meeting/' + S.m.id + '/export/' + kind).then(function (f) { download(f.filename, f.type, f.content); }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ new meeting, calendar, live transcription
  function field(label, el) { return h('label', { class: 'field' }, label, el); }
  function newMeeting(pre) {
    pre = pre || {};
    var m = clear($('modal')); m.hidden = false;
    var title = h('input', { type: 'text', value: pre.title || '' }), date = h('input', { type: 'date', value: pre.date || (S.status || {}).today || '' });
    var att = h('input', { type: 'text', value: pre.attendees || '', placeholder: 'Names, separated by commas' }), acct = h('input', { type: 'text', placeholder: 'Client (optional)' });
    var tpl = h('select', null, [['client', 'Client meeting'], ['internal', 'Internal'], ['sprint', 'Sprint review'], ['steerco', 'Steering committee']].map(function (o) { return h('option', { value: o[0], text: o[1] }); }));
    var tr = h('textarea', { placeholder: 'Paste a transcript (Zoom, Teams, Meet .vtt/.srt/.txt), or choose a file. Leave empty to transcribe live.' });
    var file = h('input', { type: 'file', accept: '.vtt,.srt,.txt,.md,.docx' });
    var docx = null;
    file.addEventListener('change', function () {
      var f = file.files[0]; if (!f) return;
      docx = null;
      if (f.size > 1200000) { toast('Choose a transcript smaller than 1.2 MB.'); file.value = ''; return; }
      if (/\.docx$/i.test(f.name)) { f.arrayBuffer().then(function (buf) { var b = ''; new Uint8Array(buf).forEach(function (x) { b += String.fromCharCode(x); }); docx = btoa(b); tr.value = '(Word document: ' + f.name + ')'; }); }
      else f.text().then(function (t) { tr.value = t; });
      if (!title.value) title.value = f.name.replace(/\.[^.]+$/, '');
    });
    function save() {
      var body = { title: title.value, date: date.value, time: pre.time || '', attendees: att.value, account: acct.value, template: tpl.value };
      if (docx) body.docx_b64 = docx; else body.transcript = tr.value;
      api('POST', 'meeting', body).then(function (mt) { m.hidden = true; return refreshList().then(function () { open(mt.id); }); }).catch(function (e) { toast(e.message); });
    }
    m.appendChild(h('div', { class: 'modal', role: 'dialog', 'aria-label': 'New meeting' }, h('h2', { text: 'New meeting' }),
      field('Title', title), h('div', { class: 'grid2' }, field('Date', date), field('Type', tpl)), h('div', { class: 'grid2' }, field('Attendees', att), field('Client', acct)),
      field('Transcript', tr), file, h('div', { class: 'row' }, h('button', { class: 'btn ghost', type: 'button', text: 'Cancel', onclick: function () { m.hidden = true; } }),
        h('button', { class: 'btn primary', type: 'button', text: 'Create', onclick: save }))));
    title.focus();
  }
  function importCalendar() {
    var m = clear($('modal')); m.hidden = false;
    var ta = h('textarea', { placeholder: 'BEGIN:VCALENDAR…' }), file = h('input', { type: 'file', accept: '.ics' });
    file.addEventListener('change', function () { var f = file.files[0]; if (f) f.text().then(function (t) { ta.value = t; }); });
    m.appendChild(h('div', { class: 'modal' }, h('h2', { text: 'Import a calendar' }),
      h('p', { class: 'muted', text: 'Export your calendar as .ics (Google Calendar, Outlook, Apple Calendar). For a calendar that stays up to date, put its secret iCal address in settings.ini; Minutes only reads it.' }),
      file, field('Or paste it', ta), h('div', { class: 'row' }, h('button', { class: 'btn ghost', type: 'button', text: 'Cancel', onclick: function () { m.hidden = true; } }),
        h('button', { class: 'btn primary', type: 'button', text: 'Import', onclick: function () {
          api('POST', 'calendar', { ics: ta.value }).then(function (r) { m.hidden = true; toast(r.events + ' events imported'); return api('GET', 'status'); })
            .then(function (st) { if (st) { S.status = st; renderSide(); } }).catch(function (e) { toast(e.message); });
        } }))));
  }
  function startRec() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast('This browser has no speech recognition. Try Chrome or Edge, or paste a transcript.'); return; }
    if (!window.confirm('Have you told everyone about AI notes? Browser speech recognition may send audio to its provider. Minutes does not save audio.')) return;
    var mid = S.m.id;
    var rec = new SR(); rec.continuous = true; rec.interimResults = false; rec.lang = navigator.language || 'en-GB';
    var t0 = Date.now();
    rec.onresult = function (ev) {
      for (var i = ev.resultIndex; i < ev.results.length; i++) if (ev.results[i].isFinal) {
        var txt = ev.results[i][0].transcript.trim();
        if (txt) api('POST', 'meeting/' + mid + '/lines', { lines: [{ speaker: S.status.user_name || 'Me', text: txt, t: (Date.now() - t0) / 1000 }] })
          .then(function () { return api('GET', 'meeting/' + mid); }).then(function (m) { if (S.current !== mid) return; S.m = m; if (S.tab === 'transcript') renderDoc(); }).catch(function (e) { toast(e.message); });
      }
    };
    rec.onend = function () { if (S.recOn) try { rec.start(); } catch (e) { /* running */ } };
    rec.onerror = function (e) { S.recOn = false; renderDoc(); toast('Transcription stopped: ' + e.error + '. You can paste a transcript instead.'); };
    S.rec = rec; S.recOn = true;
    try { rec.start(); } catch (e) { S.recOn = false; toast('Could not start transcription: ' + e.message); }
    renderDoc();
    if (S.recOn) toast('Transcribing from your microphone.');
  }
  function stopRec() { S.recOn = false; try { S.rec.stop(); } catch (e) { /* ignore */ } renderDoc(); }

  // ------------------------------------------------------------------ ask
  function openAsk() {
    var m = clear($('modal')); m.hidden = false;
    var input = h('input', { class: 'askin', type: 'text', id: 'askin', placeholder: 'What did we decide about the product page refresh?' });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') runAsk(input.value); });
    m.appendChild(h('div', { class: 'modal', role: 'dialog', 'aria-label': 'Ask' }, input, h('div', { id: 'ask-out' })));
    m.onclick = function (e) { if (e.target === m) m.hidden = true; };
    input.focus();
  }
  function runAsk(q) {
    q = (q || '').trim(); if (!q) return;
    var inp = $('askin'); if (inp) inp.value = q;
    var out = clear($('ask-out')); out.appendChild(h('div', { class: 'answer muted', text: 'Searching your meetings…' }));
    api('POST', 'ask', { question: q }).then(function (r) {
      clear(out);
      var label = { claude: 'Claude', saved: 'Claude (saved demo answer)', search: 'Keyword search' }[r.mode] || r.mode;
      out.appendChild(h('div', { class: 'answer' }, h('div', { class: 'muted', style: 'font-size:12px;text-transform:uppercase;letter-spacing:.08em', text: label }), r.answer));
      var cites = h('div', { class: 'cites' });
      (r.citations || []).forEach(function (c) {
        var parts = c.split(':L'), mt = S.meetings.filter(function (x) { return x.id === parts[0]; })[0];
        cites.appendChild(h('button', { class: 'cite', type: 'button', onclick: function () {
          $('modal').hidden = true;
          if (S.recOn) stopRec();
          S.current = parts[0];
          flushNotes().then(function () { return api('GET', 'meeting/' + parts[0]); }).then(function (m) {
            if (S.current !== parts[0]) return;
            S.m = m; S.tab = 'transcript'; S.hl = parseInt(parts[1], 10); renderSide(); renderDoc(); renderRail();
          }).catch(function (e) { toast(e.message); });
        } }, h('b', { text: c }), mt ? mt.title + ' · ' + fmtDate(mt.date) : ''));
      });
      out.appendChild(cites);
    }).catch(function (e) { clear(out).appendChild(h('div', { class: 'answer', text: e.message })); });
  }

  boot();
}());
