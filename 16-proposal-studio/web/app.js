/* Proposal Studio web UI. Vanilla JS, no dependencies.
 * Safety: API strings go in through textContent (h()); innerHTML is never used. The session token comes from the URL
 * fragment (#t=...), is kept in sessionStorage for this tab, and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'proposal-studio.session';
  var S = { token: '', view: 'list', status: null, list: null, cur: null, basis: null, tab: 'scope', hl: null, saving: null };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = String(v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : String(v));
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el) {
    for (var i = 1; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); continue; }
      el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    }
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function sym() { return (S.cur && S.cur.symbol) || '$'; }
  function money(v) { return sym() + Math.round(v || 0).toLocaleString('en-US'); }
  function day(iso, long) { if (!iso) return '–'; var d = new Date(iso.slice(0, 10) + 'T12:00:00Z'); return d.toLocaleDateString('en-US', long ? { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' } : { month: 'short', day: 'numeric', timeZone: 'UTC' }); }
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }
  function api(path, body) {
    var o = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'request failed'); return j; }); });
  }

  // ------------------------------------------------------------ shell
  function go(view, id) {
    S.epoch = (S.epoch || 0) + 1;
    S.view = view;
    if (view === 'edit') { S.cur = null; S.curId = id; location.hash = 'edit/' + id; } else location.hash = view;
    render();
  }
  function render() {
    Array.prototype.forEach.call(document.querySelectorAll('#nav button'), function (b) { b.classList.toggle('on', b.dataset.view === S.view || (S.view === 'edit' && b.dataset.view === 'list')); });
    var v = clear($('view')), acts = clear($('top-actions'));
    $('crumb').textContent = S.view === 'library' ? 'Pricing library' : S.view === 'edit' ? (S.cur ? S.cur.proposal.client : '') : 'Proposals';
    if (!S.status) return;
    if (S.view === 'list') { add(acts, h('button', { class: 'btn primary', text: '+ New proposal', onclick: openNew })); viewList(v); }
    else if (S.view === 'library') viewLibrary(v);
    else viewEdit(v, acts);
  }
  function renderMode() {
    var m = clear($('mode')), st = S.status;
    m.className = 'rail-foot ' + st.ai;
    add(m, h('i'), st.ai === 'live' ? 'Claude live' : st.ai === 'saved' ? 'Claude saved example' : 'Claude off', h('br'), st.demo ? 'Demo' : '');
  }

  // ------------------------------------------------------------ list
  function viewList(v) {
    if (!S.list) { api('proposals').then(function (j) { S.list = j.proposals; render(); }); return; }
    var tot = { draft: [0, 0], sent: [0, 0], won: [0, 0], lost: [0, 0] };
    S.list.forEach(function (p) { tot[p.status][0]++; tot[p.status][1] += p.value; });
    add(v, h('div', { class: 'pipe' }, ['draft', 'sent', 'won', 'lost'].map(function (k) {
      return h('div', {}, h('span', { text: k + ' · ' + tot[k][0] }), h('b', { text: money(tot[k][1]) }));
    })));
    var cards = h('div', { class: 'cards' }, h('button', { class: 'new-card', onclick: openNew }, h('b', { text: '+' }), 'New proposal from a brief', h('span', { class: 'sub', text: 'Paste call notes, a transcript or an email' })));
    S.list.forEach(function (p) {
      add(cards, h('div', { class: 'pcard', tabindex: 0, onclick: function () { go('edit', p.id); }, onkeydown: function (e) { if (e.key === 'Enter') go('edit', p.id); } },
        h('div', { class: 'thumb' }, h('small', { text: 'Proposal · ' + p.client }), h('h4', { text: p.title }), h('i')),
        h('div', { class: 'meta' }, h('span', { class: 'st st-' + p.status, text: p.status }), h('div', {}, h('div', { class: 'sub', text: (p.option ? p.option + ' · ' : '') + 'updated ' + day(p.updated) }),
          p.by_claude ? h('div', { class: 'sub', text: 'Drafted with Claude' }) : null), h('div', { class: 'val', text: money(p.value) }))));
    });
    add(v, cards);
  }

  // ------------------------------------------------------------ new
  function openNew() {
    var m = clear($('modal')); m.hidden = false;
    var client = h('input', { class: 'in', placeholder: 'Client name', maxlength: 120 });
    var title = h('input', { class: 'in', placeholder: 'Proposal title (optional)', maxlength: 160 });
    var contact = h('input', { class: 'in', placeholder: 'Who it goes to (optional)', maxlength: 200 });
    var brief = h('textarea', { placeholder: 'Paste the brief: call transcript, meeting notes or the client\'s email. The draft only uses what is written here.' });
    var go1 = h('button', { class: 'btn primary', text: 'Draft and price' });
    var dlg = h('div', { class: 'dialog' }, h('h2', { text: 'New proposal from a brief' }),
      h('p', { class: 'sub', text: 'Claude picks deliverables from your library and writes the first draft; your past projects set the days and the price.' }),
      h('div', { class: 'grid2f' }, h('div', {}, h('label', { class: 'f', text: 'Client' }), client), h('div', {}, h('label', { class: 'f', text: 'Title' }), title)),
      h('label', { class: 'f', text: 'Send to' }), contact, h('label', { class: 'f', text: 'Brief' }), brief,
      h('div', { class: 'acts' }, S.status.demo_brief ? h('button', { class: 'btn ghost', text: 'Use the demo brief (Copperline Fitness)', onclick: function () {
        brief.value = S.status.demo_brief; client.value = 'Copperline Fitness'; title.value = 'Copperline member booking platform';
        contact.value = 'Jess Romero <jess.romero@copperline.example>, Marco Diaz <marco.diaz@copperline.example>';
      } }) : null, h('button', { class: 'btn', text: 'Cancel', onclick: function () { m.hidden = true; } }), go1));
    go1.addEventListener('click', function () {
      go1.disabled = true; clear(go1); add(go1, h('span', { class: 'spin' }), ' Drafting…');
      api('proposals', { brief: brief.value, client: client.value, title: title.value, contact: contact.value }).then(function (v) {
        m.hidden = true; S.list = null; S.cur = v; S.curId = v.proposal.id; S.view = 'edit'; location.hash = 'edit/' + v.proposal.id; render(); toast('Draft ready');
      }).catch(function (e) { toast(e.message); go1.disabled = false; go1.textContent = 'Draft and price'; });
    });
    add(m, dlg);
    client.focus();
  }

  // ------------------------------------------------------------ editor
  function viewEdit(v, acts) {
    if (!S.cur || S.cur.proposal.id !== S.curId) { var id = S.curId, epoch = S.epoch; api('proposal/' + encodeURIComponent(id)).then(function (j) { if (S.view !== 'edit' || S.curId !== id || S.epoch !== epoch) return; S.cur = j; render(); }).catch(function (e) { if (S.view === 'edit' && S.curId === id && S.epoch === epoch) { toast(e.message); go('list'); } }); return; }
    var p = S.cur.proposal;
    var sel = h('select', { class: 'in', 'aria-label': 'Status' }, ['draft', 'sent', 'won', 'lost'].map(function (s) { var o = h('option', { value: s, text: 'Status: ' + s }); if (s === p.status) o.selected = true; return o; }));
    sel.style.width = 'auto';
    sel.addEventListener('change', function () { patch({ status: sel.value }); });
    add(acts, sel, h('button', { class: 'btn', text: 'Export HTML', onclick: exportHtml }), h('button', { class: 'btn primary', text: 'Print / PDF', onclick: function () { window.print(); } }));
    add(v, h('div', { class: 'editor' }, h('div', { class: 'paper-wrap' }, paper()), side()));
  }
  function patch(body, quiet) {
    var id = S.cur.proposal.id, epoch = S.epoch;
    return api('proposal/' + encodeURIComponent(id), body).then(function (j) { S.list = null; if (S.view !== 'edit' || S.curId !== id || S.epoch !== epoch) return; S.cur = j; render(); if (!quiet) toast('Saved'); })
      .catch(function (e) { toast(e.message); });
  }
  function level() { return S.cur.proposal.chosen || S.cur.pricing.recommended; }
  function paper() {
    var d = S.cur, p = d.proposal, pr = d.pricing;
    var doc = h('article', { class: 'paper', id: 'paper' });
    add(doc, h('div', { class: 'cover' }, h('div', { class: 'kicker', text: 'Proposal · ' + d.agency }), h('h1', { text: p.title }),
      h('div', { class: 'who' }, h('div', {}, h('b', { text: 'Prepared for' }), p.client, p.contact ? h('div', { text: p.contact }) : null),
        h('div', {}, h('b', { text: 'Prepared by' }), (d.prepared_by ? d.prepared_by + ', ' : '') + d.agency), h('div', {}, h('b', { text: 'Date' }), day(d.today, true)))));
    add(doc, sec('summary', 'Summary', h('p', { text: p.sections.summary })));
    if (p.goals.length) add(doc, sec('goals', 'What you told us you need', h('ul', {}, p.goals.map(function (g) { return h('li', { class: 'goal' }, g.text, g.quote ? h('q', { text: g.quote }) : null); }))));
    var inc = p.scope.filter(function (i) { return i.included; });
    var tbl = h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: 'Deliverable' }), h('th', { text: 'Phase' }), pr.options.map(function (o) { return h('th', { text: o.name }); }))));
    var tb = h('tbody');
    inc.forEach(function (i) {
      add(tb, h('tr', { class: S.hl === i.id ? 'hl' : null }, h('td', {}, h('b', { text: i.name }), h('div', { text: i.description })), h('td', { text: i.phase }),
        pr.options.map(function (o) { return h('td', { class: 'c', text: o.items.indexOf(i.id) >= 0 ? '✓' : '' }); })));
    });
    add(tbl, tb);
    add(doc, sec('scope', 'Scope', tbl));
    var tiers = h('div', { class: 'tiers' });
    pr.options.forEach(function (o) {
      add(tiers, h('div', { class: 'tier' + (o.level === pr.recommended ? ' rec' : '') + (o.level === p.chosen ? ' chosen' : '') },
        o.level === pr.recommended ? h('span', { class: 'badge', text: 'Recommended' }) : null, h('div', { class: 'tg', text: o.tag }), h('h3', { text: o.name }),
        h('div', { class: 'pr', text: money(o.price) }), h('div', { class: 'dt', text: o.items.length + ' deliverables · live ' + day(o.end, true) })));
    });
    add(doc, sec('investment', 'Investment', tiers, h('p', { text: 'Fixed price for the option you choose, including project management and a contingency based on our delivery record.' })));
    var lv = pr.options.filter(function (o) { return o.level === level(); })[0];
    if (lv) {
      var t0 = new Date(lv.phases[0].start).getTime(), t1 = new Date(lv.end).getTime() + 86400000;
      var g = h('div', { class: 'gantt' });
      lv.phases.forEach(function (ph) {
        var a = (new Date(ph.start).getTime() - t0) / (t1 - t0), b = (new Date(ph.end).getTime() + 86400000 - t0) / (t1 - t0);
        var bar = h('div', { class: 'br', text: day(ph.start) + ' – ' + day(ph.end) }); bar.style.left = (a * 100) + '%'; bar.style.width = ((b - a) * 100) + '%';
        add(g, h('div', { class: 'row' }, h('span', { text: ph.phase }), h('div', { class: 'tr' }, bar)));
      });
      add(doc, sec('timeline', 'Timeline (' + lv.name + ')', g, h('p', { text: 'Start ' + day(lv.start, true) + ', live ' + day(lv.end, true) + '.' })));
    }
    add(doc, sec('approach', 'How we will work', h('p', { text: p.sections.approach })));
    if (p.sections.assumptions) add(doc, sec('assumptions', 'Assumptions', h('p', { text: p.sections.assumptions })));
    add(doc, sec('terms', 'Terms', h('p', { text: p.sections.terms })));
    add(doc, sec('accept', 'Acceptance', h('p', { text: 'To go ahead, sign below and tell us which option you choose.' }),
      h('div', { class: 'sign' }, h('div', { text: 'For ' + p.client + ': name, signature, date' }), h('div', { text: 'For ' + d.agency + ': name, signature, date' }))));
    add(doc, h('div', { class: 'foot', text: d.agency + ' · ' + p.title }));
    return doc;
  }
  function sec(key, title) {
    var s = h('section', { class: S.hl === key ? 'hl' : null }, h('h2', { text: title }));
    for (var i = 2; i < arguments.length; i++) add(s, arguments[i]);
    return s;
  }
  function side() {
    var d = S.cur, p = d.proposal, pr = d.pricing, col = h('aside', { class: 'side' });
    var price = h('div', { class: 'card' }, h('h3', {}, 'Good · better · best', h('span', { class: 'r', text: 'click to choose' })), h('p', { class: 'headline', text: pr.headline }));
    var opts = h('div', { class: 'opts' });
    pr.options.forEach(function (o) {
      add(opts, h('div', { class: 'opt' + (o.level === pr.recommended ? ' rec' : '') + (o.level === p.chosen ? ' chosen' : ''), tabindex: 0,
        onclick: function () { patch({ chosen: p.chosen === o.level ? 0 : o.level }); } },
        h('b', {}, o.tag + ' · ' + o.name), h('span', { class: 'p', text: money(o.price) }),
        h('div', { class: 'f' }, h('span', { class: 'tag', text: o.total_days + ' days' }), h('span', { class: 'tag', text: 'live ' + day(o.end) }),
          o.fits_budget === null ? null : h('span', { class: 'tag ' + (o.fits_budget ? 'ok' : 'no'), text: o.fits_budget ? 'in budget' : 'over budget' }),
          o.fits_deadline === null ? null : h('span', { class: 'tag ' + (o.fits_deadline ? 'ok' : 'no'), text: o.fits_deadline ? 'meets deadline' : 'misses deadline' }),
          h('span', { class: 'tag', title: 'Margin at estimate / if it overruns like past projects', text: 'margin ' + Math.round(o.margin * 100) + '% / ' + Math.round(o.margin_if_overrun * 100) + '%' }))));
    });
    add(price, opts, h('p', { class: 'sub', text: 'Contingency ' + pr.contingency_why + ' Margins are for you only; they never appear on the proposal.' }));
    if (pr.unpriced.length) add(price, h('div', { class: 'note', text: 'No past project to price: ' + pr.unpriced.join(', ') + '. Enter days in Scope.' }));
    add(col, price);
    if (p.notes && p.notes.length) add(col, h('div', { class: 'card' }, h('h3', { text: 'Draft notes' }), p.notes.map(function (n) { return h('div', { class: 'note', text: n }); })));
    var card = h('div', { class: 'card' });
    var tabs = h('div', { class: 'tabs' });
    [['scope', 'Scope'], ['sections', 'Sections'], ['details', 'Details'], ['brief', 'Brief']].forEach(function (t) {
      add(tabs, h('button', { class: S.tab === t[0] ? 'on' : '', text: t[1], onclick: function () { S.tab = t[0]; render(); } }));
    });
    add(card, h('h3', {}, 'Edit', h('span', { class: 'r', text: p.by_claude ? 'drafted with Claude · checked' : 'keyword draft' })), tabs);
    if (S.tab === 'scope') scopeTab(card); else if (S.tab === 'sections') sectionsTab(card); else if (S.tab === 'details') detailsTab(card); else briefTab(card);
    add(col, card);
    return col;
  }
  function scopeTab(card) {
    var d = S.cur, p = d.proposal;
    p.scope.forEach(function (i) {
      var cb = h('input', { type: 'checkbox', 'aria-label': 'Include ' + i.name }); cb.checked = i.included;
      cb.addEventListener('change', function () { patch({ scope: [{ id: i.id, included: cb.checked }] }, true); });
      var tier = h('select', { 'aria-label': 'Option' }, [[1, 'Essentials'], [2, 'Plus'], [3, 'Complete']].map(function (t) { var o = h('option', { value: t[0], text: t[1] }); if (t[0] === i.tier) o.selected = true; return o; }));
      tier.addEventListener('change', function () { patch({ scope: [{ id: i.id, tier: parseInt(tier.value, 10) }] }, true); });
      var days = h('div', { class: 'days' });
      d.roles.forEach(function (role) {
        var inp = h('input', { type: 'number', min: 0, max: 500, step: 0.5, value: i.days[role] || 0, 'aria-label': role + ' days' });
        inp.addEventListener('change', function () {
          var nd = {}; d.roles.forEach(function (r) { nd[r] = i.days[r] || 0; }); nd[role] = parseFloat(inp.value) || 0;
          patch({ scope: [{ id: i.id, days: nd }] }, true);
        });
        add(days, h('label', { title: role }, role.split(' ')[0].slice(0, 3), inp));
      });
      add(card, h('div', { class: 'srow' + (i.included ? '' : ' off'), onmouseenter: function () { if (S.hl !== i.id) { S.hl = i.id; } } },
        h('div', { class: 'h' }, cb, h('b', { text: i.name }), tier), days,
        h('div', { class: 'basis' + (i.custom_days ? ' custom' : '') }, i.custom_days ? 'Edited by you · ' : (i.basis.length ? 'Median of ' + i.basis.length + ' past project(s): ' + i.basis.join(', ') + ' · ' : 'Never built before: estimate by hand · '),
          i.custom_days ? h('a', { href: '#', onclick: function (e) { e.preventDefault(); patch({ scope: [{ id: i.id, reset_days: true }] }); }, text: 'reset to median' }) : null,
          i.quote ? h('div', { text: '“' + i.quote + '”' }) : null)));
    });
    var have = {}; p.scope.forEach(function (i) { have[i.id] = 1; });
    var addSel = h('select', { class: 'in', 'aria-label': 'Add a deliverable' }, h('option', { value: '', text: '+ Add a deliverable from your library' }),
      d.library.filter(function (x) { return !have[x.id]; }).map(function (x) { return h('option', { value: x.id, text: x.name + (x.priced ? '' : ' (no history)') }); }));
    addSel.addEventListener('change', function () { if (addSel.value) patch({ scope: [{ id: addSel.value, add: true, tier: 2 }] }); });
    add(card, h('div', { class: 'srow' }, addSel), h('p', { class: 'sub', text: 'Roles: ' + d.roles.join(', ') + '. Days are actual days; the delivery lead\'s management time and contingency are added by the pricing rules.' }));
  }
  function sectionsTab(card) {
    var p = S.cur.proposal;
    [['summary', 'Summary'], ['approach', 'How we will work'], ['assumptions', 'Assumptions'], ['terms', 'Terms']].forEach(function (k) {
      var ta = h('textarea', { 'aria-label': k[1] }); ta.value = p.sections[k[0]] || '';
      ta.addEventListener('focus', function () { S.hl = k[0]; var el = document.querySelector('#paper .hl'); if (el) el.classList.remove('hl'); });
      ta.addEventListener('change', function () { var s = {}; s[k[0]] = ta.value; patch({ sections: s }); });
      add(card, h('label', { class: 'f', text: k[1] }), ta);
    });
  }
  function detailsTab(card) {
    var p = S.cur.proposal;
    function field(label, key, type) {
      var inp = h('input', { class: 'in', type: type || 'text', value: p[key] === 0 ? '' : (p[key] || '') });
      inp.addEventListener('change', function () { var b = {}; b[key] = type === 'number' ? (parseFloat(inp.value) || 0) : inp.value; patch(b); });
      return h('div', {}, h('label', { class: 'f', text: label }), inp);
    }
    add(card, field('Title', 'title'), field('Client', 'client'), field('Send to', 'contact'),
      h('div', { class: 'grid2f' }, field('Budget from', 'budget_low', 'number'), field('Budget to', 'budget_high', 'number')), field('Must be live by', 'deadline', 'date'));
    if (p.budget_quote) add(card, h('div', { class: 'note', text: 'Budget, in their words: “' + p.budget_quote + '”' }));
    if (p.deadline_quote) add(card, h('div', { class: 'note', text: 'Deadline, in their words: “' + p.deadline_quote + '”' }));
    add(card, h('div', { class: 'row-btns' }, h('button', { class: 'btn small', text: 'Delete proposal', onclick: function () {
      if (window.confirm('Delete this proposal? This only removes it from this computer.')) api('proposal/' + encodeURIComponent(p.id) + '/delete', {}).then(function () { S.list = null; go('list'); });
    } })));
  }
  function briefTab(card) {
    var pre = h('div', { class: 'note', text: S.cur.proposal.brief }); pre.style.whiteSpace = 'pre-wrap'; pre.style.borderColor = 'var(--line2)';
    add(card, h('p', { class: 'sub', text: 'The draft only uses what is written here. Every quote in the draft was checked word for word against it.' }), pre);
  }
  function exportHtml() {
    var css = Array.prototype.map.call(document.styleSheets, function (ss) {
      try { return Array.prototype.map.call(ss.cssRules, function (r) { return r.cssText; }).join('\n'); } catch (e) { return ''; }
    }).join('\n');
    var doc = $('paper').cloneNode(true);
    Array.prototype.forEach.call(doc.querySelectorAll('.hl'), function (el) { el.classList.remove('hl'); });
    var html = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>' + esc(S.cur.proposal.title) + '</title><style>' + css +
      ' body{background:#fff} .paper{box-shadow:none;margin:0 auto}</style></head><body>' + doc.outerHTML + '</body></html>';
    var a = h('a', { href: URL.createObjectURL(new Blob([html], { type: 'text/html' })), download: S.cur.proposal.title.replace(/[^A-Za-z0-9 _-]/g, '') + '.html' });
    document.body.appendChild(a); a.click(); a.remove(); toast('Exported');
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  // ------------------------------------------------------------ library
  function viewLibrary(v) {
    if (!S.basis) { api('basis').then(function (j) { S.basis = j; render(); }); return; }
    var b = S.basis;
    var t = h('table', { class: 't' }, h('thead', {}, h('tr', {}, h('th', { text: 'Deliverable' }), h('th', { text: 'Usual option' }), h('th', { class: 'r', text: 'Median days' }), h('th', { text: 'By role' }), h('th', { text: 'From' }))));
    var tb = h('tbody');
    b.deliverables.forEach(function (d) {
      var total = Object.keys(d.days).reduce(function (a, k) { return a + d.days[k]; }, 0);
      add(tb, h('tr', {}, h('td', {}, h('b', { text: d.name }), h('div', { class: 'sub', text: d.phase + ' · ' + d.id })), h('td', { text: ['', 'Essentials', 'Plus', 'Complete'][d.tier] }),
        h('td', { class: 'r num', text: total ? total : '–' }), h('td', { class: 'sub', text: Object.keys(d.days).map(function (k) { return k + ' ' + d.days[k]; }).join(' · ') || 'no history yet' }),
        h('td', { class: 'sub', text: d.projects.length ? d.projects.length + ' project(s)' : '–' })));
    });
    add(t, tb);
    var left = h('div', { class: 'card' }, h('h3', {}, 'Deliverables and their real days', h('span', { class: 'r', text: 'median of actual days on your past projects' })), t);
    var past = h('div', { class: 'card' }, h('h3', {}, 'Past projects', h('span', { class: 'r', text: 'contingency ' + b.contingency_pct + '%' })), h('p', { class: 'sub', text: b.contingency_why }));
    var max = Math.max.apply(null, b.past.map(function (r) { return Math.abs(r.overrun_pct); }).concat([1]));
    b.past.forEach(function (r) {
      var bar = h('i'); bar.style.width = (100 * Math.max(0, r.overrun_pct) / max) + '%';
      add(past, h('div', { class: 'srow' }, h('div', { class: 'h' }, h('b', { text: r.name }), h('span', { class: 'num', text: (r.overrun_pct >= 0 ? '+' : '') + r.overrun_pct + '%' })),
        h('div', { class: 'sub', text: 'estimated ' + r.estimated + ' days, actual ' + r.actual + ' days' }), h('div', { class: 'bar' }, bar)));
    });
    var rates = h('div', { class: 'card' }, h('h3', { text: 'Rate card' }), h('table', { class: 't' }, h('tbody', {}, b.roles.map(function (r) {
      return h('tr', {}, h('td', { text: r.role }), h('td', { class: 'r num', text: '$' + r.rate + '/day' }), h('td', { class: 'r sub', text: r.people + ' people' }));
    }))), h('p', { class: 'sub', text: 'Management adds ' + b.management_pct + '% of the other days for the delivery lead.' }));
    var imp = h('div', { class: 'card' }, h('h3', { text: 'Import your library' }), h('p', { class: 'sub', text: 'deliverables.csv, rate_card.csv, past_projects.csv and past_items.csv (actual days per deliverable and role). Saved to my_data/ on this computer.' }));
    var input = h('input', { type: 'file', multiple: true, accept: '.csv,.json', hidden: true });
    var drop = h('div', { class: 'drop', tabindex: 0, text: 'Drop the CSV files here, or click to choose' });
    drop.addEventListener('click', function () { input.click(); });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', function () { drop.classList.remove('over'); });
    drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); });
    input.addEventListener('change', function () { upload(input.files); });
    add(imp, drop, input, h('div', { class: 'files' }, S.status.templates.map(function (f) { return h('a', { href: '/templates/' + f, download: f, text: f }); })));
    add(v, h('div', { class: 'lib' }, left, h('div', { style: null, class: 'side' }, rates, past, imp)));
  }
  function upload(list) {
    var arr = Array.prototype.slice.call(list || []), out = {}, n = 0;
    arr.forEach(function (f) {
      var r = new FileReader();
      r.onload = function () { out[f.name.toLowerCase()] = String(r.result); if (++n === arr.length) api('import', { files: out }).then(function (j) { toast(j.detail); S.basis = null; S.list = null; S.cur = null; boot(); }); };
      r.readAsText(f);
    });
  }

  // ------------------------------------------------------------ boot
  function boot() {
    api('status').then(function (st) { S.status = st; renderMode(); if (!st.library_size && S.view === 'list') S.view = 'library'; render(); });
  }
  function init() {
    var m = location.hash.match(/t=([A-Za-z0-9_\-]+)/);
    try { if (m) sessionStorage.setItem(TOKEN_KEY, m[1]); S.token = m ? m[1] : (sessionStorage.getItem(TOKEN_KEY) || ''); } catch (e) { S.token = m ? m[1] : ''; }
    var rest = location.hash.replace(/^#/, '').replace(/[?&]?t=[A-Za-z0-9_\-]+/, '').split('?')[0], parts = rest.split('/');
    if (parts[0] === 'edit' && parts[1]) { S.view = 'edit'; S.curId = decodeURIComponent(parts[1]); S.tab = parts[2] || 'scope'; }
    else if (parts[0] === 'library') S.view = 'library';
    if (m) history.replaceState(null, '', location.pathname + '#' + (rest || 'list'));
    Array.prototype.forEach.call(document.querySelectorAll('#nav button'), function (b) { b.addEventListener('click', function () { go(b.dataset.view); }); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') $('modal').hidden = true; });
    if (!S.token) { add(clear($('view')), h('div', { class: 'empty' }, h('h2', { text: 'Open the link from the terminal' }), h('p', { text: 'It contains this session\'s private key.' }))); return; }
    boot();
  }
  init();
})();
