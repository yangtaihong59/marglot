// 对象引用复用已有链接目录、打开处理器和浏览器历史。预览只读，不触发窗口挂载。
'use strict';
(function ({ env }) {
  const describe = () => env.api('objects');
  const resolve = (input, { signal } = {}) => typeof input === 'string'
    ? env.api('objects/resolve?' + new URLSearchParams({ url: input }), { signal })
    : env.api('objects/resolve', { method: 'POST', body: input, signal });
  function copyMenu(anchor, input, title) {
    return env.ui.dropdown({ anchor, items: env.linkMenu(input, title).map(({ label, run }) => ({ label, onClick: run })) });
  }
  let hovered, timer;
  function leave() {
    clearTimeout(timer);
    if (hovered && hovered === env.tooltip.anchor) env.tooltip.hide(true);
    hovered = null;
  }
  function preview(event) {
    const anchor = event.target.closest?.('a.brief-link:not(.is-broken)');
    if (!anchor || hovered === anchor) return;
    leave();
    hovered = anchor;
    timer = setTimeout(async () => {
      try {
        const result = await resolve(anchor.dataset.short || anchor.href);
        if (anchor !== hovered || !anchor.isConnected) return;
        env.tooltip.show(anchor, result.ok
          ? `<strong>${env.esc(result.title)}</strong><div>${env.esc(result.preview)}</div>`
          : env.esc(result.reason));
      } catch { /* 旧后端或预览不可用时仍保留原链接。 */ }
    }, 300);
  }
  for (const name of ['mouseover', 'focusin']) document.addEventListener(name, preview);
  for (const name of ['mouseout', 'focusout']) document.addEventListener(name, (ev) => {
    if (hovered?.contains(ev.target) && !hovered.contains(ev.relatedTarget)) leave();
  });
  document.addEventListener('pointerdown', leave, true);
  Object.defineProperty(env, 'objects', { value: Object.freeze({
    describe, resolve, open: env.openLink, copy: env.copyLink, copyMenu,
  }), enumerable: true });
})(window.Tiling);
