/* Sentinel Live web UI. Vanilla JS, no dependencies, works offline against the local server.
 *
 * Safety rules:
 *  - Every string from the API is inserted as text (h() uses textContent); innerHTML is never used.
 *    Transcript lines are what other people said: treat them as hostile.
 *  - The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab,
 *    sent as X-Session-Token on every /api call, and removed from the visible URL.
 *  - Disclosed by design: a call cannot start until the user confirms everyone was told, and the
 *    "AI notes on" indicator is visible for the whole call, in the main window and the pop-out.
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'sentinel-live.session';
  var KIND_ICON = { ticket: 'ticket', promise: 'flag', risk: 'alert', alert: 'alert', decision: 'pin', invoice: 'coin', budget: 'coin',
    scope: 'scope', question: 'q', captured: 'check', note: 'doc' };
  var S = {
    token: '', status: null, view: 'lobby', overlay: false, selected: null, account: null, source: 'demo', disclosed: false,
    paste: '', call: null, lines: [], cards: [], sugg: null, captured: [], speed: 1, paused: false, vt: 0, timer: null,
    queue: [], qi: 0, typing: null, posting: false, clockStart: 0, rec: null, micOn: false, speaker: 'them', answer: null, lastLine: -1
  };

  // ------------------------------------------------------------------ helpers
  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) {
      for (var k in props) {
        if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
        var v = props[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = String(v);
        else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, String(v));
      }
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
  function icon(name, cls) {
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'ic' + (cls ? ' ' + cls : ''));
    svg.setAttribute('aria-hidden', 'true');
    var use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', '#i-' + name);
    svg.appendChild(use);
    return svg;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg) {
    var t = $('toast'); t.textContent = msg; t.classList.add('show');
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.remove('show'); }, 2600);
  }
  function copy(text, what) {
    function done() { toast((what || 'Text') + ' copied'); }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fallback); else fallback();
    function fallback() {
      var ta = h('textarea', { style: 'position:fixed;opacity:0' }); ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); done(); } catch (e) { toast('Copy failed'); } document.body.removeChild(ta);
    }
  }
  function initials(name) { return (name || '?').split(/\s+/).map(function (p) { return p[0]; }).join('').slice(0, 2).toUpperCase(); }
  function money(v) { return v === null || v === undefined ? '-' : '$' + Math.round(v).toLocaleString('en-US'); }
  function mmss(sec) { sec = Math.max(0, Math.floor(sec)); return String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0'); }
  function fmtDate(iso) {
    if (!iso) return '';
    var d = new Date(iso.slice(0, 10) + 'T12:00:00');
    return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
  }

  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/api/' + path, opts).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    var hash = new URLSearchParams(location.hash.slice(1));
    S.token = hash.get('t') || sessionStorage.getItem(TOKEN_KEY) || '';
    S.overlay = hash.get('view') === 'overlay';
    if (S.token) sessionStorage.setItem(TOKEN_KEY, S.token);
    if (hash.get('t')) history.replaceState(null, '', location.pathname + (S.overlay ? '#view=overlay' : ''));
    if (!S.token) {
      clear($('main')).appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'big', text: 'Open the link printed in the terminal' }),
        'It contains this session’s private key.'));
      return;
    }
    if (S.overlay) { document.body.classList.add('overlay'); startOverlay(); return; }
    api('GET', 'status').then(function (st) {
      S.status = st;
      if (!st.has_script) S.source = 'paste';
      var first = st.upcoming[0];
      selectAccount(first ? first.account : (st.accounts[0] || {}).id);
      if (hash.get('speed')) S.speed = Math.max(0.5, Math.min(50, parseFloat(hash.get('speed')) || 1));
      if (hash.get('stop')) S.stopAt = parseInt(hash.get('stop'), 10);
      if (hash.get('play') === '1' && st.has_script) { S.disclosed = true; startCall(); }
    }).catch(function (e) { toast(e.message); });
    document.addEventListener('keydown', onKey);
  }

  function selectAccount(id) {
    S.selected = id;
    if (!id) { render(); return; }
    api('GET', 'account/' + encodeURIComponent(id)).then(function (a) { S.account = a; render(); }).catch(function (e) { toast(e.message); });
  }

  function render() {
    document.body.classList.toggle('idle', S.view !== 'live');
    renderTop();
    if (S.view === 'lobby') renderLobby();
    else if (S.view === 'live') renderLive();
    else renderWrap();
  }

  // ------------------------------------------------------------------ top bar
  function notesPill(on) {
    return h('span', { class: 'notes-on' + (on ? '' : ' off'), title: on ? 'Everyone on the call was told AI notes are on' : 'Not listening' },
      h('span', { class: 'dot' }), on ? 'AI notes on' : 'AI notes off');
  }
  function aiChip() {
    var ai = (S.status || {}).ai;
    var map = { live: ['ai-live', 'Claude live'], saved: ['ai-saved', 'Claude: saved demo answers'], off: ['', 'Claude off: rule-based'] };
    var m = map[ai] || map.off;
    return h('span', { class: 'chip ' + m[0] }, m[1]);
  }
  function renderTop() {
    var mid = clear($('top-mid')), right = clear($('top-right'));
    if (S.view === 'live' && S.call) {
      mid.appendChild(notesPill(true));
      mid.appendChild(h('div', { style: 'min-width:0' }, h('div', { class: 'call-title', text: S.call.title }),
        h('div', { class: 'call-sub', text: S.call.account_name + ' · ' + S.call.attendees.join(', ') })));
      mid.appendChild(h('span', { class: 'timer', id: 'timer', text: '00:00' }));
      if (S.source !== 'mic') {
        var seg = h('div', { class: 'seg', title: 'Replay speed' });
        [1, 2, 4].forEach(function (sp) {
          seg.appendChild(h('button', { class: S.speed === sp ? 'on' : '', type: 'button', text: sp + '×', onclick: function () { S.speed = sp; renderTop(); } }));
        });
        right.appendChild(seg);
        right.appendChild(h('button', { class: 'btn sm', type: 'button', onclick: togglePause, title: 'Pause (space)' },
          icon(S.paused ? 'play' : 'pause'), S.paused ? 'Resume' : 'Pause'));
      }
      right.appendChild(h('button', { class: 'btn sm', type: 'button', onclick: popOut, title: 'Open the compact overlay window' }, icon('pop'), 'Pop out'));
      right.appendChild(h('button', { class: 'btn sm danger', type: 'button', onclick: endCall }, icon('stop', 'fill'), 'End call'));
    } else {
      mid.appendChild(notesPill(false));
      mid.appendChild(h('span', { class: 'call-sub', text: ((S.status || {}).company || '') + ((S.status || {}).demo ? ' · demo data' : '') }));
      right.appendChild(aiChip());
      right.appendChild(h('button', { class: 'btn sm ghost', type: 'button', onclick: openImport }, icon('upload'), 'Import'));
      if (S.view === 'wrap') right.appendChild(h('button', { class: 'btn sm', type: 'button', onclick: function () { S.view = 'lobby'; render(); } }, 'New call'));
    }
  }

  // ------------------------------------------------------------------ lobby
  function renderLobby() {
    var st = S.status || { upcoming: [], accounts: [], sessions: [] };
    var main = clear($('main'));
    var grid = h('div', { class: 'lobby' });

    var left = h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', { text: 'Today’s calls' })));
    var list = h('div', { class: 'scroll pad' });
    st.upcoming.forEach(function (c) {
      var acc = st.accounts.filter(function (a) { return a.id === c.account; })[0] || { metrics: {} };
      var m = acc.metrics || {};
      var chips = [];
      if (m.renewal_days !== null && m.renewal_days !== undefined && m.renewal_days <= 45) chips.push(h('span', { class: 'chip warn', text: 'Renewal in ' + m.renewal_days + 'd' }));
      if (m.missed_promises) chips.push(h('span', { class: 'chip bad', text: m.missed_promises + ' missed promise' + (m.missed_promises > 1 ? 's' : '') }));
      if (m.blocked_tickets) chips.push(h('span', { class: 'chip bad', text: m.blocked_tickets + ' blocked' }));
      if (m.open_risks) chips.push(h('span', { class: 'chip', text: m.open_risks + ' risk' + (m.open_risks > 1 ? 's' : '') }));
      list.appendChild(h('button', { class: 'call-row' + (S.selected === c.account ? ' on' : ''), type: 'button', onclick: function () { selectAccount(c.account); } },
        h('div', { class: 't', text: (c.when || '').slice(11, 16) + '  ' + fmtDate(c.when) }), h('div', { class: 'n', text: c.title }),
        h('div', { class: 'muted', style: 'font-size:13px;margin-bottom:8px', text: (c.attendees || []).join(', ') }), h('div', { class: 'chips' }, chips)));
    });
    if (!st.upcoming.length) list.appendChild(h('p', { class: 'muted', text: 'No calls listed. Add "calls" to an account pack, or pick an account below.' }));
    list.appendChild(h('div', { class: 'sect-title', text: 'All accounts' }));
    st.accounts.forEach(function (a) {
      list.appendChild(h('button', { class: 'call-row' + (S.selected === a.id ? ' on' : ''), type: 'button', onclick: function () { selectAccount(a.id); } },
        h('div', { class: 'n', text: a.name }), h('div', { class: 'muted', style: 'font-size:13px', text: a.items + ' records · lead ' + (a.lead || '-') })));
    });
    if (st.sessions.length) {
      list.appendChild(h('div', { class: 'sect-title', text: 'Calls this session' }));
      st.sessions.forEach(function (s) { list.appendChild(h('div', { class: 'past' }, icon('doc'), s.title + ' · ' + s.lines + ' lines')); });
    }
    left.appendChild(list);

    var center = h('section', { class: 'panel scroll' });
    var a = S.account;
    if (a) {
      var m = a.metrics;
      center.appendChild(h('div', { class: 'acct-head' }, h('div', { class: 'sect-title', style: 'margin-top:0', text: 'Call prep · what Sentinel Live will have ready' }),
        h('h1', { text: a.name }), h('p', { text: a.summary })));
      var people = h('div', { class: 'people' });
      a.people.forEach(function (p) {
        people.appendChild(h('span', { class: 'person' }, h('span', { class: 'avatar' + (p.side === 'client' ? ' them' : ''), text: initials(p.name) }),
          h('span', null, p.name, ' ', h('span', { class: 'role', text: p.role || '' }))));
      });
      center.appendChild(people);
      var stats = h('div', { class: 'stats' });
      if (m.hours_budget) stats.appendChild(stat('Hours left', (m.hours_left || 0).toLocaleString('en-US'), 'of ' + m.hours_budget.toLocaleString('en-US') + ' · ' + m.burn_pct + '% used', m.burn_pct, m.burn_pct >= 85));
      if (m.contract_value) stats.appendChild(stat('Billed', money(m.billed_to_date), 'of ' + money(m.contract_value), m.billed_pct, false));
      if (m.renewal_date) stats.appendChild(stat('Renewal', m.renewal_days + ' days', fmtDate(m.renewal_date) + ' · ' + money(m.renewal_value)));
      stats.appendChild(stat('Open records', String(m.open_tickets + m.open_promises + m.open_risks),
        m.blocked_tickets + ' blocked · ' + m.missed_promises + ' missed promise(s)'));
      center.appendChild(stats);
      var groups = h('div', { class: 'rec-groups' });
      [['ticket', 'Open tickets', 'ticket'], ['promise', 'Promises', 'flag'], ['risk', 'Risks', 'alert'], ['decision', 'Past decisions', 'pin'], ['invoice', 'Invoices', 'coin'], ['note', 'Notes', 'doc']].forEach(function (g) {
        var items = a.items.filter(function (i) { return i.kind === g[0] && ['done', 'closed'].indexOf(i.status.toLowerCase()) < 0; });
        if (!items.length) return;
        var box = h('div', { class: 'rec-group' }, h('h3', null, icon(g[2]), g[1] + ' (' + items.length + ')'));
        items.forEach(function (i) {
          var cls = /block|missed/i.test(i.status) ? 'chip bad' : /high/i.test(i.status) ? 'chip warn' : 'chip';
          box.appendChild(h('div', { class: 'rec' }, h('span', { class: 'id', text: i.id }), h('span', { class: 'tt', text: i.title }),
            i.status ? h('span', { class: cls, text: i.status }) : null));
        });
        groups.appendChild(box);
      });
      center.appendChild(groups);
    } else {
      center.appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'big', text: 'No account packs yet' }),
        'Import one (top right) or put JSON files in my_data/accounts/. The template is in templates/account_template.json.'));
    }

    var right = h('section', { class: 'panel scroll' });
    var start = h('div', { class: 'start' }, h('h2', { text: 'Start the call' }));
    var line = (st.disclosure || '');
    start.appendChild(h('div', { class: 'disclose' }, h('div', { class: 'lbl' }, h('span', { class: 'dot', style: 'width:8px;height:8px;border-radius:50%;background:var(--live)' }), 'Tell everyone first'),
      h('blockquote', { text: line }),
      h('div', { class: 'controls' }, h('button', { class: 'btn sm', type: 'button', onclick: function () { copy(line, 'Disclosure line'); } }, icon('copy'), 'Copy for chat'),
        h('span', { class: 'hint', text: 'Say it at the start, or paste it in the meeting chat.' }))));
    var cb = h('input', { type: 'checkbox', id: 'disclosed' });
    cb.checked = S.disclosed;
    cb.addEventListener('change', function () { S.disclosed = cb.checked; $('btn-start').disabled = !canStart(); });
    start.appendChild(h('label', { class: 'check', for: 'disclosed' }, cb, h('span', null, 'I’ve told everyone on the call that AI notes are on. ',
      h('span', { class: 'muted', text: 'The indicator stays on your screen. Other participants only see it if you share that screen; tell them aloud or in chat.' }))));
    start.appendChild(h('div', { class: 'sect-title', style: 'margin:4px 0 0', text: 'Listen to' }));
    var pick = h('div', { class: 'source-pick' });
    var srcs = [['demo', 'play', 'Demo call', !st.has_script], ['mic', 'mic', 'Microphone', !speechSupported()], ['paste', 'paste', 'Transcript', false]];
    srcs.forEach(function (s) {
      pick.appendChild(h('button', { type: 'button', class: S.source === s[0] ? 'on' : '', disabled: s[3], title: s[3] && s[0] === 'mic' ? 'Your browser has no speech recognition (try Chrome or Edge)' : null,
        onclick: function () { S.source = s[0]; renderLobby(); } }, icon(s[1]), s[2]));
    });
    start.appendChild(pick);
    if (S.source === 'demo') start.appendChild(h('p', { class: 'hint', text: 'Replays a scripted Kestrel Logistics COO review in real time. Cards pop up as the client speaks.' }));
    if (S.source === 'mic') start.appendChild(h('p', { class: 'hint', text: 'Microphone only; it does not capture meeting audio directly. Use speakers if you need the other person heard. Your browser may send audio to its speech service. Sentinel Live saves text, not audio. Tap Me / Them (M / T) to label the speaker.' }));
    if (S.source === 'paste') {
      var ta = h('textarea', { class: 'paste', placeholder: 'One turn per line:\nAditya: Thanks for joining...\nRaj Patel: Where is the retry queue?' });
      ta.value = S.paste;
      ta.addEventListener('input', function () { S.paste = ta.value; $('btn-start').disabled = !canStart(); });
      start.appendChild(ta);
      start.appendChild(h('p', { class: 'hint', text: 'It streams at speaking pace, so you can watch the cards appear. Pick the account first.' }));
    }
    start.appendChild(h('button', { class: 'btn primary', id: 'btn-start', type: 'button', disabled: !canStart(), onclick: startCall },
      icon('play', 'fill'), S.account ? 'Start call with ' + S.account.name : 'Start call'));
    if (st.warnings && st.warnings.length) start.appendChild(h('div', { class: 'hint' }, st.warnings.map(function (w) { return h('div', { text: 'Note: ' + w }); })));
    right.appendChild(start);

    grid.appendChild(left); grid.appendChild(center); grid.appendChild(right);
    main.appendChild(grid);
  }
  function stat(k, v, s, pct, hot) {
    return h('div', { class: 'stat' }, h('div', { class: 'k', text: k }), h('div', { class: 'v num', text: v }), h('div', { class: 's', text: s }),
      pct !== undefined && pct !== null ? h('div', { class: 'bar' + (hot ? ' hot' : '') }, h('i', { style: 'width:' + Math.min(100, pct) + '%' })) : null);
  }
  function speechSupported() { return !!(window.SpeechRecognition || window.webkitSpeechRecognition); }
  function canStart() {
    if (!S.disclosed || !S.selected) return false;
    if (S.source === 'paste') return parsePaste(S.paste).length > 0;
    return true;
  }
  function parsePaste(text) {
    var out = [], t = 1;
    (text || '').split(/\n/).forEach(function (raw) {
      var m = raw.match(/^\s*([^:]{1,60}):\s*(.+)$/);
      if (!m) return;
      out.push({ speaker: m[1].trim(), text: m[2].trim(), t: t });
      t += 1.4 + m[2].split(/\s+/).length / 2.9;
    });
    return out;
  }

  // ------------------------------------------------------------------ call lifecycle
  function startCall() {
    var acc = S.source === 'demo' ? null : S.selected;
    var getScript = S.source === 'demo' ? api('GET', 'script') : Promise.resolve(null);
    getScript.then(function (script) {
      var accountId = script ? script.account : acc;
      return api('POST', 'call', { account: accountId, disclosed: S.disclosed === true, attendees: script ? script.attendees : undefined,
        title: script ? script.title : undefined }).then(function (call) {
        S.call = call; S.lines = []; S.cards = []; S.sugg = null; S.captured = []; S.answer = null; S.vt = 0; S.qi = 0; S.typing = null; S.paused = false;
        S.queue = script ? script.lines : (S.source === 'paste' ? parsePaste(S.paste) : []);
        S.autoEnded = false; S.ending = false; S.pending = Promise.resolve(); S.clockStart = Date.now();
        S.view = 'live';
        return api('GET', 'account/' + encodeURIComponent(call.account)).then(function (a) { S.account = a; render(); startClock(); });
      });
    }).catch(function (e) { toast(e.message); });
  }
  function startClock() {
    clearInterval(S.timer);
    S.timer = setInterval(tick, 100);
    if (S.source === 'mic') startMic();
  }
  function tick() {
    var el = $('timer');
    if (S.source === 'mic') { if (el) el.textContent = mmss((Date.now() - S.clockStart) / 1000); return; }
    if (el) el.textContent = mmss(S.vt);
    if (S.paused || S.posting) return;
    S.vt += 0.1 * S.speed;
    var bar = $('replay-bar');
    if (bar && S.queue.length) bar.style.width = Math.min(100, 100 * S.qi / S.queue.length) + '%';
    if (S.typing) {
      var ln = S.typing, words = ln.text.split(' ');
      var shown = Math.min(words.length, Math.ceil((S.vt - ln.t) / ln.dur * words.length));
      ln.el.textContent = words.slice(0, Math.max(1, shown)).join(' ');
      if (shown >= words.length) { var done = S.typing; S.typing = null; ln.row.classList.remove('typing'); postLine(done.speaker, done.text, done.t); }
      return;
    }
    if (S.qi < S.queue.length && S.queue[S.qi].t <= S.vt) {
      var q = S.queue[S.qi], next = S.queue[S.qi + 1];
      var dur = Math.max(0.8, ((next ? next.t : q.t + 4) - q.t) * 0.72);
      var row = transcriptRow({ speaker: q.speaker, text: '', side: guessSide(q.speaker), t: q.t }, true);
      S.typing = { speaker: q.speaker, text: q.text, t: q.t, dur: dur, el: row.querySelector('.txt'), row: row };
      S.qi++;
    } else if (S.qi >= S.queue.length && S.queue.length && !S.typing && !S.autoEnded) {
      S.autoEnded = true;
      setTimeout(function () { if (S.view === 'live') toast('The scripted call has finished. Press End call for the wrap-up.'); }, 600);
    }
  }
  function guessSide(name) {
    var p = ((S.account || {}).people || []).filter(function (x) { return x.name === name; })[0];
    return p ? (p.side === 'team' ? 'us' : 'them') : (/^(me|you)$/i.test(name) ? 'us' : 'them');
  }
  function postLine(speaker, text, t) {
    S.posting = true;
    var callId = S.call.id;
    S.pending = (S.pending || Promise.resolve()).then(function () {
      return api('POST', 'call/' + callId + '/line', { speaker: speaker, text: text, t: t });
    }).then(function (r) {
      S.posting = false;
      var pending = document.querySelector('.tl.pending');
      if (pending) pending.parentNode.removeChild(pending);
      S.lines.push(r.line);
      finalizeRow(r.line);
      r.cards.slice().reverse().forEach(function (c) { S.cards.push(c); addCard(c); });
      r.cards.forEach(function (c) { if (c.kind === 'captured') addCaptured(c); });
      if (r.suggestion) setSay(r.suggestion);
      if (S.stopAt !== undefined && S.stopAt >= 0 && r.line.n >= S.stopAt) { S.paused = true; renderTop(); }
      if (S.stopAt !== undefined && S.stopAt < 0 && S.qi >= S.queue.length) endCall();
    }).catch(function (e) { S.posting = false; toast(e.message); });
    return S.pending;
  }
  function togglePause() { S.paused = !S.paused; renderTop(); }
  function onKey(e) {
    if (S.view !== 'live' || /INPUT|TEXTAREA/.test((e.target || {}).tagName)) return;
    if (e.key === ' ' && S.source !== 'mic') { e.preventDefault(); togglePause(); }
    if (S.source === 'mic' && (e.key === 'm' || e.key === 't')) { S.speaker = e.key === 'm' ? 'me' : 'them'; renderSpeaker(); }
  }
  function endCall() {
    if (S.ending) return;
    S.ending = true; clearInterval(S.timer); stopMic();
    var go = S.typing ? postLine(S.typing.speaker, S.typing.text, S.typing.t) : (S.pending || Promise.resolve());
    S.typing = null;
    toast('Writing the wrap-up…');
    go.then(function () { return api('POST', 'call/' + S.call.id + '/end', {}); }).then(function (st) {
      S.call = st; S.view = 'wrap';
      return api('GET', 'status').then(function (s) { S.status = s; render(); });
    }).catch(function (e) { toast(e.message); });
  }
  function popOut() {
    var w = window.open('/#t=' + encodeURIComponent(S.token) + '&view=overlay', 'sentinel-live-overlay', 'width=430,height=760');
    if (!w) toast('Your browser blocked the pop-out window. Allow pop-ups for this page.');
  }

  // ------------------------------------------------------------------ microphone (Web Speech API)
  function startMic() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast('Speech recognition is not available in this browser. Use Transcript instead.'); return; }
    var rec = new SR();
    rec.continuous = true; rec.interimResults = true; rec.lang = navigator.language || 'en-GB';
    rec.onresult = function (ev) {
      if (S.ending) return;
      var interim = '';
      for (var i = ev.resultIndex; i < ev.results.length; i++) {
        var r = ev.results[i];
        if (r.isFinal) { var txt = r[0].transcript.trim(); if (txt) postLine(S.speaker === 'me' ? ((S.status || {}).user_name || 'Me') : 'Them', txt); }
        else interim += r[0].transcript;
      }
      var el = $('interim'); if (el) el.textContent = interim;
    };
    rec.onend = function () { if (S.micOn) { try { rec.start(); } catch (e) { /* already running */ } } };
    rec.onerror = function (e) { if (e.error === 'not-allowed') { S.micOn = false; toast('Microphone permission was refused.'); } };
    S.rec = rec; S.micOn = true;
    try { rec.start(); } catch (e) { toast('Could not start the microphone.'); }
  }
  function stopMic() { S.micOn = false; if (S.rec) { try { S.rec.stop(); } catch (e) { /* ignore */ } } }
  function renderSpeaker() {
    var box = $('speaker'); if (!box) return;
    clear(box);
    [['me', 'Me (M)'], ['them', 'Them (T)']].forEach(function (s) {
      box.appendChild(h('button', { type: 'button', class: (S.speaker === s[0] ? 'on ' : '') + s[0], text: s[1], onclick: function () { S.speaker = s[0]; renderSpeaker(); } }));
    });
  }

  // ------------------------------------------------------------------ live view
  function renderLive() {
    var main = clear($('main'));
    var grid = h('div', { class: 'live' });
    var left = h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', { text: 'Live transcript' }), h('span', { class: 'sp' }),
      S.source === 'mic' ? h('div', { class: 'seg speaker-toggle', id: 'speaker' }) : h('span', { class: 'chip', text: S.source === 'demo' ? 'Scripted replay' : 'Pasted transcript' })),
    h('div', { class: 'progress' }, h('i', { id: 'replay-bar' })),
    h('div', { class: 'scroll transcript', id: 'transcript' }, S.source === 'mic' ? h('div', { class: 'interim', id: 'interim' }) : null));
    var center = h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', { text: 'Right now' }), h('span', { class: 'sp' }),
      h('span', { class: 'muted', style: 'font-size:12.5px', text: 'Cards appear as the client speaks' })),
    h('div', { class: 'scroll', id: 'center-scroll' }, h('div', { style: 'padding:0 16px' }, sayBox()), h('div', { class: 'cards', id: 'cards' },
      h('div', { class: 'empty-state', id: 'cards-empty' }, h('div', { class: 'big', text: 'Listening…' }), 'Tickets, promises, risks, budget and past decisions pop up here when they come up.'))));
    var right = h('section', { class: 'panel scroll' });
    right.appendChild(h('div', { class: 'panel-h' }, h('h2', { text: S.account ? S.account.name : 'Account' })));
    right.appendChild(sideStats());
    right.appendChild(h('div', { class: 'panel-h' }, h('h2', { text: 'Captured on this call' })));
    right.appendChild(h('div', { class: 'side-block' }, h('div', { class: 'captured', id: 'captured' }, h('p', { class: 'muted', id: 'cap-empty', style: 'margin:0;font-size:13.5px', text: 'Promises and decisions land here as they are said.' }))));
    right.appendChild(h('div', { class: 'panel-h' }, h('h2', { text: 'Ask about this account' })));
    right.appendChild(askBox());
    grid.appendChild(left); grid.appendChild(center); grid.appendChild(right);
    main.appendChild(grid);
    renderSpeaker();
  }
  function sideStats() {
    var m = (S.account || {}).metrics || {};
    var box = h('div', { class: 'side-block' });
    var g = h('div', { class: 'mini-stats' });
    if (m.hours_budget) g.appendChild(mini('Hours left', (m.hours_left || 0).toLocaleString('en-US'), m.burn_pct >= 85 ? 'warn' : ''));
    if (m.renewal_date) g.appendChild(mini('Renewal', m.renewal_days + ' days', m.renewal_days <= 30 ? 'warn' : ''));
    g.appendChild(mini('Blocked tickets', String(m.blocked_tickets || 0), m.blocked_tickets ? 'bad' : ''));
    g.appendChild(mini('Missed promises', String(m.missed_promises || 0), m.missed_promises ? 'bad' : ''));
    box.appendChild(g);
    var ppl = h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px;margin-top:10px' });
    ((S.account || {}).people || []).filter(function (p) { return p.side === 'client'; }).forEach(function (p) {
      ppl.appendChild(h('span', { class: 'person', title: p.notes || '' }, h('span', { class: 'avatar them', text: initials(p.name) }), h('span', null, p.name, ' ', h('span', { class: 'role', text: p.role || '' }))));
    });
    box.appendChild(ppl);
    return box;
  }
  function mini(k, v, cls) { return h('div', { class: 'mini' }, h('div', { class: 'k', text: k }), h('div', { class: 'v num ' + (cls || ''), text: v })); }
  function sayBox() {
    return h('div', { class: 'say empty', id: 'say' }, h('div', { class: 'lbl' }, icon('hand'), 'Say this', h('span', { class: 'sp' })),
      h('div', { class: 'line', id: 'say-line', text: 'Suggestions appear when the client speaks.' }), h('div', { class: 'why', id: 'say-why' }));
  }
  function setSay(s) {
    S.sugg = s;
    var box = $('say'); if (!box) { if (S.overlay) renderOverlayBody(); return; }
    box.classList.remove('empty', 'flash'); void box.offsetWidth; box.classList.add('flash');
    $('say-line').textContent = s.text;
    var by = { claude: 'Claude', saved: 'Claude (saved demo answer)', rules: 'from the record' }[s.by] || s.by;
    clear($('say-why')).appendChild(document.createTextNode((s.why ? s.why + ' · ' : '') + by));
    var lbl = box.querySelector('.lbl');
    var old = lbl.querySelector('button'); if (old) lbl.removeChild(old);
    lbl.appendChild(h('button', { class: 'btn sm ghost', type: 'button', onclick: function () { copy(s.text, 'Line'); } }, icon('copy'), 'Copy'));
  }
  function transcriptRow(line, typing) {
    var t = $('transcript'); if (!t) return h('div');
    var row = h('div', { class: 'tl ' + (line.side === 'us' ? 'us' : 'them') + (typing ? ' typing pending' : '') },
      h('span', { class: 'avatar' + (line.side === 'us' ? '' : ' them'), text: initials(line.speaker) }),
      h('div', null, h('div', { class: 'who' }, line.speaker, h('span', { class: 'ts', text: mmss(line.t || 0) })), h('div', { class: 'txt', text: line.text })));
    var interim = $('interim');
    if (interim) t.insertBefore(row, interim); else t.appendChild(row);
    t.scrollTop = t.scrollHeight;
    return row;
  }
  function finalizeRow(line) {
    var row = transcriptRow(line, false);
    row.dataset.line = line.n;
    if (line.disclosure) row.lastChild.appendChild(h('div', { class: 'tag' }, 'AI notes disclosed aloud'));
    if (line.flag) row.lastChild.appendChild(h('div', { class: 'tag flag', text: line.flag }));
    if (line.side === 'them') row.classList.add('hot');
    setTimeout(function () { row.classList.remove('hot'); }, 2500);
  }
  function cardEl(c) {
    var el = h('article', { class: 'card ' + (c.tone || 'info'), 'data-ref': c.ref || '', 'data-line': String(c.line) },
      h('div', { class: 'row1' }, h('span', { class: 'kind' }, c.kind_label), h('span', { class: 'ttl', text: c.title }), h('span', { class: 'ln', text: 'L' + c.line })));
    if (c.fields && c.fields.length) el.appendChild(h('div', { class: 'fields' }, c.fields.map(function (f) { return h('span', null, h('b', { text: f[0] }), f[1]); })));
    if (c.detail && c.kind !== 'scope') el.appendChild(h('div', { class: 'det', text: c.detail }));
    if (c.quote) el.appendChild(h('div', { class: 'qt', text: '“' + c.quote + '”' }));
    if (c.source) el.appendChild(h('div', { class: 'src', text: c.source }));
    if (c.kind === 'scope' && c.detail) el.appendChild(h('div', { class: 'det', text: c.detail }));
    return el;
  }
  function addCard(c) {
    var box = $('cards'); if (!box) return;
    var empty = $('cards-empty'); if (empty) empty.parentNode.removeChild(empty);
    Array.prototype.forEach.call(box.children, function (x) { if (x.dataset.line !== String(c.line)) x.classList.add('old'); });
    box.insertBefore(cardEl(c), box.firstChild);
    var sc = $('center-scroll'); if (sc) sc.scrollTop = 0;
  }
  function addCaptured(c) {
    var box = $('captured'); if (!box) return;
    var e = $('cap-empty'); if (e) e.parentNode.removeChild(e);
    var due = (c.fields || []).filter(function (f) { return f[0] === 'Due' || f[0] === 'When'; })[0];
    box.appendChild(h('div', { class: 'cap' }, icon('check'), h('div', null, h('div', null, h('b', { text: c.title.replace('Promise captured: ', '') + ' ' }),
      due ? h('span', { class: 'due', text: '· ' + due[1] }) : null), h('div', { class: 'muted', text: c.quote }))));
  }
  function askBox() {
    var input = h('input', { type: 'text', placeholder: 'e.g. What is blocking the switch?', 'aria-label': 'Ask a question' });
    var out = h('div', { id: 'answer' });
    function go() {
      var q = input.value.trim(); if (!q) return;
      clear(out).appendChild(h('div', { class: 'answer muted', text: 'Looking it up…' }));
      api('POST', 'ask', { question: q, call: S.call ? S.call.id : '', account: S.selected }).then(function (r) {
        var cites = h('div');
        (r.citations || []).forEach(function (c) {
          cites.appendChild(h('button', { class: 'cite', type: 'button', text: c, onclick: function () { highlight(c); } }));
        });
        var label = { claude: 'Claude', saved: 'Claude (saved demo answer)', search: 'Keyword search' }[r.mode] || r.mode;
        clear(out).appendChild(h('div', { class: 'answer' }, h('div', { class: 'mode', text: label }), h('div', { text: r.answer }), cites));
      }).catch(function (e) { clear(out).appendChild(h('div', { class: 'answer', text: e.message })); });
    }
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') go(); });
    return h('div', { class: 'side-block' }, h('div', { class: 'ask' }, input, h('button', { class: 'btn sm primary', type: 'button', onclick: go, 'aria-label': 'Ask' }, icon('send'))), out);
  }
  function highlight(ref) {
    var m = /^L(\d+)$/.exec(ref);
    var el = m ? document.querySelector('.tl[data-line="' + m[1] + '"]') : document.querySelector('.card[data-ref="' + ref.replace(/"/g, '') + '"]');
    if (!el) { toast(ref + ' is in the account pack; it has not come up on this call yet.'); return; }
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    el.classList.add('lit'); setTimeout(function () { el.classList.remove('lit'); }, 1800);
  }

  // ------------------------------------------------------------------ wrap-up
  function renderWrap() {
    var c = S.call, w = c.wrap || {};
    var main = clear($('main'));
    var wrap = h('div', { class: 'wrap-view' });
    var grid = h('div', { class: 'wrap-grid' });
    var lines = c.lines || [];
    var usW = 0, themW = 0;
    lines.forEach(function (l) { var n = l.text.split(/\s+/).length; if (l.side === 'us') usW += n; else themW += n; });
    var dur = lines.length ? lines[lines.length - 1].t - lines[0].t : 0;
    grid.appendChild(h('div', { class: 'wrap-hero' }, h('div', null, h('div', { class: 'sect-title', style: 'margin:0 0 4px', text: 'Wrap-up · ' + c.account_name + ' · ' + fmtDate(c.date) }),
      h('h1', { text: c.title }), h('div', { class: 'by', text: 'Written by ' + ({ claude: 'Claude', saved: 'Claude (saved demo answer)', rules: 'the rule-based fallback' }[c.wrap_by] || c.wrap_by) +
        '. AI notes were disclosed to everyone. Nothing has been sent.' })), h('span', { class: 'sp' }),
    h('div', { class: 'kpis' }, kpi(mmss(dur), 'duration'), kpi(String(lines.length), 'lines'), kpi(String((c.cards || []).length), 'cards shown'),
      kpi((usW + themW ? Math.round(100 * usW / (usW + themW)) : 0) + '%', 'our talk share'), kpi(String((w.actions || []).length), 'actions')),
    h('button', { class: 'btn', type: 'button', onclick: function () { copy(markdown(c), 'Notes'); } }, icon('copy'), 'Copy notes')));

    var colA = h('div', null), colB = h('div', null);
    colA.appendChild(h('section', { class: 'panel wsec', style: 'margin-bottom:18px' }, h('h2', { text: 'Summary' }), h('p', { class: 'sum', text: w.summary || '' })));
    var tbl = h('table', { class: 'acts' }, h('thead', null, h('tr', null, h('th', { text: 'Owner' }), h('th', { text: 'Action' }), h('th', { text: 'Due' }))));
    var tb = h('tbody');
    (w.actions || []).forEach(function (a) {
      tb.appendChild(h('tr', null, h('td', null, h('div', { text: a.owner }), h('span', { class: 'side-tag ' + a.side, text: a.side === 'us' ? 'us' : 'client' })),
        h('td', null, h('div', { text: a.what }), h('div', { class: 'q', text: '“' + a.quote + '”' })), h('td', { class: 'num', style: 'white-space:nowrap', text: a.due ? fmtDate(a.due) : '—' })));
    });
    tbl.appendChild(tb);
    colA.appendChild(h('section', { class: 'panel wsec', style: 'margin-bottom:18px' }, h('h2', { text: 'Action items' }), (w.actions || []).length ? tbl : h('p', { class: 'muted', text: 'No promises were captured.' })));
    colA.appendChild(listSec('Decisions', w.decisions, function (d) { return [h('div', { text: d.text }), h('div', { class: 'q', text: '“' + d.quote + '”' })]; }));
    colA.appendChild(listSec('Risks raised', w.risks, function (r) { return [h('div', null, r.text, r.ref ? h('span', { class: 'chip', style: 'margin-left:8px', text: r.ref }) : null), h('div', { class: 'q', text: '“' + r.quote + '”' })]; }));
    colA.appendChild(listSec('Scope requests (send a change request)', w.scope_requests, function (s) { return [h('div', { text: s.text }), h('div', { class: 'q', text: '“' + s.quote + '”' })]; }));
    var e = w.follow_up_email || {};
    colB.appendChild(h('section', { class: 'panel wsec', style: 'margin-bottom:18px' }, h('div', { style: 'display:flex;align-items:center;gap:8px;margin-bottom:10px' },
      h('h2', { style: 'margin:0;flex:1', text: 'Follow-up email · draft' }), h('button', { class: 'btn sm', type: 'button', onclick: function () { copy(e.body || '', 'Email'); } }, icon('copy'), 'Copy')),
    h('div', { class: 'email' }, h('div', { class: 'hdr', text: 'To: ' + (e.to || '') }), h('div', { class: 'hdr', text: 'Subject: ' + (e.subject || '') }), h('pre', { text: e.body || '' })),
    h('p', { class: 'hint', text: 'Sentinel Live never sends anything. Review it and send it from your own email.' })));
    var tr = h('div', { class: 'transcript', style: 'padding:0' });
    lines.forEach(function (l) {
      tr.appendChild(h('div', { class: 'tl ' + l.side }, h('span', { class: 'avatar' + (l.side === 'us' ? '' : ' them'), text: initials(l.speaker) }),
        h('div', null, h('div', { class: 'who' }, l.speaker, h('span', { class: 'ts', text: mmss(l.t) })), h('div', { class: 'txt', text: l.text }))));
    });
    colB.appendChild(h('section', { class: 'panel wsec' }, h('h2', { text: 'Transcript' }), tr));
    grid.appendChild(colA); grid.appendChild(colB);
    wrap.appendChild(grid);
    main.appendChild(wrap);
  }
  function kpi(v, k) { return h('div', { class: 'kpi' }, h('div', { class: 'v num', text: v }), h('div', { class: 'k', text: k })); }
  function listSec(title, items, fn) {
    var ul = h('ul', { class: 'wl' });
    (items || []).forEach(function (x) { ul.appendChild(h('li', null, fn(x))); });
    return h('section', { class: 'panel wsec', style: 'margin-bottom:18px' }, h('h2', { text: title }), (items || []).length ? ul : h('p', { class: 'muted', style: 'margin:0', text: 'None.' }));
  }
  function markdown(c) {
    var w = c.wrap || {}, out = ['# ' + c.title, '', c.account_name + ', ' + fmtDate(c.date) + '. Attendees: ' + c.attendees.join(', ') + '. AI notes were on and disclosed.', '', '## Summary', '', w.summary || '', ''];
    if ((w.decisions || []).length) out = out.concat(['## Decisions', ''], w.decisions.map(function (d) { return '- ' + d.text; }), ['']);
    if ((w.actions || []).length) out = out.concat(['## Actions', ''], w.actions.map(function (a) { return '- ' + a.owner + ': ' + a.what + (a.due ? ' (by ' + a.due + ')' : ''); }), ['']);
    if ((w.scope_requests || []).length) out = out.concat(['## Scope requests', ''], w.scope_requests.map(function (s) { return '- ' + s.text; }), ['']);
    return out.join('\n');
  }

  // ------------------------------------------------------------------ import
  function openImport() {
    var m = clear($('modal')); m.hidden = false;
    var ta = h('textarea', { class: 'paste', style: 'min-height:200px', placeholder: 'Paste an account pack (JSON), or a ticket CSV export (Issue key, Summary, Status, Assignee, Due date)' });
    var acc = h('input', { type: 'text', placeholder: 'Account name (for a CSV)', style: 'width:100%;margin-top:8px;padding:8px 10px;border-radius:8px;border:1px solid var(--line-2);background:var(--bg-2)' });
    var file = h('input', { type: 'file', accept: '.json,.csv' });
    file.addEventListener('change', function () { var f = file.files[0]; if (!f) return; f.text().then(function (t) { ta.value = t; }); });
    function save() {
      var text = ta.value.trim(), body;
      if (!text) return;
      if (text[0] === '{') { try { body = { account: JSON.parse(text) }; } catch (e) { toast('That JSON does not parse: ' + e.message); return; } }
      else body = { csv: text, account: acc.value.trim() || S.selected };
      api('POST', 'import', body).then(function (r) {
        S.importedAccount = r.account; m.hidden = true; toast('Imported ' + r.items + ' records'); return api('GET', 'status');
      }).then(function (st) { if (st) { S.status = st; selectAccount(S.importedAccount); } }).catch(function (e) { toast(e.message); });
    }
    m.appendChild(h('div', { class: 'modal', role: 'dialog', 'aria-label': 'Import' }, h('h2', { text: 'Import an account' }),
      h('p', { class: 'muted', text: 'An account pack holds people, budget, statement of work and records (tickets, promises, risks, decisions, invoices). Templates: ' },
        h('a', { href: '/templates/account_template.json', text: 'account_template.json' }), ', ', h('a', { href: '/templates/tickets_template.csv', text: 'tickets_template.csv' }), '.'),
      file, ta, acc, h('div', { class: 'row' }, h('button', { class: 'btn ghost', type: 'button', text: 'Cancel', onclick: function () { m.hidden = true; } }),
        h('button', { class: 'btn primary', type: 'button', text: 'Import', onclick: save }))));
  }

  // ------------------------------------------------------------------ overlay (pop-out window)
  var OV = { since: 0, cards: [], lines: [], sugg: null, call: null };
  function startOverlay() {
    document.title = 'Sentinel Live · overlay';
    clear($('app')).appendChild(h('div', { class: 'ov' }, h('div', { class: 'ov-top', id: 'ov-top' }), h('div', { class: 'ov-body', id: 'ov-body' }), h('div', { class: 'ov-tick', id: 'ov-tick' })));
    poll(); setInterval(poll, 700);
  }
  function poll() {
    api('GET', 'call/current?since=0').then(function (st) {
      if (!st.id) { OV.call = null; renderOverlayBody(); return; }
      if (!OV.call || OV.call.id !== st.id) { OV = { since: 0, cards: [], lines: [], sugg: null, call: st }; }
      OV.call = st;
      var changed = st.line_count !== OV.since;
      OV.lines = st.lines; OV.cards = st.cards.slice().reverse().slice(0, 12);
      if (st.suggestions.length) OV.sugg = st.suggestions[st.suggestions.length - 1];
      OV.since = st.line_count;
      if (changed || !document.querySelector('.ov .say')) renderOverlayBody();
    }).catch(function () { /* the main window may be restarting */ });
  }
  function renderOverlayBody() {
    var top = clear($('ov-top')), body = clear($('ov-body')), tick = clear($('ov-tick'));
    top.appendChild(notesPill(!!OV.call));
    top.appendChild(h('span', { class: 'sp' }));
    top.appendChild(h('span', { class: 'brand', style: 'font-size:14px' }, 'Sentinel ', h('b', { text: 'Live' })));
    if (!OV.call) { body.appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'big', text: 'No call running' }), 'Start a call in the main window.')); return; }
    body.appendChild(h('div', { class: 'muted', style: 'font-size:12.5px;margin-bottom:8px', text: OV.call.title }));
    var say = h('div', { class: 'say' + (OV.sugg ? '' : ' empty') }, h('div', { class: 'lbl' }, icon('hand'), 'Say this'), h('div', { class: 'line', text: OV.sugg ? OV.sugg.text : 'Listening…' }));
    body.appendChild(say);
    OV.cards.slice(0, 5).forEach(function (c, i) { var el = cardEl(c); if (i > 0) el.classList.add('old'); body.appendChild(el); });
    var last = OV.lines[OV.lines.length - 1];
    if (last) tick.appendChild(h('span', null, h('b', { text: last.speaker + ': ' }), last.text));
  }

  boot();
}());
