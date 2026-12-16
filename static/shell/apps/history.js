// 跨来源历史只使用服务端明确签发的逆操作。窗口和浏览器偏好只在本页保留。
'use strict';
(function (W) {
  const { env } = W, { ui } = env;
  const actions = { restore: '恢复', undo: '撤销', redo: '重做' };
  const route = pid => 'papers/' + encodeURIComponent(pid) + '/history';
  const names = { progress: '更新进度', close: '完结', reopen: '重开', edit: '编辑', delete: '删除', ...actions };
  const recent = [];
  async function apply(pid, event, action) {
    if (pid !== env.paper() && pid !== '_briefs') return env.toast('请回到原论文操作', true);
    try {
      const result = await env.api(route(pid), { method: 'POST', body: { id: event.id, action } });
      env.emit('history', { pid, ref: result.ref });
      if (result.ref?.kind === 'note') await env.review(pid).refreshNotes();
      notify(pid, result, '已' + actions[action]);
    } catch (e) {
      env.toast(e.message, true);
      env.emit('history', { pid });
    }
  }
  function notify(pid, result, message) {
    const event = result?.history_event || result;
    const action = event?.actions?.find(a => Object.hasOwn(actions, a));
    if (!event?.id || !action) return env.toast(message);
    ui.undo({ message, label: actions[action], run: () => apply(pid, event, action) });
  }
  function local(title, label, key, run) {
    const pid = env.paper(), ws = W.state.active;
    if (key) {
      const old = recent.findIndex(x => x.key === key);
      if (old >= 0) recent.splice(old, 1);
    }
    const entry = { title, label, pid, ws, key, run() {
      if (!recent.includes(entry) || pid !== env.paper() || ws !== W.state.active)
        return env.toast('当前工作区或内容已变更，无法恢复', true);
      if (run() === false) return env.toast('设置已有新修改，未覆盖', true);
      recent.splice(recent.indexOf(entry), 1);
      env.emit('local-history');
    } };
    recent.unshift(entry);
    recent.length = Math.min(20, recent.length);
    ui.undo({ message: title, label, run: entry.run });
    env.emit('local-history');
  }
  env.activity = Object.freeze({
    notify,
    closed(app, state, floating) {
      const label = W.apps().find(x => x.name === app)?.label || app;
      local('已关闭窗口 · ' + label, '重新打开', null, () => W.open({ app, state }, { float: floating }));
    },
    setting(key, before, after, read, set) {
      if (before === after) return;
      local('已调整偏好 · ' + key + ' → ' + after, '撤销', key, () => {
        if (read() !== after) return false;
        set(before);
        env.emit('preference', key);
      });
    },
  });

  // 只折叠相邻、同一任务、无逆操作的相同进度。允许时间戳与修订号不同。
  function groupProgress(events) {
    const groups = [];
    for (const event of events) {
      let signature;
      if (event.source === 'task' && event.action === 'progress' && event.key &&
          Number.isFinite(event.progress) && !event.actions.length) {
        const { id, revision, created, ...content } = event;
        signature = JSON.stringify(content);
      }
      const prev = groups.at(-1);
      if (signature && signature === prev?.signature) prev.earlier.push(event);
      else groups.push({ event, earlier: [], signature });
    }
    return groups;
  }

  W.app('history', {
    label: '操作历史', launchTail: 2,
    launchItems: () => [{ single: true, hint: '对象历史、撤销、恢复窗口和偏好设置', state: {} }],
    create(host) {
      const localList = ui.stack(), events = ui.stack();
      const query = ui.input({ label: '筛选对象链接', placeholder: '短链接或网页地址', value: host.state.url || '' });
      const pane = ui.panel({ children: [localList, ui.filterBar({ children: [query,
        ui.button({ label: '查询历史', onClick: () => load() }),
        ui.button({ label: '显示全部', onClick: () => open({ url: '' }) }),
      ] }), events] });
      pane.classList.add('history-pane');
      host.body.replaceChildren(pane);
      let pid, seq = 0, dead = false;
      function locals() {
        localList.replaceChildren(...recent.filter(x => x.pid === env.paper() && x.ws === W.state.active)
          .map(x => ui.row({ children: [x.title, ui.button({ label: x.label, onClick: x.run })] })));
      }
      function card(e) {
        const el = ui.card({ title: e.title, children: [
          ui.row({ children: [ui.badge({ label: e.action === 'progress' && Number.isFinite(e.progress) ? '更新进度 ' + e.progress + '%' : names[e.action] || e.action }), ui.tag({ label: ui.sourceName(e.source) }),
            [e.author, e.created && env.fmtTime(e.created)].filter(Boolean).join(' · ')] }), e.text,
          ui.actionBar({ children: [
            ...e.actions.filter(a => Object.hasOwn(actions, a)).map(a => ui.button({ label: actions[a], onClick: () => apply(pid, e, a) })),
            ui.button({ label: '打开来源', onClick: () => env.objects.open(e.ref) }),
          ] }),
        ] });
        el.dataset.historyId = e.id;
        return el;
      }
      function entry({ event, earlier }) {
        const current = card(event);
        if (!earlier.length) return current;
        const folded = document.createElement('details');
        const label = document.createElement('summary');
        label.textContent = '查看此前相同进度（' + earlier.length + '）';
        folded.append(label);
        folded.ontoggle = () => {
          if (folded.open && !folded.querySelector('ul')) folded.append(ui.list({ items: earlier, render: card }));
        };
        current.append(folded);
        return current;
      }
      async function load() {
        if (dead) return;
        const req = ++seq;
        if (pid && pid !== env.paper()) query.value = '';
        pid = env.paper();
        locals();
        if (!pid) return events.replaceChildren(ui.empty({ message: '请先选择论文' }));
        const url = query.value.trim();
        events.replaceChildren(ui.loading());
        try {
          const data = await env.api(route(pid) + (url ? '?url=' + encodeURIComponent(url) : ''));
          if (req !== seq || dead) return;
          events.replaceChildren(...(data.unavailable.length ? [ui.error({ message: '暂不可用 · ' + data.unavailable.join('、') })] : []),
            data.events.length ? ui.list({ items: groupProgress(data.events), render: entry }) : ui.empty({ message: '暂无匹配历史' }));
        } catch (e) {
          if (req === seq && !dead) events.replaceChildren(ui.error({ message: e.message, retry: load }));
        }
      }
      function open(target) {
        if (target?.url != null) query.value = target.url;
        load();
      }
      query.onkeydown = ev => { if (!ev.isComposing && ev.key === 'Enter') load(); };
      const offs = [env.on('focus', () => { if (pid !== env.paper()) load(); }),
        env.on('history', load), env.on('tasks', load), env.on('local-history', locals),
        env.on('review', e => { if (e.kind === 'notes' && e.pid === pid) load(); })];
      queueMicrotask(load);
      return { open, serialize: () => ({ url: query.value }), destroy() { dead = true; offs.forEach(off => off()); } };
    },
  });
})(window.Tiling);
