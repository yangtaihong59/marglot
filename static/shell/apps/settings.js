// 应用“设置”：窗口管理（mainMod）、外观（主题、字体、字号、版心）、正文显示（段落编号、“已同步”标记、图表位置）、阅读与触屏手势。
// 都是全局偏好（记在本浏览器），作用于所有窗口；语言视图（中 / 双 / 英）在每个文档窗口的标题栏里各自选。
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
    if (key === 'floats') env.emit('floats', value);   // 文档窗口按新的行顺序重画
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
    return '<div class="app-pane settings-pane">' +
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
      '<h4>正文</h4><div class="group">' + check('ids', '段落编号') +
      (has('word-count') ? check('wordCount', '正文显示字数统计') : '') +
      (has('sync-badges') ? check('synced', '“已同步”标记') : '') +
      seg('notesPlace', '批注位置', [['side', '旁注'], ['below', '段后']]) +
      '<p class="set-note">窄窗和触屏设备自动在段后显示批注。</p>' +
      (has('floats') ? seg('floats', '图表位置', [['logical', '段落逻辑', '图表放在首次引用它的段落之后（或稿件声明的锚点），不跟随 PDF 版面'],
        ['source', 'LaTeX 源码', '按 LaTeX 源码中的位置']]) : '') + '</div>' +
      (has('reading-progress') ? '<h4>阅读</h4><div class="group">' + check('hlUnread', '突出未读段') +
        check('autoNextUnread', '标已读后跳到下一段未读') + '</div>' : '') +
      (has('block-edit') ? '<h4>编辑</h4><div class="group">' + check('autoCompile', '保存源码后自动重编 PDF') + '</div>' : '') +
      '<h4>触屏</h4><div class="group">' + check('swipe', '在正文上左右滑动切换中 / 双 / 英') + '</div>' +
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

  window.Tiling.app('settings', {
    label: '设置',
    launchItems: () => [{ label: '设置', hint: 'mainMod、主题、字体、字号、版心、正文显示、阅读', state: {}, single: true }],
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
      return { serialize: () => ({}) };
    },
  });
})();
