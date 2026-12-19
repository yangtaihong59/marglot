// 文档扩展 figures：正文里的 PDF 插图（占位元素 .fig-pdf[data-src]）用本地 pdf.js 画到 canvas 上，
// 按显示宽度 × devicePixelRatio 渲染，尺寸变化时重画，进入窗口滚动区附近才画（懒加载）。由旧插件 figures.js 移植：
// 观察器的 root 改为各窗口自己的滚动容器。点图全屏用 zoomFigure 给出高分辨率图。
'use strict';
(function () {
  const PDFJS = new URL('../../vendor/pdfjs/', document.currentScript.src).href;
  let lib = null;
  let worker = null;          // 所有插图共用一个 pdf.js worker
  const pages = new Map();    // 地址 → Promise<第 1 页>
  const state = new WeakMap(); // 元素 → { width, dpr, busy, again }

  async function firstPage(url) {
    if (!lib) {
      lib = await import(PDFJS + 'pdf.min.mjs');
      lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.mjs';
      worker = new lib.PDFWorker({ name: 'figures' });
    }
    if (!pages.has(url)) {
      pages.set(url, lib.getDocument({ url: new URL(url, document.baseURI).href, worker, isEvalSupported: false, enableXfa: false })
        .promise.then((pdf) => pdf.getPage(1)));
    }
    return pages.get(url);
  }

  async function renderPage(page, width) {
    const base = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: width / base.width });
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(viewport.width);
    canvas.height = Math.round(viewport.height);
    await page.render({ canvasContext: canvas.getContext('2d'), viewport, background: 'rgb(255,255,255)' }).promise;
    return canvas;
  }

  // 画一张：显示宽度由 CSS 决定（宽高比拿到页面尺寸后写入 --ar），canvas 像素 = 显示宽度 × dpr。
  async function draw(el) {
    const st = state.get(el) || {};
    state.set(el, st);
    if (st.busy) { st.again = true; return; }
    let page;
    try { page = await firstPage(el.dataset.src); } catch (err) {
      el.classList.add('fig-error');
      el.textContent = `插图读取失败：${err.message || err}`;
      return;
    }
    const base = page.getViewport({ scale: 1 });
    el.style.setProperty('--ar', String(base.width / base.height));
    const width = el.clientWidth;
    const dpr = window.devicePixelRatio || 1;
    if (!width || (st.width && Math.abs(st.width - width) / st.width < 0.05 && st.dpr === dpr)) return;
    st.busy = true;
    try {
      const canvas = await renderPage(page, width * dpr);
      const old = el.querySelector('canvas');
      if (old) old.replaceWith(canvas); else el.appendChild(canvas);
      el.classList.add('fig-ready');
      Object.assign(st, { width, dpr });
    } catch (err) {
      if (err && err.name !== 'RenderingCancelledException') el.classList.add('fig-error');
    } finally {
      st.busy = false;
      if (st.again) { st.again = false; draw(el); }
    }
  }

  // 尺寸变化（窗口拖动、切视图、跨屏切换 DPI）后重画：防抖 200 ms。
  const pending = new Set();
  let resizeTimer = 0;
  function scheduleRedraw(els) {
    for (const el of els) pending.add(el);
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { for (const el of pending) if (el.isConnected) draw(el); pending.clear(); }, 200);
  }
  const ro = new ResizeObserver((entries) => {
    scheduleRedraw(entries.map((e) => e.target));
  });
  window.Tiling.env.on('dpr', () => {
    const els = document.querySelectorAll('.doc-root .fig-pdf.fig-ready');
    if (els.length) scheduleRedraw(els);
  });

  // 每个窗口的滚动容器一个懒加载观察器（上下各一屏内开始画）。
  const observers = new WeakMap();
  function observerOf(scroller) {
    if (!observers.has(scroller)) {
      observers.set(scroller, new IntersectionObserver((entries, io) => {
        for (const e of entries) if (e.isIntersecting) { io.unobserve(e.target); draw(e.target); ro.observe(e.target); }
      }, { root: scroller, rootMargin: '100% 0px' }));
    }
    return observers.get(scroller);
  }

  function figuresIn(scroller, el) {
    const io = observerOf(scroller);
    el.querySelectorAll('.fig-pdf[data-src]').forEach((fig) => io.observe(fig));
  }

  // 点图全屏：按屏幕大小（× dpr，最多 4096 像素宽）再画一张。
  async function zoomFigure(el) {
    const page = await firstPage(el.dataset.src);
    const base = page.getViewport({ scale: 1 });
    const dpr = window.devicePixelRatio || 1;
    const width = Math.min(4096, Math.max(window.innerWidth, window.innerHeight * (base.width / base.height)) * dpr * 1.5);
    return (await renderPage(page, width)).toDataURL('image/png');
  }

  window.Tiling.docExt('figures', {
    decorate(view) { figuresIn(view.scroller, view.root); },
    figuresIn,  // 段内对比等后插入的 HTML 里的 PDF 图也要画
    zoomFigure,
  });
})();
