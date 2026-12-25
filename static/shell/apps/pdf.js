// 应用“PDF”（插件 pdf-view）：当前工作区论文构建出的 PDF。每个窗口一份阅读器
// （本地 pdf.js，首次打开时才加载；只渲染可见页附近、按设备像素比出图）。控件都在标题栏一行里：目录侧栏开关、
// 文档下拉（中 / 英 × 正文 / 补充材料……）、页码、缩放、搜索（点按钮或 ⌘/Ctrl+F 才出搜索条）、同步滚动、窗口菜单
// （文件信息、重新读取、打开原 PDF）。语言、文档、缩放与页码随窗口记住；PDF 重建后重新读取，留在原位置。
// 缩放：Ctrl/⌘ + 滚轮、触控板捏合、触屏双指，以指针 / 两指中点为不动点。单键：j / k、空格 / Shift+空格、+ / - / 0、g 跳页、G 末页。
// 与阅读窗口同步（SyncTeX，后端 /pdf/{lang}/sync 给出每段在 PDF 上的范围），对象是本工作区的焦点阅读窗口（§5.3）：
//   - 同步滚动（标题栏按钮，默认开）：阅读窗口滚动时阅读器跟到当前段落，阅读器滚动时阅读窗口跟到对应段落；
//     主动的一方加锁，跟随方被程序滚动期间的滚动事件不回传；
//   - 按句定位（⌘ / Ctrl + 单击，⌥ / Alt + 单击同样可用；触屏上长按 PDF）：
//     单击阅读窗口里的一句 → 阅读器跳到该句并高亮（没有 PDF 窗口时在旁边新开）；
//     单击 PDF 文字 → 阅读窗口滚到对应段落，高亮那一句和另一种语言里对应的那一句（按句长对齐，见 sentence.js 的 alignSentence）。
//     PDF→文档找的是焦点阅读窗口；它显示的不是这份 PDF 的文档时，用本工作区里开着该文档的窗口，没有就新开。
//     比对不上时退回段落级并说明。
// 阅读窗口里的 f 键打开（或聚焦）PDF 窗口。
'use strict';
(function () {
  window.WmKeys.registerApp('KeyF', '打开 PDF 窗口（已开着则转到它）', { plugin: 'pdf-view' });
  const PDFJS = new URL('../../vendor/pdfjs/', document.currentScript.src).href;
  const LANG_NAME = new Proxy({}, { get: (_, l) => (typeof DocRender !== 'undefined' ? DocRender.labelOf({}, String(l)) : String(l)) });
  const ICON = {
    download: '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M8 2.5v8M4.75 7.5 8 10.75 11.25 7.5M3 13.25h10" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    sync: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M6.5 3.5v13M6.5 16.5 4 14M6.5 16.5 9 14M13.5 16.5v-13M13.5 3.5 11 6M13.5 3.5 16 6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    toc: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M7 5.5h9M7 10h9M7 14.5h9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><circle cx="4" cy="5.5" r="1" fill="currentColor"/><circle cx="4" cy="10" r="1" fill="currentColor"/><circle cx="4" cy="14.5" r="1" fill="currentColor"/></svg>',
    up: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    search: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="4.25" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10.2 10.2 13.5 13.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    close: '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
    down: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  const ZOOMS = [['page-width', '适合宽度'], ['page-fit', '适合页面'], ['auto', '自动'], ['0.5', '50%'], ['0.75', '75%'], ['1', '100%'],
    ['1.25', '125%'], ['1.5', '150%'], ['2', '200%']];
  const MIN_SCALE = 0.25;
  const MAX_SCALE = 6;
  const DRIVE_MS = 1500;  // 程序滚动最长按这么久算（目标位置到不了时，例如滚到底）
  const HOLD_MS = 500;    // 触屏长按多久算按句定位
  // 按句定位的单击：⌘ / Ctrl + 单击，⌥ / Alt + 单击也算；带 Shift 的留给窗口管理（Ctrl+Shift 的 mainMod）。
  const jumpClick = (ev) => (ev.metaKey || ev.ctrlKey || ev.altKey) && !ev.shiftKey;

  // 文字的展平、归一化、分句、中英对应句与阅读窗口里的高亮在 sentence.js（遥控的 goto 也用）。
  const S = window.Sentence;
  const { norm, caretAt, sentenceAt, pairMarks, flashDoc } = S;
  // 一句里可用于比对的纯文字片段（去掉公式），按出现顺序。
  const textRuns = (s) => s.split(/\$[^$]*\$/).map((x) => norm(x).out).filter((x) => x.length >= 2);

  // pdf.js 全页面只载入一次；每个 PDF 窗口各自建阅读器。
  let libLoad = null;
  function loadLib() {
    if (!libLoad) {
      libLoad = (async () => {
        const lib = await import(PDFJS + 'pdf.min.mjs');
        lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.mjs';
        globalThis.pdfjsLib = lib;  // pdf_viewer.mjs 从这里取 pdf.js
        return { lib, mod: await import(PDFJS + 'pdf_viewer.mjs') };
      })();
    }
    return libLoad;
  }

  // pdf.js 在阅读框高度变化时把 --viewer-container-height 写到根元素，只供它自带的侧栏和逐页滚动用，这里都没有。
  // 往根元素写变量会让整页元素重算样式（上下拖缝、缩放浮动窗时每帧一次），所以不写。
  function ignoreHeightVar() {
    const style = document.documentElement.style;
    if (Object.hasOwn(style, 'setProperty')) return;
    style.setProperty = (name, ...rest) => {
      if (name !== '--viewer-container-height') CSSStyleDeclaration.prototype.setProperty.call(style, name, ...rest);
    };
  }

  window.Tiling.app('pdf', {
    label: 'PDF',
    plugin: 'pdf-view',
    launchItems: () => [{ hint: '构建出的 PDF，与焦点阅读窗口同步', state: {}, single: true }],
    create: (host) => pdfWindow(host),
  });

  // 复用相同的阅读器，文献拥有独立窗口、页码和历史，不参与稿件定位。
  window.Tiling.app('ref-pdf', {
    label: '文献', plugin: 'pdf-view', internal: true, launchItems: () => [],
    create: (host) => pdfWindow(host, true),
  });

  const resolveReference = (env, pid, bib) =>
    env.api(`papers/${encodeURIComponent(pid)}/pdf/reference?` + new URLSearchParams({ bib }));
  let requested = 0;
  async function openReference(win, bib, row, context = {}) {
    const { env, pid } = win;
    const request = ++requested;
    // 解析 PDF 期间用户可能已改点证据、交叉引用或其他窗口。后续操作优先。
    const supersede = (ev) => {
      if (ev.type === 'keydown' && !['Enter', ' ', 'Escape'].includes(ev.key)) return;
      if (ev.type === 'click' && ev.detail > 1) return;
      if (request === requested) requested++;
    };
    document.addEventListener('click', supersede, true);
    document.addEventListener('keydown', supersede, true);
    let item, failure;
    try {
      item = await resolveReference(env, pid, bib);
    } catch (err) {
      failure = err;
    } finally {
      document.removeEventListener('click', supersede, true);
      document.removeEventListener('keydown', supersede, true);
    }
    // 缺文件和请求失败共用时序检查。只有证据入口提供详情回退，普通引用仍仅提示。
    if (request !== requested || !env.isVisible(win.id) || !win.root.isConnected || (row && !win.root.contains(row))) return false;
    env.tooltip.hide();
    if (!item?.version) {
      env.toast(failure ? `无法打开文献：${failure.message || failure}` : `${bib} 暂无本地 PDF`, !!failure);
      context.unavailable?.();
      return false;
    }
    win.keepPosition(row);
    return env.showApp('ref-pdf', { pid, doc: win.doc }, { ...item, doc: win.doc, para: row?.dataset.pid, claim: context.claim, destination: context.destination }, win.id, { dir: 'h', keepFocus: true });
  }

  if (window.Tiling.env.plugins.has('pdf-view')) {
    window.Tiling.registerLink('pdf', async ({ env, link, from }) => {
      const id = env.ui.split({ app: 'pdf', state: { lang: link.lang, doc: link.doc }, from });
      if (!id || !await env.instance(id).open({ destination: link })) return false;
      return id;
    });
    window.Tiling.registerLink('ref', ({ env, link }) => {
      if (env.showDoc(link.paper, link.doc) === false) return false;
      const doc = env.focusedDoc();
      if (!doc || doc.inst.info().pid !== link.paper || doc.inst.info().doc !== link.doc) return false;
      return openReference(doc.inst.win, link.bib, null, { claim: link.claim, destination: link });
    });
  }

  // ---------------------------------------------------------------- 阅读窗口一侧：⌘ / Ctrl + 单击按句定位、f 键
  window.Tiling.docExt('pdf-view', {
    attach(win) {
      const { env } = win;
      // PDF 窗口跳到这一段的这一句（没有 PDF 窗口时在旁边新开）：target = { para, lang, text }。遥控的 goto --pdf 经 win.part('pdfLocate') 用它。
      const locate = (target) => env.showApp('pdf', {}, { ...target, doc: win.doc }, win.id);
      // 捕获阶段处理：按句定位的单击不再交给批注、引用等其他点击处理；链接照常（⌘ / Ctrl + 单击链接是新标签页打开）。
      win.root.addEventListener('click', (ev) => {
        if (!jumpClick(ev) || ev.target.closest('a') || win.referenceAt(ev.target)) return;
        const cell = ev.target.closest('.cell[data-lang], .heading-cells > [data-lang]');
        const row = cell && cell.closest('.doc-root > .row');
        if (!row) return;
        ev.preventDefault();
        ev.stopPropagation();
        const s = cell.classList.contains('live') ? null : sentenceAt(cell, ev.clientX, ev.clientY);  // 未保存的预览只定位到段
        window.getSelection().removeAllRanges();
        flashDoc(win.root, row, pairMarks(row, cell.dataset.lang, s));
        locate({ para: row.dataset.pid, lang: cell.dataset.lang, text: s ? s.text : '' });
      }, true);
      return { keys: { KeyF: () => env.showApp('pdf', {}, undefined, win.id) }, provides: { pdfLocate: locate, openReference: (key, row, opts) => openReference(win, key, row, opts) } };
    },
  });

  // ---------------------------------------------------------------- PDF 窗口
  function pdfWindow(host, reference = false) {
    const { env } = host;
    const esc = env.esc;
    const prefs = env.prefs;
    const P = {
      pid: null, files: [], lang: host.state.lang || prefs.get('pdfLang', null), doc: host.state.doc || null,
      zoom: host.state.zoom || prefs.get('pdfZoom', 'page-width'), page: host.state.page || 0, sync: !reference && prefs.get('pdfSync', true) !== false,
      shown: '', map: null, mapKey: '', mid: Infinity, drive: { follower: '', target: 0, until: 0 }, outlineItems: [],
    };
    let buildTimer = 0;
    let V = null;     // { lib, viewer, eventBus, link, find, pdf, task }
    // 控件都在标题栏里（与阅读窗口一样），窗口内只有阅读区：目录侧栏、页面、按需出现的搜索条。
    const btn = (cls, icon, label) => `<button type="button" class="ib ${cls}" title="${label}" aria-label="${label}">${icon}</button>`;
    host.tools.innerHTML = '<span class="picker pdf-file" hidden><span class="picker-label win-current"></span><select class="picker-native" aria-label="选择 PDF"></select></span>' +
      btn('pdf-outline-btn', ICON.toc, '目录（PDF 书签）') +
      '<span class="pdf-pageno"><input class="pdf-page" type="text" inputmode="numeric" aria-label="页码（g）" value="–"><span class="pdf-npages">/–</span></span>' +
      '<span class="spacer"></span>' +
      `<span class="picker pdf-zoom"><span class="picker-label"></span><select class="picker-native" aria-label="缩放">${ZOOMS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select></span>` +
      btn('pdf-find-btn', ICON.search, '搜索（⌘ / Ctrl + F）') + btn('pdf-sync', ICON.sync, '同步滚动') + btn('pdf-dl', ICON.download, '下载 PDF');
    host.body.innerHTML = '<div class="pdf-app"><nav class="pdf-outline" aria-label="PDF 目录" hidden></nav>' +
      '<div class="pdf-main"><div class="pdf-scroll" tabindex="0"><div class="pdfViewer"></div></div>' +
      '<div class="pdf-status muted" hidden></div><div class="pdf-build" role="status" hidden></div>' +
      '<div class="pdf-findbar" hidden><input class="pdf-find-q" type="search" placeholder="搜索" aria-label="在 PDF 中搜索" enterkeyhint="search">' +
      '<span class="pdf-find-n"></span>' + btn('pdf-find-prev', ICON.up, '上一处（Shift+Enter）') + btn('pdf-find-next', ICON.down, '下一处（Enter）') +
      btn('pdf-find-close', ICON.close, '关闭搜索（Esc）') + '</div></div></div>';
    const $ = (sel) => host.tools.querySelector(sel) || host.body.querySelector(sel);
    const scroll = $('.pdf-scroll');

    let reader;
    reader = env.attachReader(reference ? ['pdf', 'reference'] : 'pdf', {
      reference,
      host, env, root: $('.pdf-app'), scroll, text: window.PdfText(scroll),
      goToPage: (page) => {
        if (V?.pdf && page >= 1 && page <= V.pdf.numPages) V.viewer.currentPageNumber = page;
      },
      // 只对本窗口内已挂载的阅读扩展开放服务。
      part: (name) => reader?.part(name) || null,
    });
    const previous = [];
    if (reference) {
      $('.pdf-app').classList.add('pdf-reference');
      $('.pdf-sync').hidden = true;
      $('.pdf-file select').hidden = true;
      $('.pdf-file').classList.remove('picker');
      host.tools.insertAdjacentHTML('afterbegin', btn('pdf-back', '←', '返回上一篇文献'));
      $('.pdf-back').disabled = true;
      $('.pdf-back').onclick = () => {
        const last = previous.at(-1);
        if (last && showReference(last.file, last.page, false) !== false) previous.pop();
        $('.pdf-back').disabled = !previous.length;
      };
    }
    let referenceFile = null;
    const current = () => referenceFile || P.files.find((f) => f.lang === P.lang && f.doc === P.doc) || null;
    const rawUrl = (f) => f.bib
      ? `api/papers/${encodeURIComponent(P.pid)}/pdf/reference/file?` + new URLSearchParams({ bib: f.bib, v: f.version })
      : `api/papers/${encodeURIComponent(P.pid)}/pdf/${f.lang}.pdf?` + new URLSearchParams({ doc: f.doc, v: f.version });
    // 同步对象：本工作区的焦点阅读窗口（同一论文、已载入）。
    function followed() {
      const f = env.focusedDoc();
      const i = f && f.inst && f.inst.info();
      return i && i.data && i.pid === P.pid ? f.inst : null;
    }
    const followedDoc = () => { const d = followed(); return d ? d.info().doc : null; };
    const canSync = () => P.sync && env.isVisible(host.id) && V && V.pdf && P.map && current() && current().doc === followedDoc();
    // 阅读区中央的提示（没有论文、没有 PDF、载入中、读取失败）；空串时隐藏。
    function setStatus(text) {
      const el = $('.pdf-status');
      el.textContent = text;
      el.hidden = !text;
    }

    // ---------------------------------------------------------------- 标题栏：文档、页码、缩放、同步
    // 文档下拉：中 / 英 × 已登记文档，只列构建出 PDF 的组合；只有一种语言时不写语言。
    const fileName = (f, multiLang) => multiLang ? `${f.doc_name}（${LANG_NAME[f.lang] || f.lang}）` : f.doc_name;
    const fileInfo = (f) => f.bib || `${f.file} · ${f.pages == null ? '页数未知' : `${f.pages} 页`} · 构建于 ${env.fmtTime(f.mtime)}` +
      (f.synctex ? '' : ' · 无 SyncTeX');
    function fillFilePicker() {
      const multiLang = new Set(P.files.map((f) => f.lang)).size > 1;
      const picker = $('.pdf-file');
      const sel = picker.querySelector('select');
      sel.innerHTML = P.files.map((f) => `<option value="${esc(f.lang)}|${esc(f.doc)}">${esc(fileName(f, multiLang))}</option>`).join('');
      const f = current();
      sel.value = f ? `${f.lang}|${f.doc}` : '';
      picker.hidden = !f;
      picker.querySelector('.picker-label').textContent = f ? fileName(f, multiLang) : '';
      picker.title = f ? fileInfo(f) : '';
    }
    $('.pdf-file select').addEventListener('change', (ev) => {
      if (reader.call('beforeOpen').includes(false)) { fillFilePicker(); return; }
      [P.lang, P.doc] = ev.target.value.split('|');
      prefs.set('pdfLang', P.lang);
      host.save();
      render();
    });

    function syncButton() {
      const b = $('.pdf-sync');
      const f = current();
      const doc = followedDoc();
      b.setAttribute('aria-pressed', String(P.sync));
      // 手机单窗也能预设同步。实际联动仍由 canSync 限定在可见的同一文档。
      const preset = env.mode() === 'phone' && !doc;
      b.disabled = !f?.synctex || (!preset && f.doc !== doc);
      b.title = !f ? '同步滚动' : preset && f.synctex ? `同步滚动：${P.sync ? '开' : '关'}（同一文档可见时生效）`
        : !preset && f.doc !== doc ? '同步滚动：PDF 与焦点阅读窗口不是同一文档'
        : !f.synctex ? '同步滚动：这份 PDF 没有 SyncTeX（编译时加 -synctex=1）'
          : P.sync ? '同步滚动：开（⌘/Ctrl + 单击可按句互相定位）' : '同步滚动：关';
      b.setAttribute('aria-label', b.title);
    }
    $('.pdf-sync').addEventListener('click', () => {
      P.sync = !P.sync;
      prefs.set('pdfSync', P.sync);
      syncButton();
      if (P.sync) followDoc();
    });
    $('.pdf-outline-btn').addEventListener('click', () => {
      const nav = $('.pdf-outline');
      nav.hidden = !nav.hidden;
      $('.pdf-outline-btn').setAttribute('aria-pressed', String(!nav.hidden));
    });
    $('.pdf-outline').addEventListener('click', (ev) => {
      const a = ev.target.closest('a[data-i]');
      if (!a) return;
      ev.preventDefault();
      const item = P.outlineItems[+a.dataset.i];
      if (item && item.dest && V) V.link.goToDestination(item.dest);
      else if (item && item.url) window.open(item.url, '_blank', 'noopener');
      if (getComputedStyle(ev.currentTarget).position === 'absolute') $('.pdf-outline-btn').click();   // 窄窗口里目录盖在页面上：跳转后收起
    });

    const pageInput = $('.pdf-page');
    pageInput.addEventListener('focus', () => pageInput.select());
    pageInput.addEventListener('change', () => {
      const n = parseInt(pageInput.value, 10);
      if (V && V.pdf && n >= 1 && n <= V.pdf.numPages) V.viewer.currentPageNumber = n;
      else if (V && V.pdf) pageInput.value = String(V.viewer.currentPageNumber);
    });
    pageInput.addEventListener('keydown', (ev) => {
      if (ev.isComposing || ev.keyCode === 229) return;
      if (ev.key === 'Enter' || ev.key === 'Escape') { if (ev.key === 'Escape' && V && V.pdf) pageInput.value = String(V.viewer.currentPageNumber); scroll.focus(); }
    });

    // 缩放：下拉里是预设与常用百分比；Ctrl / ⌘ + 滚轮、触控板捏合、触屏双指与 + / - 键按比例缩放（以指针或两指中点为不动点）。
    const zoomSel = $('.pdf-zoom select');
    let fittingNotes = false;
    function applyZoom(viewer, value) {
      fittingNotes = true;
      viewer.currentScaleValue = value;
      const reserve = reader?.part('pdfNoteWidth')?.() || 0;
      if (reserve && ['page-width', 'auto', 'page-fit'].includes(value)) {
        const page = $('.pdfViewer .page');
        if (page) {
          const ratio = Math.max(80, scroll.clientWidth - reserve - 40) / page.offsetWidth;
          if (value === 'page-width' || ratio < 1) viewer.currentScale *= ratio;
        }
      }
      fittingNotes = false;
    }
    function setZoom(value) {
      P.zoom = value;
      if (V && V.pdf) applyZoom(V.viewer, value);
    }
    zoomSel.addEventListener('change', () => { setZoom(zoomSel.value); if (!host.menu) scroll.focus(); });
    function showZoom(scale, preset) {
      zoomSel.value = preset || '';
      const named = ZOOMS.find(([v]) => v === preset);
      $('.pdf-zoom .picker-label').textContent = named ? named[1] : `${Math.round(scale * 100)}%`;
    }
    const presetOf = (value) => (ZOOMS.some(([v]) => v === value) ? value : '');
    showZoom(parseFloat(P.zoom), presetOf(P.zoom));
    // pdf.js 把比例取到 0.01；连续的小幅缩放（触控板）要从累计的目标比例算，不然每次都被取整回原值。
    let zoomGoal = 0;
    // 不动点 (x, y) 是视口坐标；pdf.js 要的是相对滚动容器 offsetParent（.pdf-main）的坐标。
    function zoomBy(factor, x, y) {
      if (!V || !V.pdf) return;
      const cur = V.viewer.currentScale;
      const base = Math.abs(zoomGoal - cur) < 0.02 ? zoomGoal : cur;
      zoomGoal = Math.min(MAX_SCALE, Math.max(MIN_SCALE, base * factor));
      const r = scroll.getBoundingClientRect();
      V.viewer.updateScale({ scaleFactor: zoomGoal / cur, origin: [x - r.left, y - r.top], drawingDelay: 250 });
    }
    scroll.addEventListener('wheel', (ev) => {
      if (!ev.ctrlKey && !ev.metaKey) return;
      ev.preventDefault();
      const dy = ev.deltaMode === 1 ? ev.deltaY * 30 : ev.deltaY;   // 按行滚动的鼠标（Firefox）
      zoomBy(Math.exp(-Math.max(-25, Math.min(25, dy)) / 100), ev.clientX, ev.clientY);
    }, { passive: false });
    let pinch = null;
        const touchDist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
    scroll.addEventListener('touchstart', (ev) => { pinch = ev.touches.length === 2 ? touchDist(ev.touches) : null; }, { passive: true });
    scroll.addEventListener('touchmove', (ev) => {
      if (!pinch || ev.touches.length !== 2) return;
      ev.preventDefault();
      const d = touchDist(ev.touches);
      zoomBy(d / pinch, (ev.touches[0].clientX + ev.touches[1].clientX) / 2, (ev.touches[0].clientY + ev.touches[1].clientY) / 2);
      pinch = d;
    }, { passive: false });
    scroll.addEventListener('touchend', () => { pinch = null; });

    // ---------------------------------------------------------------- 搜索条（点按钮或 ⌘ / Ctrl + F 打开，Esc 收起并清掉高亮）
    const findBar = $('.pdf-findbar');
    const findInput = $('.pdf-find-q');
    function openFind() {
      findBar.hidden = false;
      $('.pdf-find-btn').setAttribute('aria-pressed', 'true');
      findInput.focus();
      findInput.select();
    }
    function closeFind() {
      findBar.hidden = true;
      $('.pdf-find-btn').setAttribute('aria-pressed', 'false');
      findInput.value = '';
      runFind('');
      scroll.focus();
    }
    $('.pdf-find-btn').addEventListener('click', () => (findBar.hidden ? openFind() : closeFind()));
    let findTimer = 0;
    findInput.addEventListener('input', () => { clearTimeout(findTimer); findTimer = setTimeout(() => runFind(''), 250); });
    findInput.addEventListener('keydown', (ev) => {
      if (ev.isComposing || ev.keyCode === 229) return;
      if (ev.key === 'Enter') { ev.preventDefault(); runFind('again', ev.shiftKey); }
      if (ev.key === 'Escape') { ev.preventDefault(); closeFind(); }
    });
    $('.pdf-find-prev').addEventListener('click', () => runFind('again', true));
    $('.pdf-find-next').addEventListener('click', () => runFind('again', false));
    $('.pdf-find-close').addEventListener('click', closeFind);
    // ⌘ / Ctrl + F：指针在本窗口上或焦点在本窗口里时，改为窗口内搜索。
    function onDocKey(ev) {
      if (ev.defaultPrevented || ev.isComposing || ev.keyCode === 229 || ev.altKey || ev.shiftKey ||
          !(ev.metaKey || ev.ctrlKey) || ev.key.toLowerCase() !== 'f') return;
      const win = host.body.parentElement;
      if (!env.isVisible(host.id) || document.querySelector('dialog[open]')) return;
      const active = document.activeElement.closest('.win');
      if (active ? active !== win : !win.matches('.focused, .sheet, :hover')) return;
      ev.preventDefault();
      openFind();
    }
    document.addEventListener('keydown', onDocKey);

    // 随窗口宽度收起的控件与文件命令统一放进 ⋯。
    function menuItems() {
      const f = current();
      const items = f ? [{ info: fileInfo(f) }] : [];
      items.push(...(reader?.part('pdfNoteMenu')?.() || []));
      function collapsed(selector, label) {
        const b = $(selector);
        if (!b.offsetWidth) items.push({ label, disabled: b.disabled, run: () => b.click() });
      }
      collapsed('.pdf-outline-btn', '目录（PDF 书签）');
      if (!reference && f && !$('.pdf-file').offsetWidth) items.push({ label: '选择 PDF', select: $('.pdf-file select'), refresh: true });
      if (!zoomSel.offsetWidth) items.push({ label: '缩放', select: zoomSel });
      collapsed('.pdf-find-btn', '查找 PDF');
      const sync = $('.pdf-sync');
      if (!reference && !sync.offsetWidth) items.push({ label: sync.disabled ? sync.title : '同步滚动', checked: P.sync, disabled: sync.disabled, run: () => sync.click() });
      if (f?.bib) items.push(...env.linkMenu({ kind: 'ref', paper: P.pid, doc: f.doc || host.state.doc || 'main', bib: f.bib }, f.bib));
      const page = V?.viewer?.currentPageNumber;
      if (page && f) {
        const link = reader.part('pdfLink')?.({ page });
        if (link) items.push(...env.linkMenu(link, 'PDF 第 ' + page + ' 页', '当前页'));
      }
      if (f) collapsed('.pdf-dl', '下载 PDF');
      items.push({ label: '重新读取 PDF', run: refresh });
      if (f) items.push({ label: '在新标签页打开原 PDF', href: rawUrl(f) });
      return items;
    }
    // 下载当前显示的 PDF，文件名取论文、文档与语言
    $('.pdf-dl').addEventListener('click', () => {
      const f = current();
      if (!f) return;
      const a = document.createElement('a');
      a.href = rawUrl(f) + '&download=1';
      a.click();
    });
    scroll.addEventListener('scroll', onPdfScroll, { passive: true });
    // 按句定位：⌘ / Ctrl（或 ⌥ / Alt）+ 单击；PDF 里的链接照常。触屏上长按（手指不动 HOLD_MS），长按的系统菜单与选字让给它。
    scroll.addEventListener('click', (ev) => {
      if (reference || !jumpClick(ev) || ev.target.closest('.annotationLayer a')) return;
      ev.preventDefault();
      locateFromPdf(ev.target, ev.clientX, ev.clientY);
    });
    let hold = null;      // 按住中的触点 { x, y, timer }
    let heldAt = 0;       // 上一次长按触发的时刻：随后的系统长按菜单不弹
    const cancelHold = () => { if (hold) clearTimeout(hold.timer); hold = null; };
    scroll.addEventListener('pointerdown', (ev) => {
      cancelHold();
      if (ev.pointerType !== 'touch' || !ev.isPrimary) return;
      const { target, clientX: x, clientY: y } = ev;
      if (reader.part('selectPdfText')?.()) {
        const span = target.closest('.textLayer span');
        if (span && getSelection().isCollapsed) hold = { x, y, span, start: ev.timeStamp };
        return;
      }
      if (reference) return;
      hold = { x, y, timer: setTimeout(() => { hold = null; heldAt = Date.now(); swallowClick(); locateFromPdf(target, x, y); }, HOLD_MS) };
    });
    // 长按松手时浏览器可能补发一次单击；手机上那时 PDF 面板已收起，这一下会点到露出来的文档（批注、证据徽标）：
    // 吞掉松手前的这一下（下一次按下时撤销）。
    function swallowClick() {
      const swallow = (ev) => { ev.preventDefault(); ev.stopPropagation(); };
      window.addEventListener('click', swallow, { capture: true, once: true });
      window.addEventListener('pointerdown', () => window.removeEventListener('click', swallow, true), { capture: true, once: true });
    }
    scroll.addEventListener('pointermove', (ev) => { if (hold && Math.hypot(ev.clientX - hold.x, ev.clientY - hold.y) > 10) cancelHold(); });
    scroll.addEventListener('pointerup', (ev) => {
      // 部分浏览器长按仅放置光标。只在用户明确选字且没有原生选区时，补选触点下的文字片段。
      const h = hold;
      cancelHold();
      if (h?.span && ev.timeStamp - h.start >= HOLD_MS && scroll.contains(h.span) &&
          reader.part('selectPdfText')?.() && getSelection().isCollapsed) {
        // 兼容鼠标事件可能把选区再次折叠。只阻止这次补选之后的模拟点击。
        scroll.addEventListener('touchend', (end) => {
          if (end.cancelable) end.preventDefault();
        }, { once: true, passive: false });
        getSelection().selectAllChildren(h.span);
      }
    });
    scroll.addEventListener('pointercancel', cancelHold);
    scroll.addEventListener('contextmenu', (ev) => { if (hold?.timer || Date.now() - heldAt < 1000) ev.preventDefault(); });
    // 按宽度缩放（page-width 等）时窗口变宽窄要重排页面；拖窗间分隔条期间只把已排好的页面按宽度比例缩放显示
    // （以窗口顶部中点为原点，阅读处不跳），松手后壳通知 resized 时再按新宽度重排一次。
    let fitWidth = 0;
    function fit() {
      if (!(V && V.pdf && scroll.clientWidth && isNaN(parseFloat(P.zoom)))) return;
      const pages = $('.pdfViewer');
      if (document.body.matches('.drag-h, .drag-v') && fitWidth) {
        pages.style.transformOrigin = `50% ${scroll.scrollTop}px`;
        pages.style.transform = `scale(${scroll.clientWidth / fitWidth})`;
        return;
      }
      pages.style.transform = '';
      fitWidth = scroll.clientWidth;
      applyZoom(V.viewer, P.zoom);
    }
    scroll.addEventListener('pdf-layout', fit);
    const resizeObs = new ResizeObserver(fit);
    resizeObs.observe(scroll);

    // ---------------------------------------------------------------- 单键（焦点窗口、非输入框）：翻页、缩放、跳页
    const scrollBy = (dy, smooth) => scroll.scrollBy({ top: dy, behavior: smooth ? 'smooth' : 'auto' });
    const pageStep = () => scroll.clientHeight - 40;
    const noteKeys = () => reader.part('pdfNoteKeys');
    const step = dir => { if (!noteKeys()?.step(dir)) scrollBy(dir * 60); };
    const keys = {
      KeyC: () => noteKeys()?.create(), KeyN: () => noteKeys()?.toggle(),
      KeyJ: () => step(1), KeyK: () => step(-1),
      'Shift+KeyJ': () => noteKeys()?.stepOpen(1), 'Shift+KeyK': () => noteKeys()?.stepOpen(-1),
      ArrowDown: () => scrollBy(60), ArrowUp: () => scrollBy(-60),
      Space: () => scrollBy(pageStep(), true), 'Shift+Space': () => scrollBy(-pageStep(), true),
      PageDown: () => scrollBy(pageStep(), true), PageUp: () => scrollBy(-pageStep(), true),
      Equal: () => V && V.pdf && V.viewer.increaseScale(), 'Shift+Equal': () => V && V.pdf && V.viewer.increaseScale(),
      NumpadAdd: () => V && V.pdf && V.viewer.increaseScale(), Minus: () => V && V.pdf && V.viewer.decreaseScale(),
      NumpadSubtract: () => V && V.pdf && V.viewer.decreaseScale(), Digit0: () => setZoom('page-width'),
      KeyG: () => pageInput.focus(), 'Shift+KeyG': () => { if (V && V.pdf) V.viewer.currentPageNumber = V.pdf.numPages; },
      Home: () => { if (V && V.pdf) V.viewer.currentPageNumber = 1; }, End: () => { if (V && V.pdf) V.viewer.currentPageNumber = V.pdf.numPages; },
    };

    // ---------------------------------------------------------------- pdf.js 阅读器
    let viewerLoad = null;
    function ensureViewer() {
      if (!viewerLoad) viewerLoad = createViewer();
      return viewerLoad;
    }
    async function createViewer() {
      const { lib, mod } = await loadLib();
      const eventBus = new mod.EventBus();
      const link = new mod.PDFLinkService({ eventBus, externalLinkTarget: mod.LinkTarget.BLANK, externalLinkRel: 'noopener noreferrer' });
      const find = new mod.PDFFindController({ eventBus, linkService: link });
      ignoreHeightVar();
      const viewer = new mod.PDFViewer({ container: scroll, viewer: $('.pdfViewer'), eventBus, linkService: link, findController: find, textLayerMode: 1 });
      link.setViewer(viewer);
      eventBus.on('pagesinit', () => { fitWidth = scroll.clientWidth; applyZoom(viewer, P.zoom); pageInput.value = String(viewer.currentPageNumber); setStatus(''); });
      eventBus.on('pagechanging', ({ pageNumber }) => { pageInput.value = String(pageNumber); P.page = pageNumber; host.save(); });
      eventBus.on('scalechanging', ({ scale, presetValue }) => {
        if (!presetValue && !fittingNotes) P.zoom = String(scale);
        showZoom(scale, presetValue || presetOf(P.zoom));
        if (!reference) prefs.set('pdfZoom', P.zoom);
        host.save();
      });
      if (reader) {
        eventBus.on('pagesinit', () => reader.call('pages'));
        eventBus.on('textlayerrendered', ({ pageNumber }) => reader.call('textLayer', pageNumber));
        eventBus.on('scalechanging', () => reader.call('resize'));
      }
      const counts = ({ matchesCount }) => {
        const n = matchesCount || { current: 0, total: 0 };
        $('.pdf-find-n').textContent = findInput.value ? `匹配 ${n.current || 0}/${n.total || 0}` : '';
      };
      eventBus.on('updatefindmatchescount', counts);
      eventBus.on('updatefindcontrolstate', counts);
      V = { lib, viewer, eventBus, link, find, pdf: null, task: null };
    }
    function runFind(type, previous = false) {
      if (!V) return;
      V.eventBus.dispatch('find', { source: null, type, query: findInput.value, caseSensitive: false, entireWord: false,
        highlightAll: true, findPrevious: previous, matchDiacritics: false });
    }

    // 元数据重查与 PDF.js 加载分别计数。重复点同一篇不应中断尚未完成的加载。
    let lookup = 0;
    let revision = 0;
    function showReference(file, page = 1, push = true) {
      if (reader.call('beforeOpen', file).includes(false)) return false;
      lookup++;
      const old = current();
      referenceFile = file;
      reader.call('open', file, { restore: !push && !!page, ready: !!V?.pdf && old?.bib === file.bib && old.version === file.version });
      if (old && old.bib === file.bib && old.version === file.version && P.shown) {
        if (V?.pdf) setStatus('');
        host.save();
        return;
      }
      if (old && push && old.bib !== file.bib) {
        previous.push({ file: { ...old, destination: undefined }, page: P.page });
        if (previous.length > 30) previous.shift();
      }
      $('.pdf-back').disabled = !previous.length;
      P.pid = host.state.pid;
      $('.pdf-file').hidden = false;
      $('.pdf-file .picker-label').textContent = file.bib;
      $('.pdf-file').title = file.bib;
      P.page = page;
      host.save();
      return loadFile(file);
    }

    async function refreshReference() {
      const request = ++lookup;
      const key = current()?.bib || host.state.bib;
      if (!key) return;
      try {
        const file = await resolveReference(env, host.state.pid, key);
        if (request !== lookup) return;
        if (!file.version) { setStatus('文献 PDF 已不可用。'); return; }
        showReference({ ...file, doc: host.state.doc, para: host.state.para, claim: host.state.claim }, P.page, false);
      } catch (err) {
        if (request === lookup) setStatus(`读取文献失败：${err.message || err}`);
      }
    }

    // 本论文的 PDF 清单；换了论文（工作区换论文）时语言、文档重选。
    async function refresh() {
      if (reference) return refreshReference();
      const pid = env.paper();
      if (!pid) { setStatus('先在这个工作区打开一篇论文。'); return; }
      const request = ++lookup;
      try {
        const result = await env.api(`papers/${encodeURIComponent(pid)}/pdf`);
        if (request !== lookup || env.paper() !== pid || reader.call('beforeOpen').includes(false)) return;
        if (pid !== P.pid) { P.pid = pid; P.shown = ''; }
        P.files = result.files;
        P.annotations = !!result.annotations;
      } catch (err) {
        env.toast(`读取 PDF 失败：${err.message || err}`, true);
        return;
      }
      await render();
    }

    // 只在所选文件或其版本变了时重新载入（刷新后没变化不打断阅读位置；同一文件的新版本留在原位置）。
    async function render() {
      const langs = [...new Set(P.files.map((f) => f.lang))];
      const doc = followed();
      if (!langs.includes(P.lang)) P.lang = doc && langs.includes(doc.win.viewState.langs[0]) ? doc.win.viewState.langs[0] : langs[0] || null;
      const docs = P.files.filter((f) => f.lang === P.lang).map((f) => f.doc);
      if (!docs.includes(P.doc)) P.doc = docs.includes(followedDoc()) ? followedDoc() : docs[0] || null;
      fillFilePicker();
      syncButton();
      const f = current();
      if (!f) {
        revision++;
        reader.call('close');
        setStatus('这个文档还没有构建出的 PDF。');
        P.shown = '';
        if (V && V.pdf) { V.viewer.setDocument(null); V.task.destroy(); V.pdf = null; }
        return;
      }
      return loadFile(f);
    }

    async function loadFile(f) {
      const key = `${P.pid}|${f.bib || f.doc}|${f.lang || ''}|${f.version}`;
      if (key === P.shown) return;
      const sameFile = P.shown.split('|').slice(0, 3).join('|') === key.split('|').slice(0, 3).join('|');
      const restorePage = (reference || !P.shown) && !f.destination?.page && !f.destination?.note && P.page;   // 窗口恢复时回到记住的页
      const request = ++revision;
      P.shown = key;
      if (!reference) reader.call('close');
      try {
        await ensureViewer();
      } catch (err) {
        if (revision !== request) return;
        P.shown = '';
        setStatus(`阅读器初始化失败：${err.message || err}`);
        return;
      }
      if (revision !== request) return;
      const keep = sameFile && V.pdf ? { top: scroll.scrollTop, left: scroll.scrollLeft } : null;
      if (V.pdf && !keep) {
        V.viewer.setDocument(null);
        V.task.destroy();
        V.pdf = V.task = null;
        $('.pdf-outline').hidden = true;
        $('.pdf-outline-btn').setAttribute('aria-pressed', 'false');
        $('.pdf-outline').replaceChildren();
        $('.pdf-npages').textContent = '/–';
      }
      if (!V.pdf) setStatus('正在载入…');
      const task = V.lib.getDocument({ url: new URL(rawUrl(f), document.baseURI).href, isEvalSupported: false, enableXfa: false });
      let pdf;
      try {
        pdf = await task.promise;
      } catch (err) {
        if (revision !== request || P.shown !== key) return;
        P.shown = '';
        setStatus(`读取失败：${err.message || err}`);
        return;
      }
      if (revision !== request || P.shown !== key) { task.destroy(); return; }
      if (V.task) V.task.destroy();
      V.task = task;
      V.pdf = pdf;
      if (!reference) reader.call('open', { ...f, pid: P.pid }, { restore: true, ready: false, annotations: P.annotations });
      V.viewer.setDocument(pdf);
      V.link.setDocument(pdf, null);
      $('.pdf-npages').textContent = `/${pdf.numPages}`;
      if (keep) V.eventBus.on('pagesinit', () => {
        drive('pdf', keep.top);
        scroll.scrollTo(keep.left, keep.top);
      }, { once: true });
      else if (restorePage) V.eventBus.on('pagesinit', () => { V.viewer.currentPageNumber = Math.min(restorePage, pdf.numPages); }, { once: true });
      renderOutline(pdf);
      P.map = null;
      P.mapKey = '';
      if (findInput.value) setTimeout(() => runFind(''), 300);
      if (reference) return;
      await loadMap();
      if (!keep && !restorePage) {
        const visit = visitNumber;
        setTimeout(() => { if (visit === visitNumber && request === revision) followDoc(true); }, 300);
      }
    }

    async function renderOutline(pdf) {
      let outline = null;
      try { outline = await pdf.getOutline(); } catch { outline = null; }
      if (pdf !== V.pdf) return;
      P.outlineItems = [];
      const list = (items) => '<ul>' + items.map((it) => {
        const i = P.outlineItems.push(it) - 1;
        return `<li><a href="#" data-i="${i}">${esc(it.title)}</a>${it.items && it.items.length ? list(it.items) : ''}</li>`;
      }).join('') + '</ul>';
      $('.pdf-outline').innerHTML = outline && outline.length ? list(outline) : '<p class="muted">这份 PDF 没有书签目录。</p>';
    }


    // ---------------------------------------------------------------- 同步：映射与滚动跟随
    async function loadMap() {
      const f = current();
      if (!f || !f.synctex) { P.map = null; syncButton(); return; }
      const key = `${P.pid}|${f.doc}|${f.lang}|${f.version}`;
      if (P.mapKey === key && P.map) return;
      try {
        const data = await env.api(`papers/${encodeURIComponent(P.pid)}/pdf/${f.lang}/sync?doc=${encodeURIComponent(f.doc)}`);
        P.map = data.paras || {};
        P.mid = data.mid == null ? Infinity : data.mid;  // 右栏分界（单栏为无穷大）
        P.mapKey = key;
      } catch { P.map = null; }
      syncButton();
    }
    // 跟随方被程序滚到目标位置（平滑滚动会持续一阵）期间的滚动事件是“我们自己的”，不回传给对方；滚到目标（或超时）
    // 之后的滚动才算用户的。程序滚动单调逼近目标；离目标反而变远了，说明用户插手了，立即交还给用户。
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
      const target = Math.round(Math.min(Math.max(0, top - (center ? scroll.clientHeight / 2 : 40)), scroll.scrollHeight - scroll.clientHeight));
      if (Math.abs(target - scroll.scrollTop) <= 2) return;
      drive('pdf', target);
      scroll.scrollTo({ top: target, behavior: smooth ? 'smooth' : 'auto' });
    }

    // 阅读窗口里“当前”的段：窗口顶部 60 px 处所在的段；该段没有映射时往前找最近一段有映射的。
    function docAnchor(win) {
      const line = win.scroller.getBoundingClientRect().top + 60;
      const rows = win.rowEls();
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
      const a = docAnchor(followed().win);
      if (!a) return;
      const [p1, top, p2, bottom] = a.pos;
      pdfScrollTo(p1, p1 === p2 ? top + a.frac * (bottom - top) : top, !force);
    }
    let docTimer = 0;
    function onDocScroll() {
      if (!canSync() || following('doc', followed().win.scroller.scrollTop)) return;
      clearTimeout(docTimer);
      docTimer = setTimeout(() => followDoc(), 120);
    }

    // 阅读器顶部（容器顶 40 px）所在的 PDF 位置。
    function pdfAnchor() {
      const line = scroll.scrollTop + 40;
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
    const rowOf = (win, pid) => { const el = win.rowElOf(pid); return el && !el.hidden ? el : null; };
    function docScrollTo(win, el, frac = 0, smooth = true, center = false) {
      const box = win.scroller;
      const r = win.reveal(el).getBoundingClientRect();
      const top = box.getBoundingClientRect().top;
      const line = center ? box.clientHeight / 2 : 60;
      const target = Math.round(Math.min(box.scrollHeight - box.clientHeight, Math.max(0, box.scrollTop + r.top - top + frac * r.height - line)));
      if (Math.abs(target - box.scrollTop) <= 2) return;
      drive('doc', target);
      box.scrollTo({ top: target, behavior: smooth ? 'smooth' : 'auto' });
    }
    let pdfTimer = 0;
    function onPdfScroll() {
      if (following('pdf', scroll.scrollTop) || !canSync()) return;
      clearTimeout(pdfTimer);
      pdfTimer = setTimeout(() => {
        if (!canSync()) return;
        const win = followed().win;
        const at = pdfAnchor();
        const hit = at && paraAt(at.page, at.y);
        const el = hit && rowOf(win, hit.pid);
        if (!el) return;
        const [p1, top, p2, bottom] = hit.pos;
        const frac = p1 === p2 && p1 === at.page ? Math.min(1, Math.max(0, (at.y - top) / Math.max(1, bottom - top))) : 0;
        docScrollTo(win, el, frac);
      }, 120);
    }

    // ---------------------------------------------------------------- 按句定位
    // PDF 一页的文字（pdf.js 文本内容）归一化后，每个字符属于哪个文字块。
    const textCache = new Map();
    async function pageText(n) {
      const key = `${P.shown}|${n}`;
      if (textCache.has(key)) return textCache.get(key);
      const content = await (await V.pdf.getPage(n)).getTextContent();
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
      setTimeout(() => pv.div.querySelectorAll('.pdf-hit').forEach((n) => n.remove()), S.FLASH_MS);
    }
    // 段落里的一句 → PDF：先换到该文档与语言的 PDF，在该段所在的页里比对句子的首尾文字片段，高亮其间的文字块；比对不上时高亮整段范围。
    async function locateInPdf({ para, doc, lang, text }) {
      if ((P.lang !== lang || P.doc !== doc) && P.files.some((f) => f.lang === lang && f.doc === doc)) {
        if (reader.call('beforeOpen').includes(false)) return;
        P.lang = lang;
        P.doc = doc;
        prefs.set('pdfLang', lang);
        host.save();
        await render();
      }
      await loadMap();
      const pos = P.map && P.map[para];
      if (!V || !V.pdf || !pos) { env.toast('这一段在 PDF 里的位置不明（PDF 与文档不同、没有 SyncTeX，或 PDF 过期）'); return; }
      const [p1, top, p2, bottom] = pos;
      const runs = textRuns(text);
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
          const tx = V.lib.Util.transform(vp.transform, it.transform);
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
      env.toast('没能精确到句子（含公式或 PDF 过期），已定位到这一段');
    }

    // PDF 上一点 → 阅读窗口：先在这一页上的各段里比对点击处的文字（浮动体、表注的位置 SyncTeX 常记在别的段名下），
    // 比对上就是那一段那一句；比对不上时按 SyncTeX 的分栏带找段，高亮整段。
    // 单语视图里 PDF 这种语言的格子是隐藏的，照样比对（文字在），高亮落在看得见的对应句上。
    function locateInDoc(win, page, y, x, snippet) {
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
            const row = rowOf(win, pid);
            const m = row && S.match(row, lang, needle);
            const d = m ? dist(pos) : Infinity;
            if (d < best) { best = d; el = row; found = m; }
          }
          if (el || needle.length < len) break;
        }
      }
      if (!el) {
        const hit = paraAt(page, y, x);
        el = hit && rowOf(win, hit.pid);
        if (el) found = S.match(el, lang, snippet);
      }
      if (!el) { env.toast('这里在阅读窗口里找不到对应的段落'); return; }
      const { target } = S.highlight(win, el, lang, found);
      if (target !== null) { drive('doc', target); S.scrollTo(win.scroller, target); }
      if (!found) env.toast('没能精确到句子，已定位到这一段');
    }
    // 显示这篇文档的阅读窗口，载入好后调用 fn(win)：焦点阅读窗口就是它时直接用（手机上 PDF 盖在上面，先把阅读窗口换到前面）；
    // 否则用本工作区里开着它的窗口，没有就在旁边新开（env.showDoc）。换了窗口时等窗口动画结束再定位：动画结束时
    // 尺寸变了的阅读窗口会按记住的阅读位置复位一次（resized），早于它的滚动会被冲掉。
    function withDocWindow(doc, fn) {
      const d = followed();
      if (d && d.info().doc === doc && env.mode() !== 'phone') { fn(d.win); return; }
      env.showDoc(P.pid, doc);
      setTimeout(() => env.whenDoc(P.pid, doc, (inst) => fn(inst.win)), S.SETTLE_MS);
    }
    // 点击处的文字：从点中的那个词起，连上文字层里后面几块，取归一化后的前 30 个字符。
    function snippetAt(target, cx, cy) {
      let node = target.closest('.textLayer span');
      if (!node) return '';
      const caret = caretAt(cx, cy);
      const offset = caret && caret.node.parentElement === node ? caret.offset : 0;
      let snippet = node.textContent.slice(node.textContent.slice(0, offset).search(/\S*$/));
      for (node = node.nextElementSibling; node && norm(snippet).out.length < 30; node = node.nextElementSibling) {
        if (node.matches('span')) snippet += node.textContent;
      }
      return norm(snippet).out.slice(0, 30);
    }
    // PDF 上 (cx, cy) 处按句定位到阅读窗口（⌘ / Ctrl + 单击、触屏长按）。
    async function locateFromPdf(target, cx, cy) {
      const pageEl = V && V.pdf && target.closest('.page[data-page-number]');
      if (!pageEl) return;
      await loadMap();
      if (!P.map) { env.toast('这份 PDF 没有 SyncTeX，不能按句定位（编译时加 -synctex=1）'); return; }
      const page = +pageEl.dataset.pageNumber;
      const scale = pageView(page).viewport.scale;
      const r = pageEl.getBoundingClientRect();
      const snippet = snippetAt(target, cx, cy);
      window.getSelection().removeAllRanges();
      withDocWindow(current().doc, (win) => locateInDoc(win, page, (cy - r.top) / scale, (cx - r.left) / scale, snippet));
    }

    // ---------------------------------------------------------------- 跟随焦点阅读窗口
    const offDpr = env.on('dpr', () => {
      if (V && V.pdf) {
        fit();
        V.viewer.refresh();
      }
    });
    const offs = reference ? [] : [
      env.on('doc', (e) => {
        const f = followed();
        if (!f || e.id !== env.focusedDoc().id) return;
        // 重绘校正的滚动不经 SyncTeX 回传，两窗分别保留自己的阅读位置。
        if (e.kind !== 'scroll') loadMap();
        else if (!e.restoring) onDocScroll();
      }),
      env.on('focus', () => { if (env.paper() !== P.pid) refresh(); else loadMap(); }),
      env.on('wm', syncButton),
      // 按块编辑保存后的自动编译（ext/block-edit.js 发）：本窗口显示的文档在编译时给一行轻量状态。
      env.on('compile', (e) => {
        if (e.pid !== P.pid || e.doc !== P.doc) return;
        const el = $('.pdf-build');
        const text = { building: '编译中…', done: '已更新', failed: '编译失败：看日志' }[e.state];
        el.textContent = text;
        el.dataset.state = e.state;
        el.hidden = false;
        clearTimeout(buildTimer);
        if (e.state === 'done') buildTimer = setTimeout(() => { el.hidden = true; }, 3000);
      }),
      env.on('reload', (e) => { if (e.pid === P.pid) refresh(); }),   // 文档重新载入（重建、点了更新提示条）时也换上新版 PDF
    ];
    let visitNumber = 0;
    const ready = refresh();
    async function navigate(link) {
      if (reader.call('beforeOpen').includes(false)) return false;
      if (P.pid !== link.paper) await refresh();
      if (P.pid !== link.paper || !P.files.some((f) => f.lang === link.lang && f.doc === link.doc)) {
        env.toast('没有可用的稿件 PDF', true);
        return false;
      }
      const request = ++visitNumber;
      clearTimeout(docTimer);
      P.doc = link.doc;
      P.lang = link.lang;
      await render();
      if (request !== visitNumber || !V?.pdf) return false;
      reader.call('navigate', link);
      host.save();
      return true;
    }
    return {
      serialize: () => reference
        ? { pid: host.state.pid, doc: current()?.doc || host.state.doc, bib: current()?.bib || host.state.bib, para: current()?.para, claim: current()?.claim, zoom: P.zoom, page: P.page }
        : ({ lang: P.lang, doc: P.doc, zoom: P.zoom, page: P.page }),
      menuItems, resized: fit, dirty: () => reader && reader.call('dirty').some(Boolean),
      // 阅读窗口里 ⌘ / Ctrl + 单击一句：{ para, doc, lang, text }
      open: reference ? (item) => showReference(item) : (target) => ready.then(() => target?.destination ? navigate(target.destination) : locateInPdf(target)),
      keys,
      destroy() {
        lookup++;
        revision++;
        if (reader) reader.destroy();
        offDpr();
        offs.forEach((off) => off());
        clearTimeout(buildTimer);
        document.removeEventListener('keydown', onDocKey);
        resizeObs.disconnect();
        if (V && V.task) V.task.destroy();
      },
    };
  }
})();
