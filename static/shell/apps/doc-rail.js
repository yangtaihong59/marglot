// 文档窗口部件：批注旁注。设置“批注位置：旁注”（默认）时，批注卡放在正文右侧一栏（--rail-w），尽量与所引文字
// （无引文时与段首）同高，相互重叠时依次下推；每张卡片一根细线连到引文高亮（无引文时连到段落右缘），焦点卡片的线加强。
// 窗口放不下“正文最小宽度 + 旁注栏”时（含手机、平板、窄平铺窗口）退回段后。设计见 static/DESIGN.md §4.2。
//
// 卡片仍在各段的 .notes 里，回复、改状态、编辑等全由批注部件处理；这里只给卡片定位（CSS 变量 --rail-y）并画线。
// 卡片与线都在滚动内容里，滚动时自然跟随，不必重排；正文或卡片尺寸变化（ResizeObserver）、批注重画、窗口尺寸变化时
// 按帧重排一次。拖窗间分隔条期间不重排（只按帧预览），松手后壳通知 resized 再排。
// 线不平白压过另一栏正文：引文不在最右一栏（双栏的中文引文）时，平时只从段落右缘画起，从引文走到右缘的一段（leg）只在焦点时显示。
'use strict';
(function () {
  const GAP = 10;        // 卡片之间
  const CARD_Y = 16;     // 线落在卡片头一行的高度
  const PLACES = [['side', '旁注'], ['below', '段后']];
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const dragging = () => document.body.classList.contains('drag-h') || document.body.classList.contains('drag-v');

  window.DocRail = function DocRail(win) {
    const { env, root, scroller } = win;
    let want = env.prefs.get('notesPlace', 'side');
    let sticky = null;       // 点选粘住的批注：精确对齐，前面的卡片向上让位
    let focus = null;        // 悬停或粘住的批注：线加强
    let queued = false;
    let panelBox = null;
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'rail-lines');
    svg.setAttribute('aria-hidden', 'true');
    const observed = new WeakSet();
    const ro = new ResizeObserver(() => { if (!dragging()) schedule(); });
    ro.observe(root);

    // 正文最小宽度：双栏 2 × 28 em + 栏距，单语 30 em；加上旁注栏与栏前间距。
    function fits() {
      if (env.mode() !== 'desk') return false;
      const cs = getComputedStyle(root);
      const fs = parseFloat(cs.getPropertyValue('--fs')) || 16.5;
      const text = win.view === 'dual' ? 2 * 28 * fs + 40 : 30 * fs;
      const room = scroller.clientWidth - 2 * parseFloat(cs.paddingLeft);
      return room >= text + parseFloat(cs.getPropertyValue('--rail-w')) + parseFloat(cs.getPropertyValue('--rail-gap'));
    }
    // 定版式（同步）：正文重画、换视图时在恢复阅读位置之前调用，行宽先定下来。
    // 有卡片显示时才让出旁注栏（全部收起或被筛选隐藏时正文照常占满）。
    const anyCard = () => [...root.querySelectorAll('.row:not([hidden]) > .notes > *')].some((c) => c.getClientRects().length);
    function place() {
      const room = fits();
      const side = want === 'side' && !!win.data && room && anyCard();
      root.classList.toggle('notes-side', side);
      if (panelBox && panelBox.isConnected) {
        panelBox.querySelectorAll('button[data-place]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.place === want)));
        panelBox.querySelector('.rail-fallback').hidden = !(want === 'side' && !room);
      }
      return side;
    }
    function schedule() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(layout);
    }

    function layout() {
      queued = false;
      if (!place()) { svg.replaceChildren(); return; }
      const base = root.getBoundingClientRect();
      const { marksFor } = win.part('notes');
      const cards = [];
      for (const el of win.rowEls()) {
        if (el.hidden) continue;
        const box = el.querySelector(':scope > .notes');
        if (!box.firstElementChild) continue;
        let edge = null;
        for (const card of box.children) {
          const h = card.offsetHeight;
          if (!h) continue;  // 收起、正在编辑而隐藏的卡片
          if (!observed.has(card)) { observed.add(card); ro.observe(card); }
          if (!edge) edge = { cells: el.querySelector(':scope > .cells, :scope > .heading-cells').getBoundingClientRect(), box: box.getBoundingClientRect() };
          const editor = card.classList.contains('note-editor');
          const key = editor ? 'editor' : card.dataset.id;
          const marks = editor && !card.dataset.noteId ? [...el.querySelectorAll('mark.qmark.live')] : marksFor(editor ? card.dataset.noteId : key);
          const r = marks.length ? marks[0].getClientRects()[0] : null;
          const cell = r && marks[0].closest('[data-lang]').getBoundingClientRect();
          cards.push({
            card, el, h, key,
            anchor: (r ? r.top : edge.cells.top) - base.top,
            from: r ? [r.right - base.left, r.bottom - base.top] : null,   // 引文第一行的末端（下沿）
            cross: !!cell && cell.right < edge.cells.right - 2,            // 引文右边还有另一栏
            edge: edge.cells.right - base.left + 6,                       // 段落右缘
            rail: edge.box.left - base.left,
          });
        }
      }
      cards.sort((a, b) => a.anchor - b.anchor);
      pack(cards);
      for (const c of cards) c.card.style.setProperty('--rail-y', `${Math.round(c.top - c.el.offsetTop)}px`);
      svg.innerHTML = cards.map((c) => {
        const [x0, y0] = c.from || [c.edge, c.anchor + 12];
        const x1 = c.cross ? c.edge : x0;
        const x2 = c.rail - 4;
        const y2 = c.top + CARD_Y;
        const mid = (c.edge + x2) / 2;
        const f = (v) => v.toFixed(1);
        return (c.cross ? `<path class="leg" data-key="${c.key}" d="M${f(x0)},${f(y0)} H${f(c.edge)}"/>` : '') +
          `<path data-key="${c.key}" d="M${f(x1)},${f(y0)} H${f(c.edge)} C${f(mid)},${f(y0)} ${f(mid)},${f(y2)} ${f(x2)},${f(y2)}"/>`;
      }).join('');
      if (!svg.isConnected) root.appendChild(svg);
      mark();
    }

    // 按锚点顺序依次下推；粘住的卡片若被推离锚点，则让它对齐锚点，前面的卡片向上让位（不越过窗口顶端）。
    function pack(cards) {
      let y = 0;
      for (const c of cards) { c.top = Math.max(c.anchor, y); y = c.top + c.h + GAP; }
      const k = cards.findIndex((c) => c.key === String(sticky));
      if (k < 0 || cards[k].top === cards[k].anchor) return;
      const tops = cards.map((c) => c.top);
      cards[k].top = cards[k].anchor;
      for (let i = k - 1; i >= 0; i -= 1) cards[i].top = Math.min(cards[i].top, cards[i + 1].top - GAP - cards[i].h);
      if (cards[0].top < 0) { cards.forEach((c, i) => { c.top = tops[i]; }); return; }
      for (let i = k + 1; i < cards.length; i += 1) cards[i].top = Math.max(cards[i].anchor, cards[i - 1].top + cards[i - 1].h + GAP);
    }

    // 焦点卡片的线加强并画在最上层（悬停只改这一处，不重排）。
    function mark() {
      for (const p of svg.querySelectorAll('path.strong')) p.classList.remove('strong');
      if (focus == null) return;
      for (const p of svg.querySelectorAll(`path[data-key="${focus}"]`)) { p.classList.add('strong'); svg.appendChild(p); }
    }

    function setPlace(value) {
      env.prefs.set('notesPlace', value);
      env.emit('notesPlace', value);
    }
    const off = env.on('notesPlace', (value) => { want = value; place(); schedule(); });
    const offCollapse = env.on('notesCollapsed', () => { place(); schedule(); });

    return {
      rendered() { sticky = null; focus = null; place(); schedule(); },
      viewChanged() { place(); schedule(); },
      resized() { place(); schedule(); },
      notesChanged: schedule,
      noteFocus(id, stick) {
        focus = id;
        if (stick !== sticky) { sticky = stick; schedule(); } else mark();
      },
      panel: () => ({
        order: 15,
        html: '<h4>批注位置</h4>' +
          `<div class="set-row"><span class="set-label">批注卡</span><div class="seg rail-place" role="group" aria-label="批注位置">${
            PLACES.map(([v, t]) => `<button type="button" data-place="${v}">${t}</button>`).join('')}</div></div>` +
          '<p class="set-note rail-fallback" hidden>窗口太窄，暂时显示在段后；加宽窗口后回到旁注。</p>',
        bind(box) {
          panelBox = box;
          box.querySelector('.rail-place').addEventListener('click', (ev) => {
            const b = ev.target.closest('button[data-place]');
            if (b) setPlace(b.dataset.place);
          });
          place();
        },
      }),
      destroy() { off(); offCollapse(); ro.disconnect(); },
    };
  };
})();
