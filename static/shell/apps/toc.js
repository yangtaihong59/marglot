// 应用“目录”（插件 toc）：跟随当前工作区的焦点阅读窗口（DESIGN.md §5.3），
// 列出该文档的节级标题、各节未读段数与“改 n / 注 n”计数、结构差异提示，滚动时高亮当前节，筛选后没有可见段的节变灰；
// 点条目在那个阅读窗口里跳转。工作区里没有阅读窗口时显示本论文正文的目录，点条目在旁边新开阅读窗口并跳到该节。
//
// 目录按一种语言的标题序列建（服务端 toc_langs）：语言默认跟随阅读窗口的视图（英文视图用英文，其余用中文），
// 头部“中 / 英”可临时切换，阅读窗口换视图后恢复跟随；双栏时能配对的另一语言标题作为小号副标题。
'use strict';
(function () {
  const labelOf = (data, l) => R().labelOf(data, l);
  const R = () => window.DocRender;
  const fmtNum = (n) => (/^([IVXLC]+|\d+)$/.test(String(n)) ? `${n}.` : String(n));
  const plain = (text) => String(text || '').replace(/\$([^$]+)\$/g, '$1');

  // 目录节号：节“I.”，小节只显示字母“A.”（缩进已经表明从属关系）。
  function tocNum(e) {
    const n = String(e.number || '');
    if (!n) return '';
    const tail = e.level === 'subsection' || e.level === 'subsubsection' ? n.split('-').pop() : n;
    return /^[A-Z]$/.test(tail) ? `${tail}.` : fmtNum(tail);
  }

  // 结构差异的提示：只在顶级节上（服务端给出 struct），悬停列出差异。
  function structNote(e, lang, data) {
    const st = e.struct;
    if (!st) return '';
    const who = labelOf(data, st.other || (data.langs || []).find((l) => l !== lang) || lang);
    const lines = [`${who}结构不同`];
    if (st.unpaired) lines.push(`${who}稿没有能对应上的节（标签与段落编号都对不上）`);
    if (st.extra.length) lines.push(`${who}稿缺少：`, ...st.extra.map((t) => `  · ${plain(t)}`));
    if (st.missing.length) lines.push(`${who}稿多出：`, ...st.missing.map((t) => `  · ${plain(t)}`));
    return lines.join('\n');
  }

  // 目录条目：按语言的标题序列，每条带它管到的行（行下标，按阅读窗口当前的行顺序）。
  function entriesOf(data, lang, otherLang) {
    const outline = (data.toc_langs || {})[lang] || { entries: [], order: [] };
    const other = (data.toc_langs || {})[otherLang] || { entries: [] };
    const keyIndex = new Map(data.rows.map((r, i) => [r.key, i]));
    const toRows = (start, end) => outline.order.slice(start, end).map((k) => keyIndex.get(k)).filter((i) => i !== undefined);
    const out = [];
    const firstHead = outline.entries.length ? outline.entries[0].start : outline.order.length;
    if (firstHead > 0 && data.rows.length) {
      out.push({ index: -1, level: 'front', number: '', title: R().profOf(data, lang).sentence === 'cjk' || lang === 'zh' ? '标题与摘要' : 'Front matter', rows: toRows(0, firstHead) });
    }
    for (const e of outline.entries) {
      const partner = e.pair === null || e.pair === undefined ? null : other.entries[e.pair];
      out.push({ ...e, index: keyIndex.has(e.key) ? keyIndex.get(e.key) : -1, rows: toRows(e.start, e.end), partner });
    }
    return out;
  }

  window.Tiling.app('toc', {
    label: '目录',
    plugin: 'toc',
    launchItems: () => [{ hint: '跟随焦点阅读窗口', state: {}, single: true }],
    startLeft: 0.28,   // 新论文工作区默认开在正文左侧，占 28% 宽（DESIGN.md §6）
    create: (host) => tocWindow(host),
  });

  function tocWindow(host) {
    const { env } = host;
    const esc = env.esc;
    let src = null;       // 跟随的文档：{ id, win, pid, doc, data, view }（id、win 为空时是本论文正文、没有窗口）
    let entries = [];
    let lang = 'zh';
    let pick = null;      // 头部手动选的语言；null 为跟随视图
    let shape = '';       // 上次渲染的口径（文档 + 语言 + 是否双栏）与载入结果：都没变时只刷新计数
    let shownData = null;
    host.body.innerHTML = '<div class="toc-app">' +
      '<nav class="toc" aria-label="目录"></nav>' +
      '<div class="toc-legend">右侧<span class="cnt cnt-unread">蓝色数字</span>是本节未读段数；“改 n”“注 n”是本轮修改的段数和批注条数。' +
      '<button class="link legend-toggle" type="button" title="收起这段说明">收起</button></div>' +
      '<button class="link legend-show" type="button">显示说明</button></div>';
    const nav = host.body.querySelector('.toc');
    document.body.classList.toggle('legend-hidden', env.prefs.get('legendShown', true) === false);

    // ---------------------------------------------------------------- 跟随哪个文档
    async function follow() {
      const f = env.focusedDoc();
      const info = f && f.inst && f.inst.info();
      if (info && info.data) {
        src = { id: f.id, win: f.inst.win, pid: info.pid, doc: info.doc, data: info.data, view: f.inst.win.view, vs: f.inst.win.viewState };
      } else if (env.paper()) {
        const pid = env.paper();
        src = { id: null, win: null, pid, doc: 'main', data: await env.loadDocument(pid, 'main'), view: env.prefs.get('view', 'dual') };
        src.vs = window.ViewState.normalize(src.view, src.data.langs);
      } else {
        src = null;
      }
      render();
    }

    const hasEntries = (l) => !!(((src.data.toc_langs || {})[l] || {}).entries || []).length;
    const viewOf = () => (src.win && src.win.viewState) || src.vs || window.ViewState.normalize(src.view, src.data.langs) || { mode: 'single', langs: [(src.data.langs || ['zh'])[0]] };
    const followLang = () => viewOf().langs[0];
    function tocLang() {
      const want = pick || followLang();
      if (hasEntries(want)) return want;
      return (src.data.langs || []).find(hasEntries) || want;  // 该语言没有标题：退到有标题的语言
    }

    // ---------------------------------------------------------------- 渲染
    function render() {
      host.setObject(src?.data.document?.name || '');
      host.setSub(src && src.pid !== env.paper() ? env.paperName(src.pid) : '');
      if (!src) { host.tools.replaceChildren(); nav.innerHTML = '<p class="muted toc-empty">先在这个工作区打开一篇论文。</p>'; shape = ''; return; }
      lang = tocLang();
      const vs = viewOf();
      const dual = vs.mode === 'pair';
      const partnerLang = dual ? vs.langs.find((l) => l !== lang) || null : null;
      const next = `${src.id}|${src.pid}|${src.doc}|${lang}|${dual}|${partnerLang}`;
      if (next === shape && src.data === shownData) { counts(); return; }
      shape = next;
      shownData = src.data;
      entries = entriesOf(src.data, lang, partnerLang);
      const rows = src.data.rows;
      nav.classList.toggle('has-chapters', entries.some((e) => e.level === 'chapter'));  // 书籍类：节以下各缩进一级
      nav.innerHTML = entries.map((e, k) => {
        const target = e.index < 0 ? R().rowDomId(rows[0], 0) : R().rowDomId(rows[e.index], e.index);
        const sub = dual && partnerLang && e.partner ? `<span class="tsub" data-lang="${partnerLang}">${titleHtml(e.partner.title)}</span>` : '';
        return `<a href="#${esc(target)}" class="lvl-${e.level}" data-index="${e.index}" data-k="${k}"><span class="tnum">${esc(tocNum(e))}</span>` +
          `<span class="ttl" data-lang="${lang}">${titleHtml(e.title)}</span><span class="tun"></span>${sub}<span class="cnts"></span></a>`;
      }).join('');
      const tocLangs = (src.data.langs || []).filter(hasEntries);
      host.tools.innerHTML = tocLangs.length > 1
        ? `<span class="seg toc-lang" role="group" aria-label="目录语言">${tocLangs.map((l) =>
          `<button type="button" data-toc-lang="${l}" aria-pressed="${l === lang}" title="目录用${labelOf(src.data, l)}标题${pick ? '' : '（跟随视图）'}">${R().profOf(src.data, l).short || l}</button>`).join('')}</span>`
        : '';
      renderMath();
      counts();
      markFiltered();
      spy();
    }

    // 标题文字：$..$ 交给公式扩展排版（与正文同一套宏表，按语言取）。
    function titleHtml(text) {
      return String(text || '').split(/(\$[^$]+\$)/).map((part) => (/^\$[^$]+\$$/.test(part)
        ? `<span class="math" data-tex="${esc(part.slice(1, -1))}">${esc(part)}</span>` : esc(part))).join('');
    }
    function renderMath() {
      const eng = (env.exts.find((x) => x.math) || {}).math;
      if (!eng) return;
      if (!eng.ready()) { setTimeout(renderMath, 150); return; }
      nav.querySelectorAll('.math').forEach((m) => {
        eng.render(m, m.dataset.tex, { display: false, lang: m.closest('[data-lang]').dataset.lang, view: { data: src.data } });
      });
    }

    // 各节计数：未读段数（右侧蓝色数字），本轮修改段数与批注条数（标题下一行）。批注按阅读窗口的批注显示筛选计。
    function counts() {
      const reading = src.win && src.win.part('reading');
      const notes = src.win && src.win.part('notes');
      const store = env.review(src.pid);
      const byPara = new Map();
      for (const n of window.Review.orderedRoots(store.notesOf(src.doc), src.data.rows)) {
        if (!n.anchor || (notes && !notes.visible(n))) continue;
        byPara.set(n.anchor, (byPara.get(n.anchor) || 0) + 1);
      }
      nav.querySelectorAll('a[data-k]').forEach((a) => {
        const e = entries[+a.dataset.k];
        let changed = 0; let noteCount = 0; let read = 0; let total = 0;
        for (const i of new Set(e.rows)) {
          const row = src.data.rows[i];
          if (R().isChanged(row) && row.type === 'block') changed += 1;
          noteCount += byPara.get(R().pidOf(row)) || 0;
          if (reading && reading.countable(row)) { total += 1; if (reading.isRead(row)) read += 1; }
        }
        const left = total - read;
        const un = a.querySelector('.tun');
        un.className = 'tun' + (left > 0 ? ' cnt cnt-unread' : '');
        un.textContent = left > 0 ? (env.mode() === 'tablet' ? `未读 ${left}` : String(left)) : '';
        un.title = left > 0 ? `本节还有 ${left} 段未读` : '';
        const note = structNote(e, lang, src.data);
        a.querySelector('.cnts').innerHTML = (changed ? `<span class="cnt cnt-chg" title="本轮修改 ${changed} 段">改 ${changed}</span>` : '') +
          (noteCount ? `<span class="cnt cnt-note" title="批注 ${noteCount} 条">注 ${noteCount}</span>` : '') +
          (note ? `<span class="cnt tstruct" title="${esc(note)}">${esc(note.split('\n')[0])}</span>` : '');
        const title = plain(e.title);
        const other = e.partner ? plain(e.partner.title) : '';
        a.title = `${title}${other && other !== title ? ` / ${other}` : ''}：${total} 段，已读 ${read}，未读 ${left}`;
      });
    }

    // 筛选后：本节没有一段看得见的条目变灰。
    function markFiltered() {
      if (!src.win) return;
      const els = src.win.rowEls();
      const active = els.some((el) => el.hidden);
      nav.querySelectorAll('a[data-k]').forEach((a) => {
        const e = entries[+a.dataset.k];
        a.classList.toggle('filtered-out', active && !e.rows.some((i) => els[i] && !els[i].hidden));
      });
    }

    // 当前节：已经滚过阅读窗口顶部的标题里离顶部最近的一条（英文标题序列在行顺序里不一定单调）。
    const visibleEl = (el) => !!(el && !el.hidden && el.offsetParent !== null);
    function spy() {
      if (!src.win) return;
      const els = src.win.rowEls();
      const limit = src.win.scroller.getBoundingClientRect().top + 40;
      let current = 0; let best = -Infinity;
      entries.forEach((e, k) => {
        const el = els[e.index < 0 ? 0 : e.index];
        if (!visibleEl(el)) return;
        const top = el.getBoundingClientRect().top;
        if (top <= limit && top > best) { best = top; current = k; }
      });
      nav.querySelectorAll('a[data-k]').forEach((a) => a.classList.toggle('active', +a.dataset.k === current));
    }

    // ---------------------------------------------------------------- 点击：跳转、目录语言、图例
    // 标题行在阅读窗口当前视图下看得见时跳到它；看不见（如目录选了英文、视图是中文，而该标题只在英文稿里）时跳到本节第一行看得见的内容。
    function jump(e, href) {
      if (!src.win || !env.isVisible(src.id)) { env.showDoc(src.pid, src.doc, href.slice(1)); return; }
      const els = src.win.rowEls();
      let el = els[e.index < 0 ? 0 : e.index];
      if (!visibleEl(el)) el = e.rows.map((i) => els[i]).find(visibleEl) || src.win.reveal(el);
      src.win.scrollTo(el);
      src.win.flash(el);
      spy();
    }
    host.tools.addEventListener('click', (ev) => {
      const lb = ev.target.closest('button[data-toc-lang]');
      if (!lb) return;
      pick = lb.dataset.tocLang === followLang() ? null : lb.dataset.tocLang;
      render();
    });
    host.body.addEventListener('click', (ev) => {
      const t = ev.target;
      if (t.closest('.legend-toggle, .legend-show')) {
        const shown = document.body.classList.contains('legend-hidden');
        document.body.classList.toggle('legend-hidden', !shown);
        env.prefs.set('legendShown', shown);
        return;
      }
      const a = t.closest('a[data-k]');
      if (!a) return;
      ev.preventDefault();
      jump(entries[+a.dataset.k], a.getAttribute('href'));
    });

    // ---------------------------------------------------------------- 跟随：焦点变化、阅读窗口重画 / 换视图 / 滚动 / 筛选
    const offs = [
      env.on('focus', () => follow()),
      env.on('mode', () => follow()),
      env.on('doc', (e) => {
        if (e.id !== (env.focusedDoc() || {}).id) return;
        if (src && src.id === e.id && e.kind === 'scroll') spy();
        else if (src && src.id === e.id && e.kind === 'filter') markFiltered();
        else {
          if (e.kind === 'view') pick = null;  // 换视图后目录语言重新跟随视图
          follow();
        }
      }),
      env.on('review', (e) => { if (src && e.pid === src.pid) counts(); }),
    ];
    follow();
    return {
      serialize: () => ({}),
      destroy: () => offs.forEach((off) => off()),
    };
  }
})();
