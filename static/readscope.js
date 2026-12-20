/* 已读进度、“读后有改动”计数与跳转的纯函数（无 DOM 依赖，可在 node 中单测；浏览器中挂在 window.ReadScope）。 */
(function (root) {
  'use strict';

  // 当前语言视图下，这一段能不能被读到。判定与 static/shell/doc-render.js 的渲染一致：
  //  - 只有标题以外的正文段（type === 'block'）才计入；标题、已删除段（对比基准里的旧文）不计。
  //  - 单语视图：该语言的 row.cells[lang] 存在（缺失侧渲染为“稿中没有这个编号”占位，且被 CSS 隐藏）；
  //  - 并排视图：两种语言至少一侧存在（只有一侧的段落折叠成“某语言缺 N 段”条，仍可展开阅读存在的那一侧）。
  //  view 可以是 {mode, langs}，也可以是旧短写法 zh / en / dual（dual 即 zh|en）。
  const LEGACY = ['zh', 'en'];
  function langsOf(view) {
    if (view && typeof view === 'object' && Array.isArray(view.langs)) return view.langs;
    if (typeof view === 'string' && view !== 'dual' && view !== 'both') return view.indexOf('|') >= 0 ? view.split('|') : [view];
    return LEGACY;
  }
  function readable(row, view) {
    if (!row || row.type !== 'block' || row.deleted) return false;
    return langsOf(view).some((l) => !!(row.cells && row.cells[l]));
  }

  // 进度：分母 = 当前视图下可阅读的段；分子 = 其中 isRead 为真的段。
  function progress(rows, view, isRead) {
    let read = 0;
    let total = 0;
    for (const row of rows) {
      if (!readable(row, view)) continue;
      total += 1;
      if (isRead(row)) read += 1;
    }
    return { read, total };
  }

  // 当前视图下可阅读且 test 为真的段数（如“读后有改动”的段）。
  function count(rows, view, test) {
    let n = 0;
    for (const row of rows) if (readable(row, view) && test(row)) n += 1;
    return n;
  }

  // 从下标 from 出发（不含 from 本身）沿 dir（+1/-1）找下一个“可阅读且 want 为真”的段，到头后循环；
  // skip(row, i) 为真的段（例如被筛选隐藏）也跳过。from 为 -1 且 dir>0 时从头开始。找不到返回 -1。
  function nextWhere(rows, view, want, from, dir, skip) {
    const n = rows.length;
    for (let step = 1; step <= n; step += 1) {
      const i = (((from + dir * step) % n) + n) % n;
      const row = rows[i];
      if (!readable(row, view) || !want(row)) continue;
      if (skip && skip(row, i)) continue;
      return i;
    }
    return -1;
  }
  const nextUnread = (rows, view, isRead, from, dir, skip) => nextWhere(rows, view, (row) => !isRead(row), from, dir, skip);

  const api = { readable, progress, count, nextWhere, nextUnread };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ReadScope = api;
}(typeof window !== 'undefined' ? window : globalThis));
