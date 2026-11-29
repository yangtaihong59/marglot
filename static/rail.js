// 内置插件 rail（前端）：批注侧栏。每张卡片贴着自己的引文（Google Docs 式），当前批注精确对齐，其余卡片上下让位；
// 卡片与引文之间画连线。插件关闭时没有侧栏：批注一律显示在段下（核心默认版式），侧栏开关、设置里的“位置”与 s 键都不存在。
//
// 核心只经钩子通知本插件：layout（版式变化）、relayout（卡片尺寸或位置可能变了）、docRendered（正文重绘）、
// cardsChanged（某段的批注区重绘）、focusChanged（批注焦点变化）、pin / hover（点选粘住 / 悬停引文的批注）、
// scrolled（滚动）。焦点本身（S.stickyNote / S.hoverNote）由核心维护。
(function () {
  'use strict';
  window.Marglot.plugin('rail', (ctx) => {
    const { $, $$, S, UI, prefs, toast, isMobile, pressed, marksFor, setActive } = ctx;

    // 批注位置：单语视图默认放在右侧栏，双栏视图可选；窗口不够三栏舒适宽度时退回段下，手机上总在段下。
    UI.sideSingle = prefs.get('notesSideSingle', true) !== false;
    UI.sideDual = prefs.get('notesSideDual', false) === true;
    const sidePref = () => (S.view === 'dual' ? UI.sideDual : UI.sideSingle);
    function sideFits() {
      if (isMobile()) return false;
      const doc = $('#doc');
      const style = getComputedStyle(doc);
      const width = doc.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      const root = getComputedStyle(document.body);
      const fs = parseFloat(root.getPropertyValue('--fs')) || 16.5;
      const railW = parseFloat(root.getPropertyValue('--rail-w')) || 300;
      const gap = parseFloat(root.getPropertyValue('--rail-gap')) || 36;
      const text = S.view === 'dual' ? 2 * 28 * fs + 40 : 30 * fs;
      return width >= text + railW + gap;
    }
    function applyLayout() {
      const want = sidePref();
      const side = want && sideFits();
      const body = document.body;
      const changed = body.classList.contains('notes-side') !== side;
      body.classList.toggle('notes-side', side);
      pressed('layout', want ? 'side' : 'below');
      const seg = $('#notes-layout');
      if (seg) seg.classList.toggle('fallback', want && !side);
      const btn = $('#rail-toggle');
      if (btn) {
        btn.setAttribute('aria-pressed', String(want));
        btn.classList.toggle('fallback', want && !side);
        btn.title = want && !side ? '批注侧栏（s）：窗口太窄，暂时显示在段下' : want ? '批注在右侧栏（s）' : '批注在段落下方（s）';
        btn.setAttribute('aria-label', btn.title);
      }
      if (changed) setActive(null, { force: true });
      scheduleRail();
    }
    function toggleNotesLayout() {
      const key = S.view === 'dual' ? 'sideDual' : 'sideSingle';
      UI[key] = !UI[key];
      prefs.set(key === 'sideDual' ? 'notesSideDual' : 'notesSideSingle', UI[key]);
      ctx.applyUi();
      if (sidePref() && !document.body.classList.contains('notes-side')) toast('窗口太窄，批注暂时显示在段下；加宽窗口或收起目录（t）后显示在侧栏');
    }

    // ---- 排布。锚点：批注引文高亮第一行的顶端；没有引文的批注锚在段落顶端；编辑框锚在实时引文（或所编辑批注的引文）处。
    // 按锚点顺序，在互不重叠的前提下使各卡片离锚点的平方偏移之和最小（带权保序回归，PAV 算法）。
    // 当前批注（点选粘住 > 悬停引文 80 ms > 都没有时取最靠近视口 35% 阅读线的锚点）权重极大，精确对齐，其余卡片上下让位。
    const RAIL = { sticky: null, hover: null, scroll: null, timer: null, cards: [], activeId: null, observer: null };
    const RAIL_GAP = 10;
    const docTop = () => $('#doc').getBoundingClientRect().top;

    function setRailHover(id) {
      clearTimeout(RAIL.timer);
      RAIL.timer = setTimeout(() => {
        const next = id == null ? null : String(id);
        if (RAIL.hover === next) return;
        RAIL.hover = next;
        scheduleRail();
      }, 80);
    }
    function setRailSticky(id) {
      clearTimeout(RAIL.timer);
      RAIL.sticky = id == null ? null : String(id);
      scheduleRail();
    }

    function railCards() {
      const base = docTop();
      const cards = [];
      for (const el of S.rowEls) {
        if (el.hidden) continue;
        const box = el.querySelector(':scope > .notes');
        if (!box || !box.firstElementChild) continue;
        const cells = el.querySelector(':scope > .cells, :scope > .heading-cells');
        const paraTop = el.offsetTop + (cells ? cells.offsetTop : 0);
        for (const card of box.children) {
          if (!card.matches('.note, .note-editor') || card.hidden) continue;
          const height = card.offsetHeight;
          if (!height) continue;
          const editor = card.classList.contains('note-editor');
          const id = editor ? 'editor' : card.dataset.id;
          let marks;
          if (!editor) marks = marksFor(id);
          else if (card.dataset.noteId) marks = marksFor(card.dataset.noteId);
          else marks = $$('mark.qmark.live, .math.qmark-math.live', el);
          let top = Infinity;
          let lineHeight = 28;
          for (const m of marks) {
            const r = m.getClientRects()[0];
            if (r && r.top < top) { top = r.top; lineHeight = r.height; }
          }
          const quoted = top < Infinity;
          cards.push({ el, box, card, id, anchor: quoted ? top - base : paraTop, lineHeight, height, order: cards.length, quoted });
        }
      }
      return cards;
    }

    // 带权保序回归：z_i = y_i − c_i（c_i 为前面卡片高度与间距之和），在 z 非降、z ≥ 0 下拟合 b_i = 锚点 − c_i。
    function packRail(cards, active) {
      let acc = 0;
      const c = cards.map((card) => { const v = acc; acc += card.height + RAIL_GAP; return v; });
      const blocks = [];
      cards.forEach((card, i) => {
        const w = i === active ? 1e6 : 1;
        blocks.push({ sw: w * (card.anchor - c[i]), w, n: 1 });
        while (blocks.length > 1) {
          const b = blocks[blocks.length - 1];
          const a = blocks[blocks.length - 2];
          if (a.sw / a.w <= b.sw / b.w) break;
          a.sw += b.sw;
          a.w += b.w;
          a.n += b.n;
          blocks.pop();
        }
      });
      let i = 0;
      for (const blk of blocks) {
        const z = Math.max(blk.sw / blk.w, 0);
        for (let k = 0; k < blk.n; k += 1, i += 1) cards[i].top = z + c[i];
      }
    }

    let railQueued = false;
    function scheduleRail() {
      if (railQueued) return;
      railQueued = true;
      requestAnimationFrame(() => { railQueued = false; layoutRail(); });
    }
    function layoutRail() {
      if (!S.rowEls.length) return;
      const doc = $('#doc');
      const side = document.body.classList.contains('notes-side');
      if (!side) {
        $$('#doc > .row > .notes > .note, #doc > .row > .notes > .note-editor').forEach((card) => {
          if (card.style.transform) card.style.transform = '';
          card.classList.remove('rail-active');
        });
        doc.style.minHeight = '';
        RAIL.cards = [];
        RAIL.activeId = null;
        drawConnectors();
        return;
      }
      const cards = railCards();
      cards.sort((a, b) => a.anchor - b.anchor || a.order - b.order);
      if (RAIL.sticky && !cards.some((c) => c.id === RAIL.sticky)) RAIL.sticky = null;
      if (RAIL.hover && !cards.some((c) => c.id === RAIL.hover)) RAIL.hover = null;
      let activeId = RAIL.sticky ?? RAIL.hover;
      if (activeId == null) {
        // 跟随滚动：最靠近阅读线（视口 35% 处）的锚点。
        const line = window.innerHeight * 0.35 - docTop();
        let best = null;
        let distance = Infinity;
        for (const c of cards) {
          const d = Math.abs(c.anchor - line);
          if (d < distance) { distance = d; best = c.id; }
        }
        RAIL.scroll = best;
        activeId = best;
      }
      const k = cards.findIndex((c) => c.id === activeId);
      packRail(cards, k);
      cards.forEach((c, i) => {
        const value = `translateY(${Math.round(c.top - c.el.offsetTop)}px)`;
        if (c.card.style.transform !== value) c.card.style.transform = value;
        c.card.classList.toggle('rail-active', i === k);
        c.card.dataset.anchor = String(Math.round(c.anchor));
      });
      RAIL.cards = cards;
      RAIL.activeId = k >= 0 ? activeId : null;
      const last = cards.reduce((m, c) => Math.max(m, c.top + c.height), 0);
      doc.style.minHeight = cards.length ? `${Math.ceil(last + 120)}px` : '';
      drawConnectors();
    }

    // 连线：当前（点选、悬停或跟随滚动的）批注画实线；其余卡片只有离锚点较远时才画淡线，避免杂乱。
    function drawConnectors() {
      const svg = $('#connector');
      if (!svg) return;
      const side = document.body.classList.contains('notes-side');
      if (!side || !RAIL.cards.length) { svg.innerHTML = ''; svg.setAttribute('hidden', ''); return; }
      const focus = S.stickyNote ?? S.hoverNote ?? RAIL.activeId;
      const base = $('#doc').getBoundingClientRect();
      let html = '';
      for (const c of RAIL.cards) {
        const strong = focus != null && c.id === String(focus);
        if (!strong && Math.abs(c.top - c.anchor) <= 6) continue;
        const cells = c.el.querySelector(':scope > .cells, :scope > .heading-cells');
        const edge = (cells || c.el).getBoundingClientRect();
        const x1 = edge.right + 6 - base.left;
        const y1 = c.anchor + (c.quoted ? c.lineHeight / 2 : 14);
        const x2 = c.box.getBoundingClientRect().left - base.left - 8;
        const y2 = c.top + 19;
        const mid = Math.max(x1 + 12, (x1 + x2) / 2);
        const d = `M${x1.toFixed(1)},${y1.toFixed(1)} C${mid.toFixed(1)},${y1.toFixed(1)} ${mid.toFixed(1)},${y2.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`;
        html += `<path class="${strong ? 'strong' : 'faint'}" d="${d}"></path>`;
        if (strong) html += `<circle r="3" cx="${x1.toFixed(1)}" cy="${y1.toFixed(1)}"></circle>`;
      }
      svg.innerHTML = html;
      if (html) svg.removeAttribute('hidden');
      else svg.setAttribute('hidden', '');
    }

    // 正文重绘：连线层放在 #doc 末尾，卡片尺寸变化（展开回复、改前/改后、图片载入）时重排。
    function docRendered() {
      $('#doc').insertAdjacentHTML('beforeend',
        '<svg id="connector" aria-hidden="true" hidden><path d=""></path><circle r="3" cx="0" cy="0"></circle></svg>');
      RAIL.sticky = null;
      RAIL.hover = null;
      RAIL.scroll = null;
      RAIL.cards = [];
      if (RAIL.observer) RAIL.observer.disconnect();
      RAIL.observer = new ResizeObserver(scheduleRail);
      for (const el of S.rowEls) {
        RAIL.observer.observe(el);
        el.querySelectorAll(':scope > .notes > *').forEach((card) => RAIL.observer.observe(card));
      }
      scheduleRail();
    }
    function cardsChanged(box) {
      if (RAIL.observer) box.querySelectorAll(':scope > *').forEach((card) => RAIL.observer.observe(card));
    }

    return {
      hotkeys: { s: toggleNotesLayout },
      keyHelp: [{ order: 50, keys: '<kbd>s</kbd>', text: '批注：段下 ↔ 侧栏' }],
      mount() {
        $('#rail-toggle').addEventListener('click', toggleNotesLayout);
        document.addEventListener('click', (ev) => {
          const b = ev.target instanceof Element ? ev.target.closest('button[data-layout]') : null;
          if (b && (b.dataset.layout === 'side') !== sidePref()) toggleNotesLayout();
        });
      },
      layout: applyLayout,
      relayout: scheduleRail,
      docRendered,
      cardsChanged,
      focusChanged: drawConnectors,
      pin: setRailSticky,
      hover: setRailHover,
      scrolled: scheduleRail,
    };
  });
})();
