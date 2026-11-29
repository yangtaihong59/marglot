// 内置插件 katex（前端）：用 KaTeX（static/vendor/katex，由服务端在核心脚本之前注入）排版公式。
// 后端插件 katex 经钩子 doc.finish 给 /document 响应加 katex_macros（稿件导言区的宏，按语言）。
(function () {
  'use strict';
  window.Marglot.plugin('katex', (ctx) => ({
    math: {
      ready: () => !!window.katex,
      render(el, tex, { display, lang }) {
        const all = (ctx.S.doc && ctx.S.doc.katex_macros) || {};
        window.katex.render(tex, el, {
          displayMode: display,
          throwOnError: false,
          strict: 'ignore',
          trust: (opts) => opts.command === '\\htmlClass',
          macros: Object.assign({}, all[lang] || {}),  // 每次给副本：\gdef 之类不污染宏表
        });
      },
    },
  }));
})();
