// 应用“简报”：全局 AI 简报列表，按状态分组（waiting 置顶，其次 running / blocked / paused，done 默认折叠），
// 可按会话筛选；每条显示标题、会话、状态、现状、下一步、更新时间与未处理批注数。
// 点开一条在阅读窗口里渲染该简报（pid="_briefs"，doc=briefId），复用阅读窗口的划句批注、AI 回复、接受与再改。
'use strict';
(function () {
  const GROUPS = [
    { key: 'waiting', label: '等用户决定', collapsed: false },
    { key: 'running', label: '运行中', collapsed: false },
    { key: 'blocked', label: '受阻', collapsed: false },
    { key: 'paused', label: '已暂停', collapsed: false },
    { key: 'done', label: '已完成', collapsed: true },
  ];
  const STATE_LABEL = Object.fromEntries(GROUPS.map((g) => [g.key, g.label]));

  window.Tiling.app('briefs', {
    label: '简报',
    launchItems: (env) => [
      { hint: '各 AI 会话的简报与待决事项', state: {}, single: true },
      { label: '简报 · 早晨版面', hint: '左简报列表，右首条待决简报', run: () => env.openMorning() },
    ],
    create: (host) => briefsWindow(host),
  });

  // 顶栏简报提示：有“等用户决定”的简报或简报上有待确认 AI 回复时显示，点击进入早晨版面。
  (function initBriefsChip() {
    const env = window.Tiling.env;
    let seq = 0;

    async function refreshChip() {
      const chip = document.getElementById('briefs-chip');
      if (!chip) return;
      const cur = ++seq;
      try {
        const res = await env.api('briefs');
        if (cur !== seq) return;
        const items = res.briefs || [];
        const waiting = items.filter((b) => b.state === 'waiting').length;
        const replied = items.reduce((sum, b) => sum + (b.replied_notes || 0), 0);
        if (!waiting && !replied) {
          chip.hidden = true;
          chip.textContent = '';
          chip.classList.remove('has-waiting', 'has-replied');
          return;
        }
        const parts = [];
        if (waiting) parts.push(`待决 ${waiting}`);
        if (replied) parts.push(`待确认 ${replied}`);
        chip.textContent = `简报 ${parts.join(' · ')}`;
        chip.title = `${chip.textContent}；点击进入早晨版面`;
        chip.classList.toggle('has-waiting', waiting > 0);
        chip.classList.toggle('has-replied', waiting === 0 && replied > 0);
        chip.hidden = false;
      } catch { /* 服务暂不可用时隐藏提示 */ }
    }

    document.addEventListener('DOMContentLoaded', () => {
      const chip = document.getElementById('briefs-chip');
      if (chip) chip.addEventListener('click', () => env.openMorning().catch((err) => env.toast(err.message, true)));
    });
    env.on('ready', refreshChip);
    env.on('briefs', refreshChip);
    env.on('review', (e) => { if (e.pid === '_briefs') refreshChip(); });
  })();

  function briefsWindow(host) {
    const { env } = host;
    const esc = env.esc;
    const st = {
      session: host.state.session || '',
      doneOpen: Boolean(host.state.doneOpen),
    };
    let data = { briefs: [], sessions: [] };
    let seq = 0;

    host.body.innerHTML = '<div class="app-pane briefs-pane"><div class="br-panel" hidden></div><div class="br-list"><p class="muted" role="status">正在载入简报…</p></div></div>';
    host.tools.innerHTML = '<button class="btn small br-toggle" aria-expanded="false" type="button">筛选</button>' +
      '<span class="br-tools"><select class="br-session" aria-label="按会话筛选"><option value="">全部会话</option></select></span>' +
      '<span class="br-count muted"></span>';
    const toggle = host.tools.querySelector('.br-toggle');
    const tools = host.tools.querySelector('.br-tools');
    const sel = host.tools.querySelector('.br-session');
    const count = host.tools.querySelector('.br-count');
    const panel = host.body.querySelector('.br-panel');
    const list = host.body.querySelector('.br-list');

    // 窄窗时将筛选下拉收进内容区折叠栏，放宽恢复到标题栏。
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

    function activeBriefId() {
      const doc = env.focusedDoc();
      const info = doc?.inst?.info?.();
      return info && info.pid === '_briefs' ? info.doc : null;
    }

    function syncFilterOptions() {
      const sessions = data.sessions || [];
      const cur = st.session;
      sel.innerHTML = '<option value="">全部会话</option>' +
        sessions.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
      if (cur && !sessions.includes(cur)) {
        sel.insertAdjacentHTML('beforeend', `<option value="${esc(cur)}">${esc(cur)}</option>`);
      }
      sel.value = cur;
      toggle.textContent = cur ? `会话 · ${cur}` : '筛选';
    }

    function cardHtml(b, activeId) {
      const state = b.state || 'running';
      const openBadge = b.open_notes > 0 ? `<span class="chip st-open" title="待 AI 处理批注">待处理 ${b.open_notes}</span>` : '';
      const repliedBadge = b.replied_notes > 0 ? `<span class="chip st-replied" title="AI 已回复待确认">待确认 ${b.replied_notes}</span>` : '';
      const area = b.area ? `<span class="br-area">${esc(b.area)}</span>` : '';
      const summary = b.summary ? `<div class="br-summary">${esc(b.summary)}</div>` : '';
      const next = b.next
        ? `<div class="br-next"><span class="br-next-lbl">下一步</span><span class="br-next-txt">${esc(b.next)}</span>` +
          (b.eta ? `<span class="br-eta">预计 ${esc(b.eta)}</span>` : '') + '</div>'
        : (b.eta ? `<div class="br-next"><span class="br-eta">预计 ${esc(b.eta)}</span></div>` : '');
      return `<button type="button" class="br-card st-${esc(state)}${activeId === b.id ? ' active' : ''}" data-id="${esc(b.id)}">` +
        `<div class="br-card-meta"><span class="br-st st-${esc(state)}"><span class="br-dot st-${esc(state)}"></span>${esc(STATE_LABEL[state] || state)}</span>` +
        `<span class="br-sess">${esc(b.session)}</span>${area}<span class="grow"></span>` +
        `${openBadge}${repliedBadge}<span class="br-time" title="${esc(b.updated || '')}">${esc(env.fmtTime(b.updated))}</span></div>` +
        `<div class="br-title">${esc(b.title || b.id)}</div>${summary}${next}</button>`;
    }

    function render() {
      syncFilterOptions();
      const items = data.briefs || [];
      const waiting = items.filter((b) => b.state === 'waiting').length;
      count.textContent = waiting ? `${items.length} 条 · ${waiting} 待决` : `${items.length} 条`;
      host.setObject(st.session || '');
      if (!items.length) {
        list.innerHTML = st.session
          ? '<p class="br-empty">当前会话筛选下没有简报。</p>'
          : '<p class="br-empty">还没有简报。AI 会话可通过命令行 <code>marglot brief set</code> 或 MCP 写入简报。</p>';
        return;
      }
      const activeId = activeBriefId();
      let html = '';
      for (const g of GROUPS) {
        const mine = items.filter((b) => (b.state || 'running') === g.key);
        if (!mine.length) continue;
        const cards = `<div class="br-items">${mine.map((b) => cardHtml(b, activeId)).join('')}</div>`;
        if (g.collapsed) {
          html += `<details class="br-group br-${g.key}" data-state="${g.key}"${st.doneOpen ? ' open' : ''}>` +
            `<summary class="br-group-head"><span class="br-caret" aria-hidden="true">▸</span>` +
            `<span class="br-dot st-${g.key}"></span><span>${esc(g.label)}</span><span>（${mine.length}）</span></summary>` +
            `${cards}</details>`;
        } else {
          html += `<section class="br-group br-${g.key}" data-state="${g.key}">` +
            `<h3 class="br-group-head"><span class="br-dot st-${g.key}"></span><span>${esc(g.label)}</span><span>（${mine.length}）</span></h3>` +
            `${cards}</section>`;
        }
      }
      list.innerHTML = html;
    }

    async function load() {
      const cur = ++seq;
      const q = new URLSearchParams();
      if (st.session) q.set('session', st.session);
      try {
        const fresh = await env.api('briefs' + (q.toString() ? '?' + q : ''));
        if (cur !== seq) return;
        data = fresh;
        render();
      } catch (err) {
        if (cur === seq) list.innerHTML = `<p class="doc-error" role="alert">简报载入失败：${esc(err.message)} <button class="btn small" data-act="retry" type="button">重试</button></p>`;
      }
    }

    function openBrief(briefId, float = false) {
      if (!float) {
        const T = window.Tiling;
        const ws = T.state.workspaces[T.state.active];
        const ids = ws ? window.WmCore.allIds(ws) : [];
        // 优先复用当前工作区已打开的简报阅读窗口，避免重复拆出多个阅读窗。
        const existing = ids.find((id) => {
          const i = env.instance(id)?.info?.();
          return i && i.pid === '_briefs' && i.doc === briefId;
        }) || ids.find((id) => {
          const i = env.instance(id)?.info?.();
          return i && i.pid === '_briefs';
        });
        if (existing) {
          const inst = env.instance(existing);
          if (inst.info().doc !== briefId && inst.switchDoc) {
            if (!inst.switchDoc(briefId)) return;
          }
          T.run('select', existing);
          return;
        }
      }
      host.openBeside({ app: 'doc', state: { pid: '_briefs', doc: briefId } }, { float });
    }

    list.addEventListener('click', (ev) => {
      if (ev.target.closest('[data-act="retry"]')) { load(); return; }
      const card = ev.target.closest('.br-card[data-id]');
      if (!card) return;
      openBrief(card.dataset.id, ev.shiftKey);
    });
    list.addEventListener('toggle', (ev) => {
      const det = ev.target;
      if (det instanceof HTMLDetailsElement && det.classList.contains('br-done')) {
        st.doneOpen = det.open;
        host.save();
      }
    }, true);
    sel.addEventListener('change', () => {
      st.session = sel.value;
      host.save();
      load();
    });

    const offs = [
      env.on('briefs', () => load()),
      env.on('review', (e) => { if (e.pid === '_briefs') load(); }),
      env.on('focus', () => { if (data.briefs.length) render(); }),
    ];

    load();
    return {
      open: (arg) => {
        if (arg && typeof arg === 'object' && arg.session !== undefined) {
          st.session = arg.session || '';
          host.save();
        }
        load();
      },
      serialize: () => ({ session: st.session, doneOpen: st.doneOpen }),
      menuItems: () => {
        const chip = document.getElementById('briefs-chip');
        const narrow = chip && !chip.hidden && getComputedStyle(chip).display === 'none';
        return [
          { label: narrow ? `早晨版面（${chip.textContent.replace(/^简报\s*/, '')}）` : '早晨版面', run: () => env.openMorning() },
          { label: '刷新简报', run: () => load() },
        ];
      },
      destroy() { resize.disconnect(); offs.forEach((off) => off()); },
    };
  }
})();
