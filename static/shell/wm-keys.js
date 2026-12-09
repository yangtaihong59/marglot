// 窗口管理器快捷键（纯函数，不碰 DOM）。设计见 static/DESIGN.md 第 3 节。
// 一律按 event.code 匹配：Mac 上 Option+字母的 event.key 是特殊字符（⌥H = ˙），不可靠。从不使用 Cmd（metaKey）组合。
'use strict';
(function (root) {
  // mainMod：'alt'（Linux / Windows 的 Alt，Mac 的 Option ⌥）或 'ctrl-shift'。
  // 每种 mainMod 下“mainMod”与“mainMod+Shift”两层各要求的修饰键（必须完全一致）。
  const MODS = {
    alt: { base: { alt: true, ctrl: false, shift: false }, shifted: { alt: true, ctrl: false, shift: true } },
    'ctrl-shift': { base: { alt: false, ctrl: true, shift: true }, shifted: { alt: true, ctrl: true, shift: true } },
  };

  const DIRS = { KeyH: 'l', KeyJ: 'd', KeyK: 'u', KeyL: 'r', ArrowLeft: 'l', ArrowDown: 'd', ArrowUp: 'u', ArrowRight: 'r' };
  // mainMod 层（不带 Shift）的单键动作。
  const BASE = { KeyF: 'fullscreen', KeyV: 'float', KeyQ: 'close', Enter: 'launcher', NumpadEnter: 'launcher', KeyE: 'togglesplit' };

  const digit = (code) => { const m = /^(?:Digit|Numpad)([1-9])$/.exec(code); return m ? +m[1] : null; };
  const modsOf = (ev) => ({ alt: !!ev.altKey, ctrl: !!ev.ctrlKey, shift: !!ev.shiftKey });
  const same = (a, b) => a.alt === b.alt && a.ctrl === b.ctrl && a.shift === b.shift;

  // 按键 → { action, arg } 或 null。action：focus / swap（arg 方向 l r u d）、workspace / movetows（arg 1..9）、
  // fullscreen、float、close、launcher、togglesplit。
  function match(ev, mainMod = 'alt') {
    if (ev.metaKey) return null;
    const mod = MODS[mainMod] || MODS.alt;
    const m = modsOf(ev);
    const n = digit(ev.code);
    if (same(m, mod.base)) {
      if (DIRS[ev.code]) return { action: 'focus', arg: DIRS[ev.code] };
      if (n) return { action: 'workspace', arg: n };
      if (BASE[ev.code]) return { action: BASE[ev.code], arg: null };
    }
    if (same(m, mod.shifted)) {
      if (DIRS[ev.code]) return { action: 'swap', arg: DIRS[ev.code] };
      if (n) return { action: 'movetows', arg: n };
    }
    return null;
  }

  // 鼠标手势的修饰键：只看 mainMod 层（不带额外 Shift）。
  function isMainMod(ev, mainMod = 'alt') {
    if (ev.metaKey) return false;
    return same(modsOf(ev), (MODS[mainMod] || MODS.alt).base);
  }

  // 焦点在可输入元素里：无 mainMod 的按键一律不拦截。
  function isEditable(target) {
    if (!target || !target.closest) return false;
    return !!(target.isContentEditable || target.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]'));
  }

  const isMac = (platform) => /Mac|iPhone|iPad/.test(platform || '');

  // 写给人看的组合键（快捷键帮助与设置里用）。
  function label(mainMod, platform, { shift = false } = {}) {
    const mac = isMac(platform);
    const alt = mac ? '⌥' : 'Alt';
    if (mainMod === 'ctrl-shift') return shift ? `Ctrl+Shift+${alt}` : 'Ctrl+Shift';
    return shift ? `${alt}+Shift` : alt;
  }

  root.WmKeys = Object.freeze({ match, isMainMod, isEditable, isMac, label, MODS: Object.keys(MODS) });
})(typeof window !== 'undefined' ? window : globalThis);
