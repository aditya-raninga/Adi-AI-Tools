/* Account Research web UI. Vanilla JS, no dependencies.
 * Safety: page text and answers are inserted as text only (h() uses createTextNode); innerHTML is never used with data.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'research.session';
  var S = { token: '', status: null, accounts: [], account: null, threads: [], thread: null, view: 'home', busy: false, briefing: null };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else if (k === 'text') el.textContent = v;
      else el.setAttribute(k, v === true ? '' : v);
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
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.remove('hidden'); clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.add('hidden'); }, 2600); }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }); });
  }
  var navigation = 0;
  function selectAccount(name) { navigation++; S.busy = false; S.account = name; S.thread = null; S.briefing = null; S.view = 'home'; $('drawer').classList.add('hidden'); renderSide(); renderSources(); renderHome(); }
  function acct() { return S.accounts.filter(function (a) { return a.name === S.account; })[0] || null; }
  function initials(n) { return (n || '?').split(/\s+/).slice(0, 2).map(function (p) { return p[0]; }).join('').toUpperCase(); }

  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'accounts'), api('GET', 'threads')]).then(function (r) {
      S.status = r[0]; S.crawling = r[0].crawling; S.accounts = r[1].accounts; S.threads = r[2].threads;
      if (!S.account && S.accounts.length) S.account = S.accounts[0].name;
      renderSide(); renderSources(); if (S.view === 'home') renderHome();
    }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ sidebar
  function renderSide() {
    var st = S.status || {};
    $('brandSub').textContent = st.demo ? 'demo · Brightwork Studio' : (st.company || 'research agent');
    var p = $('aiPill'); p.className = 'pill ' + st.ai;
    p.textContent = st.ai === 'live' ? 'Claude: live research' : st.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude off: matching sentences';
    var flags = (st.injection_flags || []).length;
    $('guard').textContent = flags ? '🛡 ' + flags + ' page(s) tried to instruct the AI; ignored' : '';
    $('addAcctBtn').classList.toggle('hidden', !!st.demo);
    var box = clear($('accounts'));
    S.accounts.forEach(function (a) {
      box.appendChild(h('button', { class: 'acct' + (a.name === S.account ? ' active' : ''), type: 'button', onclick: function () { selectAccount(a.name); } },
        h('span', { class: 'ini', text: initials(a.name) }), h('span', { class: 'nm', text: a.name }), h('span', { class: 'k', text: a.kind === 'prospect' ? 'prospect' : 'client' })));
    });
    var hist = clear($('history'));
    if (!S.threads.length) hist.appendChild(h('div', { class: 'muted', style: 'padding:4px 10px;font-size:12.5px', text: 'Your questions appear here.' }));
    S.threads.forEach(function (t) {
      hist.appendChild(h('button', { class: 'hist' + (S.thread && S.thread.id === t.id ? ' active' : ''), type: 'button', title: t.account,
        onclick: function () { openThread(t.id); } }, h('span', { text: t.title })));
    });
  }

  // ------------------------------------------------------------------ source panel and drawer
  function renderSources() {
    var a = acct(), c = clear($('srcPanel'));
    if (!a) return;
    c.appendChild(h('h2', { text: a.name }));
    c.appendChild(h('div', { class: 'who', text: (a.contact ? 'Meeting ' + a.contact : '') + (a.purpose ? ' · ' + a.purpose : '') }));
    var flagged = a.sources.filter(function (s) { return s.flagged; }), hidden = a.sources.reduce(function (n, s) { return n + (s.hidden_chars || 0); }, 0);
    if (flagged.length || hidden) {
      c.appendChild(h('div', { class: 'shield' }, h('b', { text: 'Injection defence on. ' }),
        flagged.length ? flagged.length + ' page(s) contain text aimed at an AI; they are marked, never trusted alone, and their instructions are ignored. ' : '',
        hidden ? hidden + ' characters of text hidden from people were left out.' : ''));
    }
    c.appendChild(h('div', { class: 'label', text: 'Sources (' + a.sources.filter(function (s) { return s.kind !== 'you'; }).length + ' pages)' }));
    a.sources.forEach(function (s) {
      c.appendChild(h('button', { class: 'srow' + (s.flagged ? ' flag' : ''), type: 'button', onclick: function () { openSource(s.id); } },
        h('span', { class: 'id', text: s.id }),
        h('div', null, h('div', { class: 't', text: s.kind === 'you' ? 'Your private notes' : s.title || s.url }),
          h('div', { class: 's', text: s.kind === 'you' ? 'never cited as a public fact' : s.site + (s.fetched ? ' · read ' + s.fetched : '') }),
          s.flagged ? h('div', { class: 'warn', text: '⚠ Contains text aimed at an AI' }) : null)));
    });
    if (S.crawling && S.crawling[a.name]) c.appendChild(h('div', { class: 'muted', text: 'Reading pages…' }));
    if (!S.status.demo) {
      var inp = h('input', { type: 'text', placeholder: 'Add a page: https://…' });
      c.appendChild(h('div', { class: 'addrow' }, inp, h('button', { class: 'ghost', type: 'button', onclick: function () {
        api('POST', 'sources/' + encodeURIComponent(a.name), { url: inp.value.trim() }).then(function (r) { toast(r.detail); if (r.ok) setTimeout(load, 4000); });
      } }, 'Add')));
      var notes = a.sources.filter(function (s) { return s.kind === 'you'; })[0];
      var ta = h('textarea', { placeholder: 'Your private notes about this account (used for questions and watch-outs, never cited as public fact)' });
      if (notes) api('GET', 'source/' + encodeURIComponent(a.name) + '/Y1').then(function (r) { ta.value = r.text; });
      c.appendChild(h('div', { class: 'notes' }, h('div', { class: 'label', text: 'Your notes' }), ta,
        h('button', { class: 'ghost small', type: 'button', onclick: function () { api('POST', 'notes/' + encodeURIComponent(a.name), { text: ta.value }).then(function () { toast('Notes saved'); load(); }); } }, 'Save notes')));
    }
  }

  function openSource(id, quote) {
    var a = acct(); if (!a) return;
    var request = navigation;
    api('GET', 'source/' + encodeURIComponent(a.name) + '/' + id).then(function (s) {
      if (request !== navigation) return;
      $('dTitle').textContent = id + ' · ' + (s.kind === 'you' ? 'Your private notes' : s.title);
      $('dMeta').textContent = s.url ? s.url + (s.fetched ? ' · read ' + s.fetched : '') : 'Saved locally. Live Claude may receive these notes for analysis.';
      var w = clear($('dWarn'));
      if (s.flagged) w.appendChild(h('div', { class: 'shield', style: 'border-color:rgba(242,107,107,.5);background:rgba(242,107,107,.07)' },
        h('b', { style: 'color:var(--red)', text: 'This page contains text aimed at an AI: ' }), '“' + s.flags.join('”, “') + '”. It is shown struck through and was never obeyed.'));
      if (s.hidden_chars) w.appendChild(h('div', { class: 'shield', text: s.hidden_chars + ' characters of text hidden from people were removed before anything read this page.' }));
      var body = clear($('dBody'));
      s.text.split('\n').forEach(function (line) {
        var inj = (s.flags || []).some(function (f) { return line.toLowerCase().indexOf(f.toLowerCase()) >= 0; });
        var p = h('p', { class: inj ? 'inj' : '' });
        var qi = quote ? line.toLowerCase().indexOf(quote.toLowerCase()) : -1;
        if (qi >= 0) { add(p, line.slice(0, qi)); add(p, h('mark', { text: line.slice(qi, qi + quote.length) })); add(p, line.slice(qi + quote.length)); }
        else add(p, line);
        body.appendChild(p);
      });
      $('drawer').classList.remove('hidden');
      var m = body.querySelector('mark'); if (m) m.scrollIntoView({ block: 'center' });
    }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ home
  function askBox(big) {
    var ta = h('textarea', { rows: big ? 2 : 1, placeholder: big ? 'Ask anything about ' + (S.account || 'an account') + '…' : 'Ask a follow-up…' });
    var go = h('button', { class: 'go', type: 'button', title: 'Ask (Enter)', text: '→' });
    function send() { var q = ta.value.trim(); if (q && !S.busy) ask(q, big ? null : S.thread); }
    go.addEventListener('click', send);
    ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
    if (big) return h('div', { class: 'askbox' }, ta, h('div', { class: 'askbar' }, h('span', { class: 'sp', text: 'Answers cite their sources. Enter to ask.' }),
      h('button', { class: 'ghost', type: 'button', onclick: function () { showBriefing(false); } }, 'Briefing for the call'), go));
    return h('div', { class: 'askbox' }, ta, go);
  }

  function renderHome() {
    S.view = 'home';
    var a = acct(), m = clear($('main'));
    var w = h('div', { class: 'wrap' });
    m.appendChild(w);
    var hero = h('div', { class: 'hero' }, h('h1', { text: a ? 'What do you want to know about ' + a.name + '?' : 'Add an account to start researching' }),
      h('div', { class: 'sub', text: a ? 'The agent reads their public pages and your notes, then answers with numbered sources.' : '' }));
    hero.appendChild(h('div', { class: 'chips' }, S.accounts.map(function (x) {
      return h('button', { class: 'chip' + (x.name === S.account ? ' on' : ''), type: 'button', onclick: function () { selectAccount(x.name); } }, x.name);
    })));
    if (a) {
      var box = askBox(true);
      hero.appendChild(box);
      hero.appendChild(h('div', { class: 'sugg' }, (a.suggested || []).map(function (q, i) {
        return h('button', { class: 'sug', type: 'button', onclick: function () { ask(q, null); } }, h('b', { text: i === 0 ? 'Start here' : 'Suggested' }), q);
      })));
      setTimeout(function () { var t = box.querySelector('textarea'); if (t) t.focus(); }, 30);
    }
    w.appendChild(hero);
  }

  // ------------------------------------------------------------------ threads
  function openThread(id) {
    var request = ++navigation; S.busy = false;
    api('GET', 'thread/' + encodeURIComponent(id)).then(function (t) { if (request !== navigation) return; S.thread = t; S.account = t.account; S.view = 'thread'; renderSide(); renderSources(); renderThread(); });
  }

  function ask(q, thread) {
    var request = ++navigation;
    S.busy = true;
    if (!thread) { S.thread = { id: '', account: S.account, title: q, turns: [] }; }
    S.view = 'thread'; renderThread(q);
    api('POST', 'ask', { question: q, account: S.account, thread_id: thread ? thread.id : '' }).then(function (t) {
      if (request !== navigation) return;
      S.busy = false; S.thread = t; S.account = t.account; renderThread(); return api('GET', 'threads');
    }).then(function (r) { if (r && request === navigation) { S.threads = r.threads; renderSide(); renderSources(); } })
      .catch(function (e) { if (request !== navigation) return; S.busy = false; toast(e.message); renderThread(); });
  }

  function citeBtn(n, src, quote) {
    return h('button', { class: 'cite', type: 'button', title: src ? src.title : '', onclick: function () { if (src) openSource(src.id, quote); } }, String(n));
  }

  function renderTurn(t) {
    var byN = {}; (t.sources || []).forEach(function (s) { byN[s.n] = s; });
    var modeText = { claude: 'Claude, checked against every cited page', saved: 'Claude (saved demo answer), checked against every cited page', search: 'matching sentences from the pages' }[t.mode] || t.mode;
    return h('div', { class: 'turn' },
      h('h2', { class: 'q', text: t.question }),
      (t.sources || []).length ? h('div', { class: 'label', text: 'Sources' }) : null,
      h('div', { class: 'srcs' }, (t.sources || []).map(function (s) {
        return h('button', { class: 'src' + (s.flagged ? ' flag' : '') + (s.kind === 'you' ? ' mine' : ''), type: 'button', onclick: function () { openSource(s.id); } },
          h('div', { class: 't', text: s.kind === 'you' ? 'Your private notes' : s.title }),
          h('div', { class: 's' }, h('span', { class: 'fav', text: s.kind === 'you' ? 'Y' : (s.site || '?')[0].toUpperCase() }), h('span', { text: (s.kind === 'you' ? 'notes' : s.site) + ' · ' + s.n })));
      })),
      (t.steps || []).length ? [h('div', { class: 'label', text: 'Research steps' }), h('div', { class: 'steps' }, t.steps.map(function (s) {
        var arg = s.input ? Object.keys(s.input).map(function (k) { return s.input[k]; }).join(', ') : '';
        return h('span', { class: 'step', text: s.tool + '(' + (arg ? JSON.stringify(arg).slice(1, -1) : '') + ')' });
      }))] : null,
      h('div', { class: 'label' }, 'Answer', h('span', { class: 'mode', text: '· ' + modeText })),
      h('div', { class: 'answer' }, (t.answer || []).map(function (p) {
        return h('p', null, p.text, (p.refs || []).map(function (n) { return citeBtn(n, byN[n], p.quote); }));
      })),
      (t.notes || []).map(function (n) { return h('div', { class: 'note', text: n }); }),
      (t.follow_ups || []).length ? [h('div', { class: 'label', text: 'Related' }), h('div', { class: 'follow' }, t.follow_ups.map(function (f) {
        return h('button', { class: 'fu', type: 'button', onclick: function () { ask(f, S.thread && S.thread.id ? S.thread : null); } }, f);
      }))] : null);
  }

  function renderThread(pending) {
    var m = clear($('main')), w = h('div', { class: 'wrap' });
    m.appendChild(w);
    (S.thread ? S.thread.turns : []).forEach(function (t) { w.appendChild(renderTurn(t)); });
    if (S.busy) {
      w.appendChild(h('div', { class: 'turn' }, h('h2', { class: 'q', text: pending || '' }),
        h('div', { class: 'thinking' }, h('span', { class: 'dots' }, h('i'), h('i'), h('i')),
          S.status.ai === 'live' ? 'Researching: listing sources, searching and reading pages…' : 'Searching the saved pages…')));
    }
    if (S.thread && S.thread.id) w.appendChild(h('div', { class: 'dock' }, askBox(false)));
    var last = w.querySelector('.turn:last-of-type'); if (last && S.thread && S.thread.turns.length > 1) last.scrollIntoView({ block: 'start' });
  }

  // ------------------------------------------------------------------ briefing
  function showBriefing(regen) {
    if (!S.account) return;
    var request = ++navigation; S.busy = false; S.view = 'briefing';
    var m = clear($('main'));
    m.appendChild(h('div', { class: 'wrap' }, h('div', { class: 'thinking' }, h('span', { class: 'dots' }, h('i'), h('i'), h('i')), 'Preparing the briefing…')));
    api('POST', 'briefing/' + encodeURIComponent(S.account), { regenerate: !!regen }).then(function (b) { if (request !== navigation) return; S.briefing = b; S.view = 'briefing'; renderBriefing(b); load(); })
      .catch(function (e) { if (request !== navigation) return; toast(e.message); renderHome(); });
  }

  function renderBriefing(b) {
    var byN = {}; (b.sources || []).forEach(function (s) { byN[s.n] = s; });
    function refs(it) { return (it.refs || []).map(function (n) { return citeBtn(n, byN[n], it.quote); }); }
    function list(items, fn) { return items && items.length ? h('ul', null, items.map(fn)) : h('div', { class: 'muted', text: 'Nothing found in the pages.' }); }
    var modeText = { claude: 'written by Claude and checked against every cited page', saved: 'Claude (saved demo answer), checked against every cited page', rules: 'plain briefing from the pages (no Claude)' }[b.mode];
    var m = clear($('main'));
    m.appendChild(h('div', { class: 'wrap brief' },
      h('h1', { text: b.account + ': call briefing' }),
      h('div', { class: 'meta', text: (b.contact ? 'With ' + b.contact + ' · ' : '') + (b.purpose ? b.purpose + ' · ' : '') + 'as of ' + b.as_of + ' · ' + modeText }),
      (b.notes || []).map(function (n) { return h('div', { class: 'note', text: n }); }),
      h('div', { class: 'bactions' }, h('button', { class: 'ghost', type: 'button', onclick: function () { window.print(); } }, 'Print'),
        h('button', { class: 'ghost', type: 'button', onclick: function () { showBriefing(true); } }, 'Redo'), h('button', { class: 'ghost', type: 'button', onclick: renderHome }, 'Ask a question')),
      h('div', { class: 'bgrid' },
        h('div', { class: 'bcard wide' }, h('h3', { text: 'In two sentences' }), h('div', { class: 'lead' }, b.summary.text, refs(b.summary))),
        h('div', { class: 'bcard' }, h('h3', { text: 'Key facts' }), list(b.facts, function (f) { return h('li', null, f.text, refs(f)); })),
        h('div', { class: 'bcard' }, h('h3', { text: 'Recent news' }), list(b.news, function (n) { return h('li', null, h('span', { class: 'date', text: n.date }), n.text, refs(n)); })),
        h('div', { class: 'bcard wide' }, h('h3', { text: 'Likely priorities' }), list(b.priorities, function (p) { return h('li', null, h('b', { text: p.text }), refs(p), h('div', { class: 'why', text: p.why })); })),
        h('div', { class: 'bcard wide' }, h('h3', { text: 'Questions to ask' }), list(b.questions, function (q) { return h('li', null, q.text, refs(q), h('div', { class: 'why', text: q.why })); })),
        h('div', { class: 'bcard' }, h('h3', { text: 'Watch-outs (from your notes)' }), list(b.watch_outs, function (x) { return h('li', null, x.text, refs(x)); })),
        h('div', { class: 'bcard' }, h('h3', { text: b.hiring && b.hiring.length ? 'Hiring' : 'Still unknown' }),
          list(b.hiring && b.hiring.length ? b.hiring : b.unknowns, function (u) { return h('li', { text: u }); })),
        h('div', { class: 'bcard wide' }, h('h3', { text: 'Sources' }), h('div', { class: 'srcs' }, (b.sources || []).map(function (s) {
          return h('button', { class: 'src' + (s.flagged ? ' flag' : ''), type: 'button', onclick: function () { openSource(s.id); } },
            h('div', { class: 't', text: s.kind === 'you' ? 'Your private notes' : s.title }), h('div', { class: 's' }, h('span', { class: 'fav', text: String(s.n) }), h('span', { text: s.kind === 'you' ? 'notes' : s.site })));
        }))))));
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    var m = /[#&]t=([^&]+)/.exec(location.hash || '');
    if (m) { S.token = decodeURIComponent(m[1]); try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* ignore */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
    if (!S.token) { $('main').appendChild(h('div', { class: 'wrap' }, h('p', { text: 'Open the link printed in the terminal (it carries this session’s private key).' }))); return; }
    $('newBtn').addEventListener('click', function () { selectAccount(S.account); });
    $('addAcctBtn').addEventListener('click', function () { $('aMsg').textContent = ''; $('addDlg').classList.remove('hidden'); });
    $('aGo').addEventListener('click', function () {
      api('POST', 'accounts', { name: $('aName').value, website: $('aSite').value, contact: $('aContact').value, purpose: $('aPurpose').value, kind: $('aClient').checked ? 'client' : 'prospect' })
        .then(function (r) { $('aMsg').textContent = r.detail; if (r.ok) { S.account = $('aName').value.trim(); setTimeout(load, 500); setTimeout(load, 8000); } });
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-close]'), function (b) { b.addEventListener('click', function () { $('drawer').classList.add('hidden'); $('addDlg').classList.add('hidden'); }); });
    $('drawer').addEventListener('click', function (e) { if (e.target === $('drawer')) $('drawer').classList.add('hidden'); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { $('drawer').classList.add('hidden'); $('addDlg').classList.add('hidden'); }
      var tag = (e.target && e.target.tagName) || '';
      if ((e.key === 'n' || e.key === 'N') && tag !== 'INPUT' && tag !== 'TEXTAREA' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); selectAccount(S.account); }
    });
    load();
  }
  boot();
})();
