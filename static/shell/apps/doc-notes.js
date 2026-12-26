// 阅读窗口的批注部分：段下批注卡片、引文高亮、新建（含选区批注、跨段）、编辑、删除、追问（再改）、接受、
// 历史批注折叠与轮次 / 状态显示筛选、待确认与待处理跳转（窗口键 j / k、Shift+J / Shift+K）、收起全部批注（n）、写批注（c）。
// 一切都限定在本窗口（root 内查找、窗口内滚动），数据来自同一论文共用的 Review 仓（review.js）：
// 一个窗口改了批注，同一论文的其他窗口随事件 'review' 一起重画。
'use strict';
(function () {
  const cards = window.Tiling.env.ui.noteCards.register('doc', { actions: ['edit', 'delete', 'followup', 'close', 'reopen'] });
  const K = window.WmKeys;
  const readers = { app: ['doc', 'pdf', 'ref-pdf'] };
  K.registerApp('KeyJ', '下一条待确认批注（PDF 无待确认时跳未完结）', readers);
  K.registerApp('KeyK', '上一条待确认批注（PDF 无待确认时跳未完结）', readers);
  K.registerApp('Shift+KeyJ', '下一条待处理批注（正文仅已提交）', readers);
  K.registerApp('Shift+KeyK', '上一条待处理批注（正文仅已提交）', readers);
  K.registerApp('KeyN', '收起 / 展开批注（PDF 仅当前窗口）', readers);
  K.registerApp('KeyC', '写批注（PDF 需选中文字，正文无选区时批注最近跳到或点击的段落，默认顶部段落）', readers);
  const { statusNames: STATUS_NAME, displayStatus, isSuperseded, reopenButton } = window.Review;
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
    const decDrafts = new Map(); // 决策卡未提交草稿：decision_id → { selected: Set, comment, editing, rid, ridText }
    const DEC_TYPE_LABEL = { single: '单选', multi: '多选', text: '意见' };
    // 批注显示：轮次 + 状态（默认“本轮 + 待处理”，偏好记在本浏览器）；被筛掉的在段落旁留一行“历史批注 n”。
    const NV = { round: 'focus', status: '', reveal: new Set(), hist: new Set() };
    const saved = env.prefs.get('noteFilter', null);
    if (saved && typeof saved === 'object') {
      if (typeof saved.round === 'string' || typeof saved.round === 'number') NV.round = String(saved.round);
      if (STATUS_NAME[saved.status]) NV.status = saved.status;
    }

    // ---------------------------------------------------------------- 数据
    function index() {
      const notes = store().notesOf(win.doc).filter((n) => !isSuperseded(n));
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
    const noteStale = (note, row) => Object.entries(note.shas || {}).some(([l, sha]) => sha && row.cells && row.cells[l] && row.cells[l].sha && sha !== row.cells[l].sha);
    const shasOf = (row) => Object.fromEntries(Object.entries(row.cells || {}).map(([l, c]) => [l, c && c.sha]).filter(([, v]) => v));
    // 批注卡片落在并排视图的右栏：中英稿件是英文，其余稿件是当前视图的第二种语言。
    const rightLang = () => (win.scoped ? (win.viewState.mode === 'pair' ? win.viewState.langs[1] : null) : 'en');
    const findNote = (id) => roots.find((n) => n.id === +id);
    const rowElOfNote = (n) => n.anchor ? win.rowElOf(n.anchor) : root.querySelector('.orphan-notes');
    const noteEl = (id) => root.querySelector(`.note[data-id="${id}"]`);
    // 告诉其他部件（如旁注 doc-rail.js）：批注卡变了（notesChanged）、焦点变了（noteFocus(id, sticky)）。
    const tell = (hook, ...args) => { for (const p of win.parts()) if (p[hook]) p[hook](...args); };

    // ---------------------------------------------------------------- 卡片
    const replyHtml = cards.replyHtml;
    const aiAuthorHtml = (note) => note.author === 'user' ? '' : `<span class="chip ai-author">AI · ${esc(note.author)}</span>`;
    const isBrief = () => win.pid === '_briefs';
    const roundLabel = (r) => (isBrief() ? '' : ` · 第 ${r} 轮`);
    function threadHtml(note) {
      return cards.history(childrenOf.get(note.id), (k) => ({
        style: `note-child st-${k.status}${k.author !== 'user' ? ' ai-note' : ''}`,
        meta: `<div class="nc-meta"><span class="chip st-${k.status}">${STATUS_NAME[k.status] || k.status}</span>` +
          aiAuthorHtml(k) +
          `<span>#${k.id} · 追问${roundLabel(k.round)} · ${fmtTime(k.created_at)}</span><span class="grow"></span>` +
          '<button type="button" class="link act-copy-child">复制回复链接</button>' +
          (editable(k) ? '<button class="link danger act-del-child" type="button">删除</button>' : '') + '</div>',
        text: k.text, reply: replyHtml(k),
      }));
    }
    // 卡片底行：左边是标签与提示，右边是接受 / 再改与其他部分的按钮（如“改前 / 改后”）。
    function threadActionsHtml(note, extras) {
      const judge = displayStatus(note) === 'replied' ? cards.judgement() : reopenButton(note);
      const more = win.parts().map((p) => (p.noteActions ? p.noteActions(note) : '')).join('');
      return `${extras}<span class="grow"></span>${judge}${more}`;
    }
    function noteHtml(note, row, hist = false) {
      const tools = editable(note) ? cards.tools() :
        `<span class="chip locked" title="本轮已提交，批注只读；可另加新批注">${LOCK_SVG}已提交</span>`;
      const multi = (note.para_ids || []).length > 1
        ? `<span class="chip span" title="${esc(note.para_ids.join('、'))}">跨 ${note.para_ids.length} 段</span>` : '';
      const stale = !row ? '' : (note.para_id === note.anchor && noteStale(note, row) ? '<span class="chip stale" title="批注之后这一段已经修改">段落已改</span>' : '') +
        (note.quote ? '<span class="chip stale quote-missing" title="引文在当前段落中找不到（段落可能已改）">引文未在段中</span>' : '');
      const tags = (note.tags || []).map((t) => `<span class="tagchip">${esc(t)}</span>`).join('');
      const extras = (tags ? `<span class="note-tags">${tags}</span>` : '') + (multi || stale ? `<span class="flags">${multi}${stale}</span>` : '');
      const status = displayStatus(note);
      const locRaw = row ? (row.unmarked ? '未编号' : String(note.anchor || note.para_id || '').replace(/^h:[a-z]*:/, '')) : String(note.para_id || '');
      const locFull = (note.para_ids || []).length > 1 ? note.para_ids.join('、') : locRaw;
      const locTitle = row ? `跳回段落 ${locFull} 并对齐` : `原段落 ${locFull}（已删除）`;
      const locHtml = row && locRaw
        ? `<button type="button" class="link note-loc" title="${esc(locTitle)}" aria-label="${esc(locTitle)}">${esc(locRaw)}</button>`
        : '';
      return cards.read({
        id: note.id, status, style: (hist ? ' hist' : '') + (note.author !== 'user' ? ' ai-note' : ''),
        label: STATUS_NAME[status], tools,
        meta: aiAuthorHtml(note) +
          (hist ? '<span class="chip hist-tag" title="被当前筛选隐藏的历史批注">历史</span>' : '') +
          `<span class="when" title="${esc(fmtTime(note.created_at))}">#${note.id}${roundLabel(note.round)} · ${fmtShort(note.created_at)}</span>` +
          locHtml,
        origin: row ? '' : `<div class="note-origin">原段落已删除 · <span>${esc(note.para_ids.join('、'))}</span></div>`,
        quote: note.quote, text: note.text, replies: replyHtml(note) + threadHtml(note),
        footer: threadActionsHtml(note, extras),
      });
    }

    // ---------------------------------------------------------------- 决策卡
    function decSummaryText(ans) {
      const choices = ans.meta && Array.isArray(ans.meta.choices) ? ans.meta.choices : [];
      const comment = (ans.meta && ans.meta.comment) || (!choices.length ? ans.text : '');
      return { choices, comment, main: choices.length ? `你选了 ${choices.join('、')}` : `你答复了：${comment}` };
    }

    function renderDecision(el, row, list) {
      const d = row.decision;
      const card = el.querySelector(':scope > .dec-card');
      if (!d || !card) return;
      const ans = list.filter((n) => n.kind === 'decision').at(-1) || null;
      const stale = Boolean(ans && noteStale(ans, row));
      const draft = decDrafts.get(d.id) || null;
      const showForm = !ans || Boolean(draft && draft.editing);
      const sig = JSON.stringify({
        id: ans?.id || 0, st: ans?.status || '', rep: ans?.reply || '', repBy: ans?.reply_by || '',
        dec: Boolean(ans?.declined), sha: Object.values(shasOf(row)).join('|'), edit: showForm,
      });
      if (card.dataset.renderSig === sig && card.contains(document.activeElement)) return;
      card.dataset.renderSig = sig;
      card.dataset.noteId = ans ? String(ans.id) : '';
      const status = ans ? displayStatus(ans) : '';
      card.className = 'dec-card' + (ans ? ` is-answered st-${status}` : ' is-unanswered') +
        (stale ? ' is-stale' : '') + (showForm ? ' is-editing' : '');

      const type = d.type || 'single';
      const statusChip = ans
        ? `<span class="chip st-${status}">${ans.status === 'open' ? '等会话处理' : (STATUS_NAME[status] || status)}</span>`
        : '';
      const staleChip = stale
        ? '<span class="chip stale dec-changed" title="会话修改了题目或选项，原答复保留，可重新作答">题目已改</span>' : '';
      const headHtml = `<div class="dec-head"><span class="dec-type">${esc(DEC_TYPE_LABEL[type] || '单选')}</span>` +
        `<h3 class="dec-question">${esc(d.question)}</h3><span class="dec-badges">${staleChip}${statusChip}</span></div>`;

      let bodyHtml = '';
      if (ans && !showForm) {
        const { choices, comment, main } = decSummaryText(ans);
        const tail = ans.status === 'open' ? ' · 等会话处理' : (ans.status === 'replied' ? ' · 会话已回复' : ' · 已完结');
        const replyBlock = (ans.reply || ans.declined)
          ? `<div class="dec-reply"><span class="who">${ans.reply_by ? esc(ans.reply_by) + ' ' : ''}回复</span>` +
            `${ans.declined ? '<span class="tagchip">未采纳</span>' : ''}<span class="dec-reply-body">${esc(ans.reply || '')}</span></div>`
          : '';
        const threadBtn = status === 'replied'
          ? '<button type="button" class="btn small primary dec-accept">接受</button>'
          : reopenButton(ans, 'dec-reopen');
        const reselectLabel = stale ? '重新作答' : (type === 'text' ? '修改答复' : '改选');
        bodyHtml = `<div class="dec-answer"><div class="dec-answer-main"><span class="dec-check" aria-hidden="true">✓</span>` +
          `<span class="dec-answer-text" title="${esc(fmtTime(ans.created_at))}">${esc(main)}（${esc(fmtShort(ans.created_at))}）${esc(tail)}</span></div>` +
          (choices.length && comment ? `<div class="dec-answer-comment">补充：${esc(comment)}</div>` : '') +
          (stale ? '<div class="dec-stale-note">题目或选项已更新，原答复已保留，可重新作答。</div>' : '') +
          `</div>${replyBlock}` +
          `<div class="dec-actions">${threadBtn}<button type="button" class="btn small ghost dec-reselect">${reselectLabel}</button></div>`;
      } else {
        const prevLine = ans && stale
          ? `<div class="dec-prev">原答复（题目已改）：${esc(decSummaryText(ans).main)}</div>` : '';
        const selected = draft ? draft.selected : new Set();
        const commentVal = draft ? draft.comment : '';
        let optsHtml = '';
        if (type !== 'text' && Array.isArray(d.options)) {
          const recs = new Set(Array.isArray(d.recommend) ? d.recommend : (d.recommend ? [d.recommend] : []));
          optsHtml = `<div class="dec-options type-${esc(type)}" role="group" aria-label="${esc(d.question)}">` +
            d.options.map((opt) => {
              const on = selected.has(opt.label);
              const rec = recs.has(opt.label);
              return `<button type="button" class="dec-opt${on ? ' selected' : ''}${rec ? ' is-rec' : ''}" data-label="${esc(opt.label)}" aria-pressed="${on}">` +
                '<span class="dec-ind" aria-hidden="true"></span><span class="dec-opt-body">' +
                `<span class="dec-opt-top"><span class="dec-opt-label">${esc(opt.label)}</span>${rec ? '<span class="dec-rec">推荐</span>' : ''}</span>` +
                (opt.detail ? `<span class="dec-opt-detail">${esc(opt.detail)}</span>` : '') +
                '</span></button>';
            }).join('') + '</div>';
        }
        const isText = type === 'text';
        const canSubmit = isText ? Boolean(commentVal.trim()) : selected.size > 0;
        const hint = isText ? 'Ctrl/⌘+Enter 提交' : (type === 'multi' ? '可多选 · Ctrl/⌘+Enter 提交' : '单选 · Ctrl/⌘+Enter 提交');
        bodyHtml = prevLine + optsHtml +
          `<div class="dec-form"><textarea class="dec-comment" rows="${isText ? 2 : 1}" ` +
          `placeholder="${isText ? '写下你的决定或意见…' : '补充说明（可选）'}" ` +
          `aria-label="${isText ? '决策意见' : '补充说明（可选）'}">${esc(commentVal)}</textarea>` +
          `<div class="dec-form-bar"><span class="dec-hint muted">${hint}</span><span class="grow"></span>` +
          (ans ? '<button type="button" class="btn small ghost dec-cancel">取消</button>' : '') +
          `<button type="button" class="btn small primary dec-submit"${canSubmit ? '' : ' disabled'}>提交</button></div></div>`;
      }
      card.innerHTML = headHtml + bodyHtml;
    }

    function ensureDecDraft(d) {
      let draft = decDrafts.get(d.id);
      if (!draft) {
        draft = { selected: new Set(), comment: '', editing: false, rid: '', ridText: '' };
        decDrafts.set(d.id, draft);
      }
      return draft;
    }

    function syncDecSubmit(card, d, draft) {
      const btn = card.querySelector('.dec-submit');
      if (!btn || card.dataset.saving) return;
      btn.disabled = d.type === 'text' ? !draft.comment.trim() : draft.selected.size === 0;
    }

    async function submitDecision(rowEl, card, row) {
      if (card.dataset.saving) return;
      const d = row.decision;
      const draft = ensureDecDraft(d);
      const isText = d.type === 'text';
      const choices = isText ? [] : (d.options || []).map((o) => o.label).filter((lbl) => draft.selected.has(lbl));
      const comment = draft.comment.trim();
      if (isText ? !comment : choices.length === 0) return;
      const text = isText ? comment : (`选择：${choices.join('、')}` + (comment ? `\n补充：${comment}` : ''));
      if (!draft.rid || draft.ridText !== text) { draft.rid = newRequestId(); draft.ridText = text; }

      card.dataset.saving = '1';
      const controls = card.querySelectorAll('button, textarea');
      controls.forEach((c) => { c.disabled = true; });
      try {
        await env.api(`papers/${win.pid}/annotations`, {
          method: 'POST', retries: 2, timeoutMs: 15000,
          body: {
            doc: win.doc, para_id: pidOf(row), kind: 'decision',
            meta: { decision_id: d.id, question: d.question, choices, comment },
            text, shas: shasOf(row), client_request_id: draft.rid,
          },
        });
        decDrafts.delete(d.id);
        delete card.dataset.saving;
        delete card.dataset.renderSig;
        await store().refreshNotes();
        env.toast('已提交决定');
      } catch (err) {
        delete card.dataset.saving;
        controls.forEach((c) => { c.disabled = false; });
        syncDecSubmit(card, d, draft);
        env.toast(err.message, true);
      }
    }

    // 一段的批注区：可见的卡片 +（展开历史时）折叠的历史卡片；编辑框保留；计数徽标；引文高亮。
    function renderNotes(el) {
      const pid = el.dataset.pid;
      const row = pid ? win.rowOf(el) : null;
      const list = byPara.get(pid) || [];
      if (row && row.kind === 'decision') {
        renderDecision(el, row, list);
        tell('notesChanged');
        return;
      }
      const box = el.querySelector(':scope > .notes');
      const editor = box.querySelector('.note-editor');
      const shown = list.filter(noteVisible);
      const hidden = list.filter((n) => !noteVisible(n));
      const histOpen = NV.hist.has(pid);
      // 其他批注的多窗更新不得清空正在写的追问。
      const focused = box.contains(document.activeElement) && document.activeElement.matches('textarea') ? document.activeElement : null;
      const drafts = [...box.querySelectorAll('.followup-form')].map((form) => [form.closest('.note'), form]);
      box.innerHTML = shown.map((n) => noteHtml(n, row)).join('') + (histOpen ? hidden.map((n) => noteHtml(n, row, true)).join('') : '');
      for (const [old, form] of drafts) {
        const fresh = box.querySelector(`.note[data-id="${old.dataset.id}"]`);
        if (fresh) fresh.append(form);
        else if (form.querySelector('textarea').value.trim()) box.append(old);
      }
      if (editor) {
        mountEditor(box, editor);
      }
      if (focused?.isConnected) focused.focus({ preventScroll: true });
      el.classList.toggle('has-notes', list.length > 0);
      const hist = el.querySelector('.hist-count');
      if (hist) {
        hist.hidden = hidden.length === 0;
        if (hidden.length) {
          const by = {};
          hidden.forEach((n) => { const s = displayStatus(n); by[s] = (by[s] || 0) + 1; });
          hist.textContent = `${histOpen ? '▾' : '▸'} 历史批注 ${hidden.length}`;
          hist.title = '被当前筛选隐藏：' + Object.entries(by).map(([k, v]) => `${STATUS_NAME[k] || k} ${v}`).join('、') + '；点击展开或收起';
        }
      }
      const badge = el.querySelector('.note-count');
      if (badge) {
        badge.hidden = shown.length === 0;
        badge.textContent = `批注 ${shown.length}`;
        badge.title = `${list.length} 条批注（待处理 ${list.filter((n) => displayStatus(n) === 'open').length}）；点击展开或收起本段批注`;
      }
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
        items.push({ label: `上一条待处理批注（共 ${open} 条）`, short: '↑', heading: `待处理批注 ${open}`, run: () => jumpNotes(-1, 'open') },
          { label: `下一条待处理批注（共 ${open} 条）`, short: '↓', run: () => jumpNotes(1, 'open') });
      }
      if (replied) {
        items.push({ label: `上一条待确认批注（共 ${replied} 条）`, short: '↑', heading: `待确认 ${replied}`, run: () => jumpNotes(-1, 'replied') },
          { label: `下一条待确认批注（共 ${replied} 条）`, short: '↓', run: () => jumpNotes(1, 'replied') });
      }
      return items;
    }
    function renderNav() {
      nav.replaceChildren();
      for (const item of noteCommands()) {
        if (item.heading) nav.append(item.heading);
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
      const all = [...rowEl.querySelectorAll('.cells > .cell[data-lang], .heading-cells > [data-lang]')].map((e) => e.dataset.lang);
      const langs = all.includes(lang) ? [lang] : [...new Set(all)];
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
          art.classList.toggle('q-en', (found || note.lang) === rightLang());
        }
      }
      for (const note of list) {
        const art = !note.quote && rowEl.querySelector(`.note[data-id="${note.id}"]`);
        if (art) art.classList.toggle('q-en', note.lang === rightLang());
      }
      markPreview(rowEl, list);
    }
    // 源码编辑的原位预览（.live）里仍逐字找得到的引文照样画线，只供显示。匹配状态以已保存的正文为准，找不到就不画，旁注退回对齐段首。
    function markPreview(rowEl, list = byPara.get(rowEl.dataset.pid) || []) {
      for (const live of rowEl.querySelectorAll('.live')) {
        Q().clear(live);
        for (const note of list.filter((n) => n.quote && (!n.lang || n.lang === live.dataset.lang)).sort((a, b) => b.quote.length - a.quote.length || a.id - b.id)) {
          const hit = Q().find(live, note.quote);
          if (!hit) continue;
          for (const m of Q().wrap(hit, 'qmark', String(note.id))) {
            if (!noteVisible(note)) m.classList.add('dim');
            if (String(hover) === String(note.id)) m.classList.add('active');
          }
        }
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
    const marksFor = (id, scope = root) => [...scope.querySelectorAll(`mark.qmark[data-note="${id}"]`)].concat(
      [...scope.querySelectorAll('.math.qmark-math')].filter((m) => (m.dataset.notes || '').split(' ').includes(String(id))));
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
    // 悬停只标 .hover（不展开、不重排）；点选粘住标 .active（展开并对齐）。两者均高亮引文、关联段落并通知旁注连线。
    function setActive(id, { sticky: stick = false, force = false } = {}) {
      if (!force && !stick && sticky != null) return;
      if (stick || force) sticky = stick ? id : null;
      hover = id;
      root.querySelectorAll('.note.active, .note.hover, mark.qmark.active, .math.qmark-math.active')
        .forEach((x) => x.classList.remove('active', 'hover'));
      root.querySelectorAll('.row.linked').forEach((r) => r.classList.remove('linked'));
      const art = id != null && noteEl(id);
      if (art) {
        art.classList.add(sticky != null ? 'active' : 'hover');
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
      const visibleMark = marks.find((m) => m.getClientRects().length);
      ensureVisible(visibleMark || row);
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
      // 全篇旁注已同步让位。只在卡片超出视口时移动文档，正在写的同段草稿保持原位。
      if (!art.parentElement.querySelector('.composer')) {
        if (root.classList.contains('notes-side')) art.scrollIntoView({ block: 'nearest', behavior: 'instant' });
        else ensureVisible(art);
      }
      win.flash(art);
      return true;
    }

    function showNote(id, reply) {
      const n = findNote(id);
      if (!n) return;
      const el = rowElOfNote(n);
      if (!el || el.hidden) { env.toast('该批注所在段落被筛选隐藏，请先清除筛选'); return; }
      win.reveal(el);
      if (n.kind === 'decision' && el.classList.contains('kind-decision')) {
        ensureVisible(el);
        win.flash(el.querySelector('.dec-card') || el);
        return;
      }
      revealNote(n.id, false);
      if (document.body.classList.contains('notes-collapsed')) el.classList.add('notes-open');
      if (!reply) { focusNote(n.id); return; }
      setActive(n.id, { sticky: true });
      const child = noteEl(n.id)?.querySelector(`.note-child[data-cid="${CSS.escape(String(reply))}"]`);
      if (!child) { env.toast('未找到指定回复', true); return; }
      requestAnimationFrame(() => {
        if (!child.isConnected) return;
        child.scrollIntoView({ block: 'nearest', behavior: 'instant' });
        win.flash(child);
      });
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
    // 编辑在原卡位置替换，避免同段其余卡片因进入编辑态而交换次序。
    function mountEditor(box, form) {
      const art = form.dataset.noteId && box.querySelector(`.note[data-id="${form.dataset.noteId}"]`);
      if (art) art.hidden = true;
      box.insertBefore(form, art || null);
    }

    function closeEditor(form) {
      const box = form.parentElement;
      const id = form.dataset.noteId;
      form.remove();
      const art = id && box.querySelector(`.note[data-id="${id}"]`);
      if (art) { art.hidden = false; win.part('rail')?.syncFrame(art); }
      const rowEl = box.parentElement;
      rowEl.classList.remove('has-editor');
      markLive(rowEl, null, '');
      tell('notesChanged');
    }

    // 写入态与阅读态定位同一个外框，输入框只负责显示光标和滚动文字。
    function focusComposer(input) {
      if (!root.closest('.win')?.classList.contains('focused')) window.Tiling.run('select', win.id);
      if (document.activeElement === input && window.getSelection()?.type === 'None') input.blur();
      const frame = input.closest('.note-frame');
      input.focus({ preventScroll: true });
      win.part('rail')?.syncFrame(frame);
      if (env.mode() === 'desk') {
        const target = root.classList.contains('notes-side') ? frame : input.closest('.composer');
        target.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'instant' : 'smooth' });
      }
    }

    // 只有一个文本框；引文取自选中的文字（编辑时沿用原引文）。本窗口里内容为空的其他编辑框先关掉。
    function openEditor(el, { lang = null, quote = '', note = null, paras = [] } = {}) {
      selection = null;
      SELECTION.clear();
      root.querySelectorAll('.note-editor').forEach((f) => { if (!f.querySelector('textarea').value.trim()) closeEditor(f); });
      const box = el.querySelector(':scope > .notes');
      const existing = box.querySelector('.note-editor');
      if (existing) {
        const draft = existing.querySelector('textarea');
        if (draft.value !== draft.defaultValue || existing.dataset.saving) {
          focusComposer(draft);
          env.toast('请先保存或取消本段正在编辑的批注');
          return;
        }
        closeEditor(existing);
      }
      const captured = note ? note.quote || '' : quote || '';
      const form = document.createElement('form');
      if (note) form.dataset.noteId = note.id;
      form.dataset.quote = captured;
      form.dataset.paras = JSON.stringify(note ? [] : paras);
      form.classList.toggle('q-en', (note ? note.lang : lang) === rightLang());
      mountEditor(box, form);
      el.classList.add('has-editor');
      const text = cards.editor(form, {
        editing: !!note, number: note?.id, value: note?.text, quote: captured, paras,
        where: el.dataset.pid && !el.dataset.pid.startsWith('h:') ? el.dataset.pid : '',
        cancel: () => closeEditor(form),
      });
      form.addEventListener('submit', (ev) => { ev.preventDefault(); saveNote(el, form, note); });
      if (!note && captured) markLive(el, lang || 'auto', captured);
      tell('notesChanged');
      focusComposer(text);
      text.setSelectionRange(text.value.length, text.value.length);
      text.scrollTop = text.scrollHeight;
    }

    async function saveNote(el, form, note) {
      if (form.dataset.saving) return;  // 提交中：忽略重复点击与回车
      const text = form.querySelector('textarea').value;
      if (!text.trim()) { env.toast('批注内容不能为空', true); return; }
      const buttons = form.querySelectorAll('button');
      form.dataset.saving = '1';
      buttons.forEach((b) => { b.disabled = true; });
      try {
        let result;
        if (note) {
          result = await env.api(`papers/${win.pid}/annotations/${note.id}`, { method: 'PATCH', body: { text } });
        } else {
          // 同一内容的重试沿用同一个请求 ID；内容改了才换新 ID。
          if (!form.dataset.rid || form.dataset.ridText !== text) { form.dataset.rid = newRequestId(); form.dataset.ridText = text; }
          const row = win.rowOf(el);
          const body = { doc: win.doc, text, quote: form.dataset.quote || null, para_id: pidOf(row), shas: shasOf(row), client_request_id: form.dataset.rid };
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
        env.activity.notify(win.pid, result, note ? '批注已更新' : '批注已保存');
      } catch (err) {
        env.toast(err.message, true);
        delete form.dataset.saving;
        buttons.forEach((b) => { b.disabled = false; });
      }
    }

    // 删除：请求成功后刷新共用数据（所有窗口重画）。
    async function act(path, method, message) {
      try {
        const result = await env.api(`papers/${win.pid}/annotations/${path}`, { method });
        await store().refreshNotes();
        env.activity.notify(win.pid, result, message);
      } catch (err) { env.toast(err.message, true); }
    }
    const deleteNote = (id) => { if (window.confirm(`删除批注 #${id}？`)) act(String(id), 'DELETE', '批注已删除'); };

    // 再改：追问作为子回复挂在原批注下，原批注回到待处理。
    function openFollowup(art, note) {
      selection = null;
      SELECTION.clear();
      let form = art.querySelector('.followup-form');
      if (form) { focusComposer(form.querySelector('textarea')); return; }
      form = document.createElement('form');
      form.className = 'followup-form';
      art.appendChild(form);
      const ta = cards.followup(form, {
        cancel: () => {
          const parent = form.closest('.note');
          form.remove();
          win.part('rail')?.syncFrame(parent);
          tell('notesChanged');
        },
      });
      focusComposer(ta);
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
          form.remove();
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
    const dispatch = cards.bind({
      close: (note, button) => store().setThreadClosed(note.id, true, button),
      reopen: (note, button) => store().setThreadClosed(note.id, false, button),
      followup: (note, button, art) => openFollowup(art, note),
      edit: (note, button, art, row) => openEditor(row, { note }),
      delete: (note) => deleteNote(note.id),
    });
    function onClick(ev, t, rowEl) {
      rowEl ||= t.closest('.orphan-notes');
      if (!rowEl) return false;
      const reopen = t.closest('.act-reopen');
      if (reopen && !reopen.closest('.note')) {
        store().setThreadClosed(+reopen.dataset.id, false, reopen);
        return true;
      }
      const decCard = rowEl.classList.contains('kind-decision') && t.closest('.dec-card');
      if (decCard) {
        const row = win.rowOf(rowEl);
        const d = row && row.decision;
        if (!d) return false;
        const opt = t.closest('.dec-opt');
        if (opt && !decCard.dataset.saving) {
          const draft = ensureDecDraft(d);
          const lbl = opt.dataset.label;
          if (d.type === 'multi') {
            if (draft.selected.has(lbl)) draft.selected.delete(lbl); else draft.selected.add(lbl);
          } else {
            draft.selected = new Set([lbl]);
          }
          decCard.querySelectorAll('.dec-opt').forEach((b) => {
            const on = draft.selected.has(b.dataset.label);
            b.classList.toggle('selected', on);
            b.setAttribute('aria-pressed', String(on));
          });
          syncDecSubmit(decCard, d, draft);
          return true;
        }
        if (t.closest('.dec-submit')) { submitDecision(rowEl, decCard, row); return true; }
        if (t.closest('.dec-reselect')) {
          const list = byPara.get(rowEl.dataset.pid) || [];
          const ans = list.filter((n) => n.kind === 'decision').at(-1) || null;
          const valid = new Set((d.options || []).map((o) => o.label));
          const prevChoices = (ans && ans.meta && Array.isArray(ans.meta.choices) ? ans.meta.choices : []).filter((c) => valid.has(c));
          const prevComment = (ans && ans.meta && ans.meta.comment) || (d.type === 'text' ? (ans?.text || '') : '');
          decDrafts.set(d.id, { selected: new Set(prevChoices), comment: prevComment, editing: true, rid: '', ridText: '' });
          delete decCard.dataset.renderSig;
          renderDecision(rowEl, row, list);
          if (d.type === 'text') {
            const ta = rowEl.querySelector('.dec-comment');
            if (ta) {
              ta.focus({ preventScroll: true });
              ta.setSelectionRange(ta.value.length, ta.value.length);
            }
          }
          return true;
        }
        if (t.closest('.dec-cancel')) {
          decDrafts.delete(d.id);
          delete decCard.dataset.renderSig;
          renderDecision(rowEl, row, byPara.get(rowEl.dataset.pid) || []);
          return true;
        }
        if (t.closest('.dec-accept')) {
          const nid = +decCard.dataset.noteId;
          if (nid) store().setThreadClosed(nid, true, t.closest('.dec-accept'));
          return true;
        }
        return true;
      }
      if (t.closest('.act-note')) { openEditor(rowEl, selectionFor(rowEl)); return true; }
      if (t.closest('.note-count')) {
        if (root.classList.contains('notes-side') && !document.body.classList.contains('notes-collapsed')) {
          const first = rowEl.querySelector(':scope > .notes > .note[data-id]');
          if (first) { focusNote(+first.dataset.id); return true; }
        }
        rowEl.classList.toggle('notes-open');
        tell('notesChanged');
        return true;
      }
      if (t.closest('.hist-count')) {
        const pid = rowEl.dataset.pid;
        if (NV.hist.has(pid)) NV.hist.delete(pid); else NV.hist.add(pid);
        // 全部收起时，展开历史同时展开本段（历史卡片与普通卡片一样受收起管理）
        if (NV.hist.has(pid) && document.body.classList.contains('notes-collapsed')) rowEl.classList.add('notes-open');
        renderNotes(rowEl);
        return true;
      }
      const more = t.closest('.reply-more');
      if (more) {
        const artForMore = more.closest('.note[data-id]');
        if (artForMore && !artForMore.classList.contains('active')) setActive(+artForMore.dataset.id, { sticky: true });
        cards.expand(more);
        win.part('rail')?.syncFrame(more.closest('.note-frame'));
        return true;
      }
      const art = t.closest('.note');
      const note = art && findNote(art.dataset.id);
      if (note) {
        if (t.closest('.note-loc')) {
          ev.stopPropagation();
          focusNote(note.id);
          return true;
        }
        const copy = t.closest('.act-copy-child');
        if (copy) {
          const reply = +copy.closest('.note-child').dataset.cid;
          env.objects.copyMenu(copy, { kind: 'note', paper: win.pid, note: note.id, reply }, '回复 #' + reply);
          return true;
        }
        const child = t.closest('.act-del-child');
        if (child) { deleteNote(+child.closest('.note-child').dataset.cid); return true; }
        if (dispatch(t, note, rowEl)) return true;
        for (const p of win.parts()) {
          for (const [sel, fn] of Object.entries(p.noteClicks || {})) if (t.closest(sel)) { fn(art, note); return true; }
        }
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

    root.addEventListener('input', (ev) => {
      const ta = ev.target instanceof Element ? ev.target.closest('.dec-comment') : null;
      if (!ta) return;
      const rowEl = ta.closest('.doc-root > .row.kind-decision');
      const card = ta.closest('.dec-card');
      const row = rowEl && win.rowOf(rowEl);
      if (!row || !row.decision || !card) return;
      const draft = ensureDecDraft(row.decision);
      draft.comment = ta.value;
      syncDecSubmit(card, row.decision, draft);
    });
    root.addEventListener('keydown', (ev) => {
      if (ev.isComposing || ev.keyCode === 229) return;
      const ta = ev.target instanceof Element ? ev.target.closest('.dec-comment') : null;
      if (!ta) return;
      const card = ta.closest('.dec-card');
      const rowEl = ta.closest('.doc-root > .row.kind-decision');
      if (!card || !rowEl) return;
      if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
        ev.preventDefault();
        const btn = card.querySelector('.dec-submit');
        if (btn && !btn.disabled) submitDecision(rowEl, card, win.rowOf(rowEl));
      } else if (ev.key === 'Escape') {
        const cancel = card.querySelector('.dec-cancel');
        if (cancel) { ev.preventDefault(); cancel.click(); }
      }
    });

    root.addEventListener('mouseover', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t || sticky != null) return;
      const art = t.closest('.note[data-id]');
      const ids = art || win.referenceAt(t) ? [] : notesAt(t);
      const id = art ? +art.dataset.id : ids.length ? +ids[0] : null;
      if (id !== hover) setActive(id);
    });
    root.addEventListener('mouseleave', () => {
      if (sticky == null && hover != null) setActive(null);
    });

    // ---------------------------------------------------------------- 选区 → 新批注（顶层的“＋ 批注”按钮，见文末）
    let selection = null;   // { rowEl, lang, quote, paras }
    function selectionFor(rowEl) {
      const hit = selection && selection.rowEl === rowEl ? { lang: selection.lang, quote: selection.quote, paras: selection.paras } : {};
      selection = null;
      return hit;
    }
    const cellOf = (node) => {
      const el = node && (node.nodeType === 1 ? node : node.parentElement);
      const cell = el && el.closest('.cells > .cell[data-lang], .heading-cells > [data-lang]');
      return cell && !cell.classList.contains('live') ? cell : null;  // 预览里的文字还没保存，不能当引文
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
      dirty: () => [...root.querySelectorAll('.note-editor textarea, .followup-form textarea')].some((t) => t.value !== t.defaultValue)
        || [...decDrafts.values()].some((d) => d.selected.size > 0 || d.comment.trim()),
      menuItems: () => {
        const commands = env.mode() === 'tablet' && !nav.offsetWidth ? noteCommands() : [];
        if (sticky != null && findNote(sticky)) {
          const title = '批注 #' + sticky;
          commands.push(...env.linkMenu({ kind: 'note', paper: win.pid, note: sticky }, title, title));
        }
        return commands;
      },
      // 给批注列表、目录用：本窗口的批注显示筛选与“跳到某条批注”。
      provides: {
        notes: {
          visible: noteVisible,
          marksFor,
          previewChanged(rowEl) { markPreview(rowEl); tell('notesChanged'); },
          jumpReplied: (dir = 1) => jumpNotes(dir, 'replied'),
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
            SELECTION.clear();
            noteFromSelection();
            return;
          }
          const el = win.currentRow();
          if (el && !el.classList.contains('kind-decision')) openEditor(el, {});
        },
        KeyJ: () => jumpNotes(1, 'replied'),
        KeyK: () => jumpNotes(-1, 'replied'),
        'Shift+KeyJ': () => jumpNotes(1, 'open'),
        'Shift+KeyK': () => jumpNotes(-1, 'open'),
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
    let timer = 0;
    const btn = () => document.getElementById('sel-note');
    function clear() {
      clearTimeout(timer);
      current = null;
      const b = btn();
      if (b) b.hidden = true;
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed) {
        if (document.activeElement?.matches?.('textarea, input')) document.activeElement.blur();
        sel.removeAllRanges();
      }
    }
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
        const target = current;
        clear();
        target.noteFromSelection();
      });
      document.addEventListener('mouseup', (ev) => {
        if (!(ev.target instanceof Element && ev.target.closest('#sel-note, .note-editor'))) setTimeout(check, 0);
      });
      document.addEventListener('keyup', (ev) => { if (ev.shiftKey) setTimeout(check, 0); });
      document.addEventListener('selectionchange', () => { clearTimeout(timer); timer = setTimeout(check, 300); });
      document.body.classList.toggle('notes-collapsed', window.Tiling.env.prefs.get('notesCollapsed', false) === true);
    });
    return { register: (r, o) => owners.set(r, o), unregister: (r) => owners.delete(r), clear };
  })();
})();
