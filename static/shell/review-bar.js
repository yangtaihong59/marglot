// 顶栏的审阅部分：待确认（j / k）与待处理（Shift+J / Shift+K）的批注、阅读进度与未读跳转（u / p）、“N 段读后有改动”（i）、提交批注。
// 进度与跳转跟随焦点阅读窗口（焦点不在阅读窗口时为本工作区最近获得焦点的那个，见 shell.js focusedDoc）：按钮等同在该窗口里按对应的键；
// “提交批注 (n)”是当前工作区论文的本轮批注（跨文档；工作区里没有阅读窗口也照常显示）。
'use strict';
(function () {
  const { statusNames: STATUS_NAME, displayStatus } = window.Review;
  const env = window.Tiling.env;
  const $ = (sel) => document.querySelector(sel);
  const esc = (s) => env.esc(s);
  const pidOf = (row) => row.id || row.key;
  const target = () => env.focusedDoc();   // { id, inst } 或 null
  const info = () => { const t = target(); return t?.inst ? { ...t.inst.info(), side: t.side } : null; };
  const press = (code) => { const t = target(); if (t && t.inst) t.inst.keys[code](); };

  // ---------------------------------------------------------------- 刷新
  function update() {
    const i = info();
    const pid = env.paper();
    const store = pid && env.review(pid);
    updateProgress(i);
    updatePending(i);
    if (!store) { updateSubmit(null); return; }
    store.loadNotes().then(() => { if (env.paper() === pid) updateSubmit(store); }, (err) => env.toast(err.message, true));
  }

  function updateProgress(i) {
    const group = $('#unread-group');
    const p = i && i.progress;
    const c = i && i.counts;
    const showStat = !!c && env.mode() !== 'desk';
    group.hidden = !p && !showStat;
    $('#progress').hidden = !p;
    $('#unread-prev').hidden = !p;
    $('#unread-next').hidden = !p;
    updateCounts(c);
    if (!p) { $('#stale-next').hidden = true; return; }
    const done = p.read === p.total;
    const empty = done || p.filteredOut;
    const reason = done ? '已全部读完' : (empty ? '筛选内无未读' : '');
    for (const b of [$('#unread-prev'), $('#unread-next')]) {
      b.disabled = empty;
      b.title = [b.getAttribute('aria-label'), reason].filter(Boolean).join(' · ');
    }
    $('#progress-doc').textContent = i.name;
    $('#progress-side').textContent = i.side;
    $('#progress-state').textContent = done ? '已全部读完' : '';
    const pct = p.total ? (100 * p.read / p.total) : 0;
    $('#progress-text').textContent = `${p.read}/${p.total}`;
    $('#progress').title = `已读 ${p.read} 段，共 ${p.total} 段（不含当前视图下读不到的缺失段）`;
    $('#progress-ring').setAttribute('stroke-dasharray', `${pct.toFixed(1)} 100`);
    $('#progress-ring').style.opacity = p.read ? '' : '0';  // 0% 时圆头线帽会画出一个点
    group.title = [i.name, `未读 ${p.total - p.read} 段 · 已读 ${p.read}/${p.total}`, reason].filter(Boolean).join(' · ');
    // 标为已读之后又被改过的段（按未读计）单独列出，免得像是已读丢了；点了逐段看差异
    const stale = $('#stale-next');
    stale.hidden = !p.stale;
    stale.innerHTML = `<span class="lbl-long">${p.stale} 段读后有改动</span><span class="lbl-short">读后改 ${p.stale}</span>`;
    stale.title = `${p.stale} 段在标为已读之后被改过（按未读计）。点击或按 i 逐段跳过去并展开“标为已读时 → 现在”的差异。看完点段落右上角的“重新标为已读”或按 r / →`;
  }

  function updateCounts(c) {
    const el = $('#doc-stat');
    const show = !!c && env.mode() !== 'desk';
    el.hidden = !show;
    if (!show) { el.classList.remove('has-sel'); el.title = ''; return; }
    el.querySelector('.wc-full').textContent = c.doc.full;
    el.querySelector('.wc-mid').textContent = c.doc.mid;
    el.querySelector('.wc-short').textContent = c.doc.short;
    const selEl = el.querySelector('.wc-sel');
    selEl.hidden = !c.sel;
    el.classList.toggle('has-sel', !!c.sel);
    if (c.sel) {
      el.querySelector('.wc-sel-full').textContent = c.sel.full;
      el.querySelector('.wc-sel-short').textContent = c.sel.short;
    }
    el.title = c.sel ? `${c.doc.title}；${c.sel.full}` : c.doc.title;
  }

  // 待处理计已提交批注，待确认也计本轮批注。
  function updatePending(i) {
    const { open, replied } = i ? env.review(i.pid).pending(i.doc) : { open: 0, replied: 0 };
    $('#pending-group').hidden = open === 0;
    $('#nv-chip').textContent = `待处理 ${open}`;
    $('#nv-chip').title = `已提交且待统筹处理 ${open} 条；Shift+J / Shift+K 在焦点窗口里逐条跳转`;
    const repliedGroup = $('#replied-group');
    const chip = $('#replied-next');
    if (repliedGroup) repliedGroup.hidden = replied === 0;
    chip.hidden = replied === 0;
    chip.textContent = `待确认 ${replied}`;
    chip.title = `待确认 ${replied} 条；点击或按 j 跳到下一条，k 上一条`;
  }

  function updateSubmit(store) {
    const btn = $('#submit-round');
    const cur = store && store.currentRound();
    if (!cur) { btn.disabled = true; btn.innerHTML = '提交<span class="lbl-long">批注</span> (0)'; return; }
    const count = store.notes.filter((n) => n.round === cur.round).length;
    btn.innerHTML = `提交<span class="lbl-long">批注</span> (${count})`;
    btn.disabled = count === 0;
    const last = [...store.rounds].reverse().find((r) => r.submitted_at);
    btn.title = `提交第 ${cur.round} 轮批注（${count} 条）` + (last ? `；第 ${last.round} 轮已于 ${env.fmtTime(last.submitted_at)} 提交` : '；提交后本轮锁定，交给统筹批量处理');
  }

  // ---------------------------------------------------------------- 提交对话框
  const quoteHtml = (n) => (n.quote ? `<div class="sl-quote">“${esc(n.quote.length > 90 ? n.quote.slice(0, 90) + '…' : n.quote)}”</div>` : '');
  const noteLine = (n) => {
    const status = displayStatus(n);
    return `<div class="sl-note">${quoteHtml(n)}<div class="sl-text">${esc(n.text)}</div>` +
      `<span class="sl-status st-${esc(status)}">#${n.id} · ${esc(STATUS_NAME[status] || status)}</span></div>`;
  };

  // 没有对应的正文行时（原段落已删或其他文档），按根批注编号跳转。
  function submitLink(n, at = {}) {
    const doc = esc(n.doc || 'main');
    if (at.dom) return `<a class="sl-jump" href="#${esc(at.dom)}" data-doc="${doc}" data-dom="${esc(at.dom)}" title="跳到该段落">${esc(at.label)}</a>`;
    return `<button type="button" class="link sl-jump" data-doc="${doc}" data-note="${n.parent_id || n.id}" title="跳到批注">${esc(n.para_id)}</button>`;
  }

  // 焦点窗口的文档：按文档顺序、按段落分组，带所在小节。
  function roundNotesHtml(notes, rows) {
    const where = new Map();
    let section = '';
    rows.forEach((row, i) => {
      if (row.type === 'heading') { const c = Object.values(row.cells || {})[0]; section = c ? `${c.number || ''} ${c.text || ''}`.trim() : ''; }
      if (row.deleted) return;
      where.set(pidOf(row), { index: i, label: row.unmarked ? '未编号' : pidOf(row), section, dom: window.DocRender.rowDomId(row, i) });
    });
    const groups = new Map();
    for (const n of notes) {
      const g = groups.get(n.para_id) || { at: where.get(n.para_id) || { index: rows.length }, notes: [] };
      g.notes.push(n);
      groups.set(n.para_id, g);
    }
    return [...groups.values()].sort((a, b) => a.at.index - b.at.index).map((g) =>
      `<div class="sl-group"><div class="sl-head">${submitLink(g.notes[0], g.at)}` +
      (g.at.section ? `<span class="sl-sec">${esc(g.at.section)}</span>` : '') + `<span class="sl-n">${g.notes.length} 条</span></div>` +
      g.notes.map(noteLine).join('') + '</div>').join('');
  }

  // 本轮全部批注：焦点窗口的文档在前（按段落分组），其他文档按文档清单顺序，各自列出。
  async function submitListHtml(i, all) {
    const docs = await env.docsOf(i.pid);
    const names = new Map(docs.map((d) => [d.id, d.name]));
    const withNotes = [...new Set(all.map((n) => n.doc || 'main'))];
    const here = all.filter((n) => (n.doc || 'main') === i.doc);
    if (withNotes.length === 1 && withNotes[0] === i.doc) return roundNotesHtml(here, i.rows);
    const order = [...new Set([i.doc, ...docs.map((d) => d.id), ...withNotes])];
    return order.map((did) => {
      const notes = all.filter((n) => (n.doc || 'main') === did);
      if (!notes.length) return '';
      const body = did === i.doc ? roundNotesHtml(here, i.rows) : notes.map((n) =>
        `<div class="sl-group"><div class="sl-head">${submitLink(n)}</div>${noteLine(n)}</div>`).join('');
      return `<div class="sl-doc"><h4>${esc(names.get(did) || did)}（${notes.length} 条）</h4>${body}</div>`;
    }).join('');
  }

  async function submitRound() {
    const btn = $('#submit-round');
    const i = info() || { pid: env.paper(), doc: null, rows: [] };  // 工作区里没有阅读窗口时只按文档列出
    if (btn.disabled) return;
    const store = env.review(i.pid);
    const cur = store.currentRound();
    const all = store.notes.filter((n) => n.round === cur.round);
    const dialog = $('#submit-dialog');
    $('#submit-title').textContent = `提交第 ${cur.round} 轮批注（${all.length} 条）`;
    const open = all.filter((n) => (n.doc || 'main') === i.doc && displayStatus(n) === 'open').length;
    $('#submit-desc').textContent = `提交后本轮批注锁定（不再能编辑或删除），统筹据此批量修改；其中待处理 ${open} 条。之后新加的批注进入第 ${cur.round + 1} 轮。`;
    const list = $('#submit-list');
    list.innerHTML = await submitListHtml(i, all);
    list.scrollTop = 0;
    $('#submit-note').value = '';
    dialog.returnValue = '';
    dialog.dataset.pid = i.pid;
    dialog.showModal();
    $('#submit-title').focus();  // 不让引文列表抢到焦点
  }

  async function onSubmitClose() {
    const dialog = $('#submit-dialog');
    if (dialog.returnValue !== 'ok') return;
    const btn = $('#submit-round');
    btn.disabled = true;  // 提交中禁用，防止重复点击
    try {
      const store = env.review(dialog.dataset.pid);
      const res = await env.api(`papers/${store.pid}/rounds/submit`, { method: 'POST', body: { note: $('#submit-note').value } });
      await store.refreshNotes();
      env.toast(`第 ${res.submitted.round} 轮已提交（${res.submitted.count} 条）；新批注进入第 ${res.current.round} 轮`);
    } catch (err) { env.toast(err.message, true); }
    update();
  }

  // 清单里的段落链接：关掉对话框，在显示该文档的窗口里跳过去（没有就在旁边新开）。
  function onListClick(ev) {
    const a = ev.target.closest('.sl-jump');
    if (!a) return;
    ev.preventDefault();
    const dialog = $('#submit-dialog');
    dialog.returnValue = 'cancel';
    dialog.close();
    const { doc, dom, note } = a.dataset;
    const { pid } = dialog.dataset;
    if (note) env.showNote(pid, doc, +note);
    else env.showDoc(pid, doc, dom);
  }

  // ---------------------------------------------------------------- 绑定
  env.on('wm', update);
  env.on('doc', (e) => { if (e.kind === 'render' && target()?.id === e.id) updatePending(info()); });
  window.addEventListener('resize', () => updateProgress(info()));
  env.on('progress', (id) => { const t = target(); if (t && t.id === id) updateProgress(info()); });
  env.on('counts', (id) => { const t = target(); if (t && t.id === id) updateProgress(info()); });
  env.on('mode', () => updateProgress(info()));
  env.on('review', update);
  document.addEventListener('DOMContentLoaded', () => {
    $('#submit-round').addEventListener('click', submitRound);
    $('#submit-dialog').addEventListener('close', onSubmitClose);
    $('#submit-list').addEventListener('click', onListClick);
    $('#pending-prev').addEventListener('click', () => press('Shift+KeyK'));
    $('#pending-next').addEventListener('click', () => press('Shift+KeyJ'));
    $('#replied-prev')?.addEventListener('click', () => press('KeyK'));
    $('#replied-next').addEventListener('click', () => press('KeyJ'));
    $('#replied-down')?.addEventListener('click', () => press('KeyJ'));
    $('#unread-prev').addEventListener('click', () => press('KeyP'));
    $('#unread-next').addEventListener('click', () => press('KeyU'));
    $('#stale-next').addEventListener('click', () => press('KeyI'));
  });
})();
