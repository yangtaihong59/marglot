// 图 / 表全屏查看（window.Zoom）。
// 桌面：点任意处或 Esc 关闭。触屏（手机、平板）：双指缩放（以两指中点为不动点）、单指拖动、双击放大 / 复原，点空白处或右上角关闭。
'use strict';
(function () {
  const CLOSE_SVG = '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';

  // src：图片地址；node：要放进全屏层的元素（表格副本）。touch：用触屏手势。
  function open({ src = '', node = null, touch = false }) {
    const overlay = document.createElement('div');
    overlay.className = 'zoom';
    const stage = document.createElement('div');
    stage.className = 'zoom-stage';
    if (node) { stage.classList.add('zoom-table'); stage.appendChild(node); } else {
      const img = document.createElement('img');
      img.src = src;
      img.alt = '';
      stage.appendChild(img);
    }
    overlay.appendChild(stage);
    const onKey = (ev) => { if (ev.key === 'Escape') close(); };
    const close = () => { overlay.remove(); document.removeEventListener('keydown', onKey); };
    document.addEventListener('keydown', onKey);
    if (!touch) {
      overlay.addEventListener('click', close);
      document.body.appendChild(overlay);
      return;
    }
    overlay.classList.add('touch');
    overlay.insertAdjacentHTML('beforeend', `<button type="button" class="zoom-close" aria-label="关闭">${CLOSE_SVG}</button>` +
      '<div class="zoom-hint">双指缩放 · 双击放大</div>');
    document.body.appendChild(overlay);
    bindGestures(overlay, stage, close, fitScale(overlay, stage, node));
  }

  // 比屏幕大的表格先整体缩到放得下（最小缩放即此值），再按需放大。
  function fitScale(overlay, stage, node) {
    if (!node) return 1;
    const w = Math.max(stage.offsetWidth, node.scrollWidth + 2);
    const h = Math.max(stage.offsetHeight, node.scrollHeight);
    const fit = Math.min(1, (overlay.clientWidth - 32) / w, (overlay.clientHeight - 104) / h);
    return fit > 0 ? fit : 1;
  }

  function bindGestures(overlay, stage, close, kMin) {
    let k = kMin;
    let tx = 0;
    let ty = 0;
    let g = null;        // 手势起点
    let moved = false;
    let lastTap = 0;
    const apply = () => { stage.style.transform = `translate(${tx}px, ${ty}px) scale(${k})`; overlay.classList.toggle('zoomed', k > kMin * 1.01); };
    const settle = () => { k = Math.min(6, Math.max(kMin, k)); if (k <= kMin * 1.01) { k = kMin; tx = 0; ty = 0; } };
    const dist = (a, b) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
    const mid = (a, b) => [(a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2];
    const center = () => { const r = overlay.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
    apply();

    overlay.addEventListener('touchstart', (ev) => {
      const t = ev.touches;
      if (t.length === 2) g = { d: dist(t[0], t[1]), m: mid(t[0], t[1]), k, tx, ty };
      else if (t.length === 1) g = { x: t[0].clientX, y: t[0].clientY, tx, ty };
      moved = false;
    }, { passive: true });

    overlay.addEventListener('touchmove', (ev) => {
      if (!g) return;
      const t = ev.touches;
      ev.preventDefault();
      if (t.length === 2 && g.d) {
        // 两指中点在缩放前后对准内容上的同一点（stage 以中心为变换原点）。
        const [cx, cy] = center();
        const [mx, my] = mid(t[0], t[1]);
        const nk = Math.min(6, Math.max(kMin * 0.85, g.k * dist(t[0], t[1]) / g.d));
        tx = mx - cx - (g.m[0] - cx - g.tx) * nk / g.k;
        ty = my - cy - (g.m[1] - cy - g.ty) * nk / g.k;
        k = nk;
        moved = true;
      } else if (t.length === 1 && g.x != null && k > kMin * 1.01) {
        tx = g.tx + t[0].clientX - g.x;
        ty = g.ty + t[0].clientY - g.y;
        moved = true;
      }
      apply();
    }, { passive: false });
    overlay.addEventListener('touchend', (ev) => { if (!ev.touches.length) { g = null; settle(); apply(); } });

    // 轻点：关闭按钮、空白处关闭；内容上双击放大到 2.5 倍（以点按处为中心）或复原。
    overlay.addEventListener('click', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (moved) { moved = false; return; }
      if (!t || t.closest('.zoom-close') || !stage.contains(t)) { close(); return; }
      const now = Date.now();
      if (now - lastTap > 320) { lastTap = now; return; }
      lastTap = 0;
      if (k > kMin * 1.01) { k = kMin; tx = 0; ty = 0; } else {
        const [cx, cy] = center();
        k = kMin * 2.5;
        tx = -(ev.clientX - cx) * 1.5;
        ty = -(ev.clientY - cy) * 1.5;
      }
      apply();
    });
  }

  // 表格全屏：复制表格（含已渲染的公式）与图注，去掉批注引文高亮。
  function table(wrap, touch) {
    const fig = wrap.closest('figure.float');
    const cell = wrap.closest('.cell');
    const box = document.createElement('div');
    box.className = 'zoom-doc ' + (cell ? [...cell.classList].filter((c) => c !== 'alt').join(' ') : 'cell');
    if (cell && cell.dataset.lang) box.dataset.lang = cell.dataset.lang;
    if (cell && cell.getAttribute('lang')) box.setAttribute('lang', cell.getAttribute('lang'));
    const cap = fig && fig.querySelector('.caption');
    if (cap) box.appendChild(cap.cloneNode(true));
    box.appendChild(wrap.cloneNode(true));
    box.querySelectorAll('mark.qmark').forEach((m) => m.replaceWith(...m.childNodes));
    open({ node: box, touch });
  }

  window.Zoom = Object.freeze({ open, table });
})();
