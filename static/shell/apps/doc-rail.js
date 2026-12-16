// 全篇旁注共用一列。卡片仍属于原段，纵向坐标由全篇排布决定，随正文一起滚动。
// 选中的卡片对齐引文，前后的卡片分别向上、向下让位。只有文档首尾可能增加留白。
'use strict';
(function () {
  const PAD = 4;
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const dragging = () => document.body.classList.contains('drag-h') || document.body.classList.contains('drag-v');
  const px = (el, name, value) => {
    const next = value + 'px';
    if (el.style.getPropertyValue(name) !== next) el.style.setProperty(name, next);
  };

  window.DocRail = function DocRail(win) {
    const { env, root, scroller } = win;
    let want = env.prefs.get('notesPlace', 'side');
    let sticky = null;
    let focus = null;
    let current = null;  // 主动展开、编辑或选中的卡片，悬停不改变排布
    let activeHeight = 0;
    let before = 0;
    let layoutQueued = false;
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'rail-lines');
    svg.setAttribute('aria-hidden', 'true');
    const observed = new WeakSet();
    const ro = new ResizeObserver(() => { if (!dragging()) schedule(); });
    function observe(el) {
      if (!observed.has(el)) { observed.add(el); ro.observe(el); }
    }
    observe(root);
    observe(scroller);

    // 正文最小宽度：双栏 2 × 28 em + 栏距，单语 30 em；加上旁注栏与栏前间距。
    function fits() {
      if (env.mode() !== 'desk') return false;
      const cs = getComputedStyle(root);
      const fs = parseFloat(cs.getPropertyValue('--fs')) || 16.5;
      const text = win.view === 'dual' ? 2 * 28 * fs + 40 : 30 * fs;
      const room = scroller.clientWidth - 2 * parseFloat(cs.paddingLeft);
      return room >= text + parseFloat(cs.getPropertyValue('--rail-w')) + parseFloat(cs.getPropertyValue('--rail-gap'));
    }
    // 有卡片显示时才让出旁注栏（全部收起或被筛选隐藏时正文照常占满）。
    const anyCard = () => [...root.querySelectorAll('.row:not([hidden]) > .notes > *')].some((c) => c.getClientRects().length);
    function place() {
      const side = want === 'side' && !!win.data && fits() && anyCard();
      root.classList.toggle('notes-side', side);
      return side;
    }

    // 在同一轮读取所有锚点和实际卡高。坐标相对正文起点，不包含上次排布的额外留白。
    function measure(origin) {
      const frames = [];
      const { marksFor } = win.part('notes');
      for (const row of win.rowEls()) {
        if (row.hidden) continue;
        const box = row.querySelector(':scope > .notes');
        if (!box?.childElementCount) continue;
        const cells = row.querySelector(':scope > .cells, :scope > .heading-cells');
        if (!cells) continue;
        observe(row);
        const rowY = row.getBoundingClientRect().top - origin;
        const body = cells.getBoundingClientRect();
        for (const card of box.children) {
          const { height, left } = card.getBoundingClientRect();
          if (!height) continue;
          observe(card);
          const id = card.dataset.id || card.dataset.noteId;
          const marks = id ? marksFor(id, row) : [...row.querySelectorAll('mark.qmark.live')];
          const mark = marks.find((m) => m.getClientRects().length);
          const line = mark?.getClientRects()[0];
          const cross = line && mark.closest('[data-lang]')?.getBoundingClientRect().right < body.right - 2;
          const top = (line?.top ?? body.top + PAD) - origin;
          frames.push({ card, height, left, box, rowY, body, line, cross, top });
        }
      }
      return frames;
    }

    // DOM 顺序即阅读顺序。沿两个方向各走一次，保持空闲处的自然锚点。
    function arrange(frames, anchor) {
      window.Tiling.env.ui.marginLayout.arrange(frames, anchor);
      // 同段保留一个自然高度的 flex 容器，额外间距只加在需要下移的卡片前。
      let prev;
      for (const f of frames) {
        const first = f.box !== prev?.box;
        if (first) px(f.box, '--rail-top', f.top - f.rowY - PAD);
        px(f.card, '--rail-gap-before', first ? 0 : f.top - prev.top - prev.height);
        prev = f;
      }
    }

    function reserve(start, end) {
      const delta = start - before;
      const scroll = scroller.scrollTop;
      px(root, '--rail-before', start);
      px(root, '--rail-after', end);
      // 只补偿文档开头新增或释放的空间，正文在窗口内的位置保持不变。
      if (delta) scroller.scrollTop = scroll + delta;
      before = start;
    }

    function drawLines(frames, base) {
      const paths = [];
      const f = (v) => v.toFixed(1);
      for (const { card, left, body, line, cross, top } of frames) {
        const key = card.dataset.id || 'editor';
        const edge = body.right - base.left + 6;
        const x0 = line ? line.right - base.left : edge;
        const y0 = (line?.bottom ?? body.top + 12) - base.top;
        const x1 = cross ? edge : x0;
        const x2 = left - base.left - 4;
        const y2 = top + before + 16;
        if (cross) paths.push(`<path class="leg" data-key="${key}" d="M${f(x0)},${f(y0)} H${f(edge)}"/>`);
        paths.push(`<path data-key="${key}" d="${window.Tiling.env.ui.marginLayout.path(x1, y0, edge, x2, y2)}"/>`);
      }
      svg.innerHTML = paths.join('');
      if (!svg.isConnected) root.appendChild(svg);
      markStrong();
    }

    // 焦点卡片的线加强并画在最上层（悬停只改这一处，不重排）。
    function markStrong() {
      for (const p of svg.querySelectorAll('path.strong')) p.classList.remove('strong');
      if (focus == null) return;
      for (const p of svg.querySelectorAll(`path[data-key="${focus}"]`)) { p.classList.add('strong'); svg.appendChild(p); }
    }

    function layout() {
      layoutQueued = false;
      if (!place()) {
        activeHeight = 0;
        reserve(0, 0);
        svg.replaceChildren();
        return;
      }
      // 只有单卡的长内容区内部滚动，栏和段落没有高度上限。
      px(root, '--rail-frame-max', Math.max(240, scroller.clientHeight - 48));
      const base = root.getBoundingClientRect();
      const contentEnd = base.height - before - parseFloat(getComputedStyle(root).paddingBottom);
      const frames = measure(base.top + before);
      const editing = root.querySelector('.row > .notes > .note-frame:has(.composer:focus-within)');
      if (!current?.isConnected) current = sticky && root.querySelector(`.note[data-id="${sticky}"]`);
      arrange(frames, editing || current);
      const last = frames.at(-1);
      reserve(frames.length ? Math.max(0, Math.ceil(PAD - frames[0].top)) : 0,
        last ? Math.max(0, Math.ceil(last.top + last.height + PAD - contentEnd)) : 0);
      drawLines(frames, base);
      const height = editing?.offsetHeight || 0;
      if (activeHeight && height > activeHeight) editing.scrollIntoView({ block: 'nearest', behavior: 'instant' });
      activeHeight = height;
    }

    function schedule() {
      if (layoutQueued) return;
      layoutQueued = true;
      requestAnimationFrame(layout);
    }

    function syncFrame(frame) {
      current = frame;
      layout();
    }

    const off = env.on('notesPlace', (value) => { want = value; layout(); });
    const offCollapse = env.on('notesCollapsed', layout);

    return {
      provides: { rail: { syncFrame } },
      rendered() { sticky = null; focus = null; current = null; layout(); },
      viewChanged: layout,
      resized: layout,
      notesChanged: schedule,
      noteFocus(id, stick) {
        focus = id;
        const prev = sticky;
        sticky = stick;
        if (stick != null) {
          const card = root.querySelector(`.note[data-id="${stick}"]`);
          const editor = card?.parentElement.querySelector('.composer');
          syncFrame(editor?.closest('.note-frame') || card);
        } else if (prev != null) {
          syncFrame(null);
        } else {
          markStrong();
        }
      },
      destroy() { off(); offCollapse(); ro.disconnect(); },
    };
  };
})();
