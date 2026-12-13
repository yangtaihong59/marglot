// 应用“批注”（插件 rail）：当前工作区论文的全部批注总览，按文档分组、按正文顺序排，
// 上方可按轮次与状态筛选（“上一轮”为最近一次已提交的轮次，方便看最近一次修改；默认“本轮 + 待处理”，与文档窗口的批注显示默认一致）。点一条批注：
// 在这个工作区里打开着该文档的窗口里跳到这条批注（没有则在旁边新开），临时显示被窗口筛选隐藏的卡片并闪一下引文。
'use strict';
(function () {
  const { statusNames: STATUS_NAME, displayStatus } = window.Review;
  const ROUNDS = [['focus', '本轮 + 待处理'], ['cur', '仅本轮'], ['prev', '上一轮'], ['all', '全部轮次']];
  const clip = (s, n) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n) + '…' : t; };

  window.Tiling.app('notes', {
    label: '批注',
    plugin: 'rail',
    launchItems: () => [{ label: '批注', hint: '本论文全部批注', state: {}, single: true }],
    create: (host) => notesWindow(host),
  });

  function notesWindow(host) {
    const { env } = host;
    const esc = env.esc;
    const view = { round: host.state.round || 'focus', status: STATUS_NAME[host.state.status] ? host.state.status : '' };
    host.body.innerHTML = '<div class="app-pane notes-pane"><div class="nl-panel" hidden></div><div class="nl-list"></div></div>';
    host.tools.innerHTML = '<button class="btn small nl-toggle" aria-expanded="false" type="button"></button><span class="nl-tools">' +
      `<select class="nl-round" aria-label="轮次">${ROUNDS.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>` +
      `<select class="nl-status" aria-label="状态"><option value="">全部状态</option>${Object.entries(STATUS_NAME).map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>` +
      '</span><span class="nl-count muted"></span>';
    const toggle = host.tools.querySelector('.nl-toggle');
    const tools = host.tools.querySelector('.nl-tools');
    const count = host.tools.querySelector('.nl-count');
    const panel = host.body.querySelector('.nl-panel');
    // 宽窄两种布局共用同一对选择器，缩放时保留当前条件。
    const resize = new ResizeObserver(() => {
      const compact = !!toggle.offsetWidth;
      if (compact === panel.contains(tools)) return;
      if (compact) panel.append(tools);
      else host.tools.insertBefore(tools, count);
      panel.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
    });
    resize.observe(toggle);
    toggle.onclick = () => {
      panel.hidden = !panel.hidden;
      toggle.setAttribute('aria-expanded', String(!panel.hidden));
      if (!panel.hidden) host.body.scrollTop = 0;
    };
    const list = host.body.querySelector('.nl-list');
    let shownPid = null;
    // 轮次号（遥控 ui open --round 28）不在固定选项里：临时补一个“第 N 轮”选项。
    function syncTools() {
      const sel = tools.querySelector('.nl-round');
      if (/^\d+$/.test(view.round) && !sel.querySelector(`option[value="${view.round}"]`)) {
        sel.insertAdjacentHTML('beforeend', `<option value="${view.round}">第 ${view.round} 轮</option>`);
      }
      sel.value = view.round;
      tools.querySelector('.nl-status').value = view.status;
      toggle.textContent = ['筛选', sel.selectedOptions[0]?.text, STATUS_NAME[view.status]].filter(Boolean).join(' · ');
    }
    syncTools();

    function shown(n, store) {
      const cur = (store.currentRound() || {}).round;
      const prev = Math.max(0, ...store.rounds.filter((r) => r.submitted_at).map((r) => r.round));
      const inRound = view.round === 'all' || (/^\d+$/.test(view.round) ? n.round === +view.round
        : view.round === 'cur' ? n.round === cur : view.round === 'prev' ? n.round === prev : n.round === cur || n.status === 'open');
      return inRound && (!view.status || displayStatus(n) === view.status);
    }

    // 一个文档里的批注按正文顺序（该文档已载入时用它的行顺序，否则按段落编号）。
    let request = 0;
    async function render() {
      const seq = ++request;
      const pid = env.paper();
      shownPid = pid;
      host.setSub(pid ? env.paperName(pid) : '');
      count.textContent = '';
      if (!pid) { list.innerHTML = '<p class="muted">先在这个工作区打开一篇论文。</p>'; return; }
      list.innerHTML = '<p role="status" class="muted">正在载入批注…</p>';
      try {
        const { html, total } = await notesHtml(pid);
        if (seq !== request) return;
        list.innerHTML = html || '<p class="muted">没有符合筛选的批注。</p>';
        count.textContent = `${total} 条`;
      } catch (err) {
        if (seq === request) list.innerHTML = `<p class="doc-error" role="alert">批注载入失败，${esc(err.message)} <button class="btn" data-act="retry">重试</button></p>`;
      }
    }
    async function notesHtml(pid) {
      const store = env.review(pid);
      const [docs] = await Promise.all([env.docsOf(pid), store.loadNotes()]);
      const kids = new Map();
      for (const n of store.notes) if (n.parent_id) kids.set(n.parent_id, (kids.get(n.parent_id) || 0) + 1);
      const roots = store.notes.filter((n) => !n.parent_id && shown(n, store));
      let html = '';
      for (const d of docs) {
        const mine = roots.filter((n) => (n.doc || 'main') === d.id);
        if (!mine.length) continue;
        const order = await rowOrder(pid, d.id);
        mine.sort((a, b) => (order.get(a.para_id) ?? 1e9) - (order.get(b.para_id) ?? 1e9) || a.id - b.id);
        html += `<section class="nl-doc"><h4>${esc(d.name)}（${mine.length} 条）</h4>` + mine.map((n) => itemHtml(n, kids.get(n.id))).join('') + '</section>';
      }
      return { html, total: roots.length };
    }
    async function rowOrder(pid, doc) {
      const data = await env.loadDocument(pid, doc);
      return new Map(data.rows.map((r, i) => [r.id || r.key, i]));
    }
    function itemHtml(n, replies) {
      const status = displayStatus(n);
      const author = n.author === 'user' ? '' : `<span class="chip ai-author">AI · ${esc(n.author)}</span>`;
      return `<button type="button" class="nl-item st-${status}" data-id="${n.id}" data-doc="${esc(n.doc || 'main')}">` +
        `<span class="nl-meta"><span class="chip st-${status}">${STATUS_NAME[status] || status}</span>${author}` +
        `<span class="nl-para">${esc(n.para_id)}</span><span class="muted">#${n.id} · 第 ${n.round} 轮${replies ? ` · 追问 ${replies}` : ''}</span></span>` +
        (n.quote ? `<span class="nl-quote">“${esc(clip(n.quote, 60))}”</span>` : '') +
        `<span class="nl-text">${esc(clip(n.text, 120))}</span>` +
        (n.declined ? `<span class="nl-quote"><span class="tagchip">未采纳</span> ${esc(clip(n.reply, 120))}</span>` : '') +
        '</button>';
    }

    // ---------------------------------------------------------------- 点条目：到文档窗口里显示这条批注
    list.addEventListener('click', (ev) => {
      if (ev.target.matches('[data-act="retry"]')) { render(); return; }
      const b = ev.target.closest('.nl-item');
      if (!b) return;
      const pid = env.paper();
      env.showDoc(pid, b.dataset.doc, null);
      env.whenDoc(pid, b.dataset.doc, (inst) => inst.win.part('notes').show(+b.dataset.id));
    });
    tools.addEventListener('change', (ev) => {
      if (ev.target.matches('.nl-round')) view.round = ev.target.value;
      if (ev.target.matches('.nl-status')) view.status = ev.target.value;
      syncTools();
      host.save();
      render();
    });

    const offs = [
      env.on('review', (e) => { if (e.pid === env.paper() && e.kind === 'notes') render(); }),
      env.on('focus', () => { if (env.paper() !== shownPid) render(); }),   // 换工作区 / 换论文
    ];
    render();
    return {
      open: (filter) => {
        if (!filter) return;
        if (filter.round !== undefined) view.round = String(filter.round);
        if (filter.status !== undefined) view.status = filter.status;
        syncTools();
        host.save();
        render();
      },
      serialize: () => ({ round: view.round, status: view.status }),
      destroy() { resize.disconnect(); offs.forEach((off) => off()); },
    };
  }
})();
