/* Inbox Zero web UI. Vanilla JS, no dependencies.
 * Safety: every string from the API is inserted as text (h() uses createTextNode); innerHTML is never used with data.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'inboxzero.session';
  var ICONS = { priority: '★', at_risk: '⚑', clients: '◎', prospects: '◇', other: '…', follow_ups: '↺', snoozed: '◔', done: '✓' };
  var HINTS = {
    priority: 'Urgent and today, ranked by code: risk, tone, deadlines, waiting time.',
    at_risk: 'Every thread from Red and Amber accounts.',
    clients: 'All client threads.', prospects: 'Open deals.', other: 'Team, vendors, newsletters, calendar.',
    follow_ups: 'You are waiting on them, or you owe them something.', snoozed: 'Back when the snooze ends.', done: 'Marked done here (your mailbox is untouched).'
  };
  var S = { token: '', inbox: null, status: null, split: 'priority', account: null, sel: null, thread: null, draft: null,
            paletteSel: 0, paletteItems: [], filter: '' };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (k) {
        var v = props[k];
        if (v === null || v === undefined || v === false) return;
        if (k === 'class') el.className = v;
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else if (k === 'text') el.textContent = v;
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
  function toast(msg) {
    var t = $('toast'); t.textContent = msg; t.classList.remove('hidden');
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.add('hidden'); }, 2400);
  }

  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/api/' + path, opts).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }

  // ------------------------------------------------------------------ time
  function nowMs() { return S.inbox && S.inbox.now ? Date.parse(S.inbox.now) : Date.now(); }
  function ago(iso) {
    if (!iso) return '';
    var d = (nowMs() - Date.parse(iso)) / 60000;
    if (d < 1) return 'now';
    if (d < 60) return Math.round(d) + 'm';
    if (d < 60 * 24) return Math.round(d / 60) + 'h';
    if (d < 60 * 24 * 7) return Math.round(d / 1440) + 'd';
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });
  }
  function stamp(iso) {
    return new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }) + ' UTC';
  }
  function initials(n) { return (n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(function (p) { return p[0].toUpperCase(); }).join(''); }

  // ------------------------------------------------------------------ data
  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'inbox')]).then(function (r) {
      S.status = r[0]; S.inbox = r[1];
      var rows = visible();
      if (!rows.some(function (t) { return t.key === S.sel; })) S.sel = rows.length ? rows[0].key : null;
      openSel();
      if (!S.inbox.ready || S.status.refreshing) { setTimeout(load, 800); }
      render();
    }).catch(function (e) { fatal(e.message); });
  }
  function fatal(msg) {
    clear($('reader')).appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'big', text: '!' }), h('p', { text: msg })));
  }

  function visible() {
    if (!S.inbox) return [];
    return S.inbox.threads.filter(function (t) {
      if (S.account && t.account !== S.account) return false;
      if (S.filter) {
        var hay = (t.subject + ' ' + t.from + ' ' + t.account + ' ' + t.summary + ' ' + t.snippet).toLowerCase();
        if (hay.indexOf(S.filter.toLowerCase()) < 0) return false;
      }
      if (S.split === 'done') return t.done;
      if (S.split === 'snoozed') return t.snoozed && !t.done;
      if (t.done || t.snoozed) return false;
      if (S.account && !S.filter) return true;
      return t.splits.indexOf(S.split) >= 0;
    });
  }

  // ------------------------------------------------------------------ render
  function render() {
    renderRail(); renderStats(); renderList();
    if (S.sel) renderReader(); else renderContext(null);
  }

  function renderRail() {
    var nav = clear($('splits'));
    (S.inbox.splits || []).forEach(function (sp, i) {
      nav.appendChild(h('button', { class: 'split' + (S.split === sp.id && !S.account ? ' active' : ''), type: 'button',
        onclick: function () { setSplit(sp.id); } },
        h('span', { class: 'split-ico', text: ICONS[sp.id] || '•' }), h('span', { class: 'label', text: sp.label }),
        h('kbd', { text: String(i + 1) }), h('span', { class: 'count', text: sp.count ? String(sp.count) : '' })));
    });
    var ac = clear($('accounts'));
    (S.inbox.accounts || []).forEach(function (a) {
      ac.appendChild(h('button', { class: 'acct' + (S.account === a.name ? ' active' : ''), type: 'button', title: (a.risk_reasons || []).join('\n'),
        onclick: function () { S.account = S.account === a.name ? null : a.name; S.filter = ''; var rows = visible(); S.sel = rows.length ? rows[0].key : null; openSel(); render(); } },
        h('span', { class: 'dot ' + a.risk }), h('span', { class: 'nm', text: a.name }),
        h('span', { class: 'sc', text: a.kind === 'prospect' ? 'deal' : (a.open ? a.open + ' open' : String(a.risk_score)) })));
    });
    var st = S.status || {};
    var pill = $('aiPill');
    pill.className = 'pill ' + st.ai;
    pill.textContent = st.ai === 'live' ? 'Claude: live' : st.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude off: rule-based';
    $('brandSub').textContent = st.demo ? 'demo · Brightwork Studio' : (st.user_name ? st.user_name + '’s client inbox' : 'client inbox');
    $('sources').textContent = (st.sources || []).map(function (s) { return s.name + ' (' + s.messages + ')'; }).join(' · ') +
      ((st.injection_flags || []).length ? ' · ' + st.injection_flags.length + ' injection attempt(s) caught' : '');
    $('importBtn').classList.toggle('hidden', !!st.demo);
  }

  function renderStats() {
    var hl = S.inbox.headline || {};
    var box = clear($('stats'));
    [['needs_reply', 'need a reply', 'acc', 'priority'], ['urgent', 'urgent', 'bad', 'priority'], ['scope_flags', 'scope flags', 'warn', 'clients'],
     ['promises_overdue', 'promises late', 'bad', 'follow_ups'], ['follow_ups', 'follow-ups', '', 'follow_ups']].forEach(function (x) {
      box.appendChild(h('div', { class: 'stat ' + (hl[x[0]] ? x[2] : ''), onclick: function () { setSplit(x[3]); } },
        h('b', { text: String(hl[x[0]] || 0) }), h('span', { text: x[1] })));
    });
  }

  function setSplit(id) { S.split = id; S.account = null; S.filter = ''; var v = visible(); S.sel = v.length ? v[0].key : null; openSel(); render(); }

  function tagsFor(t) {
    var out = [];
    if (t.suspicious) out.push(h('span', { class: 'tag sus', text: 'Suspicious' }));
    if (t.bucket === 'urgent') out.push(h('span', { class: 'tag urgent', text: 'Urgent' }));
    else if (t.bucket === 'today') out.push(h('span', { class: 'tag today', text: 'Today' }));
    (t.signals || []).forEach(function (s) {
      if (s.kind === 'scope') out.push(h('span', { class: 'tag scope', text: s.label }));
      if (s.kind === 'promise') out.push(h('span', { class: 'tag promise', text: 'Promise overdue' }));
      if (s.kind === 'tone') out.push(h('span', { class: 'tag tone', text: 'Negative tone' }));
    });
    if (t.follow_up && t.splits.indexOf('follow_ups') >= 0 && !(t.promises_overdue && t.follow_up.indexOf('No reply') < 0)) {
      if (t.follow_up.indexOf('No reply') === 0) out.push(h('span', { class: 'tag fu', text: 'Waiting ' + t.waiting_days + 'd' }));
    }
    if (t.remind) out.push(h('span', { class: 'tag fu', text: 'Remind' }));
    if (t.snoozed) out.push(h('span', { class: 'tag snz', text: 'Snoozed' }));
    if (t.has_draft) out.push(h('span', { class: 'tag', text: 'Draft' }));
    return out;
  }

  function renderList() {
    var rows = visible();
    var title = S.account ? S.account : ((S.inbox.splits || []).filter(function (s) { return s.id === S.split; })[0] || {}).label;
    $('splitTitle').textContent = S.filter ? 'Search: ' + S.filter : title || '';
    $('splitHint').textContent = S.filter ? rows.length + ' match(es)' : (S.account ? rows.length + ' thread(s)' : HINTS[S.split] || '');
    var list = clear($('list'));
    if (!rows.length) {
      list.appendChild(h('div', { class: 'list-empty' }, h('div', { class: 'big', text: '✓' }),
        h('p', { text: S.split === 'priority' ? 'Inbox zero. Nothing urgent waits on you.' : 'Nothing here.' })));
      return;
    }
    rows.forEach(function (t) {
      var acct = (S.inbox.accounts || []).filter(function (a) { return a.name === t.account; })[0];
      list.appendChild(h('div', { class: 'row' + (S.sel === t.key ? ' sel' : '') + (t.needs_reply ? '' : ' read'), role: 'option', 'data-key': t.key,
        onclick: function () { S.sel = t.key; openSel(); renderList(); } },
        h('div', { class: 'l1' }, acct ? h('span', { class: 'dot ' + acct.risk, title: acct.risk }) : h('span', { class: 'dot' }),
          h('span', { class: 'who', text: t.from }), h('span', { class: 'acc', text: t.account || (t.kind === 'team' ? 'Team' : '') }),
          h('span', { class: 'when', text: ago(t.last_when) })),
        h('div', { class: 'subj', text: t.subject + (t.count > 1 ? '  (' + t.count + ')' : '') }),
        h('div', { class: 'sum', text: t.summary || t.snippet }),
        h('div', { class: 'tags' }, tagsFor(t))));
    });
    var selEl = list.querySelector('.row.sel');
    if (selEl && selEl.scrollIntoView) selEl.scrollIntoView({ block: 'nearest' });
  }

  function openSel() {
    if (!S.sel) { S.thread = null; clear($('reader')).appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'big', text: '✓' }), h('p', { text: 'Nothing selected.' }))); renderContext(null); return; }
    var key = S.sel;
    api('GET', 'thread/' + encodeURIComponent(key)).then(function (t) {
      if (S.sel !== key) return;
      S.thread = t; S.draft = t.draft || null; renderReader();
    }).catch(function (e) { toast(e.message); });
  }

  function verdictClass(v) { return v === 'out of scope' ? 'out' : v === 'over limit' ? 'over' : v === 'not in SOW' ? 'new' : 'in'; }

  function renderReader() {
    var t = S.thread;
    var r = clear($('reader'));
    if (!t || t.key !== S.sel) return;
    var head = h('div', { class: 'rhead' },
      h('h2', { text: t.subject }),
      h('div', { class: 'rmeta' },
        t.account ? h('span', { class: 'chip' }, t.account_info ? h('span', { class: 'dot ' + t.account_info.risk }) : null, t.account) : h('span', { class: 'chip', text: t.kind === 'team' ? 'Team' : 'Other' }),
        h('span', { text: t.count + ' message' + (t.count > 1 ? 's' : '') }),
        h('span', { text: 'last ' + ago(t.last_when) + ' ago' }),
        t.triage && t.triage.category ? h('span', { class: 'chip', text: t.triage.category }) : null),
      h('div', { class: 'actions' },
        h('button', { class: 'act main', type: 'button', onclick: makeDraft }, 'Draft reply ', h('kbd', { text: 'r' })),
        h('button', { class: 'act', type: 'button', onclick: function () { setState(t.done ? 'undone' : 'done'); } }, t.done ? 'Move to inbox ' : 'Done ', h('kbd', { text: t.done ? 'u' : 'e' })),
        h('button', { class: 'act', type: 'button', onclick: function () { t.snoozed ? setState('unsnooze') : showSnooze(); } }, t.snoozed ? 'Unsnooze ' : 'Snooze ', h('kbd', { text: t.snoozed ? 'u' : 'h' })),
        h('button', { class: 'act' + (t.remind ? ' on' : ''), type: 'button', onclick: function () { setState(t.remind ? 'unremind' : 'remind'); } }, t.remind ? 'Reminder on ' : 'Remind if no reply ', h('kbd', { text: 'f' }))));
    r.appendChild(head);
    var body = h('div', { class: 'rbody' });
    r.appendChild(body);

    if (t.suspicious) {
      body.appendChild(h('div', { class: 'sus-banner' }, h('b', { text: 'Be careful with this email. ' }),
        h('span', { text: (t.signals.filter(function (s) { return s.kind === 'suspicious'; })[0] || {}).detail || '' }),
        (t.injection || []).length ? h('div', { class: 'muted', text: 'Text aimed at an AI was found and ignored: “' + t.injection.join('”, “') + '”. It did not change the triage.' }) : null));
    }

    var tri = t.triage || {};
    body.appendChild(h('div', { class: 'card triage' },
      h('h3', null, 'Triage', h('span', { class: 'by', text: tri.by === 'claude' ? (S.status.ai === 'saved' ? '· Claude (saved demo answer, checked)' : '· Claude, checked against the thread') : '· rule-based' })),
      h('div', { class: 'sum', text: tri.summary || '' }),
      h('div', { class: 'grid' },
        tri.ask_quote ? [h('div', { text: 'They asked' }), h('div', { class: 'quote', text: '“' + tri.ask_quote + '”' })] : null,
        tri.next_step ? [h('div', { text: 'Next step' }), h('div', { text: tri.next_step })] : null,
        [h('div', { text: 'Priority' }), h('div', { class: 'scorebar' }, h('b', { text: t.bucket.toUpperCase() + ' · ' + t.score }),
          h('div', { class: 'bar' }, h('i', { style: 'width:' + t.score + '%' })))],
        [h('div', { text: 'Why' }), h('div', { class: 'reasons' }, (t.reasons || []).map(function (x) { return h('span', { class: 'tag', text: x }); }))])));

    var flags = (t.scope || []);
    if (flags.length) {
      var risky = flags.some(function (f) { return f.verdict !== 'in scope'; });
      body.appendChild(h('div', { class: 'card alert' + (flags.some(function (f) { return f.given_away; }) ? ' red' : '') },
        h('h3', { text: risky ? 'Scope check against the SOW' : 'Scope check: covered' }),
        flags.map(function (f) {
          return h('div', { class: 'flag' },
            h('div', null, h('span', { class: 'v ' + verdictClass(f.verdict), text: f.verdict.charAt(0).toUpperCase() + f.verdict.slice(1) }),
              h('span', { class: 'muted', text: ' · ' + f.asked_by + ', ' + f.asked_on })),
            h('div', { class: 'quote', text: '“' + f.quote + '”' }),
            f.clause ? h('div', { class: 'clause', text: (f.clause_kind === 'exclusion' ? 'SOW excludes: ' : f.clause_kind === 'limit' ? 'SOW limit: ' : 'SOW covers: ') + f.clause })
              : h('div', { class: 'clause', text: 'Nothing in the SOW covers this: new, billable work.' }),
            f.response !== 'no reply' ? h('div', { class: 'clause', text: 'Your team replied (' + f.response + '): “' + f.response_quote + '”' }) : null,
            f.given_away ? h('div', { class: 'given', text: 'Agreed without a change order: this is work being given away.' }) : null);
        })));
    }
    var proms = (t.promises || []).filter(function (p) { return p.status !== 'kept'; });
    if (proms.length) {
      body.appendChild(h('div', { class: 'card alert amber' }, h('h3', { text: 'Promises you made' }),
        proms.map(function (p) {
          return h('div', { class: 'flag' }, h('div', null, h('span', { class: 'v over', text: p.status === 'overdue' ? 'Overdue' : 'Open' }),
            h('span', { class: 'muted', text: ' · due ' + p.due + ' · ' + p.who + ' on ' + p.made_on })), h('div', { class: 'quote', text: '“' + p.text + '”' }));
        })));
    }

    if (S.draft) body.appendChild(draftCard());

    t.messages.forEach(function (m) {
      body.appendChild(h('div', { class: 'msg ' + m.side },
        h('div', { class: 'mh' }, h('div', { class: 'avatar', text: initials(m.sender) }),
          h('div', null, h('div', { class: 'n' }, m.sender + ' ', h('span', { class: 'side-tag', text: m.side === 'team' ? 'you / team' : 'them' })), h('div', { class: 'a', text: m.addr })),
          h('div', { class: 't', text: stamp(m.when) })),
        h('div', { class: 'mb', text: m.body })));
    });
    renderContext(t.account_info);
  }

  function draftCard() {
    var d = S.draft;
    var modeText = { claude: 'Claude draft · every date, number and ticket checked against your project data', saved: 'Claude draft (saved demo answer) · checked against your project data',
      template: 'Plain draft (no Claude)', yours: 'Your draft' }[d.mode] || d.mode;
    var subj = h('input', { type: 'text', value: d.subject || '', 'aria-label': 'Subject' });
    var ta = h('textarea', { 'aria-label': 'Reply', spellcheck: 'true' });
    ta.value = d.body || '';
    var card = h('div', { class: 'card draft', id: 'draftCard' },
      h('h3', null, 'Reply draft', h('span', { class: 'by', text: '· ' + modeText + (d.edited ? ' · edited' : '') })),
      (d.notes || []).map(function (n) { return h('div', { class: 'note', text: n }); }),
      subj, ta,
      (d.facts || []).length ? h('ul', { class: 'facts' }, d.facts.map(function (f) { return h('li', { text: f.text + '  (' + f.source + ')' }); })) : null,
      h('div', { class: 'row2' },
        h('button', { class: 'primary', type: 'button', onclick: function () { copyDraft(subj.value, ta.value); } }, 'Copy draft'),
        h('button', { class: 'ghost', type: 'button', onclick: function () {
          api('POST', 'draft/' + encodeURIComponent(S.sel) + '/save', { subject: subj.value, body: ta.value }).then(function () { d.subject = subj.value; d.body = ta.value; d.edited = true; toast('Draft saved on this computer'); markDraft(); });
        } }, 'Save'),
        h('button', { class: 'ghost', type: 'button', onclick: function () { makeDraft(true); } }, 'Redraft'),
        h('span', { class: 'never', text: 'Never sent: copy it into your mail app to send.' })));
    return card;
  }
  function markDraft() { var row = S.inbox.threads.filter(function (x) { return x.key === S.sel; })[0]; if (row) { row.has_draft = true; renderList(); } }

  function copyDraft(subject, body) {
    var text = body;
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { toast('Copied. Paste it into your reply.'); }, function () { toast('Select the text and copy it'); });
    else toast('Select the text and copy it');
  }

  function makeDraft(regen) {
    if (!S.sel) return;
    var key = S.sel;
    toast(S.status.ai === 'live' ? 'Claude is drafting with your project context…' : 'Drafting…');
    api('POST', 'draft/' + encodeURIComponent(key), { regenerate: regen === true }).then(function (d) {
      if (S.sel !== key) return;
      S.draft = d; renderReader(); markDraft();
      var ta = document.querySelector('#draftCard textarea'); if (ta) { ta.scrollIntoView({ block: 'center' }); }
    }).catch(function (e) { toast(e.message); });
  }

  function setState(action, until) {
    if (!S.sel) return;
    var key = S.sel;
    var rows = visible(); var idx = rows.map(function (x) { return x.key; }).indexOf(key);
    api('POST', 'thread/' + encodeURIComponent(key) + '/state', { action: action, until: until || '' }).then(function () {
      toast({ done: 'Done. (Local only: your mailbox is untouched.)', undone: 'Back in the inbox', snooze: 'Snoozed', unsnooze: 'Unsnoozed',
        remind: 'You will see it in Follow-ups if they do not reply', unremind: 'Reminder off' }[action] || 'OK');
      return api('GET', 'inbox');
    }).then(function (ib) {
      S.inbox = ib;
      if (action === 'done' || action === 'snooze') {
        var v = visible(); S.sel = v.length ? v[Math.min(idx, v.length - 1)].key : null;
      }
      openSel(); render();
    }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ context column
  function ring(score, risk) {
    var c = 2 * Math.PI * 26, col = { Red: '#f26464', Amber: '#f2b649', Green: '#45cf91' }[risk] || '#73a7ff';
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg'); svg.setAttribute('viewBox', '0 0 64 64'); svg.setAttribute('class', 'ring');
    var bg = document.createElementNS(ns, 'circle'); bg.setAttribute('cx', 32); bg.setAttribute('cy', 32); bg.setAttribute('r', 26);
    bg.setAttribute('fill', 'none'); bg.setAttribute('stroke', 'rgba(140,144,160,.25)'); bg.setAttribute('stroke-width', 6);
    var fg = document.createElementNS(ns, 'circle'); fg.setAttribute('cx', 32); fg.setAttribute('cy', 32); fg.setAttribute('r', 26);
    fg.setAttribute('fill', 'none'); fg.setAttribute('stroke', col); fg.setAttribute('stroke-width', 6); fg.setAttribute('stroke-linecap', 'round');
    fg.setAttribute('stroke-dasharray', (c * score / 100) + ' ' + c); fg.setAttribute('transform', 'rotate(-90 32 32)');
    var tx = document.createElementNS(ns, 'text'); tx.setAttribute('x', 32); tx.setAttribute('y', 37); tx.setAttribute('text-anchor', 'middle'); tx.textContent = String(score);
    svg.appendChild(bg); svg.appendChild(fg); svg.appendChild(tx);
    return svg;
  }

  function renderContext(a) {
    var c = clear($('context'));
    if (!a) {
      var hl = S.inbox ? S.inbox.headline : {};
      c.appendChild(h('p', { class: 'ctx-name', text: 'Your clients' }));
      c.appendChild(h('div', { class: 'ctx-sub', text: 'Risk is computed from project health, tone, late promises and free work.' }));
      (S.inbox ? S.inbox.accounts : []).forEach(function (x) {
        c.appendChild(h('div', { class: 'ticket' }, h('span', { class: 'dot ' + x.risk }), h('span', { text: x.name }), h('span', { class: 'st', text: x.kind === 'prospect' ? 'prospect' : x.risk_score + '/100' })));
      });
      if (hl && hl.given_away) c.appendChild(h('p', { class: 'note', text: hl.given_away + ' out-of-scope request(s) were agreed without a change order.' }));
      return;
    }
    var p = a.project || {};
    c.appendChild(h('p', { class: 'ctx-name', text: a.name }));
    c.appendChild(h('div', { class: 'ctx-sub', text: (a.kind === 'prospect' ? 'Prospect' : 'Client') + (a.lead ? ' · lead ' + a.lead : '') + (a.monthly_value ? ' · $' + Number(a.monthly_value).toLocaleString() + '/mo' : '') }));
    if (a.kind !== 'prospect') {
      c.appendChild(h('div', { class: 'gauge' }, ring(a.risk_score, a.risk),
        h('div', null, h('b', { text: a.risk + ' account' }), h('ul', { class: 'reason-list' }, (a.risk_reasons || []).map(function (x) { return h('li', { text: x }); })))));
    }
    c.appendChild(h('h4', { text: 'Project' }));
    c.appendChild(h('div', { class: 'kv' },
      h('div', { text: 'Name' }), h('div', { text: p.name || '' }),
      h('div', { text: 'Status' }), h('div', { text: p.status || '' }),
      p.next_milestone ? [h('div', { text: p.next_milestone.name }), h('div', { text: p.next_milestone.date })] : null));
    if (p.budget_used_pct !== null && p.budget_used_pct !== undefined) {
      c.appendChild(h('div', { class: 'ctx-sub', text: 'Budget used ' + p.budget_used_pct + '%' }));
      c.appendChild(h('div', { class: 'meter' + (p.budget_used_pct >= 80 ? ' hot' : '') }, h('i', { style: 'width:' + Math.min(100, p.budget_used_pct) + '%' })));
    }
    if (p.note) c.appendChild(h('p', { class: 'ctx-sub', text: p.note }));
    var sow = a.sow || {};
    if ((sow.in_scope || []).length) {
      c.appendChild(h('h4', { text: 'SOW covers' }));
      c.appendChild(h('ul', { class: 'list-plain' }, sow.in_scope.map(function (x) { return h('li', { text: x }); })));
      c.appendChild(h('h4', { text: 'SOW excludes' }));
      c.appendChild(h('ul', { class: 'list-plain x' }, (sow.exclusions || []).map(function (x) { return h('li', { text: x }); })));
    }
    if ((a.tickets || []).length) {
      c.appendChild(h('h4', { text: 'Open tickets' }));
      a.tickets.forEach(function (tk) { c.appendChild(h('div', { class: 'ticket' }, h('span', { class: 'id', text: tk.id }), h('span', { text: tk.title }), h('span', { class: 'st', text: tk.status + (tk.due ? ' · ' + tk.due.slice(5) : '') }))); });
    }
    if ((a.contacts || []).length) {
      c.appendChild(h('h4', { text: 'People' }));
      a.contacts.forEach(function (p2) { c.appendChild(h('div', { class: 'ticket' }, h('span', { text: p2.name }), h('span', { class: 'st', text: p2.role || '' }))); });
    }
  }

  // ------------------------------------------------------------------ overlays
  function show(id) { $(id).classList.remove('hidden'); }
  function hide(id) { $(id).classList.add('hidden'); }
  function anyOpen() { return ['palette', 'help', 'snooze', 'importDlg'].some(function (id) { return !$(id).classList.contains('hidden'); }); }
  function closeAll() { ['palette', 'help', 'snooze', 'importDlg'].forEach(hide); }
  function showSnooze() { if (S.sel) show('snooze'); }

  function commands() {
    var out = [];
    (S.inbox.splits || []).forEach(function (sp, i) { out.push({ k: 'Go to', t: sp.label, s: String(i + 1), run: function () { setSplit(sp.id); } }); });
    if (S.sel) {
      out.push({ k: 'Thread', t: 'Draft a reply', s: 'r', run: makeDraft });
      out.push({ k: 'Thread', t: 'Mark done', s: 'e', run: function () { setState('done'); } });
      out.push({ k: 'Thread', t: 'Snooze until tomorrow', s: 'h', run: function () { setState('snooze', 'tomorrow'); } });
      out.push({ k: 'Thread', t: 'Remind me if no reply', s: 'f', run: function () { setState('remind'); } });
    }
    out.push({ k: 'App', t: 'Refresh mail', s: '', run: refresh });
    out.push({ k: 'App', t: 'Keyboard shortcuts', s: '?', run: function () { show('help'); } });
    return out;
  }
  function paletteRender() {
    var q = $('paletteInput').value.trim().toLowerCase();
    var items = commands().filter(function (c) { return !q || (c.k + ' ' + c.t).toLowerCase().indexOf(q) >= 0; });
    if (q) {
      (S.inbox.accounts || []).forEach(function (a) { if (a.name.toLowerCase().indexOf(q) >= 0) items.push({ k: 'Account', t: a.name, s: a.risk, run: function () { S.account = a.name; S.filter = ''; var v = visible(); S.sel = v.length ? v[0].key : null; openSel(); render(); } }); });
      S.inbox.threads.forEach(function (t) {
        var hay = (t.subject + ' ' + t.from + ' ' + t.account + ' ' + t.summary + ' ' + t.snippet).toLowerCase();
        if (hay.indexOf(q) >= 0) items.push({ k: 'Thread', t: t.subject, s: t.from, run: function () { S.account = null; S.split = t.done ? 'done' : t.snoozed ? 'snoozed' : (t.splits[0] || 'other'); S.filter = ''; S.sel = t.key; openSel(); render(); } });
      });
      items.push({ k: 'Search', t: 'Filter the list by “' + q + '”', s: '', run: function () { S.filter = q; var v = visible(); S.sel = v.length ? v[0].key : null; openSel(); render(); } });
    }
    S.paletteItems = items.slice(0, 40);
    S.paletteSel = Math.min(S.paletteSel, Math.max(0, S.paletteItems.length - 1));
    var list = clear($('paletteList'));
    S.paletteItems.forEach(function (it, i) {
      list.appendChild(h('div', { class: 'pi' + (i === S.paletteSel ? ' sel' : ''), onclick: function () { runPalette(i); } },
        h('span', { class: 'k', text: it.k }), h('span', { class: 't', text: it.t }), h('span', { class: 's', text: it.s })));
    });
  }
  function runPalette(i) { var it = S.paletteItems[i]; closeAll(); if (it) it.run(); }
  function openPalette() { show('palette'); $('paletteInput').value = ''; S.paletteSel = 0; paletteRender(); $('paletteInput').focus(); }

  function refresh() {
    api('POST', 'refresh', {}).then(function () { toast('Refreshing…'); setTimeout(load, 600); }).catch(function (e) { toast(e.message); });
  }

  function move(d) {
    var v = visible(); if (!v.length) return;
    var i = v.map(function (x) { return x.key; }).indexOf(S.sel);
    i = i < 0 ? 0 : Math.max(0, Math.min(v.length - 1, i + d));
    S.sel = v[i].key; openSel(); renderList();
  }

  function onKey(e) {
    var tag = (e.target && e.target.tagName) || '';
    var typing = tag === 'INPUT' || tag === 'TEXTAREA';
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); return; }
    if (!$('palette').classList.contains('hidden')) {
      if (e.key === 'ArrowDown') { e.preventDefault(); S.paletteSel = Math.min(S.paletteItems.length - 1, S.paletteSel + 1); paletteRender(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); S.paletteSel = Math.max(0, S.paletteSel - 1); paletteRender(); }
      else if (e.key === 'Enter') { e.preventDefault(); runPalette(S.paletteSel); }
      else if (e.key === 'Escape') closeAll();
      return;
    }
    if (!$('snooze').classList.contains('hidden')) {
      var map = { '1': 'later', '2': 'tomorrow', '3': 'monday', '4': 'next_week' };
      if (map[e.key]) { closeAll(); setState('snooze', map[e.key]); }
      if (e.key === 'Escape') closeAll();
      return;
    }
    if (e.key === 'Escape') { if (anyOpen()) closeAll(); else if (typing) e.target.blur(); else if (S.filter || S.account) { S.filter = ''; S.account = null; var rows = visible(); S.sel = rows.length ? rows[0].key : null; openSel(); render(); } return; }
    if (typing || e.metaKey || e.ctrlKey || e.altKey || anyOpen()) return;
    var k = e.key;
    if (k === 'j' || k === 'ArrowDown') { e.preventDefault(); move(1); }
    else if (k === 'k' || k === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (k === 'e') setState('done');
    else if (k === 'u') { if (S.thread && S.thread.done) setState('undone'); else if (S.thread && S.thread.snoozed) setState('unsnooze'); }
    else if (k === 'h') showSnooze();
    else if (k === 'r') { e.preventDefault(); makeDraft(); }
    else if (k === 'f') setState(S.thread && S.thread.remind ? 'unremind' : 'remind');
    else if (k === 'c') { var ta = document.querySelector('#draftCard textarea'); var su = document.querySelector('#draftCard input'); if (ta) copyDraft(su ? su.value : '', ta.value); }
    else if (k === '/') { e.preventDefault(); openPalette(); }
    else if (k === '?') show('help');
    else if (/^[1-8]$/.test(k)) { var sp = (S.inbox.splits || [])[Number(k) - 1]; if (sp) setSplit(sp.id); }
  }

  function boot() {
    var m = /[#&]t=([^&]+)/.exec(location.hash || '');
    if (m) { S.token = decodeURIComponent(m[1]); try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* ignore */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
    if (!S.token) { fatal('Open the link printed in the terminal (it carries this session’s private key).'); return; }
    document.addEventListener('keydown', onKey);
    $('cmdBtn').addEventListener('click', openPalette);
    $('refreshBtn').addEventListener('click', refresh);
    $('paletteInput').addEventListener('input', function () { S.paletteSel = 0; paletteRender(); });
    $('importBtn').addEventListener('click', function () { $('importMsg').textContent = ''; $('importFile').value = ''; show('importDlg'); });
    $('importFile').addEventListener('change', function (ev) {
      var f = ev.target.files && ev.target.files[0]; if (!f) return;
      if (f.size > 3500000) { $('importMsg').textContent = 'That file is large: copy it into the my_data folder instead, then press refresh.'; return; }
      var rd = new FileReader();
      rd.onload = function () { api('POST', 'import', { name: f.name, text: String(rd.result) }).then(function (r) { $('importMsg').textContent = r.detail; if (r.ok) load(); }).catch(function (e2) { $('importMsg').textContent = e2.message; }); };
      rd.readAsText(f);
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-close]'), function (b) { b.addEventListener('click', closeAll); });
    Array.prototype.forEach.call(document.querySelectorAll('[data-until]'), function (b) { b.addEventListener('click', function () { closeAll(); setState('snooze', b.getAttribute('data-until')); }); });
    Array.prototype.forEach.call(document.querySelectorAll('.overlay'), function (o) { o.addEventListener('click', function (ev) { if (ev.target === o) closeAll(); }); });
    load().then(function () {
      if (!S.sel && S.inbox && S.inbox.ready) { var v = visible(); if (v.length) { S.sel = v[0].key; openSel(); renderList(); } }
    });
  }
  boot();
})();
