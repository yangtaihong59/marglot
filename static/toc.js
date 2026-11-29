// 内置插件 toc（前端）：目录的条目、节号、各节未读/修改/批注计数、筛选后变灰与滚动时高亮当前节；
// 以及目录的版式：桌面左栏（可收起，t 键）、平板横屏单语视图常驻左侧、手机底部抽屉、目录图例。
// 插件关闭时目录栏、目录按钮与相关设置都不存在（标了 data-plugin 的界面隐藏），正文占满版心。
(function () {
  'use strict';
  window.Marglot.plugin('toc', (ctx) => {
    const { $, $$, S, UI, prefs, esc, fmtNum, isChanged, noteVisible, pidOf, rowDomId, headerOffset, isMobile, isTabletWide } = ctx;
    const range = (a, b) => Array.from({ length: Math.max(0, b - a) }, (_, k) => a + k);
    // 已读计数由提供 reading 服务的插件给出；没有时各节不计未读。
    const countable = (row) => { const r = ctx.service('reading'); return !!(r && r.countable(row)); };
    const isRead = (row) => { const r = ctx.service('reading'); return !!(r && r.isRead(row)); };
    UI.toc = prefs.get('tocCollapsed', false) === true;   // 目录收起（桌面左栏、平板常驻栏）
    UI.legend = prefs.get('legendShown', true) !== false;

    // 目录只用当前视图的语言：中文视图与双栏用中文标题（缺中文时才用英文），英文视图用英文标题。
    function tocTitle(entry) {
      if (S.view === 'en') return entry.en || entry.zh;
      return entry.zh || entry.en;
    }
    // 目录条目对应的标题行：中英标题错位（两侧各成一行）合并后，各视图跳到自己语言的那一行。
    const entryIndex = (e) => (e.index < 0 ? -1 : S.view === 'en' ? e.enIndex : S.view === 'zh' ? e.zhIndex : Math.min(e.zhIndex, e.enIndex));
    // 目录节号：节“I.”，小节只显示字母“A.”（缩进已经表明从属关系）。
    function tocNum(e) {
      const n = String(e.number || '');
      if (!n) return '';
      const tail = e.level === 'subsection' || e.level === 'subsubsection' ? n.split('-').pop() : n;
      return /^[A-Z]$/.test(tail) ? `${tail}.` : fmtNum(tail);
    }

    // 中文稿重组后常见：同一节在中英两侧的首段编号不同，解析出两条相邻、同级、同节号、一条只有中文一条只有英文的标题。
    // 目录里把它们并成一条（例如“相关工作 / Related Work”），不再中英各占一行。
    function tocEntries() {
      const rows = S.doc.rows;
      const raw = [];
      const firstHeading = rows.findIndex((r) => r.type === 'heading');
      if (firstHeading !== 0 && rows.length) raw.push({ index: -1, level: 'front', number: '', zh: '标题与摘要', en: 'Front matter' });
      raw.push(...S.doc.toc);
      const out = [];
      for (const e of raw) {
        const prev = out[out.length - 1];
        const pair = prev && !prev.merged && prev.index >= 0 && e.index >= 0 && prev.level === e.level &&
          (prev.number || '') === (e.number || '') &&
          ((prev.zh && !prev.en && e.en && !e.zh) || (prev.en && !prev.zh && e.zh && !e.en));
        if (pair) {
          if (e.zh) { prev.zh = e.zh; prev.zhIndex = e.index; } else { prev.en = e.en; prev.enIndex = e.index; }
          prev.merged = true;
          continue;
        }
        out.push({ ...e, zhIndex: e.index, enIndex: e.index });
      }
      return out;
    }

    const SIDEBAR_SVG = '<svg class="ico-side" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="2.75" y="3.75" width="14.5" height="12.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M7.75 3.75v12.5" stroke="currentColor" stroke-width="1.5"/></svg>' +
      '<svg class="ico-close" viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';

    function renderToc() {
      const rows = S.doc.rows;
      const entries = tocEntries();
      S.tocEntries = entries;
      const items = entries.map((e, k) => {
        const idx = entryIndex(e);
        const target = idx < 0 ? rowDomId(rows[0], 0) : rowDomId(rows[idx], idx);
        return `<a href="#${esc(target)}" class="lvl-${e.level}" data-index="${idx}" data-k="${k}"><span class="tnum">${esc(tocNum(e))}</span>` +
          `<span class="ttl">${esc(tocTitle(e))}</span><span class="tun"></span><span class="cnts"></span></a>`;
      }).join('');
      $('#toc').innerHTML = `<div class="toc-head sheet-grab"><span>目录</span><button id="toc-collapse" class="ib" type="button" title="收起目录（t）" aria-label="收起目录（t）" data-sheet-close>${SIDEBAR_SVG}</button></div><div class="toc">${items}</div>` +
        '<div class="toc-legend">右侧<span class="cnt cnt-unread">蓝色数字</span>是本节未读段数；“改 n”“注 n”是本轮修改的段数和批注条数。' +
        '<button class="link legend-toggle" type="button" title="收起这段说明">收起</button></div>' +
        '<button class="link legend-show" type="button">显示说明</button>';
      renderTocCounts();
      spy();
    }

    function tocScope(entry) {
      if (entry.index < 0) {
        const end = S.doc.rows.findIndex((r) => r.type === 'heading');
        return [0, end < 0 ? S.doc.rows.length : end];
      }
      const first = Math.min(entry.zhIndex, entry.enIndex);
      const last = Math.max(entry.zhIndex, entry.enIndex);
      const scope = S.scopes[last] || [last + 1, last + 1];
      return [first + 1, scope[1]];
    }

    function renderTocCounts() {
      if (!S.tocEntries) return;
      $$('#toc a[data-k]').forEach((a) => {
        const entry = S.tocEntries[+a.dataset.k];
        if (!entry) return;
        const [start, end] = tocScope(entry);
        let changed = 0; let notes = 0; let read = 0; let total = 0;
        const own = entry.index >= 0 ? [entry.zhIndex, entry.enIndex] : [];
        for (const i of new Set([...own, ...range(start, end)])) {
          const row = S.doc.rows[i];
          if (!row) continue;
          if (isChanged(row) && row.type === 'block') changed += 1;
          notes += (S.notesBy.get(pidOf(row)) || []).filter(noteVisible).length;
          if (countable(row)) { total += 1; if (isRead(row)) read += 1; }
        }
        // 右侧只放“本节未读”一个数字（蓝色）；改动与批注数在标题下一行，用次要色，不再三色并列。
        const left = total - read;
        const un = a.querySelector('.tun');
        un.className = 'tun' + (left > 0 ? ' cnt cnt-unread' : '');
        un.textContent = left > 0 ? String(left) : '';
        un.title = left > 0 ? `本节还有 ${left} 段未读` : '';
        a.querySelector('.cnts').innerHTML = (changed ? `<span class="cnt cnt-chg" title="本轮修改 ${changed} 段">改 ${changed}</span>` : '') +
          (notes ? `<span class="cnt cnt-note" title="批注 ${notes} 条">注 ${notes}</span>` : '');
        const other = S.view === 'en' ? entry.zh : entry.en;
        a.title = `${tocTitle(entry)}${other && other !== tocTitle(entry) ? ` / ${other}` : ''}：${total} 段，已读 ${read}，未读 ${left}`;
      });
    }

    function markFiltered(visible, active) {
      $$('#toc a[data-k]').forEach((a) => {
        const entry = S.tocEntries[+a.dataset.k];
        if (!entry) return;
        const [start, end] = tocScope(entry);
        let any = false;
        for (let j = start; j < end && !any; j += 1) if (visible[j]) any = true;
        const heads = entry.index >= 0 ? [entry.zhIndex, entry.enIndex] : [];
        a.classList.toggle('filtered-out', active && !any && !heads.some((h) => visible[h]));
      });
    }

    // 目录高亮当前节。
    let spyQueued = false;
    function spy() {
      if (spyQueued) return;
      spyQueued = true;
      requestAnimationFrame(() => {
        spyQueued = false;
        if (!S.tocEntries) return;
        const limit = headerOffset() + 40;
        let current = 0;
        S.tocEntries.forEach((e, k) => {
          const i = entryIndex(e);
          const el = i < 0 ? S.rowEls[0] : S.rowEls[i];
          // 当前视图下收起不显示的行（offsetParent 为空）不参与判断。
          if (el && !el.hidden && el.offsetParent !== null && el.getBoundingClientRect().top <= limit) current = k;
        });
        $$('#toc a[data-k]').forEach((a) => a.classList.toggle('active', +a.dataset.k === current));
      });
    }

    // ---- 版式
    function setUi(key, value, pref) { UI[key] = value; prefs.set(pref, value); ctx.applyUi(); }
    // 平板横屏、单语视图：目录常驻左侧（可收起，沿用桌面的“目录收起”偏好）；双栏或竖屏时目录是底部抽屉。
    function syncTocPin() {
      const pin = isTabletWide() && S.view !== 'dual' && !UI.toc;
      const body = document.body;
      if (pin && body.classList.contains('toc-open')) { body.classList.remove('toc-open'); ctx.syncSheetState(); }
      body.classList.toggle('toc-pinned', pin);
      const handle = document.getElementById('toc-handle');
      if (handle) {
        const label = isTabletWide() && S.view !== 'dual' ? (pin ? '收起目录（t）' : '展开目录（t）') : '目录（t）';
        handle.title = label;
        handle.setAttribute('aria-label', label);
        handle.setAttribute('aria-expanded', String(pin));
      }
    }
    function toggleToc() {
      if (isTabletWide() && S.view !== 'dual') { setUi('toc', !UI.toc, 'tocCollapsed'); return; }
      if (isMobile()) {
        setTocSheet(!document.body.classList.contains('toc-open'));
        return;
      }
      setUi('toc', !UI.toc, 'tocCollapsed');
    }
    // 手机：目录是底部抽屉。打开时把当前节滚到抽屉中部。
    function setTocSheet(open) {
      const body = document.body;
      if (open) { ctx.closeSettings(); ctx.selectPara(null); }
      body.classList.toggle('toc-open', open);
      ctx.syncSheetState();
      if (open) {
        const active = $('#toc a.active');
        const toc = $('#toc');
        toc.style.transform = '';
        if (active) toc.scrollTop = Math.max(0, active.offsetTop - toc.clientHeight / 2 + active.offsetHeight / 2);
      }
    }
    function onTocButton(hide) {  // 设置里的“目录：显示 / 收起”
      if (isTabletWide() && S.view !== 'dual') {
        if (hide !== UI.toc) toggleToc();
      } else if (isMobile()) {
        document.body.classList.toggle('toc-open', !hide);
        if (!hide) ctx.closeSettings();
      } else if (hide !== UI.toc) {
        toggleToc();
      }
    }

    return {
      api: { render: renderToc, counts: renderTocCounts, spy, markFiltered },
      hotkeys: { t: toggleToc },
      keyHelp: [{ order: 30, keys: '<kbd>t</kbd>', text: '收起 / 展开目录' }],
      applyUi() {
        const body = document.body;
        body.classList.toggle('toc-collapsed', UI.toc);
        body.classList.toggle('legend-hidden', !UI.legend);
        ctx.pressed('toc', UI.toc ? 'hide' : 'show');
        $('#s-legend').checked = UI.legend;
        syncTocPin();
      },
      viewChanged({ save }) {
        if (S.doc) { if (save) renderToc(); renderTocCounts(); }
        syncTocPin();
      },
      rendered: renderToc,
      rowsReordered(newIndex, doc) {  // 换了行顺序（如图表按源码顺序）：目录条目跟着它的标题行走
        (doc.toc || []).forEach((t) => { const r = doc.rows[t.index]; if (r && newIndex.has(r)) t.index = newIndex.get(r); });
      },
      countsChanged: renderTocCounts,
      filtered: markFiltered,
      scrolled: spy,
      sheetsClose: () => setTocSheet(false),
      sheetOpen: () => document.body.classList.contains('toc-open'),
      mount() {
        ctx.attachSheetDrag($('#toc'), '.toc-head');
        $('#toc-handle').addEventListener('click', toggleToc);
        $('#toc-scrim').addEventListener('click', () => setTocSheet(false));
        $('#s-legend').addEventListener('change', (ev) => setUi('legend', ev.target.checked, 'legendShown'));
        document.addEventListener('click', (ev) => {
          const b = ev.target instanceof Element ? ev.target.closest('button[data-toc]') : null;
          if (b) onTocButton(b.dataset.toc === 'hide');
        });
        $('#toc').addEventListener('click', (ev) => {
          if (!(ev.target instanceof Element) || !ev.target.closest('#toc-collapse')) return;
          if (isMobile() && !document.body.classList.contains('toc-pinned')) setTocSheet(false); else toggleToc();
        });
        $('#toc').addEventListener('click', (ev) => {
          if (!(ev.target instanceof Element)) return;
          if (ev.target.closest('.legend-toggle, .legend-show')) { setUi('legend', !UI.legend, 'legendShown'); return; }
          const a = ev.target.closest('a[href^="#"]');
          if (!a) return;
          ev.preventDefault();
          if (isMobile()) setTocSheet(false);
          history.replaceState(null, '', a.getAttribute('href'));
          ctx.quietScroll();
          ctx.scrollToHash(a.getAttribute('href'));
        });
      },
    };
  });
})();
