// 阅读窗口的批注部分：段下批注卡片、引文高亮、新建（含选区批注、跨段）、编辑、删除、追问（再改）、接受、
// 历史批注折叠与轮次 / 状态显示筛选、待处理跳转（窗口键 j / k）、收起全部批注（n）、写批注（c）。
// 一切都限定在本窗口（root 内查找、窗口内滚动），数据来自同一论文共用的 Review 仓（review.js）：
// 一个窗口改了批注，同一论文的其他窗口随事件 'review' 一起重画。
'use strict';
(function () {
  const K = window.WmKeys;
  K.registerApp('KeyJ', '下一条已提交的待处理批注');
  K.registerApp('KeyK', '上一条已提交的待处理批注');
  K.registerApp('KeyN', '收起 / 展开全部批注');
  K.registerApp('KeyC', '写批注：有选中文字就批注选区，否则批注当前段（最近跳到或悬停的段，否则窗口顶部那段）');
  const { statusNames: STATUS_NAME, displayStatus } = window.Review;
  const NV_ROUNDS = { focus: '本轮 + 待处理', cur: '仅本轮', all: '全部轮次' };
  const LOCK_SVG = '<svg viewBox="0 0 16 16" width="11" height="11" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M5.6 7V5.3a2.4 2.4 0 0 1 4.8 0V7" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
  const Q = () => window.Quote;
  const pidOf = (row) => row.id || row.key;
  const pad = (n) => String(n).padStart(2, '0');

  const fmtTime = (value) => window.Tiling.env.fmtTime(value);
  // 当天的时间只显示时分。
  function fmtShort(value) {
    const d = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
    if (Number.isNaN(d.getTime()) || d.toDateString() !== new Date().toDateString()) return fmtTime(value);
    return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  const firstLine = (s, n = 46) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n) + '…' : t; };
  const newRequestId = () => (crypto.randomUUID ? crypto.randomUUID() : 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12));
  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // “收起全部批注”是全局偏好，作用于所有窗口。
  function setCollapsed(on) {
    document.body.classList.toggle('notes-collapsed', on);
    window.Tiling.env.prefs.set('notesCollapsed', on);
    window.Tiling.env.emit('notesCollapsed', on);
  }

  window.DocNotes = function DocNotes(win) {
    const { env, root, scroller } = win;
    const store = () => env.review(win.pid);
    const esc = env.esc;
    let byPara = new Map();     // 段落编号 → 根批注
    let childrenOf = new Map(); // 根批注 → 追问
    let roots = [];
    let sticky = null;          // 点选粘住的批注
    let hover = null;           // 悬停的批注
    // 批注显示：轮次 + 状态（默认“本轮 + 待处理”，偏好记在本浏览器）；被筛掉的在段落旁留一行“历史批注 n”。
    const NV = { round: 'focus', status: '', reveal: new Set(), hist: new Set() };
    const saved = env.prefs.get('noteFilter', null);
    if (saved && typeof saved === 'object') {
      if (typeof saved.round === 'string' || typeof saved.round === 'number') NV.round = String(saved.round);
      if (STATUS_NAME[saved.status]) NV.status = saved.status;
    }

    // ---------------------------------------------------------------- 数据
    function index() {
      const notes = store().notesOf(win.doc);
      roots = window.Review.orderedRoots(notes, win.data.rows);
      byPara = new Map();
      childrenOf = new Map();
      for (const n of roots) {
        if (!byPara.has(n.anchor)) byPara.set(n.anchor, []);
        byPara.get(n.anchor).push(n);
      }
      for (const n of notes) {
        if (!n.parent_id) continue;
        if (!childrenOf.has(n.parent_id)) childrenOf.set(n.parent_id, []);
        childrenOf.get(n.parent_id).push(n);
      }
    }
    const editable = (note) => store().editable(note);
    const curRoundNo = () => (store().currentRound() || {}).round;
    function noteMatches(n) {
      let ok;
      if (NV.round === 'focus') ok = n.round === curRoundNo() || n.status === 'open';
      else if (NV.round === 'cur') ok = n.round === curRoundNo();
      else if (NV.round === 'all') ok = true;
      else ok = n.round === Number(NV.round);
      return ok && (!NV.status || displayStatus(n) === NV.status);
    }
    const noteVisible = (n) => NV.reveal.has(n.id) || noteMatches(n);
    const noteStale = (note, row) => ['zh', 'en'].some((l) => note[l + '_sha'] && row[l] && row[l].sha && note[l + '_sha'] !== row[l].sha);
    const findNote = (id) => roots.find((n) => n.id === +id);
    const rowElOfNote = (n) => n.anchor ? win.rowElOf(n.anchor) : root.querySelector('.orphan-notes');
    const noteEl = (id) => root.querySelector(`.note[data-id="${id}"]`);
    // 告诉其他部件（如旁注 doc-rail.js）：批注卡变了（notesChanged）、焦点变了（noteFocus(id, sticky)）。
    const tell = (hook, ...args) => { for (const p of win.parts()) if (p[hook]) p[hook](...args); };

    // ---------------------------------------------------------------- 卡片
    function replyHtml(note) {
      if (!note.reply && !note.declined) return '';
      const by = note.reply_by ? esc(note.reply_by) + ' ' : '';
      const label = note.declined ? '<span class="tagchip">未采纳</span>' : '';
      const reply = note.reply || '';
      const long = reply.length > 140;
      return `<div class="note-reply${long ? ' clamp' : ''}"><span class="who">${by}回复</span>${label}${esc(reply)}</div>` +
        (long ? '<button class="link reply-more" type="button">展开回复</button>' : '');
    }
    const aiAuthorHtml = (note) => note.author === 'user' ? '' : `<span class="chip ai-author">AI · ${esc(note.author)}</span>`;
    const isBrief = () => win.pid === '_briefs';
    const roundLabel = (r) => (isBrief() ? '' : ` · 第 ${r} 轮`);
    function threadHtml(note) {
      return (childrenOf.get(note.id) || []).map((k) =>
        `<div class="note-child st-${k.status}${k.author !== 'user' ? ' ai-note' : ''}" data-cid="${k.id}"><div class="nc-meta"><span class="chip st-${k.status}">${STATUS_NAME[k.status] || k.status}</span>` +
        aiAuthorHtml(k) +
        `<span>#${k.id} · 追问${roundLabel(k.round)} · ${fmtTime(k.created_at)}</span><span class="grow"></span>` +
        (editable(k) ? '<button class="link danger act-del-child" type="button">删除</button>' : '') + '</div>' +
        `<div class="note-text">${esc(k.text)}</div>${replyHtml(k)}</div>`).join('');
    }
    // 卡片底行：左边是标签与提示，右边是接受 / 再改与其他部分的按钮（如“改前 / 改后”）。
    function threadActionsHtml(note, extras) {
      const judge = displayStatus(note) === 'replied'
        ? '<button class="btn small act-accept" type="button" title="接受并完结整串批注">接受</button>' +
          '<button class="btn small act-redo" type="button" title="追问或要求再改：作为这条批注的子回复，状态回到待处理">再改</button>' : '';
      const more = win.parts().map((p) => (p.noteActions ? p.noteActions(note) : '')).join('');
      return `<div class="note-actions">${extras}<span class="grow"></span>${judge}${more}</div>`;
    }
    function noteHtml(note, row, hist = false) {
      const tools = editable(note)
        ? '<span class="note-tools"><button class="link act-edit" type="button">编辑</button><button class="link danger act-delete" type="button">删除</button></span>'
        : `<span class="chip locked" title="本轮已提交，批注只读；可另加新批注">${LOCK_SVG}已提交</span>`;
      const multi = (note.para_ids || []).length > 1
        ? `<span class="chip span" title="${esc(note.para_ids.join('、'))}">跨 ${note.para_ids.length} 段</span>` : '';
      const stale = !row ? '' : (note.para_id === note.anchor && noteStale(note, row) ? '<span class="chip stale" title="批注之后这一段已经修改">段落已改</span>' : '') +
        (note.quote ? '<span class="chip stale quote-missing" title="引文在当前段落中找不到（段落可能已改）">引文未在段中</span>' : '');
      const tags = (note.tags || []).map((t) => `<span class="tagchip">${esc(t)}</span>`).join('');
      const extras = (tags ? `<span class="note-tags">${tags}</span>` : '') + (multi || stale ? `<span class="flags">${multi}${stale}</span>` : '');
      const status = displayStatus(note);
      return `<article class="note st-${status}${hist ? ' hist' : ''}${note.author !== 'user' ? ' ai-note' : ''}" data-id="${note.id}">` +
        `<div class="note-meta"><span class="chip st-${status}">${STATUS_NAME[status] || status}</span>` +
        aiAuthorHtml(note) +
        (hist ? '<span class="chip hist-tag" title="被当前筛选隐藏的历史批注">历史</span>' : '') +
        `<span class="when" title="${esc(fmtTime(note.created_at))}">#${note.id}${roundLabel(note.round)} · ${fmtShort(note.created_at)}</span><span class="grow"></span>${tools}</div>` +
        (row ? '' : `<div class="note-origin">原段落已删除 · <span>${esc(note.para_ids.join('、'))}</span></div>`) +
        (note.quote ? `<blockquote>${esc(note.quote)}</blockquote>` : '') +
        `<div class="note-text">${esc(note.text)}</div>${replyHtml(note)}${threadHtml(note)}${threadActionsHtml(note, extras)}</article>`;
    }

    // 一段的批注区：可见的卡片 +（展开历史时）折叠的历史卡片；编辑框保留；计数徽标；引文高亮。
    function renderNotes(el) {
      const pid = el.dataset.pid;
      const row = pid ? win.rowOf(el) : null;
      const list = byPara.get(pid) || [];
      const box = el.querySelector(':scope > .notes');
      const editor = box.querySelector('.note-editor');
      const shown = list.filter(noteVisible);
      const hidden = list.filter((n) => !noteVisible(n));
      const histOpen = NV.hist.has(pid);
      box.innerHTML = shown.map((n) => noteHtml(n, row)).join('') + (histOpen ? hidden.map((n) => noteHtml(n, row, true)).join('') : '');
      if (editor) {
        box.appendChild(editor);
        const art = editor.dataset.noteId && box.querySelector(`.note[data-id="${editor.dataset.noteId}"]`);
        if (art) art.hidden = true;
      }
      el.classList.toggle('has-notes', list.length > 0);
      const hist = el.querySelector('.hist-count');
      hist.hidden = hidden.length === 0;
      if (hidden.length) {
        const by = {};
        hidden.forEach((n) => { const s = displayStatus(n); by[s] = (by[s] || 0) + 1; });
        hist.textContent = `${histOpen ? '▾' : '▸'} 历史批注 ${hidden.length}`;
        hist.title = '被当前筛选隐藏：' + Object.entries(by).map(([k, v]) => `${STATUS_NAME[k] || k} ${v}`).join('、') + '；点击展开或收起';
      }
      const badge = el.querySelector('.note-count');
      badge.hidden = shown.length === 0;
      badge.textContent = `批注 ${shown.length}`;
      badge.title = `${list.length} 条批注（待处理 ${list.filter((n) => displayStatus(n) === 'open').length}）；点击展开或收起本段批注`;
      if (row) applyMarks(el, list);
      tell('notesChanged');
    }

    // 平板两格各自的批注导航，不借用顶栏的焦点目标。
    const nav = document.createElement('span');
    nav.className = 'doc-pending';
    const seg = win.host.tools.querySelector('.seg');
    if (seg) seg.before(nav); else win.host.tools.append(nav);
    function noteCommands() {
      const { open, replied } = store().pending(win.doc);
      const items = [];
      if (open) {
        items.push({ label: `上一条待处理批注（共 ${open} 条）`, short: '↑', count: open, run: () => jumpNotes(-1, 'open') },
          { label: `下一条待处理批注（共 ${open} 条）`, short: '↓', run: () => jumpNotes(1, 'open') });
      }
      if (replied) items.push({ label: `下一条待确认批注（共 ${replied} 条）`, short: `待确认 ${replied}`, run: () => jumpNotes(1, 'replied') });
      return items;
    }
    function renderNav() {
      nav.replaceChildren();
      for (const item of noteCommands()) {
        if (item.count) nav.append(`待处理批注 ${item.count}`);
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'ib';
        b.setAttribute('aria-label', item.label);
        b.textContent = item.short;
        b.onclick = item.run;
        nav.append(b);
      }
    }

    // 文末单独分组，不作为正文行参与已读、段落筛选或旁注排版。无锚点的组用 undefined 作键。
    function renderOrphans() {
      const list = byPara.get(undefined);
      let section = root.querySelector('.orphan-notes');
      if (!list) { section?.remove(); return; }
      if (!section) {
        section = document.createElement('section');
        section.className = 'orphan-notes';
        section.innerHTML = `<header><h3></h3>${countHtml}</header><div class="notes"></div>`;
        root.append(section);
      }
      section.querySelector('h3').textContent = `原段落已删除的批注（${list.length}）`;
      renderNotes(section);
    }

    function rerenderAll() {
      index();
      renderNav();
      for (const el of win.rowEls()) renderNotes(el);
      renderOrphans();
      win.applyFilters();
      if (sticky != null && !noteEl(sticky)) setActive(null, { force: true });
    }

    // ---------------------------------------------------------------- 引文高亮
    function quoteRoots(rowEl, lang) {
      const langs = lang === 'zh' || lang === 'en' ? [lang] : ['zh', 'en'];
      return langs.map((l) => rowEl.querySelector(`.cells > .cell[data-lang="${l}"] > .content, .heading-cells > [data-lang="${l}"]`)).filter(Boolean);
    }
    const contentRoots = (rowEl) => rowEl.querySelectorAll('.cells > .cell > .content, .heading-cells > [data-lang]');

    // 先标长引文、后标短引文：重叠时短的在内层。找不到时卡片标“引文未在段中”；双栏时卡片落在引文那一栏下。
    function applyMarks(rowEl, list) {
      contentRoots(rowEl).forEach((r) => Q().clear(r));
      const ordered = list.filter((n) => n.quote).sort((a, b) => b.quote.length - a.quote.length || a.id - b.id);
      for (const note of ordered) {
        let found = null;
        for (const r of quoteRoots(rowEl, note.lang)) {
          const hit = Q().find(r, note.quote);
          if (!hit) continue;
          const ms = Q().wrap(hit, 'qmark', String(note.id));
          if (!noteVisible(note)) ms.forEach((m) => m.classList.add('dim'));
          found = r.closest('[data-lang]').dataset.lang;
          break;
        }
        const art = rowEl.querySelector(`.note[data-id="${note.id}"]`);
        if (art) {
          art.classList.toggle('no-quote-match', !found);
          art.classList.toggle('q-en', found === 'en' || (!found && note.lang === 'en'));
        }
      }
      for (const note of list) {
        const art = !note.quote && rowEl.querySelector(`.note[data-id="${note.id}"]`);
        if (art) art.classList.toggle('q-en', note.lang === 'en');
      }
    }
    function markLive(rowEl, lang, quote) {
      contentRoots(rowEl).forEach((r) => Q().clear(r, true));
      if (!quote) return;
      for (const r of quoteRoots(rowEl, lang)) {
        const hit = Q().find(r, quote);
        if (hit) { Q().wrap(hit, 'qmark live', 'live'); return; }
      }
    }
    const marksFor = (id) => [...root.querySelectorAll(`mark.qmark[data-note="${id}"]`)].concat(
      [...root.querySelectorAll('.math.qmark-math')].filter((m) => (m.dataset.notes || '').split(' ').includes(String(id))));
    const quoteLen = (id) => ((findNote(id) || {}).quote || '').length;
    // 指针下的全部引文批注，从最内层（最短）到最外层。
    function notesAt(target) {
      const ids = [];
      for (let m = target.closest('mark.qmark:not(.live)'); m; m = m.parentElement && m.parentElement.closest('mark.qmark:not(.live)')) ids.push(m.dataset.note);
      const math = target.closest('.math.qmark-math');
      if (math) ids.push(...(math.dataset.notes || '').split(' ').filter((x) => x && x !== 'live').sort((a, b) => quoteLen(a) - quoteLen(b)));
      return [...new Set(ids)];
    }

    // ---------------------------------------------------------------- 批注焦点（悬停 / 点选粘住）
    function setActive(id, { sticky: stick = false, force = false } = {}) {
      if (!force && !stick && sticky != null) return;
      if (stick || force) sticky = stick ? id : null;
      hover = id;
      root.querySelectorAll('.note.active, mark.qmark.active, .math.qmark-math.active').forEach((x) => x.classList.remove('active'));
      root.querySelectorAll('.row.linked').forEach((r) => r.classList.remove('linked'));
      const art = id != null && noteEl(id);
      if (art) {
        art.classList.add('active');
        marksFor(id).forEach((m) => m.classList.add('active'));
        art.closest('.row')?.classList.add('linked');
      }
      tell('noteFocus', art ? id : null, sticky);
    }
    // 把元素滚到窗口中部（不在可见区内才滚）。
    function ensureVisible(el) {
      if (!el) return;
      const r = el.getBoundingClientRect();
      const box = scroller.getBoundingClientRect();
      const top = box.top + 12;
      const bottom = box.bottom - 24;
      if (r.top >= top && r.bottom <= bottom) return;
      win.goTo(el, (top + bottom) / 2 - Math.min(r.height, 200) / 2 - box.top, !reducedMotion());
    }
    // 点一条批注：粘住，滚到引文（不在视野内时），闪一下段落与引文。
    function focusNote(id) {
      const art = noteEl(id);
      if (!art) return;
      setActive(+id, { sticky: true });
      const row = art.closest('.doc-root > .row');
      if (!row) { ensureVisible(art); win.flash(art); return; }
      const marks = marksFor(id);
      ensureVisible(marks[0] || row);
      win.flash(row);
      marks.forEach((m) => win.flash(m, 'pulse'));
    }
    // 被当前筛选隐藏的批注临时显示出来（点高亮、跳转时）。
    function revealNote(id, message = true) {
      const n = findNote(id);
      if (!n || noteVisible(n)) return false;
      NV.reveal.add(n.id);
      const el = rowElOfNote(n);
      if (el) renderNotes(el);
      if (message) env.toast(`已切换显示：这条批注被当前筛选隐藏（第 ${n.round} 轮，${STATUS_NAME[displayStatus(n)] || n.status}）`);
      return true;
    }
    // 点正文里的高亮：对应卡片（必要时先临时显示）滚入视野并闪一下。
    function focusFromMark(id, rowEl) {
      revealNote(id);
      if (document.body.classList.contains('notes-collapsed')) rowEl.classList.add('notes-open');
      const art = noteEl(id);
      if (!art) return false;
      setActive(+id, { sticky: true });
      ensureVisible(art);
      win.flash(art);
      return true;
    }

    function showNote(id) {
      const n = findNote(id);
      if (!n) return;
      const el = rowElOfNote(n);
      if (el.hidden) { env.toast('该批注所在段落被筛选隐藏，请先清除筛选'); return; }
      win.reveal(el);
      revealNote(n.id, false);
      if (document.body.classList.contains('notes-collapsed')) el.classList.add('notes-open');
      focusNote(n.id);
    }

    // 按正文顺序跳转：从粘住的批注（没有时从窗口顶部）出发，到头循环。
    function jumpNotes(dir, status) {
      if (!win.data || !env.isVisible(win.id)) return;
      const label = STATUS_NAME[status];
      const list = roots.filter((n) => displayStatus(n) === status && (status !== 'open' || isBrief() || !editable(n)));
      if (!list.length) { env.toast(`没有${label}的批注`); return; }
      let k = sticky != null ? list.findIndex((n) => n.id === +sticky) : -1;
      if (k >= 0) k = (k + dir + list.length) % list.length;
      else {
        const line = scroller.scrollTop;
        const y = (n) => { const el = rowElOfNote(n); return el ? win.offsetIn(el) : -1; };
        k = dir > 0 ? list.findIndex((n) => y(n) > line + 4) : list.map(y).findLastIndex((v) => v >= 0 && v < line - 4);
        if (k < 0) k = dir > 0 ? 0 : list.length - 1;
      }
      const n = list[k];
      env.toast(`${label} ${k + 1}/${list.length}：#${n.id}`);
      showNote(n.id);
    }

    // ---------------------------------------------------------------- 编辑框
    function closeEditor(form) {
      const box = form.parentElement;
      const id = form.dataset.noteId;
      form.remove();
      const art = id && box.querySelector(`.note[data-id="${id}"]`);
      if (art) art.hidden = false;
      const rowEl = box.parentElement;
      rowEl.classList.remove('has-editor');
      markLive(rowEl, null, '');
      tell('notesChanged');
    }

    function editorHtml(el, note, captured, paras) {
      const where = el.dataset.pid && !el.dataset.pid.startsWith('h:') ? el.dataset.pid : '';
      const spanHint = !note && paras.length > 1 ? `<div class="ed-span">跨 ${paras.length} 段：${esc(paras.join('、'))}</div>` : '';
      return `<div class="ed-head sheet-grab">` +
        `<div class="ed-title">${note ? `编辑批注 #${note.id}` : '新批注'}${where ? `<span class="ed-sub">${esc(where)}</span>` : ''}</div>` +
        '</div>' + spanHint +
        (captured ? `<blockquote class="ed-quote" title="引文（选中的文字）">${esc(captured)}</blockquote>` : '');
    }

    // 只有一个文本框；引文取自选中的文字（编辑时沿用原引文）。本窗口里内容为空的其他编辑框先关掉。
    function openEditor(el, { lang = null, quote = '', note = null, paras = [] } = {}) {
      root.querySelectorAll('.note-editor').forEach((f) => { if (!f.querySelector('textarea').value.trim()) closeEditor(f); });
      const box = el.querySelector(':scope > .notes');
      const existing = box.querySelector('.note-editor');
      if (existing) closeEditor(existing);
      const captured = note ? note.quote || '' : quote || '';
      const form = document.createElement('form');
      form.className = 'note-editor';
      if (note) form.dataset.noteId = note.id;
      form.dataset.quote = captured;
      form.dataset.paras = JSON.stringify(note ? [] : paras);
      form.innerHTML = editorHtml(el, note, captured, paras);
      if (note) { const art = box.querySelector(`.note[data-id="${note.id}"]`); if (art) art.hidden = true; }
      form.classList.toggle('q-en', (note ? note.lang : lang) === 'en');
      box.appendChild(form);
      el.classList.add('has-editor');
      const text = window.Composer(form, {
        label: '批注内容', placeholder: '写批注…', action: '保存', value: note ? note.text : '',
        cancel: () => closeEditor(form),
      });
      form.addEventListener('submit', (ev) => { ev.preventDefault(); saveNote(el, form, note); });
      if (!note && captured) markLive(el, lang || 'auto', captured);
      tell('notesChanged');
      // 触屏上编辑框是贴底的面板（shell.css），不滚动：滚动会把整页（顶栏）推出屏幕。
      const touch = env.mode() !== 'desk';
      text.focus({ preventScroll: touch });
      if (!touch) form.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      text.setSelectionRange(text.value.length, text.value.length);
    }

    async function saveNote(el, form, note) {
      if (form.dataset.saving) return;  // 提交中：忽略重复点击与回车
      const text = form.querySelector('textarea').value;
      if (!text.trim()) { env.toast('批注内容不能为空', true); return; }
      const buttons = form.querySelectorAll('button');
      form.dataset.saving = '1';
      buttons.forEach((b) => { b.disabled = true; });
      try {
        if (note) {
          await env.api(`papers/${win.pid}/annotations/${note.id}`, { method: 'PATCH', body: { text } });
        } else {
          // 同一内容的重试沿用同一个请求 ID；内容改了才换新 ID。
          if (!form.dataset.rid || form.dataset.ridText !== text) { form.dataset.rid = newRequestId(); form.dataset.ridText = text; }
          const row = win.rowOf(el);
          const body = { doc: win.doc, text, quote: form.dataset.quote || null, para_id: pidOf(row), zh_sha: row.zh && row.zh.sha,
                         en_sha: row.en && row.en.sha, client_request_id: form.dataset.rid };
          const paras = JSON.parse(form.dataset.paras || '[]');
          if (paras.length > 1) body.para_ids = paras;
          try {
            await env.api(`papers/${win.pid}/annotations`, { method: 'POST', retries: 2, timeoutMs: 15000, body });
          } catch (err) {
            if (!err.network || !env.drafts) throw err;
            // 网络失败：暂存到本浏览器，恢复后用原请求 ID 补发（drafts.js，顶栏“待发送”）
            env.drafts.add({ pid: win.pid, rid: form.dataset.rid, body, text: firstLine(text), at: Date.now() });
            closeEditor(form);
            env.toast('网络失败，批注已暂存，恢复后自动补发（顶栏“待发送”）', true);
            return;
          }
        }
        closeEditor(form);
        if (document.body.classList.contains('notes-collapsed')) el.classList.add('notes-open');
        await store().refreshNotes();
        env.toast(note ? '批注已更新' : '批注已保存');
      } catch (err) {
        env.toast(err.message, true);
        delete form.dataset.saving;
        buttons.forEach((b) => { b.disabled = false; });
      }
    }

    // 删除、接受：请求成功后刷新共用数据（所有窗口重画）。
    async function act(path, method, message) {
      try {
        await env.api(`papers/${win.pid}/annotations/${path}`, { method });
        await store().refreshNotes();
        env.toast(message);
      } catch (err) { env.toast(err.message, true); }
    }
    const deleteNote = (id) => { if (window.confirm(`删除批注 #${id}？`)) act(String(id), 'DELETE', '批注已删除'); };
    const acceptThread = (id) => act(`${id}/accept`, 'POST', '批注已完结');

    // 再改：追问作为子回复挂在原批注下，原批注回到待处理。
    function openFollowup(art, note) {
      let form = art.querySelector('.followup-form');
      if (form) { form.querySelector('textarea').focus(); return; }
      form = document.createElement('form');
      form.className = 'followup-form';
      art.appendChild(form);
      const ta = window.Composer(form, {
        label: '追问内容', placeholder: '继续追问或说明还要怎么改…', action: '发送', cancel: () => form.remove(),
      });
      ta.focus();
      form.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const text = ta.value.trim();
        if (form.dataset.saving || !text) return;
        if (!form.dataset.rid || form.dataset.ridText !== text) { form.dataset.rid = newRequestId(); form.dataset.ridText = text; }
        form.dataset.saving = '1';
        form.querySelectorAll('button').forEach((b) => { b.disabled = true; });
        try {
          await env.api(`papers/${win.pid}/annotations/${note.id}/followup`, { method: 'POST', retries: 2, timeoutMs: 15000,
            body: { text, client_request_id: form.dataset.rid } });
          await store().refreshNotes();
          env.toast(isBrief() ? '追问已保存，这条批注回到待处理' : '追问已保存（本轮提交后交给统筹），这条批注回到待处理');
        } catch (err) {
          env.toast(err.message, true);
          delete form.dataset.saving;
          form.querySelectorAll('button').forEach((b) => { b.disabled = false; });
        }
      });
    }

    // ---------------------------------------------------------------- 点击与悬停
    function onClick(ev, t, rowEl) {
      rowEl ||= t.closest('.orphan-notes');
      if (!rowEl) return false;
      if (t.closest('.act-note')) { openEditor(rowEl, selectionFor(rowEl)); return true; }
      if (t.closest('.note-count')) { rowEl.classList.toggle('notes-open'); tell('notesChanged'); return true; }
      if (t.closest('.hist-count')) {
        const pid = rowEl.dataset.pid;
        if (NV.hist.has(pid)) NV.hist.delete(pid); else NV.hist.add(pid);
        // 全部收起时，展开历史同时展开本段（历史卡片与普通卡片一样受收起管理）
        if (NV.hist.has(pid) && document.body.classList.contains('notes-collapsed')) rowEl.classList.add('notes-open');
        renderNotes(rowEl);
        return true;
      }
      const more = t.closest('.reply-more');
      if (more) { const open = more.previousElementSibling.classList.toggle('clamp'); more.textContent = open ? '展开回复' : '收起回复'; return true; }
      const art = t.closest('.note');
      const note = art && findNote(art.dataset.id);
      if (note) {
        const child = t.closest('.act-del-child');
        if (child) { deleteNote(+child.closest('.note-child').dataset.cid); return true; }
        if (t.closest('.act-accept')) { acceptThread(note.id); return true; }
        if (t.closest('.act-redo')) { openFollowup(art, note); return true; }
        for (const p of win.parts()) {
          for (const [sel, fn] of Object.entries(p.noteClicks || {})) if (t.closest(sel)) { fn(art, note); return true; }
        }
        if (t.closest('.act-edit')) { openEditor(rowEl, { note }); return true; }
        if (t.closest('.act-delete')) { deleteNote(note.id); return true; }
        const sel = window.getSelection();
        if (!t.closest('button, a, form') && (!sel || sel.isCollapsed)) { focusNote(note.id); return true; }
      }
      // 点引文：这条批注粘住；同一处有多条重叠引文时，再点依次切换到外层。
      const ids = notesAt(t);
      if (ids.length) {
        const at = sticky == null ? -1 : ids.indexOf(String(sticky));
        if (focusFromMark(at >= 0 ? ids[(at + 1) % ids.length] : ids[0], rowEl)) return true;
      }
      if (sticky != null) setActive(null, { force: true });
      return false;
    }

    root.addEventListener('mouseover', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t || sticky != null) return;
      const art = t.closest('.note[data-id]');
      const ids = art ? [] : notesAt(t);
      const id = art ? +art.dataset.id : ids.length ? +ids[0] : null;
      if (id !== hover) setActive(id);
    });

    // ---------------------------------------------------------------- 选区 → 新批注（顶层的“＋ 批注”按钮，见文末）
    let selection = null;   // { rowEl, lang, quote, paras }
    function selectionFor(rowEl) {
      return selection && selection.rowEl === rowEl ? { lang: selection.lang, quote: selection.quote, paras: selection.paras } : {};
    }
    const cellOf = (node) => {
      const el = node && (node.nodeType === 1 ? node : node.parentElement);
      return el ? el.closest('.cells > .cell[data-lang], .heading-cells > [data-lang]') : null;
    };
    // 选区落在本窗口的段落里时记下引文（跨段：引文取第一段里选中的部分，段落列表为起止之间的可见段）。
    function readSelection(range) {
      selection = null;
      const a = cellOf(range.startContainer);
      const b = cellOf(range.endContainer);
      if (!a || !b || !root.contains(a) || !root.contains(b)) return null;
      const rowA = a.closest('.row');
      const rowB = b.closest('.row');
      let quote = '';
      let paras = [];
      if (a === b) quote = Q().textOf(range);
      else if (rowA !== rowB && a.dataset.lang === b.dataset.lang) {
        const first = range.cloneRange();
        first.setEnd(a, a.childNodes.length);
        quote = Q().textOf(first);
        const els = win.rowEls();
        for (let k = els.indexOf(rowA); k <= els.indexOf(rowB); k += 1) {
          const r = win.rowOf(els[k]);
          if (!r.deleted && !els[k].hidden && (r.id || r.key)) paras.push(pidOf(r));
        }
        paras = paras.slice(0, 60);
      } else return null;
      if (!quote && paras.length < 2) return null;
      selection = { rowEl: rowA, lang: a.dataset.lang, quote, paras };
      return selection;
    }
    // 选区批注的按钮点了：在选区所在段打开编辑框。
    function noteFromSelection() {
      if (!selection) return;
      const sel = selection;
      openEditor(sel.rowEl, { lang: sel.lang, quote: sel.quote, paras: sel.paras });
      selection = null;
    }
    SELECTION.register(root, { readSelection, noteFromSelection });

    // ---------------------------------------------------------------- 筛选与显示
    // 指定状态必然要求段内有批注，两种条件共用一个选择器。
    const noteLabel = (v) => v === 'any' ? '有批注' : `有${STATUS_NAME[v]}批注`;
    const filters = [{
      key: 'notes', order: 30,
      control: { type: 'select', label: '段落批注', options: [['', '全部段落'], ...['any', ...Object.keys(STATUS_NAME)].map((v) => [v, noteLabel(v)])] },
      chip: noteLabel,
      test: (row, v) => (byPara.get(pidOf(row)) || []).some((n) => v === 'any' || displayStatus(n) === v),
    }];
    function setNv(round, status) {
      NV.round = round;
      NV.status = status;
      NV.reveal.clear();
      env.prefs.set('noteFilter', { round: NV.round, status: NV.status });
      rerenderAll();
    }
    // 显示组的轮次与状态只决定哪些批注展开。
    function displayOptions() {
      const rounds = Object.entries(NV_ROUNDS).map(([k, v]) => [k, v])
        .concat(store().rounds.map((r) => [String(r.round), `第 ${r.round} 轮${r.submitted_at ? '' : '（本轮）'}`]));
      const opts = (list, cur) => list.map(([v, t]) => `<option value="${esc(v)}"${String(cur) === v ? ' selected' : ''}>${esc(t)}</option>`).join('');
      return {
        order: 10,
        html: `<div class="set-row"><span class="set-label">批注轮次</span><select class="nv-round" aria-label="批注轮次">${opts(rounds, NV.round)}</select></div>` +
          `<div class="set-row"><span class="set-label">批注状态</span><select class="nv-status" aria-label="批注状态">${opts([['', '全部'], ...Object.entries(STATUS_NAME)], NV.status)}</select></div>` +
          '<p class="set-note">其余批注折叠显示' +
          '<button class="link nv-reset" type="button" aria-label="恢复默认批注显示">恢复默认批注显示</button></p>',
        bind(box) {
          box.querySelector('.nv-round').addEventListener('change', (ev) => setNv(ev.target.value, NV.status));
          box.querySelector('.nv-status').addEventListener('change', (ev) => setNv(NV.round, ev.target.value));
          box.querySelector('.nv-reset').addEventListener('click', () => {
            setNv('focus', '');
            box.querySelector('.nv-round').value = 'focus';
            box.querySelector('.nv-status').value = '';
          });
        },
      };
    }

    // 同一论文的批注变了（本窗口或其他窗口的操作）：重画。
    // 按 n（全部收起 / 展开）时，单段展开、展开的历史与临时显示一并复位，所有批注同一口径
    const offCollapse = env.on('notesCollapsed', () => {
      if (!win.data) return;
      NV.hist.clear();
      NV.reveal.clear();
      root.querySelectorAll('.notes-open').forEach((el) => el.classList.remove('notes-open'));
      rerenderAll();
    });
    const off = env.on('review', (e) => { if (e.pid === win.pid && e.kind === 'notes' && win.data) rerenderAll(); });

    const countHtml = '<button class="badge note-count" type="button" hidden></button><button class="badge hist-count" type="button" hidden></button>';
    const addHtml = '<button class="btn ghost act-note" type="button">+ 批注</button>';
    return {
      load: () => store().loadNotes(),
      dirty: () => [...root.querySelectorAll('.note-editor textarea, .followup-form textarea')].some((t) => t.value !== t.defaultValue),
      menuItems: () => env.mode() === 'tablet' && !nav.offsetWidth ? noteCommands() : [],
      // 给批注列表、目录用：本窗口的批注显示筛选与“跳到某条批注”。
      provides: {
        notes: {
          visible: noteVisible,
          marksFor,
          jumpReplied: () => jumpNotes(1, 'replied'),
          show: showNote,
        },
      },
      rowBadges: () => countHtml,
      rowActions: () => addHtml,
      headingActions: () => addHtml,
      rendered() { sticky = null; hover = null; rerenderAll(); },
      onClick,
      filters,
      displayOptions,
      keys: {
        KeyC: () => {
          const sel = window.getSelection();
          if (sel && !sel.isCollapsed && sel.rangeCount && readSelection(sel.getRangeAt(0))) {
            noteFromSelection();
            sel.removeAllRanges();
            return;
          }
          const el = win.currentRow();
          if (el) openEditor(el, {});
        },
        KeyJ: () => jumpNotes(1, 'open'),
        KeyK: () => jumpNotes(-1, 'open'),
        KeyN: () => {
          const on = !document.body.classList.contains('notes-collapsed');
          setCollapsed(on);
          env.toast(on ? '批注已全部收起；点段落旁的“批注 n”可单独展开' : '批注已全部展开');
        },
      },
      destroy() { off(); offCollapse(); SELECTION.unregister(root); },
    };
  };

  // ---------------------------------------------------------------- 选区批注按钮（整个页面一个，归选区所在的窗口）
  const SELECTION = (() => {
    const owners = new Map();  // 阅读窗口的 root → { readSelection, noteFromSelection }
    let current = null;
    const btn = () => document.getElementById('sel-note');
    function check() {
      const b = btn();
      const sel = window.getSelection();
      current = null;
      if (sel && !sel.isCollapsed && sel.rangeCount) {
        const range = sel.getRangeAt(0);
        const node = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
        const docRoot = node && node.closest('.doc-root');
        const owner = docRoot && owners.get(docRoot);
        if (owner && owner.readSelection(range)) current = owner;
        if (current) {
          const rect = range.getBoundingClientRect();
          b.hidden = false;
          const w = b.offsetWidth || 70;
          b.style.left = `${Math.min(Math.max(8, rect.right - w), window.innerWidth - w - 8)}px`;
          b.style.top = `${Math.min(rect.bottom + 8, window.innerHeight - 40)}px`;
          return;
        }
      }
      b.hidden = true;
    }
    document.addEventListener('DOMContentLoaded', () => {
      const b = btn();
      b.addEventListener('mousedown', (ev) => ev.preventDefault());
      b.addEventListener('click', () => {
        if (!current) return;
        current.noteFromSelection();
        window.getSelection().removeAllRanges();
        b.hidden = true;
      });
      document.addEventListener('mouseup', (ev) => {
        if (!(ev.target instanceof Element && ev.target.closest('#sel-note, .note-editor'))) setTimeout(check, 0);
      });
      document.addEventListener('keyup', (ev) => { if (ev.shiftKey) setTimeout(check, 0); });
      let timer = 0;
      document.addEventListener('selectionchange', () => { clearTimeout(timer); timer = setTimeout(check, 300); });
      document.body.classList.toggle('notes-collapsed', window.Tiling.env.prefs.get('notesCollapsed', false) === true);
    });
    return { register: (r, o) => owners.set(r, o), unregister: (r) => owners.delete(r) };
  })();
})();
