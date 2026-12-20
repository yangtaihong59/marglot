// 文档扩展 word-count：统计当前文档（中 / 英 / 双语）正文词数/字数与字符数，以及当前选区统计。
// 桌面端显示在阅读窗口底栏（.doc-foot）；平板/手机端经 doc.info().counts 交给底部栏（#doc-stat）紧邻阅读进度显示。
// 设置项 wordCount（默认开）关闭后隐藏底栏且不做任何计算；计数纯函数见 static/wordcount.js。
'use strict';
(function () {
  const W = window.WordCount;
  const EXCLUDE_SEL = '.math, .katex, .katex-mathml, .katex-html, .row-head, .notes, .fold-bar, ' +
    '.diff, .diff-legend, .badges, .row-actions, .anchor, .missing, .cut, .preamble, ' +
    '.unk-mark, .unk-name, .fn-mark, .hnum, button, script, style, svg';
  const BLOCK_SEL = 'p, li, td, th, div, h1, h2, h3, h4, h5, h6, figcaption, blockquote, .row';

  window.Tiling.docExt('word-count', { attach: (win) => wordCountPart(win) });

  // 提取选区落在正文可视文字里的纯文本与语言（排除公式、批注、段头按钮及当前视图隐藏的另一侧语言）。
  function extractSelection(range, root, view) {
    const vlangs = Array.isArray(view) ? view : null;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const chunks = [];
    const langs = new Set();
    let prevBlock = null;
    let node;
    while ((node = walker.nextNode())) {
      if (!node.data || !range.intersectsNode(node)) continue;
      const el = node.parentElement;
      if (!el || el.offsetParent === null || el.closest(EXCLUDE_SEL)) continue;
      const row = el.closest('.doc-root > .row');
      if (!row || row.classList.contains('deleted')) continue;
      const holder = el.closest('.cell > .content, .heading-cells > [data-lang]');
      if (!holder) continue;
      const langEl = el.closest('[data-lang]');
      const lang = langEl ? langEl.dataset.lang : '';
      if (lang && vlangs && !vlangs.includes(lang)) continue;
      const start = node === range.startContainer ? range.startOffset : 0;
      const end = node === range.endContainer ? range.endOffset : node.data.length;
      if (end <= start) continue;
      const piece = node.data.slice(start, end);
      const block = el.closest(BLOCK_SEL);
      if (prevBlock && prevBlock !== block) chunks.push(' ');
      prevBlock = block;
      chunks.push(piece);
      if (lang) langs.add(lang);
    }
    const lang = langs.size === 1 ? [...langs][0] : null;
    const stat = W.countText(chunks.join(''), lang);
    if (!stat.words && !stat.chars) return null;
    return { ...stat, lang };
  }

  function wordCountPart(win) {
    const { env, root, scroller } = win;
    const isEnabled = () => env.prefs.get('wordCount', true) !== false;
    const foot = document.createElement('div');
    foot.className = 'doc-foot';
    foot.setAttribute('role', 'status');
    foot.setAttribute('aria-live', 'polite');
    foot.hidden = true;
    foot.innerHTML = '<span class="wc-doc"><span class="wc-full"></span><span class="wc-mid"></span><span class="wc-short"></span></span>' +
      '<span class="wc-sel" hidden><span class="wc-sep" aria-hidden="true">·</span><span class="wc-sel-full"></span><span class="wc-sel-short"></span></span>';
    scroller.insertAdjacentElement('afterend', foot);

    let docFmt = null;
    let selFmt = null;
    let selTimer = 0;

    function paint() {
      const show = isEnabled() && !!docFmt;
      foot.hidden = !show;
      if (show) {
        foot.querySelector('.wc-full').textContent = docFmt.full;
        foot.querySelector('.wc-mid').textContent = docFmt.mid;
        foot.querySelector('.wc-short').textContent = docFmt.short;
        const selEl = foot.querySelector('.wc-sel');
        selEl.hidden = !selFmt;
        foot.classList.toggle('has-sel', !!selFmt);
        if (selFmt) {
          foot.querySelector('.wc-sel-full').textContent = selFmt.full;
          foot.querySelector('.wc-sel-short').textContent = selFmt.short;
        }
        foot.title = selFmt ? `${docFmt.title}；${selFmt.full}` : docFmt.title;
      } else {
        foot.classList.remove('has-sel');
        foot.title = '';
      }
      env.emit('counts', win.id);
    }

    function recompute() {
      if (!isEnabled() || !win.data) {
        docFmt = null;
        selFmt = null;
        paint();
        return;
      }
      const dl = win.data.langs || ['zh', 'en'];
      const pf = win.data.profiles || {};
      const units = {}; const shorts = {}; const names = {};
      for (const l of dl) {
        const p = pf[l] || {};
        if (p.count === 'chars') units[l] = '字'; else if (p.count === 'words') units[l] = '词';
        if (p.short) shorts[l] = p.short;
        if (p.label) names[l] = p.label;
      }
      docFmt = W.formatDoc(W.countRows(win.data.rows, win.viewState || win.view, dl), { units, shorts, names });
      selFmt = readSelection();
      paint();
    }

    function readSelection() {
      if (!isEnabled() || !win.data) return null;
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
      const range = sel.getRangeAt(0);
      if (!root.contains(range.commonAncestorContainer) && !range.intersectsNode(root)) return null;
      return W.formatSel(extractSelection(range, root, win.viewState ? win.viewState.langs : null));
    }

    function syncSelection() {
      if (!isEnabled() || !win.data) return;
      const next = readSelection();
      const same = (!next && !selFmt) || (next && selFmt && next.full === selFmt.full);
      if (same) return;
      selFmt = next;
      paint();
    }

    function onSelectionChange() {
      if (!isEnabled() || !win.data) return;
      clearTimeout(selTimer);
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) { syncSelection(); return; }
      selTimer = setTimeout(syncSelection, 50);
    }

    document.addEventListener('selectionchange', onSelectionChange);
    const offPref = env.on('docCounts', () => recompute());

    return {
      provides: {
        counts: {
          summary: () => (isEnabled() && docFmt ? { doc: docFmt, sel: selFmt } : null),
        },
      },
      rendered: recompute,
      viewChanged: recompute,
      destroy() {
        clearTimeout(selTimer);
        document.removeEventListener('selectionchange', onSelectionChange);
        offPref();
        foot.remove();
        docFmt = null;
        selFmt = null;
        env.emit('counts', win.id);
      },
    };
  }
})();
