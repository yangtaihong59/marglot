// 快捷键（纯函数，不碰 DOM）。设计见 static/DESIGN.md 第 3 节。
// 一律按 event.code 匹配：Mac 上 Option+字母的 event.key 是特殊字符（⌥H = ˙），不可靠。从不使用 Cmd（metaKey）组合。
// 组合键写成“修饰键+code”，修饰键顺序固定为 Ctrl、Alt、Shift（如 'Alt+Shift+KeyH'、'KeyJ'、'Shift+KeyE'）。
// 每条命令有默认组合；用户改过的命令整条覆盖（overrides[id] = [组合…]，空数组即不绑定），恢复默认即删掉覆盖。
'use strict';
(function (root) {
  // mainMod：'alt'（Linux / Windows 的 Alt，Mac 的 Option ⌥）或 'ctrl-shift'；“mainMod”与“mainMod+Shift”两层的修饰键前缀。
  const MODS = {
    alt: { base: 'Alt', shifted: 'Alt+Shift' },
    'ctrl-shift': { base: 'Ctrl+Shift', shifted: 'Ctrl+Alt+Shift' },
  };
  const modOf = (mainMod) => MODS[mainMod] || MODS.alt;

  // ---------------------------------------------------------------- 命令表
  // 全局命令（窗口管理器，任何焦点下都有效）：{ id, action, arg, group, label, keys(mainMod) → 默认组合 }。
  // 应用命令（发给焦点窗口的应用）：id 为 'app:' + 应用 keys 表里的键名（即默认组合），plugin 为所需插件。
  const DIR_NAME = { l: '左', d: '下', u: '上', r: '右' };
  const DIR_KEYS = { l: ['KeyH', 'ArrowLeft'], d: ['KeyJ', 'ArrowDown'], u: ['KeyK', 'ArrowUp'], r: ['KeyL', 'ArrowRight'] };
  const COMMANDS = [];
  const add = (c) => COMMANDS.push({ scope: 'global', ...c });
  for (const d of ['l', 'd', 'u', 'r']) {
    add({ id: `focus.${d}`, action: 'focus', arg: d, group: '窗口', label: `焦点移到${DIR_NAME[d]}边的窗口`,
      keys: (m) => DIR_KEYS[d].map((k) => `${modOf(m).base}+${k}`) });
  }
  for (const d of ['l', 'd', 'u', 'r']) {
    add({ id: `swap.${d}`, action: 'swap', arg: d, group: '窗口', label: `与${DIR_NAME[d]}边的窗口交换位置`,
      keys: (m) => DIR_KEYS[d].map((k) => `${modOf(m).shifted}+${k}`) });
  }
  add({ id: 'launcher', action: 'launcher', arg: null, group: '窗口', label: '应用启动器（选中项按 Shift+Enter 以浮动窗打开）',
    keys: (m) => [`${modOf(m).base}+Enter`, `${modOf(m).base}+NumpadEnter`] });
  add({ id: 'close', action: 'close', arg: null, group: '窗口', label: '关闭焦点窗口', keys: (m) => [`${modOf(m).base}+KeyQ`] });
  add({ id: 'fullscreen', action: 'fullscreen', arg: null, group: '窗口', label: '全屏开 / 关', keys: (m) => [`${modOf(m).base}+KeyF`] });
  add({ id: 'float', action: 'float', arg: null, group: '窗口', label: '浮动开 / 关', keys: (m) => [`${modOf(m).base}+KeyV`] });
  add({ id: 'togglesplit', action: 'togglesplit', arg: null, group: '窗口', label: '切换焦点窗口所在分割的方向（左右 ↔ 上下）',
    keys: (m) => [`${modOf(m).base}+KeyE`] });
  for (let n = 1; n <= 9; n += 1) {
    add({ id: `workspace.${n}`, action: 'workspace', arg: n, group: '工作区', label: `切到工作区 ${n}`,
      keys: (m) => [`${modOf(m).base}+Digit${n}`, `${modOf(m).base}+Numpad${n}`] });
  }
  for (let n = 1; n <= 9; n += 1) {
    add({ id: `movetows.${n}`, action: 'movetows', arg: n, group: '工作区', label: `把焦点窗口移到工作区 ${n}`,
      keys: (m) => [`${modOf(m).shifted}+Digit${n}`, `${modOf(m).shifted}+Numpad${n}`] });
  }
  add({ id: 'help', action: 'help', arg: null, group: '其他', label: '打开帮助（本窗口）', keys: () => ['Shift+Slash'] });
  const BY_ID = new Map(COMMANDS.map((c) => [c.id, c]));
  // 应用与插件登记自己 keys 表里的键（code 为应用 keys 表里的键名，keys 缺省为 [code]，app 默认仅作用于阅读窗口）；
  // 帮助窗口据此列出并允许改；plugin 为所需插件（未启用时不列）。
  function registerApp(code, label, { plugin = null, group = '阅读窗口（只作用于焦点窗口）', keys = null, app = 'doc' } = {}) {
    const id = `app:${code}`;
    if (BY_ID.has(id)) return;
    const def = Array.isArray(keys) ? [...keys] : [code];
    const c = { scope: 'app', app, id, code, plugin, group, label, keys: () => [...def] };
    COMMANDS.push(c);
    BY_ID.set(id, c);
  }

  function sameBindings(a, b) {
    if (!Array.isArray(a) || !Array.isArray(b)) return false;
    const sa = new Set(a);
    const sb = new Set(b);
    return sa.size === sb.size && [...sa].every((k) => sb.has(k));
  }
  const defaults = (id, mainMod = 'alt') => { const c = BY_ID.get(id); return c ? c.keys(mainMod) : []; };
  function bindings(id, mainMod = 'alt', overrides = {}) {
    const def = defaults(id, mainMod);
    if (!overrides || !Array.isArray(overrides[id])) return def;
    return sameBindings(overrides[id], def) ? def : overrides[id];
  }

  // ---------------------------------------------------------------- 匹配
  const MOD_CODES = /^(?:Shift|Control|Alt|Meta|OS)(?:Left|Right)?$/;
  // 按键 → 组合键字符串；带 Cmd（metaKey）或只按了修饰键时为 null。
  function chordOf(ev) {
    if (ev.metaKey || !ev.code || MOD_CODES.test(ev.code)) return null;
    // 打出的是“?”（各键盘布局位置不同）一律记作 Shift+Slash
    if (ev.key === '?' && !ev.ctrlKey && !ev.altKey) return 'Shift+Slash';
    return [ev.ctrlKey && 'Ctrl', ev.altKey && 'Alt', ev.shiftKey && 'Shift', ev.code].filter(Boolean).join('+');
  }
  // 带 Ctrl / Alt 的组合在输入框里也生效；无修饰或只带 Shift 的在输入框里不拦截（照常输入）。
  const strong = (chord) => /(^|\+)(Ctrl|Alt)\+/.test(chord);

  // 组合 → 命令（先全局、后应用；同一组合只留第一条）。
  function table(mainMod = 'alt', overrides = {}) {
    const map = new Map();
    for (const c of COMMANDS) for (const k of bindings(c.id, mainMod, overrides)) if (!map.has(k)) map.set(k, c);
    return map;
  }

  // 全局命令：按键 → { action, arg } 或 null。editable 为真（焦点在输入框）时只认带 Ctrl / Alt 的组合。
  function match(ev, mainMod = 'alt', overrides = {}, { editable = false } = {}) {
    const chord = chordOf(ev);
    if (!chord || (editable && !strong(chord))) return null;
    const c = table(mainMod, overrides).get(chord);
    return c && c.scope === 'global' ? { action: c.action, arg: c.arg } : null;
  }
  // 应用命令：按键 → 应用 keys 表里的键名（如 'KeyJ'、'Shift+KeyE'）或 null；输入框里不调用。
  // 登记时 app 可以是单个应用或共享同一命令的应用列表；没登记或属于别的应用的键（如 PDF 窗口自己的 ↑/↓、g、空格）
  // 按原样（无修饰或只带 Shift）发给当前应用，只要这个键名没被当前应用登记占用。
  function matchApp(ev, mainMod = 'alt', overrides = {}, { app = null } = {}) {
    const chord = chordOf(ev);
    if (!chord) return null;
    // 重绑和禁用也要在全部参与窗口生效，原键不能再走未登记单键的回退。
    const applies = c => !app || !c.app || c.app === app || (Array.isArray(c.app) && c.app.includes(app));
    const c = table(mainMod, overrides).get(chord);
    if (c) {
      if (c.scope === 'global') return null;
      if (applies(c)) return c.code;
    }
    if (strong(chord)) return null;
    const owned = BY_ID.get(`app:${chord}`);
    if (owned && applies(owned)) return null;
    return chord;
  }

  // 鼠标手势的修饰键：只看 mainMod 层（不带额外 Shift）。
  function isMainMod(ev, mainMod = 'alt') {
    if (ev.metaKey) return false;
    const base = modOf(mainMod).base;
    return !!ev.ctrlKey === base.includes('Ctrl') && !!ev.altKey === base.includes('Alt') && !!ev.shiftKey === base.includes('Shift');
  }

  // 焦点在可输入元素里（含 CodeMirror 源码编辑器）：无 mainMod 的按键一律不拦截。
  function isEditable(target) {
    if (!target || !target.closest) return false;
    return !!(target.isContentEditable || target.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"], .cm-editor'));
  }

  const isMac = (platform) => /Mac|iPhone|iPad/.test(platform || '');

  // ---------------------------------------------------------------- 写给人看
  // mainMod 本身的写法（帮助与设置里用）。
  function label(mainMod, platform, { shift = false } = {}) {
    const mac = isMac(platform);
    const alt = mac ? '⌥' : 'Alt';
    if (mainMod === 'ctrl-shift') return shift ? `Ctrl+Shift+${alt}` : 'Ctrl+Shift';
    return shift ? `${alt}+Shift` : alt;
  }
  const CODE_NAMES = {
    Enter: 'Enter', NumpadEnter: '小键盘 Enter', Space: '空格', Slash: '/', Backslash: '\\', Comma: ',', Period: '.',
    Semicolon: ';', Quote: "'", BracketLeft: '[', BracketRight: ']', Minus: '-', Equal: '=', Backquote: '`',
    ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓', Escape: 'Esc', Tab: 'Tab', Backspace: '⌫', Delete: 'Del',
  };
  function codeName(code) {
    let m = /^Key([A-Z])$/.exec(code);
    if (m) return m[1];
    m = /^Digit(\d)$/.exec(code);
    if (m) return m[1];
    m = /^Numpad(\d)$/.exec(code);
    if (m) return `小键盘 ${m[1]}`;
    return CODE_NAMES[code] || code;
  }
  // 组合 → 键帽文字数组（如 ['⌥', 'Shift', 'H']）；'Shift+Slash' 写作 '?'。
  function keycaps(chord, platform) {
    if (chord === 'Shift+Slash') return ['?'];
    const parts = chord.split('+');
    const code = parts.pop();
    const mac = isMac(platform);
    return [...parts.map((p) => (p === 'Alt' && mac ? '⌥' : p)), codeName(code)];
  }

  root.WmKeys = Object.freeze({
    match, matchApp, chordOf, strong, table, defaults, bindings, sameBindings, keycaps, isMainMod, isEditable, isMac, label, registerApp,
    commands: () => COMMANDS.slice(), MODS: Object.keys(MODS),
  });
})(typeof window !== 'undefined' ? window : globalThis);
