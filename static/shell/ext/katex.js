// 文档扩展 katex：用 KaTeX（static/vendor/katex，由服务端作为插件早期脚本注入）排版公式。宏表按窗口的文档取。
'use strict';
window.Tiling.docExt('katex', {
  math: {
    ready: () => !!window.katex,
    render(el, tex, { display, lang, view }) {
      const all = view.data.katex_macros || {};
      window.katex.render(tex, el, {
        displayMode: display,
        throwOnError: false,
        strict: 'ignore',
        trust: (opts) => opts.command === '\\htmlClass',
        macros: Object.assign({}, all[lang] || {}),  // 每次给副本：\gdef 之类不污染宏表
      });
    },
  },
});
