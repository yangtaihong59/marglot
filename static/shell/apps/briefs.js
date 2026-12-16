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
      { hint: '各 AI 会话的进展与待决事项，含当前论文已提交的结果', run: () => env.openBriefs() },
    ],
    create: (host) => briefsWindow(host),
  });

  // 列表与详情共用同一个版本条件。撤回资格只取服务返回的当前版本。
  const pending = new Set();
  const reversible = new Map();
  async function transition(brief, action) {
    const { env } = window.Tiling;
    const { id, version } = brief;
    if (pending.has(id)) return;
    const editing = () => env.windows().some(({ inst }) => inst.win?.pid === '_briefs' && inst.win.doc === id && inst.dirty?.());
    if (editing()) return env.toast('请先保存或取消这条简报的批注草稿', true);
    pending.add(id);
    try {
      const result = await env.api(`briefs/${encodeURIComponent(id)}/${action}`, {
        method: 'POST', body: { if_version: version },
      });
      if (result.can_restore) env.ui.undo({
        message: '简报已完结，更新或服务重启前可撤回', label: '撤回完结',
        run: () => transition(result, 'restore'),
      });
      else env.toast(result.state === 'waiting' ? '简报已回到待决列表' : '简报已完结');
    } catch (err) {
      env.toast(err.message, true);
    } finally {
      pending.delete(id);
      env.emit('briefs', { changed: [id] });
      if (!editing()) env.reloadDoc('_briefs', id);
    }
  }

  function attachAction(container, brief) {
    const action = brief.state === 'waiting' ? 'complete'
      : brief.state === 'done' && brief.can_restore ? 'restore' : '';
    const old = container.querySelector('.br-action');
    if (old?.dataset.action === action && old.dataset.version === String(brief.version)) return;
    old?.remove();
    if (!action) return;
    const finish = action === 'complete';
    container.append(window.Tiling.env.ui.button({
      className: 'br-action', plain: true, label: finish ? '完结简报' : '撤回完结',
      title: finish ? '移入已完成，保留全部批注' : '服务重启或简报更新前可撤回',
      data: { action, version: brief.version },
      onClick(ev) {
        ev.stopPropagation();
        return transition(brief, action);
      },
    }));
  }

  function syncHeader(inst) {
    const win = inst?.win;
    if (win?.pid !== '_briefs') return;
    const brief = win.data?.header?.brief;
    const meta = win.root.querySelector('.brief-head .bh-meta');
    if (meta && brief) attachAction(meta, { ...brief, can_restore: reversible.get(brief.id) === brief.version });
  }

  // 顶栏简报提示：有“等用户决定”的简报或简报上有待确认 AI 回复时显示，点击打开简报。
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
        reversible.clear();
        for (const b of items) if (b.can_restore) reversible.set(b.id, b.version);
        for (const { inst } of env.windows()) syncHeader(inst);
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
        chip.title = `${chip.textContent}；点击打开简报`;
        chip.classList.toggle('has-waiting', waiting > 0);
        chip.classList.toggle('has-replied', waiting === 0 && replied > 0);
        chip.hidden = false;
      } catch { /* 服务暂不可用时隐藏提示 */ }
    }

    document.addEventListener('DOMContentLoaded', () => {
      const chip = document.getElementById('briefs-chip');
      if (chip) chip.addEventListener('click', () => env.openBriefs().catch((err) => env.toast(err.message, true)));
    });
    env.on('doc', ({ id, kind }) => { if (kind === 'render') syncHeader(env.instance(id)); });
    env.on('ready', refreshChip);
    env.on('briefs', refreshChip);
    env.on('review', (e) => { if (e.pid === '_briefs') refreshChip(); });
  })();

  function briefsWindow(host) {
    const { env } = host;
    const esc = env.esc;
    const st = {
      session: host.state.session || '',
      sourcePaper: host.state.sourcePaper || null,
      doneOpen: Boolean(host.state.doneOpen),
    };
    let data = { briefs: [], sessions: [] };
    const { ui } = env;
    const paper = () => host.paper() || st.sourcePaper;
    let taskSeq = 0, loadedPaper, formal = [], dialog, dead = false;
    const actionNames = { confirm: '确认完成', revise: '退回修改' };
    let seq = 0;

    host.body.innerHTML = '<div class="app-pane briefs-pane"><div class="br-list"></div></div>';
    const tools = document.createElement('span');
    tools.className = 'picker br-tools';
    const label = document.createElement('span');
    label.className = 'picker-label win-current';
    const sel = ui.select({ label: '按会话筛选', options: [{ value: '', label: '全部会话' }] });
    sel.className = 'picker-native br-session';
    tools.append(label, sel);
    const count = document.createElement('span');
    count.className = 'br-count muted';
    host.tools.replaceChildren(tools, count);
    const list = host.body.querySelector('.br-list');
    list.append(ui.loading({ message: '正在载入简报…' }));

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
      label.textContent = tools.title = cur || '全部会话';
    }

    function cardHtml(b, activeId) {
      const state = b.state || 'running';
      const openBadge = b.open_notes > 0 ? `<span class="chip st-open" title="待 AI 处理批注">待处理 ${b.open_notes}</span>` : '';
      const repliedBadge = b.replied_notes > 0 ? `<span class="chip st-replied" title="AI 已回复待确认">待确认 ${b.replied_notes}</span>` : '';
      const area = b.area ? `<span class="br-area">${esc(b.area)}</span>` : '';
      const summary = b.summary ? `<div class="br-summary">${b.summary_html || esc(b.summary)}</div>` : '';
      const next = b.next
        ? `<div class="br-next"><span class="br-next-lbl">下一步</span><span class="br-next-txt">${b.next_html || esc(b.next)}</span>` +
          (b.eta ? `<span class="br-eta">预计 ${b.eta_html || esc(b.eta)}</span>` : '') + '</div>'
        : (b.eta ? `<div class="br-next"><span class="br-eta">预计 ${b.eta_html || esc(b.eta)}</span></div>` : '');
      return `<article class="br-card st-${esc(state)}${activeId === b.id ? ' active' : ''}" data-id="${esc(b.id)}">` +
        `<div class="br-card-meta"><span class="br-st st-${esc(state)}"><span class="br-dot st-${esc(state)}"></span>${esc(STATE_LABEL[state] || state)}</span>` +
        `<span class="br-sess">${esc(b.session)}</span>${area}<span class="grow"></span>` +
        `${openBadge}${repliedBadge}<span class="br-time" title="${esc(b.updated || '')}">${esc(env.fmtTime(b.updated))}</span></div>` +
        `<div class="br-title-row"><button type="button" class="br-title">${esc(b.title || b.id)}</button></div>${summary}${next}</article>`;
    }

    function decide(task, action) {
      const pid = loadedPaper;
      if (!pid || pid !== paper() || dialog) return;
      const text = ui.textarea({ label: '说明', name: 'text', placeholder: '补充说明（可选）', rows: 3, maxLength: 8000 });
      const form = document.createElement('form');
      form.className = 'ui-stack';
      const cancel = ui.button({ label: '取消', onClick: () => dialog.close() });
      const save = ui.button({ label: actionNames[action], kind: 'primary', type: 'submit' });
      const error = ui.stack();
      form.append(task.title, text, error, ui.actionBar({ children: [cancel, save] }));
      dialog = ui.dialog({ title: actionNames[action], children: [form], initialFocus: text,
        dismiss: false, onClose() { dialog = null; } });
      dialog.oncancel = e => { if (save.disabled) e.preventDefault(); };
      form.onsubmit = async e => {
        e.preventDefault();
        if (save.disabled || dead) return;
        if (pid !== paper()) return error.replaceChildren(ui.error({ message: '来源论文已切换，未提交。' }));
        save.disabled = cancel.disabled = true;
        try {
          const result = await env.api('papers/' + encodeURIComponent(pid) + '/tasks', { method: 'POST',
            body: { action, id: task.id, revision: task.revision, text: text.value.trim() } });
          if (dead) return;
          dialog.close();
          env.emit('tasks', { pid, task: result });
          ui.toast(action === 'confirm' ? '已确认结果' : '已退回修改');
        } catch (err) {
          error.replaceChildren(ui.error({ message: err.message }));
          if (err.status === 409) loadTasks();
        } finally { save.disabled = cancel.disabled = false; }
      };
    }

    function taskCard(task) {
      const steps = { ...actionNames, create: '登记', claim: '开始处理', progress: '更新进度', submit: '提交结果',
        pause: '暂停', block: '受阻', resume: '恢复', assign: '分配', reopen: '重开', cancel: '取消' };
      const history = document.createElement('details');
      const title = document.createElement('summary');
      title.textContent = '进展记录（' + task.history.length + '）';
      history.append(title, ui.list({ items: task.history, render: h =>
        [h.created && env.fmtTime(h.created), h.author, steps[h.action] || h.action, h.text].filter(Boolean).join(' · ') }));
      const row = ui.card({ title: task.title, children: [
        ui.row({ children: [ui.badge({ label: task.label }), env.paperName(loadedPaper),
          ui.progress({ label: '进度', value: task.progress }), task.progress + '%'] }),
        task.text && ui.stack({ children: [task.text] }), history, ui.actionBar({ children: [
          ...Object.keys(actionNames).filter(a => task.status === 'review' && task.actions.includes(a))
            .map(a => ui.button({ label: actionNames[a], kind: a === 'confirm' ? 'primary' : '',
              data: { taskAction: a }, onClick: () => decide(task, a) })),
          ...task.artifacts.map((ref, i) => ui.button({ label: '打开产物 ' + (i + 1), onClick: () => env.objects.open(ref) })),
          task.ref && ui.button({ label: '定位来源', onClick: () => env.objects.open(task.ref) }),
        ] }),
      ] });
      row.classList.add('br-task');
      row.dataset.taskId = task.id;
      row.dataset.status = task.status;
      return row;
    }

    // 只合并明确引用简报的记录。其余按来源论文展示，筛选会话时不混入无关项。
    function renderTasks() {
      const expanded = new Set([...list.querySelectorAll('.br-earlier[open]')].map(el => el.dataset.group));
      list.querySelectorAll('.br-task,.br-earlier').forEach(el => el.remove());
      const groups = new Map();
      for (const task of formal) {
        const brief = task.ref?.kind === 'brief' && task.ref.identity.brief;
        const owner = brief && list.querySelector('.br-card[data-id="' + CSS.escape(brief) + '"]');
        if (!owner && st.session) continue;
        const root = owner || list;
        if (!groups.has(root)) groups.set(root, []);
        groups.get(root).push(task);
      }
      for (const [root, rows] of groups) {
        const main = rows.filter(t => ['review', 'blocked'].includes(t.status));
        const rest = rows.filter(t => !main.includes(t));
        if (root === list) list.prepend(...main.map(taskCard));
        else {
          root.append(...main.map(taskCard));
          if (main.length && root.closest('.br-done')) root.closest('.br-done').open = true;
        }
        if (!rest.length) continue;
        const fold = document.createElement('details');
        fold.className = 'br-earlier';
        fold.dataset.group = root.dataset.id || '';
        fold.open = expanded.has(fold.dataset.group);
        const summary = document.createElement('summary');
        summary.textContent = env.paperName(loadedPaper) + ' · 其他进展（' + rest.length + '）';
        fold.append(summary, ...rest.map(taskCard));
        root.append(fold);
      }
    }

    async function loadTasks() {
      const req = ++taskSeq;
      const pid = paper();
      if (loadedPaper !== pid) {
        loadedPaper = pid;
        formal = [];
        renderTasks();
      }
      if (!pid || pid === '_briefs') return;
      try {
        const res = await env.api('papers/' + encodeURIComponent(pid) + '/tasks?formal=true');
        if (dead || req !== taskSeq || pid !== paper()) return;
        formal = res.tasks;
        renderTasks();
      } catch (e) { if (!dead && req === taskSeq) env.toast('未能刷新论文进展 · ' + e.message, true); }
    }

    function render() {
      syncFilterOptions();
      const items = data.briefs || [];
      const waiting = items.filter((b) => b.state === 'waiting').length;
      count.innerHTML = waiting
        ? `<span class="br-total">${items.length} 条 · </span>${waiting} 待决` : `${items.length} 条`;
      count.title = count.textContent;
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
      const byId = new Map(items.map(b => [b.id, b]));
      for (const card of list.querySelectorAll('.br-card')) {
        attachAction(card.querySelector('.br-title-row'), byId.get(card.dataset.id));
      }
    }

    async function load() {
      loadTasks();
      const cur = ++seq;
      const q = new URLSearchParams();
      if (st.session) q.set('session', st.session);
      try {
        const fresh = await env.api('briefs' + (q.toString() ? '?' + q : ''));
        if (cur !== seq) return;
        data = fresh;
        render();
        renderTasks();
      } catch (err) {
        if (cur === seq) list.replaceChildren(env.ui.error({ message: '简报载入失败：' + err.message, retry: load }));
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
      if (ev.target.closest('.br-task,.br-earlier')) return;
      const anchor = ev.target.closest('a');
      if (anchor) {
        if (anchor.classList.contains('brief-link')) env.clickLink(ev, anchor);
        return;
      }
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

    function syncActive() {
      const activeId = activeBriefId();
      list.querySelectorAll('.br-card[data-id]').forEach((el) => {
        el.classList.toggle('active', el.dataset.id === activeId);
      });
    }

    const offs = [
      env.on('briefs', () => load()),
      env.on('review', (e) => { if (e.pid === '_briefs') load(); }),
      env.on('focus', syncActive),
      env.on('wm', () => { if (!dead && loadedPaper !== paper()) loadTasks(); }),
      env.on('tasks', e => { if (e.pid === paper()) loadTasks(); }),
    ];

    load();
    return {
      open: (arg) => {
        if (arg && Object.hasOwn(arg, 'sourcePaper')) {
          st.sourcePaper = arg.sourcePaper || null;
          host.save();
        }
        if (arg && typeof arg === 'object' && arg.session !== undefined) {
          st.session = arg.session || '';
          host.save();
        }
        load();
      },
      serialize: () => ({ ...st }),
      menuItems: () => [
        { label: '刷新简报', run: () => load() },
      ],
      destroy() { dead = true; seq++; dialog?.close(); offs.forEach((off) => off()); },
    };
  }
})();
