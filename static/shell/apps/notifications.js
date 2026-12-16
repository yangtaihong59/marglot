// 每个工作区独立收件箱。读取不改变已读标志，也不会领取或确认任务。
'use strict';
(function (W) {
  const { env } = W, { ui } = env;
  const names = { decision: '待答复', reply: '批注回复', review: '待确认', blocked: '受阻', task: '任务变更' };
  const bell = document.createElement('button');
  bell.id = 'inbox-btn';
  bell.type = 'button';
  bell.className = 'ib';
  bell.innerHTML = '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M3 15h14l-2-3V8a5 5 0 0 0-10 0v4z M8 17q2 3 4 0 M10 1v2" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg><span hidden></span>';
  document.querySelector('#settings-btn').before(bell);
  const count = bell.querySelector('span');
  let token = 0, key, panel, data, loading, posting = false;
  const identity = () => JSON.stringify([env.paper(), W.state.active]);
  function mark(n) {
    count.hidden = !n;
    count.textContent = n > 99 ? '99+' : String(n || '');
    bell.title = '通知 · ' + (n || 0) + ' 条未读';
    bell.setAttribute('aria-label', bell.title);
  }
  async function sync(change) {
    if (posting) { update(); return; }
    const pid = env.paper(), workspace = W.state.active;
    const id = ++token;
    key = identity();
    if (!pid) { mark(0); return; }
    const path = 'papers/' + encodeURIComponent(pid) + '/notifications?workspace=' + encodeURIComponent(workspace);
    const accept = () => token === id && key === identity();
    try {
      if (change) posting = true;
      const next = await env.api(path, change ? { method: 'POST', body: { ...change, workspace } } : {});
      if (accept()) {
        const updated = JSON.stringify(data) !== JSON.stringify(next);
        data = next;
        mark(next.unread);
        if (updated || change || panel?.failed) panel?.render();
      }
    } catch (error) {
      if (accept()) panel?.error(error.message);
    } finally {
      if (change) { posting = false; if (key !== identity()) switched(); }
    }
  }
  function open() {
    if (panel) return;
    if (!env.paper()) return env.toast('请先选择论文', true);
    const area = ui.stack({ children: [ui.loading()] });
    const modal = ui.dialog({ title: '通知', children: [area], onClose: () => { panel = null; } });
    modal.classList.add('inbox-panel');
    const filters = {};
    function select(label, key, options) {
      return ui.select({ label, value: filters[key], options: [{ value: '', label }, ...options],
        onChange(value) { filters[key] = value; render(); } });
    }
    function card(item) {
      const when = item.later ? '提醒于 ' + env.fmtTime(item.later) : item.created && env.fmtTime(item.created);
      const el = ui.card({ title: item.title, children: [
        ui.row({ children: [ui.badge({ label: names[item.category] || item.category }),
          ui.tag({ label: ui.sourceName(item.source) }), [item.read ? '已读' : '未读', when].filter(Boolean).join(' · ')] }), item.text,
        ui.actionBar({ children: [
          ui.button({ label: '打开来源', onClick: () => { modal.close(); return env.objects.open(item.ref); } }),
          ui.button({ label: item.read ? '标为未读' : '标为已读', onClick: () => sync({ action: 'read', id: item.id, read: !item.read }) }),
          ui.button({ label: item.later ? '取消提醒' : '一小时后提醒',
            onClick: () => sync({ action: 'later', id: item.id, seconds: item.later ? 0 : 3600 }) }),
        ] }),
      ] });
      el.dataset.notification = item.id;
      return el;
    }
    function render() {
      panel.failed = false;
      const { items, settings } = data;
      const sources = [...new Set(items.map(x => x.source).filter(Boolean))];
      if (!sources.includes(filters.source)) filters.source = '';
      const visible = items.filter(x => (!filters.source || filters.source === x.source) &&
        (!filters.category || filters.category === x.category) &&
        (!filters.status || filters.status === (x.later ? '稍后' : x.read ? '已读' : '未读')));
      const options = document.createElement('details');
      options.open = area.querySelector('details')?.open || false;
      const summary = document.createElement('summary');
      summary.textContent = '此工作区的提醒类别';
      options.append(summary, ui.row({ children: Object.entries(settings).map(([key, on]) =>
        ui.button({ label: names[key] || key, selected: on, onClick: () => sync({ action: 'settings', settings: { [key]: !on } }) })) }));
      area.replaceChildren(ui.filterBar({ children: [
        select('全部来源', 'source', sources.map(value => ({ value, label: ui.sourceName(value) }))), select('全部类别', 'category', Object.entries(names).map(([value, label]) => ({ value, label }))),
        select('全部状态', 'status', ['未读', '已读', '稍后']),
        ui.button({ label: '全部已读', disabled: !items.some(x => !x.read), onClick: () => sync({ action: 'read_all' }) }),
      ] }), options, visible.length ? ui.list({ items: visible, render: card }) : ui.empty({ message: '暂无匹配的通知' }));
    }
    panel = { modal, render, error(message) {
      panel.failed = true;
      area.replaceChildren(ui.error({ message, retry: () => sync() }));
    } };
    if (data) render();
    sync();
  }
  bell.onclick = open;
  function switched() {
    if (key === identity()) return;
    panel?.modal.close();
    data = null;
    mark(0);
    sync();
  }
  function update() {
    clearTimeout(loading);
    loading = setTimeout(() => sync(), 200);
  }
  env.on('ready', switched);
  env.on('wm', switched);
  env.on('tasks', update);
  env.on('review', e => { if (e.kind === 'notes') update(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) update(); });
  setInterval(() => { if (!document.hidden) sync(); }, 30000);
})(window.Tiling);
