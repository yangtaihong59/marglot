# PDF.js 6.5.438

用 `npm pack pdfjs-dist@6.5.438` 获取官方包（Apache-2.0，见 [LICENSE](LICENSE)）。
从包内原样复制以下文件到本目录，保留 `images/` 子目录。

- `legacy/build/pdf.min.mjs` 和 `legacy/build/pdf.worker.min.mjs`
- `legacy/web/pdf_viewer.mjs` 和 `legacy/web/pdf_viewer.css`
- 样式表引用的 `legacy/web/images/` 下的 GIF 和 SVG

为兼容 Safari 26.1，主库和独立运行的 Worker 都使用 legacy 构建。
两者各自带有 core-js 对 Map 和 WeakMap 的 `getOrInsert`、`getOrInsertComputed`
以及 `Math.sumPrecise` 的兼容实现。legacy viewer 还为搜索提供 `RegExp.escape`。

阅读器以 `isEvalSupported: false` 加载嵌入字体的 LaTeX PDF，未随包引入
`cmaps`、`standard_fonts` 和 `wasm`。
