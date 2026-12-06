// 内置插件 pdf-view（前端）：PDF 阅读器。顶栏“PDF”胶囊（插槽 bar-status）、设置里的“PDF”一节（插槽 settings-section）
// 与 f 键开合；默认收起，开合状态、语言、缩放与“同步滚动”记在本浏览器（prefs）。
// 阅读器是本地打包的 pdf.js（static/vendor/pdfjs/，首次打开时才加载）：文字层可选中复制、面板内搜索（⌘/Ctrl+F）、
// 缩放、页码跳转、目录（PDF outline）、内部链接与超链接。中 / 英与已登记文档（正文 / 补充材料 / 扩展结果…）可切换，
// PDF 重建后点刷新（或重新打开）换新版并留在原页。桌面是右侧停靠面板（宽度由核心的分隔条调），手机与平板是底部抽屉。
// 同步（SyncTeX，后端 /pdf/{lang}/sync 给出每段在 PDF 上的范围）：
//   - 同步滚动（面板头部按钮，默认开）：段落视图滚动时阅读器跟到当前段落，在阅读器里滚动时段落视图跟到对应段落；
//     主动的一方加锁，跟随方的滚动事件在锁定期内不回传，避免来回触发；
//   - 按句定位：⌥ / Alt + 单击段落里的一句 → 阅读器跳到该句并高亮；⌥ / Alt + 单击 PDF 文字 → 段落视图跳到对应段落并高亮
//     那一句。触屏上双击 PDF 文字，或轻点段落后用操作条的“PDF 定位”。句子在 PDF 文字层里按归一化文本比对，
//     公式整体跳过；比对不上时退回段落级并说明。
(function () {
  'use strict';
  const PDFJS = new URL('vendor/pdfjs/', document.currentScript.src).href;
  const CLOSE_SVG = '<svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  const REFRESH_SVG = '<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M15.5 8.5A5.75 5.75 0 1 0 15 12.5M15.5 4v4.5H11" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const SYNC_SVG = '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M6.5 3.5v13M6.5 16.5 4 14M6.5 16.5 9 14M13.5 16.5v-13M13.5 3.5 11 6M13.5 3.5 16 6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const TOC_SVG = '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M7 5.5h9M7 10h9M7 14.5h9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><circle cx="4" cy="5.5" r="1" fill="currentColor"/><circle cx="4" cy="10" r="1" fill="currentColor"/><circle cx="4" cy="14.5" r="1" fill="currentColor"/></svg>';
  const UP_SVG = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const DOWN_SVG = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const LOCATE_SVG = '<svg viewBox="0 0 20 20" width="19" height="19" aria-hidden="true"><path d="M5.5 2.75h6l3.75 3.75v10.75H5.5Z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><circle cx="10" cy="11" r="2.25" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="m11.6 12.6 1.9 1.9" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
  const ZOOMS = [['page-width', '适合宽度'], ['page-fit', '适合页面'], ['auto', '自动'], ['0.5', '50%'], ['0.75', '75%'], ['1', '100%'],
    ['1.25', '125%'], ['1.5', '150%'], ['2', '200%']];
  const DRIVE_MS = 1500;  // 程序滚动最长按这么久算（目标位置到不了时，例如滚到底）

  // ---- 文字：段落的扁平文本（公式整体为 $tex$，与批注引文的取法一致）、归一化与分句
  function flatten(root) {
    const parts = [];
    let text = '';
    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === Node.TEXT_NODE) {
          parts.push({ node: child, start: text.length, end: text.length + child.data.length });
          text += child.data;
        } else if (child.nodeType === Node.ELEMENT_NODE) {
          if (child.classList.contains('math')) {
            const tex = `$${child.dataset.tex || ''}$`;
            parts.push({ math: child, start: text.length, end: text.length + tex.length });
            text += tex;
          } else if (!child.classList.contains('anchor') && !child.classList.contains('diff-legend')) {
            walk(child);
          }
        }
      }
    };
    walk(root);
    return { text, parts };
  }
  // 比对用的归一化：去空白、连字符断行、引号与破折号统一、小写；map[i] 是归一化后第 i 个字符在原文中的位置。
  function norm(text) {
    let out = '';
    const map = [];
    for (let i = 0; i < text.length; i += 1) {
      let ch = text[i];
      if (/\s/.test(ch) || ch === '­') continue;
      if (ch === '-' && i + 1 < text.length && /\s/.test(text[i + 1])) continue;
      if ('“”„"'.includes(ch)) ch = '"';
      else if ('‘’\''.includes(ch)) ch = "'";
      else if ('–—'.includes(ch)) ch = '-';
      else if (ch === 'ﬁ') { out += 'fi'; map.push(i, i); continue; } else if (ch === 'ﬂ') { out += 'fl'; map.push(i, i); continue; }
      out += ch.toLowerCase();
      map.push(i);
    }
    return { out, map };
  }
  // 句子：在 。！？；或 .!?; 后接空白处断开；公式（$…$）内不断。
  function sentences(text) {
    const out = [];
    let start = 0;
    let inMath = false;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (ch === '$') { inMath = !inMath; continue; }
      if (inMath) continue;
      const cjk = '。！？；'.includes(ch);
      const west = '.!?;'.includes(ch) && (i + 1 >= text.length || /\s/.test(text[i + 1])) &&
        !/(?:\b(?:e\.g|i\.e|et al|Fig|Figs|Eq|Eqs|Sec|Ref|Refs|vs|cf|No)\.)$/.test(text.slice(Math.max(0, i - 6), i + 1));
      if (cjk || west) { out.push({ start, end: i + 1 }); start = i + 1; }
    }
    if (text.slice(start).trim()) out.push({ start, end: text.length });
    return out;
  }
  // 一句里可用于比对的纯文字片段（去掉公式），按出现顺序。
  const textRuns = (s) => s.split(/\$[^$]*\$/).map((x) => norm(x).out).filter((x) => x.length >= 2);

  window.Marglot.plugin('pdf-view', (ctx) => {
    const { $, S, api, esc, prefs, fmtTime, LANG_NAME, toast } = ctx;
    const P = {
      open: false, restored: false, files: [], lang: prefs.get('pdfLang', null), doc: null, shown: '',
      sync: prefs.get('pdfSync', true) !== false, zoom: prefs.get('pdfZoom', 'page-width'), map: null, mapKey: '',
      drive: { follower: '', target: 0, until: 0 }, tap: null, outline: false, outlineItems: [],
    };
    let lib = null;   // pdfjsLib
    let V = null;     // { viewer, eventBus, link, find, pdf }
    let loading = null;

    const current = () => P.files.find((f) => f.lang === P.lang && f.doc === P.doc) || null;
    const rawUrl = (f) => `api/papers/${encodeURIComponent(S.pid)}/pdf/${f.lang}.pdf?` +
      new URLSearchParams({ doc: f.doc, v: f.version }).toString();

    // ---------------------------------------------------------------- 面板
    function drawer() {
      let el = document.getElementById('pdf-drawer');
      if (el) return el;
      el = document.createElement('aside');
      el.id = 'pdf-drawer';
      el.className = 'pdf-drawer';
      el.hidden = true;
      el.setAttribute('aria-label', 'PDF');
      el.innerHTML = '<div class="sheet-grab" aria-hidden="true"></div>' +
        '<header class="pdf-head"><strong class="pdf-title">PDF</strong>' +
        '<div class="seg" id="pdf-lang" role="group" aria-label="语言"></div>' +
        '<div class="seg" id="pdf-doc" role="group" aria-label="文档"></div>' +
        '<span class="spacer"></span>' +
        `<button type="button" class="ib" id="pdf-sync" aria-pressed="false" title="同步滚动" aria-label="同步滚动">${SYNC_SVG}</button>` +
        `<button type="button" class="ib" id="pdf-refresh" title="重新读取（PDF 重建后）" aria-label="重新读取 PDF">${REFRESH_SVG}</button>` +
        `<button type="button" class="ib" id="pdf-close" data-sheet-close title="收起（f / Esc）" aria-label="收起 PDF">${CLOSE_SVG}</button></header>` +
        '<div class="pdf-tools">' +
        `<button type="button" class="ib" id="pdf-outline-btn" aria-pressed="false" title="目录" aria-label="目录">${TOC_SVG}</button>` +
        '<span class="pdf-pageno"><input id="pdf-page" type="text" inputmode="numeric" aria-label="页码" value="–"><span id="pdf-npages">/ –</span></span>' +
        `<select id="pdf-zoom" aria-label="缩放">${ZOOMS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select>` +
        '<span class="pdf-find"><input id="pdf-find" type="search" placeholder="搜索" aria-label="在 PDF 中搜索" enterkeyhint="search">' +
        '<span id="pdf-find-n" class="muted"></span>' +
        `<button type="button" class="ib" id="pdf-find-prev" title="上一处（Shift+Enter）" aria-label="上一处">${UP_SVG}</button>` +
        `<button type="button" class="ib" id="pdf-find-next" title="下一处（Enter）" aria-label="下一处">${DOWN_SVG}</button></span>` +
        '</div>' +
        '<div class="pdf-meta" id="pdf-meta"></div>' +
        '<div class="pdf-body"><nav class="pdf-outline" id="pdf-outline" aria-label="PDF 目录" hidden></nav>' +
        '<div class="pdf-scroll" id="pdf-scroll" tabindex="0"><div class="pdfViewer" id="pdf-viewer"></div></div></div>';
      ctx.mountDrawer(el);
      el.querySelector('#pdf-close').addEventListener('click', () => setOpen(false));
      el.querySelector('#pdf-refresh').addEventListener('click', () => refresh());
      el.querySelector('#pdf-sync').addEventListener('click', () => setSync(!P.sync));
      el.querySelector('#pdf-outline-btn').addEventListener('click', () => setOutline(!P.outline));
      el.querySelector('.pdf-head').addEventListener('click', (ev) => {
        const b = ev.target.closest('.seg button');
        if (!b) return;
        if (b.dataset.lang) { P.lang = b.dataset.lang; prefs.set('pdfLang', P.lang); }
        if (b.dataset.doc) P.doc = b.dataset.doc;
        render();
      });
      const zoom = el.querySelector('#pdf-zoom');
      zoom.value = P.zoom;
      zoom.addEventListener('change', () => { P.zoom = zoom.value; prefs.set('pdfZoom', P.zoom); if (V && V.pdf) V.viewer.currentScaleValue = P.zoom; });
      const page = el.querySelector('#pdf-page');
      page.addEventListener('focus', () => page.select());
      page.addEventListener('change', () => {
        const n = parseInt(page.value, 10);
        if (V && V.pdf && n >= 1 && n <= V.pdf.numPages) V.viewer.currentPageNumber = n;
        else if (V) page.value = String(V.viewer.currentPageNumber);
      });
      const find = el.querySelector('#pdf-find');
      let findTimer = 0;
      find.addEventListener('input', () => { clearTimeout(findTimer); findTimer = setTimeout(() => runFind(''), 250); });
      find.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { ev.preventDefault(); runFind('again', ev.shiftKey); }
        if (ev.key === 'Escape') { find.value = ''; runFind(''); }
      });
      el.querySelector('#pdf-find-prev').addEventListener('click', () => runFind('again', true));
      el.querySelector('#pdf-find-next').addEventListener('click', () => runFind('again', false));
      el.querySelector('#pdf-outline').addEventListener('click', (ev) => {
        const a = ev.target.closest('a[data-i]');
        if (!a) return;
        ev.preventDefault();
        const item = P.outlineItems[+a.dataset.i];
        if (item && item.dest && V) V.link.goToDestination(item.dest);
        else if (item && item.url) window.open(item.url, '_blank', 'noopener');
        if (ctx.isMobile()) setOutline(false);
      });
      const scroll = el.querySelector('#pdf-scroll');
      scroll.addEventListener('scroll', onPdfScroll, { passive: true });
      scroll.addEventListener('click', onPdfClick);
      scroll.addEventListener('dblclick', (ev) => { if (window.matchMedia('(pointer: coarse)').matches) onPdfLocate(ev); });
      new ResizeObserver(() => { if (V && V.pdf && scroll.clientWidth && isNaN(parseFloat(P.zoom))) V.viewer.currentScaleValue = P.zoom; }).observe(scroll);
      ctx.attachSheetDrag(el, '.sheet-grab, .pdf-head');
      return el;
    }

    function segHtml(items, key, active) {
      return items.map(([v, name]) => `<button type="button" data-${key}="${esc(v)}" aria-pressed="${v === active}">${esc(name)}</button>`).join('');
    }
    function setSync(on) {
      P.sync = on;
      prefs.set('pdfSync', on);
      syncButton();
      if (on) followDoc();
    }
    function syncButton() {
      const b = document.getElementById('pdf-sync');
      if (!b) return;
      const f = current();
      const usable = !!(f && f.doc === S.docId && f.synctex);
      b.setAttribute('aria-pressed', String(P.sync));
      b.disabled = !usable;
      b.title = !f ? '同步滚动' : f.doc !== S.docId ? '同步滚动：PDF 与正在看的文档不同'
        : !f.synctex ? '同步滚动：这份 PDF 没有 SyncTeX（编译时加 -synctex=1）'
          : P.sync ? '同步滚动：开（⌥/Alt + 单击可按句互相定位）' : '同步滚动：关';
      b.setAttribute('aria-label', b.title);
    }
    function setOutline(on) {
      P.outline = on;
      const nav = document.getElementById('pdf-outline');
      if (nav) nav.hidden = !on;
      const b = document.getElementById('pdf-outline-btn');
      if (b) b.setAttribute('aria-pressed', String(on));
    }

    // ---------------------------------------------------------------- pdf.js
    function ensureLib() {
      if (V) return Promise.resolve();
      if (!loading) {
        loading = (async () => {
          lib = await import(PDFJS + 'pdf.min.mjs');
          lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.mjs';
          globalThis.pdfjsLib = lib;  // pdf_viewer.mjs 从这里取 pdf.js
          const mod = await import(PDFJS + 'pdf_viewer.mjs');
          const eventBus = new mod.EventBus();
          const link = new mod.PDFLinkService({ eventBus, externalLinkTarget: mod.LinkTarget.BLANK, externalLinkRel: 'noopener noreferrer' });
          const find = new mod.PDFFindController({ eventBus, linkService: link });
          const viewer = new mod.PDFViewer({ container: $('#pdf-scroll'), viewer: $('#pdf-viewer'), eventBus, linkService: link,
            findController: find, textLayerMode: 1 });
          link.setViewer(viewer);
          eventBus.on('pagesinit', () => { viewer.currentScaleValue = P.zoom; $('#pdf-page').value = String(viewer.currentPageNumber); });
          eventBus.on('pagechanging', ({ pageNumber }) => { $('#pdf-page').value = String(pageNumber); });
          const counts = ({ matchesCount }) => {
            const n = matchesCount || { current: 0, total: 0 };
            $('#pdf-find-n').textContent = $('#pdf-find').value ? `${n.current || 0}/${n.total || 0}` : '';
          };
          eventBus.on('updatefindmatchescount', counts);
          eventBus.on('updatefindcontrolstate', counts);
          V = { viewer, eventBus, link, find, pdf: null, task: null };
        })();
      }
      return loading;
    }
    function runFind(type, previous = false) {
      if (!V) return;
      V.eventBus.dispatch('find', { source: null, type, query: $('#pdf-find').value, caseSensitive: false, entireWord: false,
        highlightAll: true, findPrevious: previous, matchDiacritics: false });
    }

    // 只在所选文件或其版本变了时重新载入（刷新后没变化就不打断阅读位置；同一文件的新版本留在原页）。
    async function render() {
      const el = drawer();
      const langs = [...new Set(P.files.map((f) => f.lang))];
      if (!langs.includes(P.lang)) P.lang = langs.includes(S.view) ? S.view : langs[0] || null;
      const docs = [];
      for (const f of P.files) if (f.lang === P.lang && !docs.some(([d]) => d === f.doc)) docs.push([f.doc, f.doc_name]);
      if (!docs.some(([d]) => d === P.doc)) P.doc = docs.some(([d]) => d === S.docId) ? S.docId : (docs[0] || [null])[0];
      el.querySelector('#pdf-lang').innerHTML = segHtml(langs.map((l) => [l, LANG_NAME[l] || l]), 'lang', P.lang);
      el.querySelector('#pdf-doc').innerHTML = segHtml(docs, 'doc', P.doc);
      el.querySelector('#pdf-doc').hidden = docs.length < 2;
      syncButton();
      const f = current();
      const meta = el.querySelector('#pdf-meta');
      if (!f) {
        meta.innerHTML = '<span class="muted">这个文档还没有构建出的 PDF。</span>';
        P.shown = '';
        if (V && V.pdf) { V.viewer.setDocument(null); V.task.destroy(); V.pdf = null; }
        return;
      }
      meta.innerHTML = `<span>${esc(f.file)}</span><span>${f.pages == null ? '页数未知' : `${f.pages} 页`}</span>` +
        `<span>构建于 ${esc(fmtTime(f.mtime))}</span>${f.synctex ? '' : '<span class="warn" title="编译时加 -synctex=1 才能与段落同步">无 SyncTeX</span>'}` +
        `<a class="link" href="${esc(rawUrl(f))}" target="_blank" rel="noopener">打开原 PDF</a>`;
      const key = `${S.pid}|${f.doc}|${f.lang}|${f.version}`;
      if (key === P.shown) return;
      const sameFile = P.shown.split('|').slice(0, 3).join('|') === key.split('|').slice(0, 3).join('|');
      P.shown = key;
      await ensureLib();
      const keep = sameFile && V.pdf ? { top: $('#pdf-scroll').scrollTop } : null;
      const task = lib.getDocument({ url: new URL(rawUrl(f), document.baseURI).href, isEvalSupported: false, enableXfa: false });
      let pdf;
      try {
        pdf = await task.promise;
      } catch (err) {
        meta.insertAdjacentHTML('beforeend', `<span class="warn">读取失败：${esc(err.message || err)}</span>`);
        return;
      }
      if (P.shown !== key) { task.destroy(); return; }
      if (V.task) V.task.destroy();
      V.task = task;
      V.pdf = pdf;
      V.viewer.setDocument(pdf);
      V.link.setDocument(pdf, null);
      $('#pdf-npages').textContent = `/ ${pdf.numPages}`;
      if (keep) V.eventBus.on('pagesinit', () => { $('#pdf-scroll').scrollTop = keep.top; }, { once: true });
      renderOutline(pdf);
      P.map = null;
      P.mapKey = '';
      if ($('#pdf-find').value) setTimeout(() => runFind(''), 300);
      await loadMap();
      if (!keep) setTimeout(() => followDoc(true), 300);
    }

    async function renderOutline(pdf) {
      const nav = $('#pdf-outline');
      let outline = null;
      try { outline = await pdf.getOutline(); } catch { outline = null; }
      P.outlineItems = [];
      const list = (items) => '<ul>' + items.map((it) => {
        const i = P.outlineItems.push(it) - 1;
        return `<li><a href="#" data-i="${i}">${esc(it.title)}</a>${it.items && it.items.length ? list(it.items) : ''}</li>`;
      }).join('') + '</ul>';
      nav.innerHTML = outline && outline.length ? list(outline) : '<p class="muted">这份 PDF 没有书签目录。</p>';
    }

    async function refresh() {
      if (!S.pid) return;
      try {
        P.files = (await api(`papers/${encodeURIComponent(S.pid)}/pdf`)).files;
      } catch (err) {
        toast(`读取 PDF 失败：${err.message || err}`, true);
        return;
      }
      if (P.open) await render();
    }

    function setOpen(open) {
      P.open = open;
      prefs.set('pdfOpen', open);
      drawer().hidden = !open;
      $('#pdf-chip').setAttribute('aria-expanded', String(open));
      ctx.syncSheetState();
      if (open) return refresh();
      return Promise.resolve();
    }

    // ---------------------------------------------------------------- 同步：映射与滚动跟随
    const canSync = () => P.open && P.sync && V && V.pdf && P.map && current() && current().doc === S.docId;
    async function loadMap() {
      const f = current();
      if (!f || !f.synctex || f.doc !== S.docId) { P.map = null; syncButton(); return; }
      const key = `${S.pid}|${f.doc}|${f.lang}|${f.version}`;
      if (P.mapKey === key && P.map) return;
      try {
        const data = await api(`papers/${encodeURIComponent(S.pid)}/pdf/${f.lang}/sync?doc=${encodeURIComponent(f.doc)}`);
        P.map = data.paras || {};
        P.mid = data.mid == null ? Infinity : data.mid;  // 右栏分界（单栏为无穷大）
        P.mapKey = key;
      } catch { P.map = null; }
      syncButton();
    }
    // 跟随方被程序滚到目标位置（平滑滚动会持续一阵）期间的滚动事件是“我们自己的”，不回传给对方；滚到目标（或超时）
    // 之后的滚动才算用户的。这样两边不会来回触发，也不会吞掉用户紧接着的滚动。
    // 程序滚动是单调地逼近目标的；离目标反而变远了，说明用户插手了，立即交还给用户。
    const drive = (follower, target) => { P.drive = { follower, target, until: Date.now() + DRIVE_MS, dist: Infinity }; };
    function following(side, pos) {
      const d = P.drive;
      if (d.follower !== side || Date.now() > d.until) return false;
      const dist = Math.abs(pos - d.target);
      if (dist > d.dist + 2) { d.follower = ''; return false; }
      d.dist = dist;
      if (dist <= 2) d.until = Math.min(d.until, Date.now() + 250);  // 到了：再留一小会儿，吞掉收尾时多发的滚动事件
      return true;
    }

    function pageView(n) { try { return V.viewer.getPageView(n - 1); } catch { return null; } }
    // PDF 上（页，自页顶的 bp）在滚动容器里的像素位置。
    function pdfOffset(page, y) {
      const pv = pageView(page);
      if (!pv || !pv.div) return null;
      return pv.div.offsetTop + pv.div.clientTop + y * pv.viewport.scale;
    }
    function pdfScrollTo(page, y, smooth = true, center = false) {
      const top = pdfOffset(page, y);
      if (top == null) return;
      const box = $('#pdf-scroll');
      const target = Math.round(Math.min(Math.max(0, top - (center ? box.clientHeight / 2 : 40)), box.scrollHeight - box.clientHeight));
      if (Math.abs(target - box.scrollTop) <= 2) return;
      drive('pdf', target);
      box.scrollTo({ top: target, behavior: smooth ? 'smooth' : 'auto' });
    }

    // 段落视图里“当前”的段：视口顶部（顶栏下 60 px）所在的段；该段没有映射时往前找最近一段有映射的。
    function docAnchor() {
      const line = ctx.headerOffset() + 60;
      const rows = S.rowEls || [];
      const i = rows.findIndex((el) => !el.hidden && el.getBoundingClientRect().bottom > line);
      if (i < 0) return null;
      for (let j = i; j >= 0; j -= 1) {
        const pos = P.map[rows[j].dataset.pid];
        if (pos && !rows[j].hidden) {
          const r = rows[j].getBoundingClientRect();
          const frac = j === i ? Math.min(1, Math.max(0, (line - r.top) / Math.max(1, r.height))) : 1;
          return { pos, frac };
        }
      }
      return null;
    }
    function followDoc(force = false) {
      if (!canSync()) return;
      const a = docAnchor();
      if (!a) return;
      const [p1, top, p2, bottom] = a.pos;
      const y = p1 === p2 ? top + a.frac * (bottom - top) : top;
      pdfScrollTo(p1, y, !force);
    }
    let docTimer = 0;
    function onDocScroll() {
      if (following('doc', window.scrollY) || !canSync()) return;
      clearTimeout(docTimer);
      docTimer = setTimeout(() => followDoc(), 120);
    }

    // 阅读器顶部（容器顶 40 px）所在的 PDF 位置。
    function pdfAnchor() {
      const box = $('#pdf-scroll');
      const line = box.scrollTop + 40;
      for (let n = 1; n <= V.pdf.numPages; n += 1) {
        const pv = pageView(n);
        if (!pv || !pv.div) continue;
        const top = pv.div.offsetTop;
        if (line < top + pv.div.offsetHeight) return { page: n, y: Math.max(0, (line - top) / pv.viewport.scale) };
      }
      return null;
    }
    // PDF 上一点（页、横坐标、自页顶的纵坐标）所在的段：先按分栏带（同页同栏、纵向包含它）找，取起点最靠后的；
    // 没有时取同栏里在它上方最近的一段；再退回按页与纵坐标的整体范围。
    function paraAt(page, y, x = null) {
      if (x != null) {
        const col = x >= P.mid ? 1 : 0;
        let inside = null;
        let above = null;
        for (const [pid, pos] of Object.entries(P.map)) {
          for (const [bp, bc, top, bottom] of pos[6] || []) {
            if (bp !== page || bc !== col) continue;
            if (top <= y && y <= bottom && (!inside || top > inside.top)) inside = { pid, pos, top };
            if (bottom < y && (!above || bottom > above.bottom)) above = { pid, pos, bottom };
          }
        }
        if (inside || above) return inside || above;
      }
      let inside = null;
      let before = null;
      let first = null;
      const later = (a, p1, top) => !a || p1 > a.pos[0] || (p1 === a.pos[0] && top > a.pos[1]);
      for (const [pid, pos] of Object.entries(P.map)) {
        const [p1, top, p2, bottom] = pos;
        const afterStart = p1 < page || (p1 === page && top <= y);
        const beforeEnd = p2 > page || (p2 === page && bottom >= y);
        if (afterStart && beforeEnd && later(inside, p1, top)) inside = { pid, pos };
        if (afterStart && later(before, p1, top)) before = { pid, pos };
        if (!first || !later(first, p1, top)) first = { pid, pos };
      }
      return inside || before || first;  // 第一段之前（页首、标题上方）按第一段算
    }
    const rowOf = (pid) => (S.rowEls || []).find((el) => el.dataset.pid === pid && !el.hidden) || null;
    function docScrollTo(el, frac = 0, smooth = true, center = false) {
      const r = ctx.revealRow(el).getBoundingClientRect();
      const line = center ? window.innerHeight / 2 : ctx.headerOffset() + 60;
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const target = Math.round(Math.min(max, Math.max(0, window.scrollY + r.top + frac * r.height - line)));
      if (Math.abs(target - window.scrollY) <= 2) return;
      drive('doc', target);
      ctx.quietScroll(DRIVE_MS);
      window.scrollTo({ top: target, behavior: smooth ? 'smooth' : 'auto' });
    }
    let pdfTimer = 0;
    function onPdfScroll() {
      if (following('pdf', $('#pdf-scroll').scrollTop) || !canSync()) return;
      clearTimeout(pdfTimer);
      pdfTimer = setTimeout(() => {
        if (!canSync()) return;
        const at = pdfAnchor();
        const hit = at && paraAt(at.page, at.y);
        const el = hit && rowOf(hit.pid);
        if (!el) return;
        const [p1, top, p2, bottom] = hit.pos;
        const frac = p1 === p2 && p1 === at.page ? Math.min(1, Math.max(0, (at.y - top) / Math.max(1, bottom - top))) : 0;
        docScrollTo(el, frac);
      }, 120);
    }

    // ---------------------------------------------------------------- 按句定位
    function caretAt(x, y) {
      if (document.caretPositionFromPoint) {
        const c = document.caretPositionFromPoint(x, y);
        return c ? { node: c.offsetNode, offset: c.offset } : null;
      }
      const r = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
      return r ? { node: r.startContainer, offset: r.startOffset } : null;
    }
    // 段落格子里，点击位置所在的句子（文本与其在扁平文本中的范围）。
    function sentenceAt(cell, x, y) {
      const flat = flatten(cell);
      const caret = caretAt(x, y);
      let index = 0;
      if (caret) {
        const part = flat.parts.find((p) => p.node === caret.node || (p.math && p.math.contains(caret.node)));
        if (part) index = part.math ? part.start : part.start + Math.min(caret.offset, part.end - part.start);
      }
      const all = sentences(flat.text);
      const s = all.find((it) => index >= it.start && index < it.end) || all[0];
      return s ? { flat, start: s.start, end: s.end, text: flat.text.slice(s.start, s.end) } : null;
    }
    // 在段落视图里短暂高亮扁平文本的一段（覆盖层，不改正文 DOM）；没有范围时高亮整段。
    function flashDoc(flat, start, end, rowEl) {
      document.querySelectorAll('.pdf-hit-doc').forEach((n) => n.remove());
      const host = $('#doc');
      const base = host.getBoundingClientRect();
      let rects = [];
      const startPart = flat.parts.find((p) => start >= p.start && start < p.end);
      const endPart = flat.parts.find((p) => end > p.start && end <= p.end);
      if (startPart && endPart) {
        const range = document.createRange();
        if (startPart.math) range.setStartBefore(startPart.math); else range.setStart(startPart.node, start - startPart.start);
        if (endPart.math) range.setEndAfter(endPart.math); else range.setEnd(endPart.node, end - endPart.start);
        rects = Array.from(range.getClientRects()).filter((r) => r.width > 0.5 && r.height > 0.5);
      }
      if (!rects.length && rowEl) rects = [rowEl.getBoundingClientRect()];
      for (const r of rects) {
        const d = document.createElement('div');
        d.className = 'pdf-hit-doc';
        d.style.cssText = `left:${r.left - base.left}px;top:${r.top - base.top}px;width:${r.width}px;height:${r.height}px`;
        host.appendChild(d);
      }
      setTimeout(() => document.querySelectorAll('.pdf-hit-doc').forEach((n) => n.remove()), 2600);
      return rects[0] || null;
    }
    // PDF 一页的文字（pdf.js 文本内容）归一化后，每个字符属于哪个文字块。
    const textCache = new Map();
    async function pageText(n) {
      const key = `${P.shown}|${n}`;
      if (textCache.has(key)) return textCache.get(key);
      const page = await V.pdf.getPage(n);
      const content = await page.getTextContent();
      let raw = '';
      const owners = [];
      for (const [i, item] of content.items.entries()) {
        if (!('str' in item)) continue;
        for (let k = 0; k < item.str.length; k += 1) owners.push(i);
        raw += item.str;
        if (item.hasEOL) { raw += ' '; owners.push(-1); }
      }
      const n0 = norm(raw);
      const value = { items: content.items, text: n0.out, owner: n0.map.map((j) => owners[j]) };
      textCache.set(key, value);
      return value;
    }
    function flashPdf(page, boxes) {
      const pv = pageView(page);
      if (!pv || !pv.div) return;
      pv.div.querySelectorAll('.pdf-hit').forEach((n) => n.remove());
      for (const [x, y, w, h] of boxes) {
        const d = document.createElement('div');
        d.className = 'pdf-hit';
        d.style.cssText = `left:${x}px;top:${y}px;width:${w}px;height:${h}px`;
        pv.div.appendChild(d);
      }
      setTimeout(() => pv.div.querySelectorAll('.pdf-hit').forEach((n) => n.remove()), 2600);
    }
    // 段落里的一句 → PDF：在该段所在的页里比对句子的首尾文字片段，高亮其间的文字块；比对不上时高亮整段范围。
    async function locateInPdf(pid, lang, sentence) {
      if (!P.open) await setOpen(true);
      if ((P.lang !== lang || P.doc !== S.docId) && P.files.some((f) => f.lang === lang && f.doc === S.docId)) {
        P.lang = lang;
        P.doc = S.docId;
        prefs.set('pdfLang', lang);
        await render();
      }
      await loadMap();
      const pos = P.map && P.map[pid];
      if (!V || !V.pdf || !pos) { toast('这一段在 PDF 里的位置不明（PDF 与文档不同、没有 SyncTeX，或 PDF 过期）'); return; }
      const [p1, top, p2, bottom] = pos;
      const runs = textRuns(sentence);
      const head = runs[0] ? runs[0].slice(0, 24) : '';
      const tail = runs.length ? runs[runs.length - 1].slice(-16) : '';
      for (let n = Math.max(1, p1 - 1); head && n <= Math.min(V.pdf.numPages, p2 + 1); n += 1) {
        const t = await pageText(n);
        const at = t.text.indexOf(head);
        if (at < 0) continue;
        let end = tail ? t.text.indexOf(tail, at) : -1;
        end = end < 0 ? at + head.length - 1 : end + tail.length - 1;
        const first = t.owner[at];
        const last = t.owner[end] >= 0 ? t.owner[end] : first;
        const vp = pageView(n).viewport;
        const boxes = [];
        for (let i = Math.min(first, last); i <= Math.max(first, last); i += 1) {
          const it = t.items[i];
          if (!it || !it.str || !it.str.trim()) continue;
          const tx = lib.Util.transform(vp.transform, it.transform);
          const h = Math.hypot(tx[2], tx[3]);
          boxes.push([tx[4], tx[5] - h, it.width * vp.scale, h * 1.25]);
        }
        if (boxes.length) {
          pdfScrollTo(n, boxes[0][1] / vp.scale, true, true);
          setTimeout(() => flashPdf(n, boxes), 150);
          return;
        }
      }
      const pv = pageView(p1);
      if (pv) {
        const s = pv.viewport.scale;
        const h = p1 === p2 ? bottom - top : pv.viewport.viewBox[3] - top;
        pdfScrollTo(p1, top, true, true);
        setTimeout(() => flashPdf(p1, [[pos[4] * s - 4, top * s, Math.max(40, (pos[5] - pos[4]) * s + 60), h * s]]), 150);
      }
      toast('没能精确到句子（含公式或 PDF 过期），已定位到这一段');
    }

    // PDF 上一点 → 段落视图：先在这一页上的各段里比对点击处的文字（浮动体、表注的位置 SyncTeX 常记在别的段名下），
    // 比对上就是那一段那一句；比对不上时按 SyncTeX 的分栏带找段，高亮整段。
    const cellOf = (el, lang) => el.querySelector(`.cell[data-lang="${lang}"]`) || el.querySelector(`.heading-cells > [data-lang="${lang}"]`);
    function matchSentence(el, lang, snippet) {
      const cell = cellOf(el, lang);
      if (!cell || !cell.getClientRects().length || snippet.length < 2) return null;
      const flat = flatten(cell);
      const n = norm(flat.text);
      const at = n.out.indexOf(snippet);
      if (at < 0) return null;
      const index = n.map[at];
      const s = sentences(flat.text).find((it) => index >= it.start && index < it.end);
      return s ? { flat, s } : null;
    }
    async function locateInDoc(page, y, x, snippet) {
      const lang = current().lang;
      let el = null;
      let found = null;
      if (snippet.length >= 4) {
        // 同样的文字可能出现在好几段里：比对上的段里取 SyncTeX 位置离点击处最近的一段。
        const col = x >= P.mid ? 1 : 0;
        const dist = (pos) => Math.min(...(pos[6] || [[pos[0], col, pos[1], pos[3]]]).map(([bp, bc, top, bottom]) =>
          Math.abs(bp - page) * 2000 + (bc === col ? 0 : 1000) + (y < top ? top - y : y > bottom ? y - bottom : 0)));
        // 先用长片段（更能区分段落），比对不上再逐步缩短（PDF 文字跨表格单元、公式时长片段会断开）。
        for (const len of [30, 20, 12]) {
          const needle = snippet.slice(0, len);
          let best = Infinity;
          for (const [pid, pos] of Object.entries(P.map)) {
            if (pos[0] > page + 1 || pos[2] < page - 1) continue;
            const row = rowOf(pid);
            const m = row && matchSentence(row, lang, needle);
            const d = m ? dist(pos) : Infinity;
            if (d < best) { best = d; el = row; found = m; }
          }
          if (el || needle.length < len) break;
        }
      }
      if (!el) {
        const hit = paraAt(page, y, x);
        el = hit && rowOf(hit.pid);
        if (el) found = matchSentence(el, lang, snippet);
      }
      if (!el) { toast('这里在段落视图里找不到对应的段落'); return; }
      docScrollTo(el, 0, true, true);
      setTimeout(() => {
        const r = found ? flashDoc(found.flat, found.s.start, found.s.end, el) : flashDoc({ parts: [] }, 0, 0, el);
        if (found && r && (r.top < 0 || r.bottom > window.innerHeight)) window.scrollBy({ top: r.top - window.innerHeight / 2 });
      }, 450);
      if (!found) toast('没能精确到句子，已定位到这一段');
    }
    function onPdfClick(ev) {
      if (ev.altKey) onPdfLocate(ev);
    }
    async function onPdfLocate(ev) {
      if (!V || !V.pdf) return;
      const pageEl = ev.target.closest('.page[data-page-number]');
      if (!pageEl) return;
      ev.preventDefault();
      await loadMap();
      if (!P.map || !current() || current().doc !== S.docId) { toast('PDF 与正在看的文档不同，或没有 SyncTeX，不能定位'); return; }
      const page = +pageEl.dataset.pageNumber;
      const pv = pageView(page);
      const r = pageEl.getBoundingClientRect();
      const y = (ev.clientY - r.top) / pv.viewport.scale;
      const x = (ev.clientX - r.left) / pv.viewport.scale;
      // 点击处的文字：文字层里被点的那一块，太短时连上后面几块。
      let snippet = '';
      let node = ev.target.closest('.textLayer span');
      while (node && norm(snippet).out.length < 30) {
        if (node.matches('span')) snippet += node.textContent;
        node = node.nextElementSibling;
      }
      if (window.getSelection) window.getSelection().removeAllRanges();
      locateInDoc(page, y, x, norm(snippet).out.slice(0, 30));
    }
    function onDocClick(ev) {
      if (!ev.altKey) return;
      const cell = ev.target.closest('#doc .cell[data-lang], #doc .heading-cells > [data-lang]');
      const row = cell && cell.closest('.row');
      if (!row) return;
      ev.preventDefault();
      ev.stopPropagation();
      const s = sentenceAt(cell, ev.clientX, ev.clientY);
      if (window.getSelection) window.getSelection().removeAllRanges();
      if (s) flashDoc(s.flat, s.start, s.end, row);
      locateInPdf(row.dataset.pid, cell.dataset.lang, s ? s.text : '');
    }
    // 触屏：轻点段落时记下点到的句子，段落操作条的“PDF 定位”用它。
    function onDocPointer(ev) {
      if (ev.pointerType === 'mouse') return;
      const cell = ev.target.closest('#doc .cell[data-lang], #doc .heading-cells > [data-lang]');
      const row = cell && cell.closest('.row');
      if (!row) return;
      const s = sentenceAt(cell, ev.clientX, ev.clientY);
      P.tap = s ? { pid: row.dataset.pid, lang: cell.dataset.lang, ...s } : { pid: row.dataset.pid, lang: cell.dataset.lang, text: '' };
    }
    function locateFromPbar() {
      const el = S.selRow;
      if (!el) return;
      const tap = P.tap && P.tap.pid === el.dataset.pid ? P.tap : null;
      const lang = tap ? tap.lang : (S.view === 'en' ? 'en' : 'zh');
      if (tap && tap.flat) flashDoc(tap.flat, tap.start, tap.end, el);
      locateInPdf(el.dataset.pid, lang, tap ? tap.text : '');
    }

    return {
      slots: {
        'bar-status': { html: '<button id="pdf-chip" class="bar-chip" type="button" aria-expanded="false" aria-controls="pdf-drawer" title="查看 PDF（f）">PDF</button>', order: 60 },
        'settings-section': '<section data-section="pdf"><h4>PDF</h4><div class="group"><div class="set-row"><span class="set-label">构建产物</span>' +
          '<button type="button" class="btn" id="pdf-open">查看 PDF</button></div></div>' +
          '<p class="set-note">PDF 阅读器：可选中复制、搜索、缩放、目录与链接；“同步滚动”开着时与段落视图互相跟随，' +
          '⌥ / Alt + 单击段落里的一句或 PDF 文字可互相定位（触屏：双击 PDF 文字，或操作条的“PDF 定位”）。</p></section>',
        pbar: { html: `<button id="pbar-pdf" type="button" hidden>${LOCATE_SVG}<span class="pbar-label">PDF 定位</span></button>`, order: 40 },
      },
      mount() {
        $('#pdf-chip').addEventListener('click', () => setOpen(!P.open));
        $('#pdf-open').addEventListener('click', () => { ctx.closeSettings(); setOpen(true); });
        $('#pbar-pdf').addEventListener('click', locateFromPbar);
        const doc = $('#doc');
        doc.addEventListener('click', onDocClick, true);
        doc.addEventListener('pointerdown', onDocPointer, { passive: true });
        document.addEventListener('keydown', (ev) => {
          const el = document.getElementById('pdf-drawer');
          if (!P.open || !el || !(ev.metaKey || ev.ctrlKey) || ev.key.toLowerCase() !== 'f') return;
          if (!el.contains(document.activeElement) && !el.matches(':hover')) return;
          ev.preventDefault();
          $('#pdf-find').focus();
          $('#pdf-find').select();
        });
      },
      // 换文档（或重新载入）后重读清单；上次开着的抽屉在首次载入时恢复。
      docLoaded() {
        const restore = !P.restored && prefs.get('pdfOpen', false);
        P.restored = true;
        P.doc = null;
        if (restore) setOpen(true);
        else refresh();  // 不开面板也读清单：段落操作条的“PDF 定位”据此显示
      },
      scrolled: onDocScroll,
      viewChanged() { syncButton(); },
      pbar(el, row) {
        const btn = $('#pbar-pdf');
        btn.hidden = !(row && P.files.some((f) => f.doc === S.docId));
      },
      sheetOpen: () => P.open && ctx.isMobile(),
      sheetsClose: () => { if (P.open) setOpen(false); },
      hotkeys: { f: () => setOpen(!P.open) },
      keyHelp: [{ order: 75, keys: '<kbd>f</kbd>', text: '查看 / 收起 PDF' },
        { order: 76, keys: '<kbd>⌥</kbd> / <kbd>Alt</kbd> + 单击', text: '在段落与 PDF 之间按句互相定位' }],
    };
  });
})();
