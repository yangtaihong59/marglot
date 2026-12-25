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
    showCrossrefs: (on) => body.classList.toggle('show-crossrefs', on === true),
    synced: (on) => body.classList.toggle('show-synced', on),
    hlUnread: (on) => body.classList.toggle('hl-unread', on),
  };
  const DEFAULTS = { font: 'serif', size: 'm', width: 'm', ids: true, notesPlace: 'side', wordCount: true, synced: true, showCrossrefs: false, hlUnread: true, autoNextUnread: false, floats: 'logical', swipe: true, autoCompile: true };
  for (const [key, fn] of Object.entries(APPLY)) fn(env.prefs.get(key, DEFAULTS[key]));

  function change(key, value, set = v => setPref(key, v)) {
    const read = () => env.prefs.get(key, DEFAULTS[key] ?? (key === 'mainMod' ? 'alt' : 'auto'));
    const old = read();
    set(value);
    env.activity.setting(key, old, value, read, set);
  }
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
      (has('crossrefs') ? check('showCrossrefs', '显示双向引用') : '') +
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
        if (b) { change(key, b.dataset.v); mark(b.dataset.v); }
      });
    });
    root.querySelectorAll('input[data-pref]').forEach((box) => {
      const key = box.dataset.pref;
      box.checked = env.prefs.get(key, DEFAULTS[key]) === true;
      box.addEventListener('change', () => change(key, box.checked));
    });
  }

  // 插件设置按服务保存。开关只写入本地草稿并经服务端预检联动项；离开插件页或点击“立即应用”时一次性提交并刷新。
  function pluginRow(p, names) {
    const esc = env.esc;
    const id = p.display_name === p.name ? '' : p.name;
    const info = p.fixed ? '服务必需' : p.requires.length ? '依赖 ' + p.requires.map((key) => names.get(key) || key).join('、') : '';
    const detail = [id, info].filter(Boolean).join(' · ');
    const label = id ? `${p.display_name}（${id}）` : p.display_name;
    return `<label class="set-row plugin-row" data-row-id="${esc(p.name)}"><span class="plugin-meta">` +
      `<span class="plugin-head-line"><strong>${esc(p.display_name)}</strong>` +
      (detail ? `<small>${esc(detail)}</small>` : '') +
      '<span class="plugin-pending" hidden></span></span>' +
      `<span class="plugin-summary">${esc(p.summary)}</span></span>` +
      `<input type="checkbox" role="switch" aria-label="${esc(label)}" data-plugin-id="${esc(p.name)}"` +
      `${p.enabled ? ' checked' : ''}${p.fixed ? ' disabled' : ''}></label>`;
  }

  function orderCategories(items, officialOrder) {
    const seen = [...new Set(items.map((p) => p.category || '其他'))];
    return seen.sort((a, b) => {
      const ia = officialOrder.indexOf(a);
      const ib = officialOrder.indexOf(b);
      if (ia !== -1 || ib !== -1) return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
      if (a === '其他') return 1;
      if (b === '其他') return -1;
      return a.localeCompare(b, 'zh-CN');
    });
  }

  function pluginSettings(host) {
    const general = host.body.querySelector('.settings-pane');
    const pane = document.createElement('section');
    pane.className = 'app-pane settings-section plugin-pane';
    host.body.append(pane);
    host.tools.innerHTML = '<div class="seg settings-tabs" role="group" aria-label="设置分组">' +
      '<button type="button" data-section="general">常规</button><button type="button" data-section="plugins">插件</button></div>';
    const send = (body) => env.api('plugins/settings', { method: 'POST', body });

    let revision = '';
    let categories = [];
    let plugins = [];
    let names = new Map();
    let byName = new Map();
    let loaded = false;
    let query = '';
    let explicit = new Map();
    let pendingChanges = {};
    let linked = {};
    let pendingConfirmation = '';
    let previewSeq = 0;
    let pendingPreview = Promise.resolve();
    let applying = false;
    let confirmDeferred = false;
    let lastError = '';

    const hasPending = () => Object.keys(pendingChanges).length > 0 || explicit.size > 0;

    function buildShell() {
      pane.innerHTML = '<div class="plugin-top">' +
        '<div class="plugin-search"><input type="search" class="plugin-search-input" placeholder="搜索插件名称或简介…" aria-label="搜索插件"></div>' +
        '<div class="plugin-bar" role="status" aria-live="polite"></div></div>' +
        '<div class="plugin-list"></div>';
      const search = pane.querySelector('.plugin-search-input');
      search.value = query;
      search.addEventListener('input', () => {
        query = search.value.trim();
        renderList();
      });
      pane.querySelector('.plugin-bar').addEventListener('click', (ev) => {
        if (ev.target.closest('.plugin-undo')) undo();
        else if (ev.target.closest('.plugin-apply')) applyChanges({ manual: true });
        else if (ev.target.closest('.plugin-reload')) load(host.body.scrollTop);
      });
    }

    function renderBar() {
      const bar = pane.querySelector('.plugin-bar');
      if (!bar) return;
      const count = Object.keys(pendingChanges).length;
      bar.classList.toggle('has-pending', count > 0);
      bar.classList.toggle('has-error', !!lastError);
      if (lastError) {
        bar.innerHTML = `<span class="warn">${env.esc(lastError)}</span>` +
          '<span class="plugin-bar-actions"><button type="button" class="btn ghost plugin-reload">重新加载</button></span>';
        return;
      }
      if (count > 0) {
        bar.innerHTML = `<span class="plugin-bar-text">${applying ? '正在应用更改…' : `${count} 项改动，离开设置时自动应用`}</span>` +
          '<span class="plugin-bar-actions">' +
          `<button type="button" class="btn ghost plugin-undo"${applying ? ' disabled' : ''}>撤销</button>` +
          `<button type="button" class="btn primary plugin-apply"${applying ? ' disabled' : ''}>立即应用</button></span>`;
        return;
      }
      bar.innerHTML = '<span class="set-note">开关适用于此服务的所有论文，离开设置时自动应用并刷新。</span>';
    }

    function syncRows() {
      for (const row of pane.querySelectorAll('.plugin-row')) {
        const name = row.dataset.rowId;
        const orig = byName.get(name);
        if (!orig) continue;
        const changed = Object.prototype.hasOwnProperty.call(pendingChanges, name);
        const on = changed ? pendingChanges[name] : orig.enabled;
        const input = row.querySelector('input[data-plugin-id]');
        if (input) {
          input.checked = on;
          input.disabled = orig.fixed || applying;
        }
        row.classList.toggle('is-changed', changed);
        const badge = row.querySelector('.plugin-pending');
        if (!badge) continue;
        const link = linked[name];
        if (link && link.by && link.by.length) {
          const who = link.by.map((k) => names.get(k) || k).join('、');
          badge.textContent = `将随 ${who} 一起${link.enabled ? '开启' : '关闭'}`;
          badge.className = 'plugin-pending is-linked';
          badge.hidden = false;
        } else if (changed) {
          badge.textContent = on ? '待开启' : '待关闭';
          badge.className = 'plugin-pending';
          badge.hidden = false;
        } else {
          badge.textContent = '';
          badge.hidden = true;
        }
      }
    }

    function matches(p, q) {
      if (!q) return true;
      const needle = q.toLowerCase();
      return `${p.display_name} ${p.name} ${p.summary} ${p.category || ''}`.toLowerCase().includes(needle);
    }

    function renderSection(sec, items, filtering) {
      const third = sec.source === 'third-party';
      if (!items.length && (!third || filtering)) return '';
      const cats = orderCategories(items, categories);
      const body = items.length
        ? cats.map((cat) => {
          const rows = items.filter((p) => (p.category || '其他') === cat);
          return `<div class="plugin-cat" data-category="${env.esc(cat)}"><h4>${env.esc(cat)}</h4>` +
            `<div class="group">${rows.map((p) => pluginRow(p, names)).join('')}</div></div>`;
        }).join('')
        : '<p class="set-note plugin-empty">暂未检测到已安装的第三方插件。</p>';
      const badge = third ? ' <span class="plugin-badge">非官方</span>' : '';
      const meta = sec.desc ? `<span class="plugin-tier-meta">${env.esc(sec.desc)}</span>` : '';
      const trust = third ? '<p class="set-note plugin-trust-note">点选开启会导入本机模块以读取权限，请只选择可信插件。</p>' : '';
      return `<section class="plugin-tier${third ? ' is-third-party' : ''}" data-source="${sec.source}"` +
        `${sec.tier ? ` data-tier="${sec.tier}"` : ''}>` +
        `<header class="plugin-tier-head"><h3>${env.esc(sec.title)}${badge}</h3>${meta}</header>${trust}${body}</section>`;
    }

    function renderList() {
      const list = pane.querySelector('.plugin-list');
      if (!list) return;
      const filtering = query.length > 0;
      const shown = plugins.filter((p) => matches(p, query));
      const sections = [
        { title: '官方 · 基础', desc: '框架基础功能，默认启用', source: 'official', tier: 'base',
          items: shown.filter((p) => p.source === 'official' && p.tier === 'base') },
        { title: '官方 · 扩展', desc: '按需开启的官方能力', source: 'official', tier: 'extension',
          items: shown.filter((p) => p.source === 'official' && p.tier === 'extension') },
        { title: '第三方', desc: '', source: 'third-party', tier: '',
          items: shown.filter((p) => p.source === 'third-party') },
      ];
      const html = sections.map((s) => renderSection(s, s.items, filtering)).join('');
      list.innerHTML = html || `<p class="set-note plugin-empty">没有找到与「${env.esc(query)}」匹配的插件。</p>`;
      syncRows();
    }

    function resetDraft() {
      explicit = new Map();
      pendingChanges = {};
      linked = {};
      pendingConfirmation = '';
      confirmDeferred = false;
      lastError = '';
      previewSeq += 1;
    }

    function undo() {
      if (applying) return;
      resetDraft();
      renderBar();
      syncRows();
    }

    async function load(top = 0) {
      pane.innerHTML = '<p role="status" class="set-note">正在读取插件…</p>';
      try {
        const data = await send({});
        revision = data.revision;
        categories = data.categories || [];
        plugins = data.plugins || [];
        names = new Map(plugins.map((p) => [p.name, p.display_name]));
        byName = new Map(plugins.map((p) => [p.name, p]));
        loaded = true;
        resetDraft();
        buildShell();
        renderBar();
        renderList();
        host.body.scrollTop = top;
      } catch (err) {
        loaded = false;
        pane.innerHTML = `<p role="status" class="set-note"><span class="warn">${env.esc(err.message)}</span> ` +
          '<button type="button" class="link plugin-reload">重新加载</button></p>';
        pane.querySelector('.plugin-reload').onclick = () => load(top);
      }
    }

    pane.addEventListener('change', (ev) => {
      const input = ev.target;
      const name = input.dataset.pluginId;
      if (!name) return;
      const nextVal = input.checked;
      if (applying) { syncRows(); return; }
      const orig = byName.get(name);
      const nextExplicit = new Map(explicit);
      nextExplicit.delete(name);
      nextExplicit.set(name, nextVal);
      if (nextExplicit.size === 1 && orig && nextVal === orig.enabled) {
        resetDraft();
        renderBar();
        syncRows();
        return;
      }
      const seq = ++previewSeq;
      const task = send({ changes: Object.fromEntries(nextExplicit), revision, preview: true }).then((result) => {
        if (seq !== previewSeq) return;
        pendingChanges = result.changes || {};
        linked = result.linked || {};
        pendingConfirmation = result.confirmation || '';
        confirmDeferred = false;
        lastError = '';
        explicit = new Map([...nextExplicit].filter(([k, v]) => pendingChanges[k] === v));
        renderBar();
        syncRows();
      }).catch((err) => {
        if (seq !== previewSeq) return;
        lastError = err.message;
        renderBar();
        syncRows();
      });
      pendingPreview = task;
    });

    async function applyChanges({ manual = false, background = false } = {}) {
      await pendingPreview;
      const keys = Object.keys(pendingChanges);
      if (!keys.length || applying || refreshing) return true;
      if (!manual && confirmDeferred) return false;
      if (hasDraft()) {
        env.toast('请先保存或取消未完成的编辑，再应用插件更改。', true);
        return false;
      }
      if (background && pendingConfirmation) return false;
      const changesToApply = { ...pendingChanges };
      applying = true;
      if (pane.isConnected) {
        pane.setAttribute('aria-busy', 'true');
        renderBar();
        syncRows();
      }
      try {
        let result = await send({ changes: changesToApply, revision });
        if (result.confirmation) {
          if (background) return false;
          if (!confirm(result.confirmation + '\n\n确认应用这些更改并刷新页面？')) {
            confirmDeferred = true;
            env.toast('已取消应用，待应用改动仍保留。');
            return false;
          }
          result = await send({ changes: changesToApply, revision, confirmation: result.confirmation });
          if (result.confirmation) throw new Error('插件权限发生变化，请重新核对。');
        }
        resetDraft();
        refresh(result.enabled);
        return true;
      } catch (err) {
        lastError = err.message;
        if (pane.isConnected) renderBar();
        else env.toast('插件设置未更新：' + err.message, true);
        return false;
      } finally {
        applying = false;
        if (pane.isConnected) {
          pane.removeAttribute('aria-busy');
          renderBar();
          syncRows();
        }
      }
    }

    function select(showPlugins, top = 0) {
      const leaving = !pane.hidden && !showPlugins;
      general.hidden = showPlugins;
      pane.hidden = !showPlugins;
      host.body.scrollTop = 0;
      for (const b of host.tools.querySelectorAll('[data-section]')) {
        b.setAttribute('aria-pressed', String((b.dataset.section === 'plugins') === showPlugins));
      }
      if (showPlugins && !loaded) load(top);
      host.save();
      if (leaving && hasPending()) applyChanges();
    }

    host.tools.addEventListener('click', (ev) => {
      if (ev.target.dataset.section) select(ev.target.dataset.section === 'plugins');
    });

    // 设置窗口失焦（焦点移到别的窗口或切换工作区）、页面隐藏、关闭设置窗口时自动应用。
    const offFocus = env.on('focus', (id) => {
      if (id !== host.id && !pane.hidden && hasPending()) applyChanges();
    });
    const onVisibility = () => {
      if (document.hidden && !pane.hidden && hasPending()) applyChanges({ background: true });
    };
    document.addEventListener('visibilitychange', onVisibility);

    select(!!host.state.plugins, host.state.top);
    return {
      serialize: () => pane.hidden ? {} : { plugins: true, top: host.body.scrollTop },
      destroy() {
        offFocus();
        document.removeEventListener('visibilitychange', onVisibility);
        if (hasPending()) applyChanges();
      },
    };
  }

  // 其他标签页或 CLI 也能改插件。编辑中保留原页面，待用户保存或取消后再刷新。
  // 刷新前同步 persist，复用一键升级重启后的接回机制，保留工作区、窗口与阅读位置。
  function hasDraft() {
    return env.windows().some(({ inst }) => inst.dirty?.()) ||
      [...document.querySelectorAll('textarea:not([readonly])')].some((el) => el.value !== el.defaultValue);
  }
  let refreshing = false;
  function reloadKeepingState() {
    if (env.persist) env.persist();
    location.reload();
  }
  function refresh(enabled) {
    if (refreshing || enabled.join(' ') === [...env.plugins].join(' ')) return;
    refreshing = true;
    if (!hasDraft()) { reloadKeepingState(); return; }
    env.toast('插件已变更。请先保存或取消编辑，完成后页面将自动刷新。', true);
    const timer = setInterval(() => {
      if (!hasDraft()) { clearInterval(timer); reloadKeepingState(); }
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
      sel.addEventListener('change', () => change('mainMod', sel.value, window.Tiling.setMainMod));
      const theme = host.body.querySelector('.s-theme');
      const mark = (t) => theme.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.theme === t)));
      mark(env.prefs.get('theme', 'auto'));
      theme.addEventListener('click', (ev) => {
        const b = ev.target.closest('button[data-theme]');
        if (b) { change('theme', b.dataset.theme, window.Tiling.setTheme); mark(b.dataset.theme); }
      });
      bindPrefs(host.body);
      const offPref = env.on('preference', key => {
        const v = env.prefs.get(key, DEFAULTS[key]);
        if (key === 'theme') return mark(v);
        if (key === 'mainMod') { sel.value = v; return; }
        const field = host.body.querySelector('[data-pref="' + key + '"]');
        if (!field) return;
        if (field.matches('input')) field.checked = !!v;
        else field.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
      });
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
      return {
        ...base,
        destroy() {
          offPref();
          offUpdate();
          base.destroy();
        },
      };
    },
  });
})();
