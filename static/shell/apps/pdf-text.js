// PDF 阅读面提供的页坐标、选区和文本定位。只读文字层，避免破坏 PDF.js 搜索与复制。
'use strict';
window.PdfText = function PdfText(scroll) {
  const page = (n) => Number.isInteger(+n) ? scroll.querySelector(`.page[data-page-number="${+n}"]`) : null;
  const norm = (s) => (s || '').normalize('NFKC').replace(/[\s\u00ad]/gu, '');
  const box = (el, r) => {
    const b = el.getBoundingClientRect();
    const x = Math.max(0, (r.left - b.left) / b.width);
    const y = Math.max(0, (r.top - b.top) / b.height);
    const w = Math.min(1 - x, r.width / b.width);
    const h = Math.min(1 - y, r.height / b.height);
    return { page: +el.dataset.pageNumber, x, y, w, h };
  };
  function rows(el, range) {
    const rects = [];
    for (const r of range.getClientRects()) {
      if (!r.width || !r.height) continue;
      const next = box(el, r);
      if (!(next.w > 0 && next.h > 0)) continue;
      const prev = rects.at(-1);
      if (prev && Math.abs(prev.y - next.y) < next.h * .22 && next.x >= prev.x && next.x < prev.x + prev.w + .006) {
        prev.w = Math.max(prev.w, next.x - prev.x + next.w);
      } else rects.push(next);
    }
    return rects;
  }

  // 选区可能跨越几个 PDF.js span 或多个页面，逐页截取，绝不把页边和交互控件算进去。
  function selection() {
    const sel = getSelection();
    if (!sel?.rangeCount || sel.isCollapsed) return null;
    const range = sel.getRangeAt(0);
    if (!scroll.contains(range.startContainer) || !scroll.contains(range.endContainer)) return null;
    const texts = [];
    const rects = [];
    let prefix = '', suffix = '';
    for (const layer of scroll.querySelectorAll('.page .textLayer')) {
      if (!range.intersectsNode(layer)) continue;
      const sub = document.createRange();
      sub.selectNodeContents(layer);
      if (layer.contains(range.startContainer)) sub.setStart(range.startContainer, range.startOffset);
      if (layer.contains(range.endContainer)) sub.setEnd(range.endContainer, range.endOffset);
      if (!sub.toString().trim()) continue;
      const side = document.createRange();
      side.selectNodeContents(layer);
      side.setEnd(sub.startContainer, sub.startOffset);
      if (!texts.length) prefix = side.toString().slice(-70);
      side.selectNodeContents(layer);
      side.setStart(sub.endContainer, sub.endOffset);
      suffix = side.toString().slice(0, 70);
      texts.push(sub.toString());
      rects.push(...rows(layer.closest('.page'), sub));
    }
    if (!rects.length) return null;
    return { original: sel.toString().trim() || texts.join('\n').trim(), page: rects[0].page, rects, prefix, suffix };
  }

  // 服务端先确定版本和页码。复核本页的唯一文本区间，歧义或扫描页不猜测位置。
  function locate(item) {
    if (item.location === 'ambiguous' || item.location === 'missing') return { state: '待定位', rects: [] };
    if (item.rects?.length) return { state: '', rects: item.rects };
    const el = page(item.page);
    if (!el || !item.original) return { state: '待定位', rects: [] };
    const layer = el.querySelector('.textLayer');
    if (!layer) return { state: '待载入', rects: [] };
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    let hay = '';
    const offsets = [];
    while (walker.nextNode()) {
      const node = walker.currentNode;
      let start = 0;
      for (const char of node.data) {
        const text = norm(char);
        hay += text;
        for (let i = 0; i < text.length; i++) offsets.push({ node, start, end: start + char.length });
        start += char.length;
      }
    }
    const needle = norm(item.original);
    if (!needle || !hay) return { state: '待定位', rects: [] };
    const hits = [];
    for (let at = hay.indexOf(needle); at >= 0; at = hay.indexOf(needle, at + 1)) hits.push(at);
    const matches = hits.length <= 1 ? hits : hits.filter((at) =>
      hay.slice(0, at).endsWith(norm(item.prefix)) && hay.slice(at + needle.length).startsWith(norm(item.suffix)));
    if (matches.length !== 1) return { state: '待定位', rects: [] };
    const first = offsets[matches[0]], last = offsets[matches[0] + needle.length - 1];
    const range = document.createRange();
    range.setStart(first.node, first.start);
    range.setEnd(last.node, last.end);
    const rects = rows(el, range);
    return { state: rects.length ? '' : '待定位', rects };
  }
  return Object.freeze({ page, selection, locate });
};
