// 内置插件 figures（前端）：正文里的 PDF 插图（占位元素 .fig-pdf[data-src]）用本地 pdf.js 画到 canvas 上，
// 按显示宽度 × devicePixelRatio 渲染，窗口、版心或浏览器缩放变化时重画，进入视口附近才加载（懒加载），保持矢量清晰。
// 点图全屏查看：按屏幕大小再画一张高分辨率的。PNG / JPG 插图仍是 <img>，不经这里。
(function () {
  'use strict';
  const PDFJS = new URL('vendor/pdfjs/', document.currentScript.src).href;

  window.Marglot.plugin('figures', (ctx) => {
    let lib = null;
    let worker = null;  // 所有插图共用一个 pdf.js worker
    const docs = new Map();  // 地址 → Promise<第 1 页>
    const state = new WeakMap();  // 元素 → { width, dpr, busy }

    async function ensureLib() {
      if (!lib) {
        lib = await import(PDFJS + 'pdf.min.mjs');
        lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.mjs';
        worker = new lib.PDFWorker({ name: 'figures' });
      }
      return lib;
    }
    function firstPage(url) {
      if (!docs.has(url)) {
        docs.set(url, ensureLib().then(() => lib.getDocument({ url: new URL(url, document.baseURI).href, worker,
          isEvalSupported: false, enableXfa: false }).promise).then((pdf) => pdf.getPage(1)));
      }
      return docs.get(url);
    }

    // 画一张：元素的显示宽度由 CSS 决定（宽高比在拿到页面尺寸后写入 --ar），canvas 像素 = 显示尺寸 × dpr。
    async function draw(el) {
      const st = state.get(el) || {};
      if (st.busy) { st.again = true; return; }
      let page;
      try {
        page = await firstPage(el.dataset.src);
      } catch (err) {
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
      state.set(el, st);
      const viewport = page.getViewport({ scale: (width * dpr) / base.width });
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      try {
        await page.render({ canvasContext: canvas.getContext('2d'), viewport, background: 'rgb(255,255,255)' }).promise;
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

    // 懒加载：进入视口上下一屏内时画；之后尺寸变化（ResizeObserver）或像素密度变化（浏览器缩放）时重画。
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) { io.unobserve(e.target); draw(e.target); ro.observe(e.target); }
    }, { rootMargin: '100% 0px' });
    let resizeTimer = 0;
    const pending = new Set();
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) pending.add(e.target);
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => { for (const el of pending) if (el.isConnected) draw(el); pending.clear(); }, 200);
    });
    function watchDpr() {
      const mq = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
      mq.addEventListener('change', () => {
        document.querySelectorAll('.fig-pdf.fig-ready').forEach((el) => draw(el));
        watchDpr();
      }, { once: true });
    }
    watchDpr();
    function scan(root = document) {
      root.querySelectorAll('.fig-pdf[data-src]:not([data-seen])').forEach((el) => {
        el.dataset.seen = '1';
        io.observe(el);
      });
    }
    // 正文重绘、对比视图展开等都会插入新的占位元素：观察 #doc 的增删。
    let scanQueued = false;
    new MutationObserver(() => {
      if (scanQueued) return;
      scanQueued = true;
      requestAnimationFrame(() => { scanQueued = false; scan(); });
    }).observe(document.getElementById('doc'), { childList: true, subtree: true });

    // 点图全屏：按屏幕大小（× dpr，最多 4096 像素宽）再画一张。
    async function zoomFigure(el) {
      const page = await firstPage(el.dataset.src);
      const base = page.getViewport({ scale: 1 });
      const dpr = window.devicePixelRatio || 1;
      const width = Math.min(4096, Math.max(window.innerWidth, window.innerHeight * (base.width / base.height)) * dpr * 1.5);
      const viewport = page.getViewport({ scale: width / base.width });
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      await page.render({ canvasContext: canvas.getContext('2d'), viewport, background: 'rgb(255,255,255)' }).promise;
      ctx.zoom(canvas.toDataURL('image/png'));
    }
    document.addEventListener('click', (ev) => {
      const el = ev.target instanceof Element ? ev.target.closest('#doc .fig-pdf.fig-ready') : null;
      if (!el || ev.altKey) return;
      ev.stopPropagation();
      zoomFigure(el);
    }, true);

    return { rendered: () => scan() };
  });
})();
