// 应用“设置”：窗口管理（mainMod）、外观（主题、字体、字号、版心）、文档显示（段落编号、“已同步”标记、图表位置）、阅读与触屏手势。
// 插件开关记在服务端，其余偏好记在本浏览器，作用于所有窗口；语言视图（中 / 双 / 英）在每个阅读窗口的标题栏里各自选。
'use strict';
(function () {
  const K = window.WmKeys;
  const env = window.Tiling.env;
  const body = document.body;

  // ---------------------------------------------------------------- 偏好 → body 上的类（页面载入时就套用）
  const APPLY = {
    font: (v) => body.classList.toggle('font-sans', v === 'sans'),
    size: (v) => { body.classList.remove('size-s', 'size-l'); if (v !== 'm') body.classList.add('size-' + v); },
    width: (v) => { body.classList.remove('width-s', 'width-l'); if (v !== 'm') body.classList.add('width-' + v); },
    ids: (on) => body.classList.toggle('hide-ids', !on),
    synced: (on) => body.classList.toggle('show-synced', on),
    hlUnread: (on) => body.classList.toggle('hl-unread', on),
  };
  const DEFAULTS = { font: 'serif', size: 'm', width: 'm', ids: true, notesPlace: 'side', wordCount: true, synced: true, hlUnread: true, autoNextUnread: false, floats: 'logical', swipe: true, autoCompile: true };
  for (const [key, fn] of Object.entries(APPLY)) fn(env.prefs.get(key, DEFAULTS[key]));

  function setPref(key, value) {
    env.prefs.set(key, value);
    if (APPLY[key]) APPLY[key](value);
    if (key === 'floats') env.emit('floats', value);   // 阅读窗口按新的行顺序重画
    if (key === 'notesPlace') env.emit('notesPlace', value);
    if (key === 'wordCount') env.emit('docCounts', value);
  }

  // ---------------------------------------------------------------- 界面
  const seg = (key, label, options) => `<div class="set-row"><span class="set-label">${label}</span>` +
    `<div class="seg" role="group" aria-label="${label}" data-pref="${key}">` +
    options.map(([v, t, title = '']) => `<button type="button" data-v="${v}"${title ? ` title="${title}"` : ''}>${t}</button>`).join('') + '</div></div>';
  const check = (key, label) => `<label class="check set-row"><span>${label}</span><input type="checkbox" data-pref="${key}"></label>`;
  const has = (plugin) => env.plugins.has(plugin);

  function paneHtml(mac) {
    return '<div class="app-pane settings-section settings-pane">' +
      '<h4>窗口管理</h4><div class="group">' +
      '<div class="set-row"><span class="set-label">mainMod</span><select class="s-mainmod" aria-label="mainMod">' +
      `<option value="alt">${mac ? 'Option ⌥' : 'Alt'}</option><option value="ctrl-shift">Ctrl+Shift</option></select></div>` +
      '</div><p class="muted small">Ctrl+Shift 模式下，“mainMod+Shift”组合改为 Ctrl+Shift+' + (mac ? '⌥' : 'Alt') +
      '。浏览器保留的 Ctrl+Shift+Q（退出浏览器）、Ctrl+Shift+J（开发者工具）无法被页面拦下。</p>' +
      '<h4>外观</h4><div class="group">' +
      '<div class="set-row"><span class="set-label">主题</span><div class="seg s-theme" role="group" aria-label="主题">' +
      '<button type="button" data-theme="auto">自动</button><button type="button" data-theme="light">浅色</button>' +
      '<button type="button" data-theme="dark">深色</button></div></div>' +
      seg('font', '字体', [['serif', '衬线'], ['sans', '无衬线']]) +
      seg('size', '字号', [['s', '小'], ['m', '中'], ['l', '大']]) +
      seg('width', '版心', [['s', '窄'], ['m', '标准'], ['l', '宽']]) + '</div>' +
      '<h4>文档显示</h4><div class="group">' + check('ids', '段落编号') +
      (has('word-count') ? check('wordCount', '显示字数统计') : '') +
      (has('sync-badges') ? check('synced', '“已同步”标记') : '') +
      seg('notesPlace', '批注位置', [['side', '旁注'], ['below', '段后']]) +
      '<p class="set-note">窄窗和触屏设备自动在段后显示批注。</p>' +
      (has('floats') ? seg('floats', '图表位置', [['logical', '段落逻辑', '图表放在首次引用它的段落之后（或稿件声明的锚点），不跟随 PDF 版面'],
        ['source', 'LaTeX 源码', '按 LaTeX 源码中的位置']]) : '') + '</div>' +
      (has('reading-progress') ? '<h4>阅读</h4><div class="group">' + check('hlUnread', '突出未读段') +
        check('autoNextUnread', '标已读后跳到下一段未读') + '</div>' : '') +
      (has('block-edit') ? '<h4>编辑</h4><div class="group">' + check('autoCompile', '保存源码后自动重编 PDF') + '</div>' : '') +
      '<h4>触屏</h4><div class="group">' + check('swipe', '在阅读窗口左右滑动切换中 / 双 / 英') + '</div>' +
      '<h4>更新</h4><div class="group">' +
      '<label class="check set-row"><span>自动检查更新</span><input type="checkbox" class="s-auto-update" checked></label>' +
      '<div class="set-row"><span class="set-label">当前版本</span><span class="s-version muted">–</span></div></div>' +
      '<p class="muted small s-update-note">后台每 6 小时只读查询上游提交，不上传本地信息；也可设环境变量 MARGLOT_NO_UPDATE_CHECK=1 关闭。</p>' +
      '</div>';
  }

  // 分段按钮（data-pref）与复选框（data-pref）都直接读写同名偏好。
  function bindPrefs(root) {
    root.querySelectorAll('.seg[data-pref]').forEach((group) => {
      const key = group.dataset.pref;
      const mark = (v) => group.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
      mark(env.prefs.get(key, DEFAULTS[key]));
      group.addEventListener('click', (ev) => {
        const b = ev.target.closest('button[data-v]');
        if (b) { setPref(key, b.dataset.v); mark(b.dataset.v); }
      });
    });
    root.querySelectorAll('input[data-pref]').forEach((box) => {
      const key = box.dataset.pref;
      box.checked = env.prefs.get(key, DEFAULTS[key]) === true;
      box.addEventListener('change', () => setPref(key, box.checked));
    });
  }

  // 插件设置按服务保存。服务端计算联动项，确认后再送回同一份变更说明。
  function pluginRow(p, names) {
    const esc = env.esc;
    const id = p.display_name === p.name ? '' : p.name;
    const info = p.fixed ? '服务必需' : p.requires.length ? '依赖 ' + p.requires.map((key) => names.get(key) || key).join('、') : '';
    const detail = [id, info].filter(Boolean).join(' · ');
    const label = id ? `${p.display_name}（${id}）` : p.display_name;
    return `<label class="set-row plugin-row"><span><strong>${esc(p.display_name)}</strong>` +
      (detail ? `<small>${esc(detail)}</small>` : '') +
      `<span class="plugin-summary">${esc(p.summary)}</span></span>` +
      `<input type="checkbox" role="switch" aria-label="${esc(label)}" data-plugin-id="${esc(p.name)}"` +
      `${p.enabled ? ' checked' : ''}${p.fixed ? ' disabled' : ''}></label>`;
  }

  function pluginSettings(host) {
    const general = host.body.querySelector('.settings-pane');
    const pane = document.createElement('section');
    pane.className = 'app-pane settings-section plugin-pane';
    host.body.append(pane);
    host.tools.innerHTML = '<div class="seg settings-tabs" role="group" aria-label="设置分组">' +
      '<button type="button" data-section="general">常规</button><button type="button" data-section="plugins">插件</button></div>';
    const send = (body) => env.api('plugins/settings', { method: 'POST', body });
    let revision, busy = false;
    function error(err) {
      const note = pane.querySelector('[role=status]');
      note.innerHTML = `<span class="warn">${env.esc(err.message)}</span> <button type="button" class="link">重新加载</button>`;
      note.querySelector('button').onclick = () => load();
      note.scrollIntoView({ block: 'nearest' });
    }
    async function load(top = 0) {
      pane.innerHTML = '<p role="status" class="set-note">正在读取插件…</p>';
      try {
        const data = await send({});
        revision = data.revision;
        const names = new Map(data.plugins.map((p) => [p.name, p.display_name]));
        const groups = [['可选插件', 'optional'], ['第三方插件', 'external'], ['基础插件', 'base']];
        pane.innerHTML = '<p role="status" class="set-note">开关适用于此服务的所有论文，保存后页面会自动刷新。</p>' +
          groups.map(([title, group]) => {
            const rows = data.plugins.filter((p) => p.group === group);
            if (!rows.length) return '';
            const hint = group === 'external' ? '<p class="set-note">点选开启会导入本机模块以读取权限，请只选择可信插件。</p>' : '';
            return `<h4>${title}</h4>${hint}<div class="group">${rows.map((p) => pluginRow(p, names)).join('')}</div>`;
          }).join('');
        host.body.scrollTop = top;
      } catch (err) { error(err); }
    }
    pane.addEventListener('change', async (ev) => {
      const input = ev.target;
      const name = input.dataset.pluginId;
      if (!name) return;
      const enabled = input.checked;
      input.checked = !enabled;
      if (busy) return;
      if (hasDraft()) { env.toast('请先保存或取消未完成的编辑，再切换插件。', true); return; }
      busy = true;
      pane.setAttribute('aria-busy', 'true');
      try {
        const body = { name, enabled, revision };
        let result = await send(body);
        if (result.confirmation) {
          if (!confirm(result.confirmation + '\n\n确认更改并刷新页面？')) return;
          result = await send({ ...body, confirmation: result.confirmation });
          if (result.confirmation) throw new Error('权限发生变化，请重新核对。');
        }
        refresh(result.enabled);
      } catch (err) { error(err); }
      finally {
        busy = false;
        pane.removeAttribute('aria-busy');
      }
    });
    function select(plugins, top = 0) {
      general.hidden = plugins;
      pane.hidden = !plugins;
      host.body.scrollTop = 0;
      for (const b of host.tools.querySelectorAll('[data-section]')) {
        b.setAttribute('aria-pressed', String((b.dataset.section === 'plugins') === plugins));
      }
      if (plugins && !pane.childNodes.length) load(top);
      host.save();
    }
    host.tools.addEventListener('click', (ev) => {
      if (ev.target.dataset.section) select(ev.target.dataset.section === 'plugins');
    });
    select(!!host.state.plugins, host.state.top);
    return { serialize: () => pane.hidden ? {} : { plugins: true, top: host.body.scrollTop } };
  }

  // 其他标签页或 CLI 也能改插件。编辑中保留原页面，待用户保存或取消后再刷新。
  function hasDraft() {
    return env.windows().some(({ inst }) => inst.dirty?.()) ||
      [...document.querySelectorAll('textarea:not([readonly])')].some((el) => el.value !== el.defaultValue);
  }
  let refreshing = false;
  function refresh(enabled) {
    if (refreshing || enabled.join(' ') === [...env.plugins].join(' ')) return;
    refreshing = true;
    if (!hasDraft()) { location.reload(); return; }
    env.toast('插件已变更。请先保存或取消编辑，完成后页面将自动刷新。', true);
    const timer = setInterval(() => {
      if (!hasDraft()) { clearInterval(timer); location.reload(); }
    }, 1000);
  }
  env.on('plugins', refresh);

  window.Tiling.app('settings', {
    label: '设置',
    launchItems: () => [{ hint: 'mainMod、主题、字体、字号、版心、文档显示、阅读、插件', state: {}, single: true }],
    create(host) {
      host.body.innerHTML = paneHtml(K.isMac(navigator.platform));
      const sel = host.body.querySelector('.s-mainmod');
      sel.value = env.mainMod;
      sel.addEventListener('change', () => window.Tiling.setMainMod(sel.value));
      const theme = host.body.querySelector('.s-theme');
      const mark = (t) => theme.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.theme === t)));
      mark(env.prefs.get('theme', 'auto'));
      theme.addEventListener('click', (ev) => {
        const b = ev.target.closest('button[data-theme]');
        if (b) { window.Tiling.setTheme(b.dataset.theme); mark(b.dataset.theme); }
      });
      bindPrefs(host.body);
      const autoBox = host.body.querySelector('.s-auto-update');
      const verEl = host.body.querySelector('.s-version');
      const noteEl = host.body.querySelector('.s-update-note');
      const applyUpdate = (data) => {
        if (!data || !autoBox.isConnected) return;
        autoBox.checked = !!data.enabled;
        autoBox.disabled = !!data.env_disabled;
        verEl.textContent = (data.current && data.current.label) || '–';
        noteEl.textContent = data.env_disabled
          ? '已由环境变量 MARGLOT_NO_UPDATE_CHECK 关闭自动检查。'
          : '后台每 6 小时只读查询上游提交，不上传本地信息；也可设环境变量 MARGLOT_NO_UPDATE_CHECK=1 关闭。';
      };
      if (env.updateState && env.updateState()) applyUpdate(env.updateState());
      env.api('update').then(applyUpdate).catch(() => {});
      const offUpdate = env.on('update-state', applyUpdate);
      autoBox.addEventListener('change', async () => {
        const nextVal = autoBox.checked;
        autoBox.disabled = true;
        try {
          const next = await env.api('update/settings', { method: 'POST', body: { auto_update_check: nextVal } });
          env.emit('update', next);
          applyUpdate(next);
        } catch (err) {
          autoBox.checked = !nextVal;
          autoBox.disabled = false;
          env.toast(err.message, true);
        }
      });
      const base = pluginSettings(host);
      return { ...base, destroy: () => offUpdate() };
    },
  });
})();
