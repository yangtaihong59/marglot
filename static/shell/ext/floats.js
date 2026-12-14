// 文档扩展 floats（后端同名插件把图表浮动体排到段落逻辑位置，行带 relocated 与 source_order）：图表上方“PDF 中位于 … 之后”的说明。
// 设置里的“图表位置”选 LaTeX 源码时，阅读窗口按 source_order 排行（apps/doc.js 的 ordered），这条说明也就不再显示。
'use strict';
window.Tiling.docExt('floats', {
  rowPrefix(row) {
    const env = window.Tiling.env;
    if (!row.relocated || env.prefs.get('floats', 'logical') === 'source') return '';
    return '<div class="relocated-note" title="前端按段落逻辑位置显示图表；LaTeX 与 PDF 不变。可在 设置 → 常规 → 文档显示 → 图表位置 切回源码顺序">' +
      `PDF 中位于 ${env.esc(row.relocated.source_after || '开头')} 之后 · ${env.esc(row.relocated.rule_name)}</div>`;
  },
});
