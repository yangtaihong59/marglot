// 应用“PDF”（插件 pdf-view）：当前工作区论文构建出的 PDF。每个窗口一份阅读器
// （本地 pdf.js，首次打开时才加载；只渲染可见页附近、按设备像素比出图）。控件都在标题栏一行里：目录侧栏开关、
// 文档下拉（中 / 英 × 正文 / 补充材料……）、页码、缩放、搜索（点按钮或 ⌘/Ctrl+F 才出搜索条）、同步滚动、“更多”菜单
// （文件信息、重新读取、打开原 PDF）。语言、文档、缩放与页码随窗口记住；PDF 重建后重新读取，留在原位置。
// 缩放：Ctrl/⌘ + 滚轮、触控板捏合、触屏双指，以指针 / 两指中点为不动点。单键：j / k、空格 / Shift+空格、+ / - / 0、g 跳页、G 末页。
// 与文档窗口同步（SyncTeX，后端 /pdf/{lang}/sync 给出每段在 PDF 上的范围），对象是本工作区的焦点文档窗口（§5.3）：
//   - 同步滚动（标题栏按钮，默认开）：文档窗口滚动时阅读器跟到当前段落，阅读器滚动时文档窗口跟到对应段落；
//     主动的一方加锁，跟随方被程序滚动期间的滚动事件不回传；
//   - 按句定位（⌘ / Ctrl + 单击，⌥ / Alt + 单击同样可用；触屏上长按 PDF）：
//     单击文档窗口里的一句 → 阅读器跳到该句并高亮（没有 PDF 窗口时在旁边新开）；
//     单击 PDF 文字 → 文档窗口滚到对应段落，高亮那一句和另一种语言里对应的那一句（按句长对齐，见 alignSentence）。
//     PDF→文档找的是焦点文档窗口；它显示的不是这份 PDF 的文档时，用本工作区里开着该文档的窗口，没有就新开。
//     比对不上时退回段落级并说明。
// 文档窗口里的 f 键打开（或聚焦）PDF 窗口。
'use strict';
(function () {
  const PDFJS = new URL('../../vendor/pdfjs/', document.currentScript.src).href;
  const LANG_NAME = { zh: '中文', en: '英文' };
  const ICON = {
    sync: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M6.5 3.5v13M6.5 16.5 4 14M6.5 16.5 9 14M13.5 16.5v-13M13.5 3.5 11 6M13.5 3.5 16 6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    toc: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M7 5.5h9M7 10h9M7 14.5h9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><circle cx="4" cy="5.5" r="1" fill="currentColor"/><circle cx="4" cy="10" r="1" fill="currentColor"/><circle cx="4" cy="14.5" r="1" fill="currentColor"/></svg>',
    up: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    search: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="4.25" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10.2 10.2 13.5 13.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    more: '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><circle cx="8" cy="8" r="6.25" fill="none" stroke="currentColor" stroke-width="1.2"/><circle cx="5.2" cy="8" r=".95" fill="currentColor"/><circle cx="8" cy="8" r=".95" fill="currentColor"/><circle cx="10.8" cy="8" r=".95" fill="currentColor"/></svg>',
    close: '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
    down: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  const ZOOMS = [['page-width', '适合宽度'], ['page-fit', '适合页面'], ['auto', '自动'], ['0.5', '50%'], ['0.75', '75%'], ['1', '100%'],
    ['1.25', '125%'], ['1.5', '150%'], ['2', '200%']];
  const MIN_SCALE = 0.25;
  const MAX_SCALE = 6;
  const DRIVE_MS = 1500;  // 程序滚动最长按这么久算（目标位置到不了时，例如滚到底）
  const FLASH_MS = 1800;  // 按句定位的高亮停留多久（与 pdf-view.css 的 pdf-hit 动画一致）
  const HOLD_MS = 500;    // 触屏长按多久算按句定位
  const SETTLE_MS = 350;  // 窗口动画（wm-view 的 ANIM_MS 300 ms）结束之后
  // 按句定位的单击：⌘ / Ctrl + 单击，⌥ / Alt + 单击也算；带 Shift 的留给窗口管理（Ctrl+Shift 的 mainMod）。
  const jumpClick = (ev) => (ev.metaKey || ev.ctrlKey || ev.altKey) && !ev.shiftKey;

  // ---------------------------------------------------------------- 文字：段落的扁平文本、归一化与分句
  // 段落的扁平文本（公式整体为 $tex$，与批注引文的取法一致），记下每段文字对应的 DOM 节点。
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

  function caretAt(x, y) {
    if (document.caretPositionFromPoint) {
      const c = document.caretPositionFromPoint(x, y);
      return c ? { node: c.offsetNode, offset: c.offset } : null;
    }
    const r = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
    return r ? { node: r.startContainer, offset: r.startOffset } : null;
  }
  // 段落格子里，点击位置所在的句子：{ flat, s: { start, end }, text }。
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
    return s ? { flat, s, text: flat.text.slice(s.start, s.end) } : null;
  }

  // ---------------------------------------------------------------- 文档窗口里的高亮：这一句与另一种语言里的对应句
  const cellOf = (row, lang) => row.querySelector(`.cell[data-lang="${lang}"]`) || row.querySelector(`.heading-cells > [data-lang="${lang}"]`);
  // 同一段两种语言的句子对齐（Gale–Church 式）：按句长（去空白的字符数）做单调对齐，每组是 1–1、1–2 或 2–1 句；
  // 一组的代价是它的句长比偏离全段句长比的程度（取对数），非 1–1 的组另加罚分。返回 a 的第 i 句所在组在 b 中的句号范围 [j0, j1)；
  // 两边分不成这样的组、或这一组的句长比偏离全段一倍以上时返回 null（对不上，不硬配）。
  const MOVES = [[1, 1, 0], [1, 2, 0.4], [2, 1, 0.4]];
  function alignSentence(a, b, i) {
    const total = (xs) => xs.reduce((x, y) => x + y, 0);
    const ratio = total(a) / Math.max(1, total(b));
    const sum = (xs, from, n) => total(xs.slice(from, from + n));
    const dev = (sa, sb) => Math.abs(Math.log(Math.max(1, sa) / Math.max(1, sb) / ratio));
    // cost[p][q]：a 的前 p 句与 b 的前 q 句对齐的最小代价；from[p][q]：最后一组的 [da, db]
    const cost = a.map(() => []).concat([[]]);
    const from = a.map(() => []).concat([[]]);
    cost[0][0] = 0;
    for (let p = 0; p <= a.length; p += 1) {
      for (let q = 0; q <= b.length; q += 1) {
        for (const [da, db, extra] of MOVES) {
          if (p < da || q < db || cost[p - da][q - db] === undefined) continue;
          const c = cost[p - da][q - db] + dev(sum(a, p - da, da), sum(b, q - db, db)) + extra;
          if (cost[p][q] === undefined || c < cost[p][q]) { cost[p][q] = c; from[p][q] = [da, db]; }
        }
      }
    }
    if (cost[a.length][b.length] === undefined) return null;
    for (let p = a.length, q = b.length; p > 0;) {
      const [da, db] = from[p][q];
      if (i >= p - da && i < p) return dev(sum(a, p - da, da), sum(b, q - db, db)) <= Math.LN2 ? [q - db, q] : null;
      p -= da;
      q -= db;
    }
    return null;
  }
  // 要高亮的几处：hit（lang 一侧找到的句子，没有为 null）与另一种语言里对应的句子（按句对齐，可能是相邻两句）；
  // 对不上（或 hit 为空）时那一侧只标整段。
  function pairMarks(row, lang, hit) {
    const other = lang === 'zh' ? 'en' : 'zh';
    const mine = cellOf(row, lang);
    const theirs = cellOf(row, other);
    const marks = [hit ? { flat: hit.flat, ...hit.s } : { el: mine || row }];
    if (!theirs) return marks;
    const flat = flatten(theirs);
    const a = hit ? sentences(hit.flat.text) : [];
    const b = sentences(flat.text);
    const lengths = (text, list) => list.map((it) => text.slice(it.start, it.end).replace(/\s+/g, '').length);
    const i = a.findIndex((it) => it.start === (hit && hit.s.start));
    const span = i >= 0 && b.length ? alignSentence(lengths(hit.flat.text, a), lengths(flat.text, b), i) : null;
    marks.push(span ? { flat, start: b[span[0]].start, end: b[span[1] - 1].end } : { el: theirs });
    return marks;
  }
  // 扁平文本一段在屏幕上的矩形（每行一块）；看不见的格子（单语视图里的另一种语言）没有矩形。
  function rangeRects({ flat, start, end }) {
    const startPart = flat.parts.find((p) => start >= p.start && start < p.end);
    const endPart = flat.parts.find((p) => end > p.start && end <= p.end);
    if (!startPart || !endPart) return [];
    const range = document.createRange();
    if (startPart.math) range.setStartBefore(startPart.math); else range.setStart(startPart.node, start - startPart.start);
    if (endPart.math) range.setEndAfter(endPart.math); else range.setEnd(endPart.node, end - endPart.start);
    // 同一行里公式、链接等各自给出的矩形会叠在一起（叠处颜色加深）：按行并成一块。
    const lines = [];
    for (const r of range.getClientRects()) {
      if (r.width <= 0.5 || r.height <= 0.5) continue;
      const line = lines.find((l) => r.top < l.bottom && r.bottom > l.top && Math.abs((r.top + r.bottom) - (l.top + l.bottom)) < l.bottom - l.top);
      if (!line) { lines.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom }); continue; }
      line.left = Math.min(line.left, r.left);
      line.right = Math.max(line.right, r.right);
      line.top = Math.min(line.top, r.top);
      line.bottom = Math.max(line.bottom, r.bottom);
    }
    return lines.map((l) => ({ ...l, width: l.right - l.left, height: l.bottom - l.top }));
  }
  // 短暂高亮段落 row 里的这几处，约 1.8 s 后淡出；返回画出的矩形（按 marks 的顺序）。句子是一行行的淡底，整段是一圈细描边。
  // 覆盖层挂在段落上（.row 是定位容器），不改正文 DOM；跳过去后上方的公式、插图才排版好、高度变了，覆盖层也跟着段落走。
  function flashDoc(root, row, marks) {
    root.querySelectorAll('.pdf-hit-doc').forEach((n) => n.remove());
    const base = row.getBoundingClientRect();
    const drawn = [];
    for (const m of marks) {
      const rects = m.el ? [m.el.getBoundingClientRect()].filter((r) => r.height > 0.5) : rangeRects(m);
      for (const r of rects) {
        const d = document.createElement('div');
        d.className = m.el ? 'pdf-hit-doc whole' : 'pdf-hit-doc';
        d.style.cssText = `left:${r.left - base.left}px;top:${r.top - base.top}px;width:${r.width}px;height:${r.height}px`;
        row.appendChild(d);
        drawn.push(r);
      }
    }
    setTimeout(() => root.querySelectorAll('.pdf-hit-doc').forEach((n) => n.remove()), FLASH_MS);
    return drawn;
  }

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

  window.Tiling.app('pdf', {
    label: 'PDF',
    plugin: 'pdf-view',
    launchItems: () => [{ label: 'PDF', hint: '构建出的 PDF，与焦点文档窗口同步', state: {}, single: true }],
    create: (host) => pdfWindow(host),
  });

  // ---------------------------------------------------------------- 文档窗口一侧：⌘ / Ctrl + 单击按句定位、f 键
  window.Tiling.docExt('pdf-view', {
    attach(win) {
      const { env } = win;
      // 捕获阶段处理：按句定位的单击不再交给批注、引用等其他点击处理；链接照常（⌘ / Ctrl + 单击链接是新标签页打开）。
      win.root.addEventListener('click', (ev) => {
        if (!jumpClick(ev) || ev.target.closest('a')) return;
        const cell = ev.target.closest('.cell[data-lang], .heading-cells > [data-lang]');
        const row = cell && cell.closest('.doc-root > .row');
        if (!row) return;
        ev.preventDefault();
        ev.stopPropagation();
        const s = sentenceAt(cell, ev.clientX, ev.clientY);
        window.getSelection().removeAllRanges();
        flashDoc(win.root, row, pairMarks(row, cell.dataset.lang, s));
        env.showApp('pdf', {}, { para: row.dataset.pid, doc: win.doc, lang: cell.dataset.lang, text: s ? s.text : '' }, win.id);
      }, true);
      return { keys: { KeyF: () => env.showApp('pdf', {}, undefined, win.id) } };
    },
  });

  // ---------------------------------------------------------------- PDF 窗口
  function pdfWindow(host) {
    const { env } = host;
    const esc = env.esc;
    const prefs = env.prefs;
    const P = {
      pid: null, files: [], lang: host.state.lang || prefs.get('pdfLang', null), doc: host.state.doc || null,
      zoom: host.state.zoom || prefs.get('pdfZoom', 'page-width'), page: host.state.page || 0, sync: prefs.get('pdfSync', true) !== false,
      shown: '', map: null, mapKey: '', mid: Infinity, drive: { follower: '', target: 0, until: 0 }, outlineItems: [],
    };
    let V = null;     // { lib, viewer, eventBus, link, find, pdf, task }
    // 控件都在标题栏里（与文档窗口一样），窗口内只有阅读区：目录侧栏、页面、按需出现的搜索条与“更多”菜单。
    const btn = (cls, icon, label) => `<button type="button" class="ib ${cls}" title="${label}" aria-label="${label}">${icon}</button>`;
    host.setTitle('PDF');
    host.tools.innerHTML = btn('pdf-outline-btn', ICON.toc, '目录（PDF 书签）') +
      '<span class="picker pdf-file"><span class="picker-label">PDF</span><select class="picker-native" aria-label="选择 PDF"></select></span>' +
      '<span class="pdf-pageno"><input class="pdf-page" type="text" inputmode="numeric" aria-label="页码（g）" value="–"><span class="pdf-npages">/–</span></span>' +
      '<span class="spacer"></span>' +
      `<span class="picker pdf-zoom"><span class="picker-label"></span><select class="picker-native" aria-label="缩放">${ZOOMS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select></span>` +
      btn('pdf-find-btn', ICON.search, '搜索（⌘ / Ctrl + F）') + btn('pdf-sync', ICON.sync, '同步滚动') +
      btn('pdf-more', ICON.more, '更多').replace('<button', '<button aria-haspopup="menu" aria-expanded="false"');
    host.body.innerHTML = '<div class="pdf-app"><nav class="pdf-outline" aria-label="PDF 目录" hidden></nav>' +
      '<div class="pdf-main"><div class="pdf-scroll" tabindex="0"><div class="pdfViewer"></div></div>' +
      '<div class="pdf-status muted" hidden></div>' +
      '<div class="pdf-findbar" hidden><input class="pdf-find-q" type="search" placeholder="搜索" aria-label="在 PDF 中搜索" enterkeyhint="search">' +
      '<span class="pdf-find-n"></span>' + btn('pdf-find-prev', ICON.up, '上一处（Shift+Enter）') + btn('pdf-find-next', ICON.down, '下一处（Enter）') +
      btn('pdf-find-close', ICON.close, '关闭搜索（Esc）') + '</div></div>' +
      '<div class="pdf-menu" role="menu" hidden></div></div>';
    const $ = (sel) => host.tools.querySelector(sel) || host.body.querySelector(sel);
    const scroll = $('.pdf-scroll');

    const current = () => P.files.find((f) => f.lang === P.lang && f.doc === P.doc) || null;
    const rawUrl = (f) => `api/papers/${encodeURIComponent(P.pid)}/pdf/${f.lang}.pdf?` + new URLSearchParams({ doc: f.doc, v: f.version });
    // 同步对象：本工作区的焦点文档窗口（同一论文、已载入）。
    function followed() {
      const f = env.focusedDoc();
      const i = f && f.inst && f.inst.info();
      return i && i.data && i.pid === P.pid ? f.inst : null;
    }
    const followedDoc = () => { const d = followed(); return d ? d.info().doc : null; };
    const canSync = () => P.sync && V && V.pdf && P.map && current() && current().doc === followedDoc();
    // 阅读区中央的提示（没有论文、没有 PDF、载入中、读取失败）；空串时隐藏。
    function setStatus(text) {
      const el = $('.pdf-status');
      el.textContent = text;
      el.hidden = !text;
    }

    // ---------------------------------------------------------------- 标题栏：文档、页码、缩放、同步
    // 文档下拉：中 / 英 × 已登记文档，只列构建出 PDF 的组合；只有一种语言时不写语言。
    const fileName = (f, multiLang) => (multiLang ? `${LANG_NAME[f.lang] || f.lang} · ` : '') + f.doc_name;
    const fileInfo = (f) => `${f.file} · ${f.pages == null ? '页数未知' : `${f.pages} 页`} · 构建于 ${env.fmtTime(f.mtime)}` +
      (f.synctex ? '' : ' · 无 SyncTeX');
    function fillFilePicker() {
      const multiLang = new Set(P.files.map((f) => f.lang)).size > 1;
      const picker = $('.pdf-file');
      const sel = picker.querySelector('select');
      sel.innerHTML = P.files.map((f) => `<option value="${esc(f.lang)}|${esc(f.doc)}">${esc(fileName(f, multiLang))}</option>`).join('');
      const f = current();
      sel.value = f ? `${f.lang}|${f.doc}` : '';
      picker.querySelector('.picker-label').textContent = f ? fileName(f, multiLang) : 'PDF';
      picker.title = f ? fileInfo(f) : '';
    }
    $('.pdf-file select').addEventListener('change', (ev) => {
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
      b.disabled = !(f && f.doc === doc && f.synctex);
      b.title = !f ? '同步滚动' : f.doc !== doc ? '同步滚动：PDF 与焦点文档窗口不是同一文档'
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
      if (ev.key === 'Enter' || ev.key === 'Escape') { if (ev.key === 'Escape' && V && V.pdf) pageInput.value = String(V.viewer.currentPageNumber); scroll.focus(); }
    });

    // 缩放：下拉里是预设与常用百分比；Ctrl / ⌘ + 滚轮、触控板捏合、触屏双指与 + / - 键按比例缩放（以指针或两指中点为不动点）。
    const zoomSel = $('.pdf-zoom select');
    function setZoom(value) {
      P.zoom = value;
      if (V && V.pdf) V.viewer.currentScaleValue = value;
    }
    zoomSel.addEventListener('change', () => { setZoom(zoomSel.value); scroll.focus(); });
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
      if (ev.key === 'Enter') { ev.preventDefault(); runFind('again', ev.shiftKey); }
      if (ev.key === 'Escape') { ev.preventDefault(); closeFind(); }
    });
    $('.pdf-find-prev').addEventListener('click', () => runFind('again', true));
    $('.pdf-find-next').addEventListener('click', () => runFind('again', false));
    $('.pdf-find-close').addEventListener('click', closeFind);
    // ⌘ / Ctrl + F：指针在本窗口上或焦点在本窗口里时，改为窗口内搜索。Esc 关“更多”菜单。
    function onDocKey(ev) {
      if (ev.key === 'Escape' && !menu.hidden) { toggleMenu(false); return; }
      if (!(ev.metaKey || ev.ctrlKey) || ev.key.toLowerCase() !== 'f') return;
      const win = host.body.parentElement;
      if (!win.contains(document.activeElement) && !win.matches(':hover')) return;
      ev.preventDefault();
      openFind();
    }
    document.addEventListener('keydown', onDocKey);

    // ---------------------------------------------------------------- “更多”菜单：文件信息、重新读取、打开原 PDF
    const menu = $('.pdf-menu');
    const moreBtn = $('.pdf-more');
    function toggleMenu(open) {
      menu.hidden = !open;
      moreBtn.setAttribute('aria-expanded', String(open));
      if (!open) return;
      const f = current();
      menu.innerHTML = (f ? `<div class="pdf-menu-info">${esc(fileInfo(f))}</div>` : '') +
        '<button type="button" role="menuitem" data-act="refresh">重新读取 PDF</button>' +
        (f ? `<a role="menuitem" href="${esc(rawUrl(f))}" target="_blank" rel="noopener">在新标签页打开原 PDF</a>` : '');
    }
    moreBtn.addEventListener('click', () => toggleMenu(menu.hidden));
    menu.addEventListener('click', (ev) => {
      const item = ev.target.closest('[role=menuitem]');
      if (!item) return;
      toggleMenu(false);
      if (item.dataset.act === 'refresh') refresh();
    });
    const onOutside = (ev) => { if (!menu.hidden && !menu.contains(ev.target) && !moreBtn.contains(ev.target)) toggleMenu(false); };
    document.addEventListener('pointerdown', onOutside, true);

    scroll.addEventListener('scroll', onPdfScroll, { passive: true });
    // 按句定位：⌘ / Ctrl（或 ⌥ / Alt）+ 单击；PDF 里的链接照常。触屏上长按（手指不动 HOLD_MS），长按的系统菜单与选字让给它。
    scroll.addEventListener('click', (ev) => {
      if (!jumpClick(ev) || ev.target.closest('.annotationLayer a')) return;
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
    scroll.addEventListener('pointerup', cancelHold);
    scroll.addEventListener('pointercancel', cancelHold);
    scroll.addEventListener('contextmenu', (ev) => { if (hold || Date.now() - heldAt < 1000) ev.preventDefault(); });
    const resizeObs = new ResizeObserver(() => { if (V && V.pdf && scroll.clientWidth && isNaN(parseFloat(P.zoom))) V.viewer.currentScaleValue = P.zoom; });
    resizeObs.observe(scroll);

    // ---------------------------------------------------------------- 单键（焦点窗口、非输入框）：翻页、缩放、跳页
    const scrollBy = (dy, smooth) => scroll.scrollBy({ top: dy, behavior: smooth ? 'smooth' : 'auto' });
    const pageStep = () => scroll.clientHeight - 40;
    const keys = {
      KeyJ: () => scrollBy(60), KeyK: () => scrollBy(-60), ArrowDown: () => scrollBy(60), ArrowUp: () => scrollBy(-60),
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
      const viewer = new mod.PDFViewer({ container: scroll, viewer: $('.pdfViewer'), eventBus, linkService: link, findController: find, textLayerMode: 1 });
      link.setViewer(viewer);
      eventBus.on('pagesinit', () => { viewer.currentScaleValue = P.zoom; pageInput.value = String(viewer.currentPageNumber); setStatus(''); });
      eventBus.on('pagechanging', ({ pageNumber }) => { pageInput.value = String(pageNumber); P.page = pageNumber; host.save(); });
      eventBus.on('scalechanging', ({ scale, presetValue }) => {
        if (!presetValue) P.zoom = String(scale);
        showZoom(scale, presetValue || presetOf(P.zoom));
        prefs.set('pdfZoom', P.zoom);
        host.save();
      });
      const counts = ({ matchesCount }) => {
        const n = matchesCount || { current: 0, total: 0 };
        $('.pdf-find-n').textContent = findInput.value ? `${n.current || 0}/${n.total || 0}` : '';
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

    // 本论文的 PDF 清单；换了论文（工作区换论文）时语言、文档重选。
    async function refresh() {
      const pid = env.paper();
      if (!pid) { setStatus('先在这个工作区打开一篇论文。'); return; }
      if (pid !== P.pid) { P.pid = pid; P.shown = ''; }
      try {
        P.files = (await env.api(`papers/${encodeURIComponent(pid)}/pdf`)).files;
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
      if (!langs.includes(P.lang)) P.lang = doc && langs.includes(doc.win.view) ? doc.win.view : langs[0] || null;
      const docs = P.files.filter((f) => f.lang === P.lang).map((f) => f.doc);
      if (!docs.includes(P.doc)) P.doc = docs.includes(followedDoc()) ? followedDoc() : docs[0] || null;
      fillFilePicker();
      syncButton();
      const f = current();
      if (!f) {
        setStatus('这个文档还没有构建出的 PDF。');
        P.shown = '';
        if (V && V.pdf) { V.viewer.setDocument(null); V.task.destroy(); V.pdf = null; }
        return;
      }
      const key = `${P.pid}|${f.doc}|${f.lang}|${f.version}`;
      if (key === P.shown) return;
      const sameFile = P.shown.split('|').slice(0, 3).join('|') === key.split('|').slice(0, 3).join('|');
      const restorePage = !P.shown && P.page;   // 窗口恢复时回到记住的页
      P.shown = key;
      await ensureViewer();
      const keep = sameFile && V.pdf ? { top: scroll.scrollTop, left: scroll.scrollLeft } : null;
      if (!V.pdf) setStatus('正在载入…');
      const task = V.lib.getDocument({ url: new URL(rawUrl(f), document.baseURI).href, isEvalSupported: false, enableXfa: false });
      let pdf;
      try {
        pdf = await task.promise;
      } catch (err) {
        setStatus(`读取失败：${err.message || err}`);
        return;
      }
      if (P.shown !== key) { task.destroy(); return; }
      if (V.task) V.task.destroy();
      V.task = task;
      V.pdf = pdf;
      V.viewer.setDocument(pdf);
      V.link.setDocument(pdf, null);
      $('.pdf-npages').textContent = `/${pdf.numPages}`;
      if (keep) V.eventBus.on('pagesinit', () => { scroll.scrollTo(keep.left, keep.top); }, { once: true });
      else if (restorePage) V.eventBus.on('pagesinit', () => { V.viewer.currentPageNumber = Math.min(restorePage, pdf.numPages); }, { once: true });
      renderOutline(pdf);
      P.map = null;
      P.mapKey = '';
      if (findInput.value) setTimeout(() => runFind(''), 300);
      await loadMap();
      if (!keep && !restorePage) setTimeout(() => followDoc(true), 300);
    }

    async function renderOutline(pdf) {
      let outline = null;
      try { outline = await pdf.getOutline(); } catch { outline = null; }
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

    // 文档窗口里“当前”的段：窗口顶部 60 px 处所在的段；该段没有映射时往前找最近一段有映射的。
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
      setTimeout(() => pv.div.querySelectorAll('.pdf-hit').forEach((n) => n.remove()), FLASH_MS);
    }
    // 段落里的一句 → PDF：先换到该文档与语言的 PDF，在该段所在的页里比对句子的首尾文字片段，高亮其间的文字块；比对不上时高亮整段范围。
    async function locateInPdf({ para, doc, lang, text }) {
      if ((P.lang !== lang || P.doc !== doc) && P.files.some((f) => f.lang === lang && f.doc === doc)) {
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

    // PDF 上一点 → 文档窗口：先在这一页上的各段里比对点击处的文字（浮动体、表注的位置 SyncTeX 常记在别的段名下），
    // 比对上就是那一段那一句；比对不上时按 SyncTeX 的分栏带找段，高亮整段。
    // 单语视图里 PDF 这种语言的格子是隐藏的，照样比对（文字在），高亮落在看得见的对应句上。
    function matchSentence(el, lang, snippet) {
      const cell = cellOf(el, lang);
      if (!cell || snippet.length < 2) return null;
      const flat = flatten(cell);
      const n = norm(flat.text);
      const at = n.out.indexOf(snippet);
      if (at < 0) return null;
      const index = n.map[at];
      const s = sentences(flat.text).find((it) => index >= it.start && index < it.end);
      return s ? { flat, s } : null;
    }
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
            const m = row && matchSentence(row, lang, needle);
            const d = m ? dist(pos) : Infinity;
            if (d < best) { best = d; el = row; found = m; }
          }
          if (el || needle.length < len) break;
        }
      }
      if (!el) {
        const hit = paraAt(page, y, x);
        el = hit && rowOf(win, hit.pid);
        if (el) found = matchSentence(el, lang, snippet);
      }
      if (!el) { env.toast('这里在文档窗口里找不到对应的段落'); return; }
      // 先画高亮（覆盖层随正文滚动），再一次滚动，让两种语言的高亮都在窗口中部（双栏上下堆叠时两句可能相隔较远；
      // 放不下时以点中的那一句为准）。远于两屏直接跳过去：平滑滚动要一秒多，到了高亮已经淡出。
      const row = win.reveal(el);
      win.renderMath(row);   // 公式平时进入视口附近才排版，排版会改行宽、换行：先排好再量
      const rects = flashDoc(win.root, row, pairMarks(row, lang, found));
      if (!rects.length) rects.push(row.getBoundingClientRect());
      const box = win.scroller;
      let top = Math.min(...rects.map((r) => r.top));
      let bottom = Math.max(...rects.map((r) => r.bottom));
      if (bottom - top > box.clientHeight - 40) [top, bottom] = [rects[0].top, rects[0].bottom];
      const mid = box.scrollTop + (top + bottom) / 2 - box.getBoundingClientRect().top;
      const target = Math.round(Math.min(box.scrollHeight - box.clientHeight, Math.max(0, mid - box.clientHeight / 2)));
      if (Math.abs(target - box.scrollTop) > 2) {
        drive('doc', target);
        box.scrollTo({ top: target, behavior: Math.abs(target - box.scrollTop) > 2 * box.clientHeight ? 'auto' : 'smooth' });
      }
      if (!found) env.toast('没能精确到句子，已定位到这一段');
    }
    // 显示这篇文档的文档窗口，载入好后调用 fn(win)：焦点文档窗口就是它时直接用（手机上 PDF 盖在上面，先把文档窗口换到前面）；
    // 否则用本工作区里开着它的窗口，没有就在旁边新开（env.showDoc）。换了窗口时等窗口动画结束再定位：动画结束时
    // 尺寸变了的文档窗口会按记住的阅读位置复位一次（resized），早于它的滚动会被冲掉。
    function withDocWindow(doc, fn) {
      const d = followed();
      if (d && d.info().doc === doc && env.mode() !== 'phone') { fn(d.win); return; }
      env.showDoc(P.pid, doc);
      setTimeout(() => env.whenDoc(P.pid, doc, (inst) => fn(inst.win)), SETTLE_MS);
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
    // PDF 上 (cx, cy) 处按句定位到文档窗口（⌘ / Ctrl + 单击、触屏长按）。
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

    // ---------------------------------------------------------------- 跟随焦点文档窗口
    const offs = [
      env.on('doc', (e) => {
        const f = followed();
        if (!f || e.id !== env.focusedDoc().id) return;
        if (e.kind === 'scroll') onDocScroll();
        else loadMap();
      }),
      env.on('focus', () => { if (env.paper() !== P.pid) refresh(); else loadMap(); }),
      env.on('reload', (e) => { if (e.pid === P.pid) refresh(); }),   // 文档重新载入（重建、点了更新提示条）时也换上新版 PDF
    ];
    const ready = refresh();
    return {
      serialize: () => ({ lang: P.lang, doc: P.doc, zoom: P.zoom, page: P.page }),
      // 文档窗口里 ⌘ / Ctrl + 单击一句：{ para, doc, lang, text }
      open: (target) => ready.then(() => locateInPdf(target)),
      keys,
      destroy() {
        offs.forEach((off) => off());
        document.removeEventListener('keydown', onDocKey);
        document.removeEventListener('pointerdown', onOutside, true);
        resizeObs.disconnect();
        if (V && V.task) V.task.destroy();
      },
    };
  }
})();
