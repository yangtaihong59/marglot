// 布局坐标由每个阅读面提供。焦点对齐引文，两侧卡片按阅读顺序让位。
'use strict';
window.MarginLayout = Object.freeze({
  arrange(frames, anchor, gap = 10) {
    const pivot = Math.max(0, frames.findIndex((f) => f.card === anchor));
    for (let i = pivot - 1; i >= 0; i--) {
      const f = frames[i];
      f.top = Math.min(f.top, frames[i + 1].top - gap - f.height);
    }
    for (let i = pivot + 1; i < frames.length; i++) {
      const prev = frames[i - 1];
      frames[i].top = Math.max(frames[i].top, prev.top + prev.height + gap);
    }
  },
  path(x, y, edge, endX, endY) {
    const f = (v) => v.toFixed(1);
    const mid = (edge + endX) / 2;
    return `M${f(x)},${f(y)} H${f(edge)} C${f(mid)},${f(y)} ${f(mid)},${f(endY)} ${f(endX)},${f(endY)}`;
  },
});
