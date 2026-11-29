// 内置插件 floats（前端；后端同名插件经钩子 doc.rows 把图表浮动体排到段落逻辑位置，行带 relocated 与 source_order）。
// 设置 → 视图里的“图表位置”（插槽 settings-view）、按 LaTeX 源码顺序显示（钩子 rowOrder）与图表上方的
// “PDF 中位于 … 之后”说明（钩子 rowPrefix）。插件关闭时服务端不重排，这些界面也不存在。
(function () {
  'use strict';
  const ROW = '<div class="set-row" data-plugin="floats"><span class="set-label">图表位置</span><div class="seg" id="floats-toggle" role="group" aria-label="图表位置"><button type="button" data-floats="logical" title="图表放在首次引用它的段落之后（或稿件声明的锚点），不跟随 PDF 版面">段落逻辑</button><button type="button" data-floats="source" title="按 LaTeX 源码中的位置">LaTeX 源码</button></div></div>';

  window.Marglot.plugin('floats', (ctx) => {
    const { esc, prefs, pressed } = ctx;
    // logical：按段落逻辑（服务端已排好）；source：按 LaTeX 源码顺序（行带 source_order）。
    let mode = prefs.get('floats', 'logical') === 'source' ? 'source' : 'logical';

    function setMode(next) {
      mode = next === 'source' ? 'source' : 'logical';
      pressed('floats', mode);
      prefs.set('floats', mode);
      ctx.reorderRows();
    }

    return {
      slots: { 'settings-view': ROW },
      mount() {
        pressed('floats', mode);
        document.addEventListener('click', (ev) => {
          const b = ev.target instanceof Element ? ev.target.closest('button[data-floats]') : null;
          if (b) setMode(b.dataset.floats);
        });
      },
      rowOrder: (rows) => (mode === 'source' && rows.some((r) => r.relocated)
        ? rows.slice().sort((a, b) => (a.source_order ?? 0) - (b.source_order ?? 0)) : null),
      rowPrefix: (row) => (row.relocated && mode !== 'source'
        ? `<div class="relocated-note" title="前端按段落逻辑位置显示图表；LaTeX 与 PDF 不变。可在 设置 → 视图 → 图表位置 切回源码顺序">` +
          `PDF 中位于 ${esc(row.relocated.source_after || '开头')} 之后 · ${esc(row.relocated.rule_name)}</div>` : ''),
    };
  });
})();
