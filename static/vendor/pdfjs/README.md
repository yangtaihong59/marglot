pdf.js（pdfjs-dist 6.5.438，2026-11-01 发布，Apache-2.0，见 LICENSE）。
来源：npm pack pdfjs-dist@6.5.438；只取 build/pdf.min.mjs、build/pdf.worker.min.mjs、web/pdf_viewer.mjs、web/pdf_viewer.css 与 web/images/loading-icon.gif。
未带 cmaps / standard_fonts / wasm：LaTeX 产出的 PDF 字体都已嵌入，阅读器以 isEvalSupported:false 加载。
