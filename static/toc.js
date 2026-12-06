// 内置插件 toc（前端）：目录的条目、节号、各节未读/修改/批注计数、筛选后变灰与滚动时高亮当前节；
// 以及目录的版式：桌面左栏（可收起，t 键）、平板横屏单语视图常驻左侧、手机底部抽屉、目录图例。
// 插件关闭时目录栏、目录按钮与相关设置都不存在（标了 data-plugin 的界面隐藏），正文占满版心。
(function () {
  'use strict';
  window.Marglot.plugin('toc', (ctx) => {
    const { $, $$, S, UI, prefs, esc, fmtNum, isChanged, noteVisible, pidOf, rowDomId, headerOffset, isMobile, isTabletWide } = ctx;
    // 已读计数由提供 reading 服务的插件给出；没有时各节不计未读。
    const countable = (row) => { const r = ctx.service('reading'); return !!(r && r.countable(row)); };
    const isRead = (row) => { const r = ctx.service('reading'); return !!(r && r.isRead(row)); };
    UI.toc = prefs.get('tocCollapsed', false) === true;   // 目录收起（桌面左栏、平板常驻栏）
    UI.legend = prefs.get('legendShown', true) !== false;

    // 目录按一种语言的标题序列来建（服务端 toc_langs：各语言源码顺序的节级标题、两侧配对与结构差异），不再按行交错。
    // 语言默认跟随视图：中文视图与双栏用中文（主稿），英文视图用英文；目录头部的“中 / 英”可临时切换，换视图时恢复跟随。
    // 双栏时，能可靠配对（同一标签或同一段落编号）的另一语言标题作为小号副标题显示在下面。
    const OTHER = { zh: 'en', en: 'zh' };
    const LANG_NAME = { zh: '中文', en: '英文' };
    let pick = null;        // 目录头部手动选的语言；null 为跟随视图
    let shown = null;       // 上次渲染的口径（语言 + 是否双栏），换视图时口径没变就只刷新计数
    const outlines = () => S.doc.toc_langs || {};
    const hasEntries = (lang) => !!((outlines()[lang] || {}).entries || []).length;
    function tocLang() {
      const want = pick || (S.view === 'en' ? 'en' : 'zh');
      return hasEntries(want) || !hasEntries(OTHER[want]) ? want : OTHER[want];  // 单语文档：只有一种语言有标题
    }
    // 目录节号：节“I.”，小节只显示字母“A.”（缩进已经表明从属关系）。
    function tocNum(e) {
      const n = String(e.number || '');
      if (!n) return '';
      const tail = e.level === 'subsection' || e.level === 'subsubsection' ? n.split('-').pop() : n;
      return /^[A-Z]$/.test(tail) ? `${tail}.` : fmtNum(tail);
    }
    // 标题文字：$..$ 交给公式排版插件（与正文同一套宏表，按语言取）。
    function titleHtml(text) {
      return String(text || '').split(/(\$[^$]+\$)/).map((part) => (/^\$[^$]+\$$/.test(part)
        ? `<span class="math" data-tex="${esc(part.slice(1, -1))}">${esc(part)}</span>` : esc(part))).join('');
    }
    const plain = (text) => String(text || '').replace(/\$([^$]+)\$/g, '$1');

    function tocEntries() {
      const lang = tocLang();
      const data = outlines()[lang] || { entries: [], order: [] };
      const other = outlines()[OTHER[lang]] || { entries: [] };
      const keyIndex = new Map(S.doc.rows.map((r, i) => [r.key, i]));
      const toRows = (start, end) => data.order.slice(start, end).map((k) => keyIndex.get(k)).filter((i) => i !== undefined);
      const out = [];
      const firstHead = data.entries.length ? data.entries[0].start : data.order.length;
      if (firstHead > 0 && S.doc.rows.length) {
        out.push({ index: -1, level: 'front', number: '', title: lang === 'en' ? 'Front matter' : '标题与摘要', rows: toRows(0, firstHead) });
      }
      for (const e of data.entries) {
        const partner = e.pair === null || e.pair === undefined ? null : other.entries[e.pair];
        const index = keyIndex.has(e.key) ? keyIndex.get(e.key) : -1;
        out.push({ ...e, index, rows: toRows(e.start, e.end), partner });
      }
      return { lang, entries: out };
    }

    // 结构差异的提示：只在顶级节上，悬停列出差异。
    function structNote(e, lang) {
      const st = e.struct;
      if (!st) return '';
      const who = LANG_NAME[OTHER[lang]];
      const lines = [`${who}结构不同`];
      if (st.unpaired) lines.push(`${who}稿没有能对应上的节（标签与段落编号都对不上）`);
      if (st.extra.length) lines.push(`${who}稿缺少：`, ...st.extra.map((t) => `  · ${plain(t)}`));
      if (st.missing.length) lines.push(`${who}稿多出：`, ...st.missing.map((t) => `  · ${plain(t)}`));
      return lines.join('\n');
    }

    const SIDEBAR_SVG = '<svg class="ico-side" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="2.75" y="3.75" width="14.5" height="12.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M7.75 3.75v12.5" stroke="currentColor" stroke-width="1.5"/></svg>' +
      '<svg class="ico-close" viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';

    function renderToc() {
      const rows = S.doc.rows;
      const { lang, entries } = tocEntries();
      const dual = S.view === 'dual';
      shown = `${lang}|${dual}`;
      S.tocEntries = entries;
      S.tocLang = lang;
      const other = OTHER[lang];
      const items = entries.map((e, k) => {
        const idx = e.index;
        const target = idx < 0 ? rowDomId(rows[0], 0) : rowDomId(rows[idx], idx);
        const sub = dual && e.partner ? `<span class="tsub" data-lang="${other}">${titleHtml(e.partner.title)}</span>` : '';
        return `<a href="#${esc(target)}" class="lvl-${e.level}" data-index="${idx}" data-k="${k}"><span class="tnum">${esc(tocNum(e))}</span>` +
          `<span class="ttl" data-lang="${lang}">${titleHtml(e.title)}</span><span class="tun"></span>${sub}<span class="cnts"></span></a>`;
      }).join('');
      const langs = hasEntries('zh') && hasEntries('en')
        ? `<span class="seg toc-lang" role="group" aria-label="目录语言">${['zh', 'en'].map((l) =>
          `<button type="button" data-toc-lang="${l}" aria-pressed="${l === lang}" title="目录用${LANG_NAME[l]}标题${pick ? '' : '（跟随视图）'}">${l === 'zh' ? '中' : '英'}</button>`).join('')}</span>`
        : '';
      $('#toc').innerHTML = `<div class="toc-head sheet-grab"><span>目录</span>${langs}<button id="toc-collapse" class="ib" type="button" title="收起目录（t）" aria-label="收起目录（t）" data-sheet-close>${SIDEBAR_SVG}</button></div><div class="toc">${items}</div>` +
        '<div class="toc-legend">右侧<span class="cnt cnt-unread">蓝色数字</span>是本节未读段数；“改 n”“注 n”是本轮修改的段数和批注条数。' +
        '<button class="link legend-toggle" type="button" title="收起这段说明">收起</button></div>' +
        '<button class="link legend-show" type="button">显示说明</button>';
      ctx.renderMath($('#toc'));
      renderTocCounts();
      spy();
    }

    function renderTocCounts() {
      if (!S.tocEntries) return;
      $$('#toc a[data-k]').forEach((a) => {
        const entry = S.tocEntries[+a.dataset.k];
        if (!entry) return;
        let changed = 0; let notes = 0; let read = 0; let total = 0;
        for (const i of new Set(entry.rows)) {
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
        const note = structNote(entry, S.tocLang);
        a.querySelector('.cnts').innerHTML = (changed ? `<span class="cnt cnt-chg" title="本轮修改 ${changed} 段">改 ${changed}</span>` : '') +
          (notes ? `<span class="cnt cnt-note" title="批注 ${notes} 条">注 ${notes}</span>` : '') +
          (note ? `<span class="cnt tstruct" title="${esc(note)}">${esc(note.split('\n')[0])}</span>` : '');
        const title = plain(entry.title);
        const other = entry.partner ? plain(entry.partner.title) : '';
        a.title = `${title}${other && other !== title ? ` / ${other}` : ''}：${total} 段，已读 ${read}，未读 ${left}`;
      });
    }

    function markFiltered(visible, active) {
      $$('#toc a[data-k]').forEach((a) => {
        const entry = S.tocEntries[+a.dataset.k];
        if (!entry) return;
        a.classList.toggle('filtered-out', active && !entry.rows.some((j) => visible[j]));
      });
    }

    // 标题行在当前视图下看得见时跳到它；看不见（例如目录选了英文、视图是中文，而该标题只在英文稿里）时跳到本节第一行看得见的内容。
    const visibleEl = (el) => !!(el && !el.hidden && el.offsetParent !== null);
    function jumpHash(entry, href) {
      if (!entry || entry.index < 0 || visibleEl(S.rowEls[entry.index])) return href;
      const alt = entry.rows.find((i) => visibleEl(S.rowEls[i]));
      return alt === undefined ? href : `#${rowDomId(S.doc.rows[alt], alt)}`;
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
        // 当前节：已经滚过视口顶部的标题里离顶部最近的一条（英文标题序列在行顺序里不一定单调）。
        let current = 0; let best = -Infinity;
        S.tocEntries.forEach((e, k) => {
          const el = e.index < 0 ? S.rowEls[0] : S.rowEls[e.index];
          // 当前视图下收起不显示的行（offsetParent 为空）不参与判断。
          if (!visibleEl(el)) return;
          const top = el.getBoundingClientRect().top;
          if (top <= limit && top > best) { best = top; current = k; }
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
      viewChanged() {
        pick = null;  // 换视图后目录语言重新跟随视图
        if (S.doc && S.doc.toc_langs) {
          if (shown !== `${tocLang()}|${S.view === 'dual'}`) renderToc(); else renderTocCounts();
        }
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
          const lb = ev.target.closest('button[data-toc-lang]');
          if (lb) {
            const want = lb.dataset.tocLang;
            pick = want === (S.view === 'en' ? 'en' : 'zh') ? null : want;
            renderToc();
            return;
          }
          const a = ev.target.closest('a[href^="#"]');
          if (!a) return;
          ev.preventDefault();
          if (isMobile()) setTocSheet(false);
          const href = jumpHash(S.tocEntries && S.tocEntries[+a.dataset.k], a.getAttribute('href'));
          history.replaceState(null, '', href);
          ctx.quietScroll();
          ctx.scrollToHash(href);
        });
      },
    };
  });
})();
