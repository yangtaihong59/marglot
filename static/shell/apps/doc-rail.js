// 全篇旁注共用一列。卡片仍属于原段，纵向坐标由全篇排布决定，随正文一起滚动。
// 选中的卡片对齐引文，前后的卡片分别向上、向下让位。只有文档首尾可能增加留白。
// 仅在卡片激活（悬停、点选或输入聚焦）且两端同屏时绘制唯一强调单线；滚动期纯算术更新段号角标与段头反查。
'use strict';
(function () {
  const PAD = 4;
  const DISPLACE_PX = 64;
  const JUMP_KEYS = new Set(['ArrowUp', 'ArrowDown', 'KeyU', 'KeyP', 'KeyI']);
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
    let current = null;   // 主动展开、编辑或选中的卡片，悬停不改变排布
    let rowPivot = null;  // 显式点击正文段或阅读跳段键选中的段；自由滚轮绝不改它
    let activeHeight = 0;
    let before = 0;
    let rootOffset = 0;
    let layoutQueued = false;
    let scrollQueued = false;
    let cachedFrames = [];
    let cachedRows = [];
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
      const text = win.viewState.mode === 'pair' ? 2 * 28 * fs + 40 : 30 * fs;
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
    function measure(origin, baseLeft) {
      const frames = [];
      const { marksFor } = win.part('notes');
      for (const row of win.rowEls()) {
        if (row.hidden) continue;
        const box = row.querySelector(':scope > .notes');
        if (!box?.childElementCount) continue;
        const cells = row.querySelector(':scope > .cells, :scope > .heading-cells');
        if (!cells) continue;
        observe(row);
        const rowRect = row.getBoundingClientRect();
        const rowY = rowRect.top - origin;
        const rowBottom = rowRect.bottom - origin;
        const body = cells.getBoundingClientRect();
        for (const card of box.children) {
          const { height, left } = card.getBoundingClientRect();
          if (!height) continue;
          observe(card);
          const id = card.dataset.id || card.dataset.noteId;
          const key = id || 'editor';
          const marks = id ? marksFor(id, row) : [...row.querySelectorAll('mark.qmark.live')];
          const mark = marks.find((m) => m.getClientRects().length);
          const line = mark?.getClientRects()[0];
          const cross = Boolean(line && mark.closest('[data-lang]')?.getBoundingClientRect().right < body.right - 2);
          const anchorTop = (line?.top ?? body.top + PAD) - origin;
          const anchorEnd = (line?.bottom ?? body.top + 24) - origin;
          const lineY0 = (line?.bottom ?? body.top + 12) - origin;
          const edge = body.right - baseLeft + 6;
          const x0 = line ? line.right - baseLeft : edge;
          const x2 = left - baseLeft - 4;
          const locEl = card.querySelector('.note-loc');
          frames.push({
            card, key, height, left, box, row, rowY, rowBottom,
            cross, top: anchorTop, anchorTop, anchorEnd, lineY0, edge, x0, x2, locEl,
          });
        }
      }
      return frames;
    }

    // 显式选段时，从 frames 中取离 rowPivot 最近的可见卡片（优先同段首张，否则按文档顺序取最近邻）。
    function pivotAnchor(frames) {
      if (!rowPivot?.isConnected || !frames.length) return null;
      const same = frames.find((f) => f.row === rowPivot);
      if (same) return same.card;
      const rows = win.rowEls();
      const idx = rows.indexOf(rowPivot);
      if (idx < 0) return null;
      let prev = null;
      let next = null;
      let prevDist = Infinity;
      let nextDist = Infinity;
      for (const f of frames) {
        const fi = rows.indexOf(f.row);
        if (fi < 0) continue;
        if (fi > idx && fi - idx < nextDist) { nextDist = fi - idx; next = f.card; }
        if (fi < idx && idx - fi <= prevDist) { prevDist = idx - fi; prev = f.card; }
      }
      if (next && (!prev || nextDist <= prevDist)) return next;
      return prev || next;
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

    // 将本轮排布结果固化为相对 scroller 内容顶部的坐标，供 scroll 期零回流更新使用。
    function cacheLayout(frames) {
      const byRow = new Map();
      cachedFrames = frames.map((f) => {
        const y0 = f.lineY0 + before;
        const cardInRoot = f.top + before;
        const y2 = cardInRoot + Math.min(16, Math.max(8, f.height / 2));
        const item = {
          card: f.card,
          key: f.key,
          row: f.row,
          locEl: f.locEl,
          cross: f.cross,
          edge: f.edge,
          x0: f.x0,
          x2: f.x2,
          y0,
          y2,
          y0Abs: rootOffset + y0,
          y2Abs: rootOffset + y2,
          anchorTop: rootOffset + f.anchorTop + before,
          anchorEnd: rootOffset + f.anchorEnd + before,
          cardTop: rootOffset + cardInRoot,
          cardBottom: rootOffset + cardInRoot + f.height,
        };
        let group = byRow.get(f.row);
        if (!group) {
          group = {
            row: f.row,
            rowTop: rootOffset + f.rowY + before,
            rowBottom: rootOffset + f.rowBottom + before,
            cards: [],
          };
          byRow.set(f.row, group);
        }
        group.cards.push(item);
        return item;
      });
      cachedRows = [...byRow.values()];
      for (const r of root.querySelectorAll(':scope > .row.notes-far')) {
        if (!byRow.has(r)) r.classList.remove('notes-far');
      }
    }

    // 仅在某张卡片激活（悬停、点选或编辑聚焦）且起止点同时位于当前视口内时绘制唯一强调单线。
    function drawActiveLine(viewTop, viewBottom) {
      const editing = root.querySelector('.row > .notes > .note-frame:has(.composer:focus-within)');
      const item = (focus != null ? cachedFrames.find((f) => f.key === String(focus)) : null)
        || (editing ? cachedFrames.find((f) => f.card === editing) : null);
      if (!item || item.y0Abs < viewTop || item.y0Abs > viewBottom || item.y2Abs < viewTop || item.y2Abs > viewBottom) {
        svg.replaceChildren();
        return;
      }
      const fmt = (v) => v.toFixed(1);
      const x1 = item.cross ? item.edge : item.x0;
      const parts = [];
      if (item.cross) parts.push(`<path class="leg strong" data-key="${item.key}" d="M${fmt(item.x0)},${fmt(item.y0)} H${fmt(item.edge)}"/>`);
      parts.push(`<path class="strong" data-key="${item.key}" d="${window.Tiling.env.ui.marginLayout.path(x1, item.y0, item.edge, item.x2, item.y2)}"/>`);
      svg.innerHTML = parts.join('');
      if (!svg.isConnected) root.appendChild(svg);
    }

    // 滚动期纯算术更新：零 getBoundingClientRect 强制回流。
    function updateViewportState() {
      scrollQueued = false;
      if (!root.classList.contains('notes-side')) {
        svg.replaceChildren();
        return;
      }
      const viewTop = scroller.scrollTop;
      const viewH = scroller.clientHeight;
      const viewBottom = viewTop + viewH;

      for (const item of cachedFrames) {
        const loc = item.locEl;
        if (!loc) continue;
        if (item.anchorEnd < viewTop) {
          if (loc.dataset.dir !== 'up') loc.dataset.dir = 'up';
          if (loc.dataset.displaced) delete loc.dataset.displaced;
        } else if (item.anchorTop > viewBottom) {
          if (loc.dataset.dir !== 'down') loc.dataset.dir = 'down';
          if (loc.dataset.displaced) delete loc.dataset.displaced;
        } else {
          if (loc.dataset.dir) delete loc.dataset.dir;
          if (Math.abs(item.cardTop - item.anchorTop) > DISPLACE_PX) {
            if (loc.dataset.displaced !== '1') loc.dataset.displaced = '1';
          } else if (loc.dataset.displaced) {
            delete loc.dataset.displaced;
          }
        }
      }

      const half = viewH / 2;
      for (const g of cachedRows) {
        const rowInView = g.rowBottom > viewTop && g.rowTop < viewBottom;
        let anyNear = false;
        for (const c of g.cards) {
          const cardInView = c.cardBottom > viewTop && c.cardTop < viewBottom;
          if (Math.abs(c.cardTop - c.anchorTop) <= half && (!rowInView || cardInView)) {
            anyNear = true;
            break;
          }
        }
        g.row.classList.toggle('notes-far', g.cards.length > 0 && !anyNear);
      }

      drawActiveLine(viewTop, viewBottom);
    }

    function clearIndicators() {
      cachedFrames = [];
      cachedRows = [];
      svg.replaceChildren();
      for (const r of root.querySelectorAll(':scope > .row.notes-far')) r.classList.remove('notes-far');
      for (const loc of root.querySelectorAll('.note-loc[data-dir], .note-loc[data-displaced]')) {
        delete loc.dataset.dir;
        delete loc.dataset.displaced;
      }
    }

    function layout() {
      layoutQueued = false;
      if (!place()) {
        activeHeight = 0;
        reserve(0, 0);
        clearIndicators();
        return;
      }
      // 只有单卡的长内容区内部滚动，栏和段落没有高度上限。
      px(root, '--rail-frame-max', Math.max(240, scroller.clientHeight - 48));
      const scrollerRect = scroller.getBoundingClientRect();
      const base = root.getBoundingClientRect();
      rootOffset = base.top - scrollerRect.top + scroller.scrollTop;
      const contentEnd = base.height - before - parseFloat(getComputedStyle(root).paddingBottom);
      const frames = measure(base.top + before, base.left);
      const editing = root.querySelector('.row > .notes > .note-frame:has(.composer:focus-within)');
      if (!current?.isConnected) current = sticky && root.querySelector(`.note[data-id="${sticky}"]`);
      const anchor = editing || current || pivotAnchor(frames);
      arrange(frames, anchor);
      const last = frames.at(-1);
      reserve(frames.length ? Math.max(0, Math.ceil(PAD - frames[0].top)) : 0,
        last ? Math.max(0, Math.ceil(last.top + last.height + PAD - contentEnd)) : 0);
      cacheLayout(frames);
      updateViewportState();
      const height = editing?.offsetHeight || 0;
      if (activeHeight && height > activeHeight) editing.scrollIntoView({ block: 'nearest', behavior: 'instant' });
      activeHeight = height;
    }

    function schedule() {
      if (layoutQueued) return;
      layoutQueued = true;
      requestAnimationFrame(layout);
    }

    function scheduleScroll() {
      if (scrollQueued) return;
      scrollQueued = true;
      requestAnimationFrame(updateViewportState);
    }

    function syncFrame(frame) {
      current = frame;
      layout();
    }

    // 显式选段：仅点击正文区域（排除旁注卡、输入区、引文与计数徽标）或无修饰阅读跳段键更新 rowPivot。
    function onRootClick(ev) {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t || t.closest('.notes, .composer, .note-frame')) return;
      const row = t.closest('.doc-root > .row');
      if (!row || row.parentElement !== root) return;
      const changed = rowPivot !== row;
      rowPivot = row;
      if (changed && !t.closest('mark.qmark, .math.qmark-math, .note-count') && !current &&
          !root.querySelector('.row > .notes > .note-frame:has(.composer:focus-within)')) {
        schedule();
      }
    }

    function onKeyDown(ev) {
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      if (ev.shiftKey ? ev.code !== 'KeyI' : !JUMP_KEYS.has(ev.code)) return;
      if (window.WmKeys?.isEditable(ev.target)) return;
      if (!root.closest('.win')?.classList.contains('focused')) return;
      requestAnimationFrame(() => {
        const row = win.selectedRow?.();
        if (!row?.isConnected) return;
        const changed = rowPivot !== row;
        rowPivot = row;
        if (changed && !current && !root.querySelector('.row > .notes > .note-frame:has(.composer:focus-within)')) {
          schedule();
        }
      });
    }

    function onComposerFocus(ev) {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t?.closest('.composer')) return;
      if (ev.type === 'focusout') requestAnimationFrame(updateViewportState);
      else updateViewportState();
    }

    scroller.addEventListener('scroll', scheduleScroll, { passive: true });
    root.addEventListener('click', onRootClick, true);
    root.addEventListener('focusin', onComposerFocus);
    root.addEventListener('focusout', onComposerFocus);
    document.addEventListener('keydown', onKeyDown);

    const off = env.on('notesPlace', (value) => { want = value; layout(); });
    const offCollapse = env.on('notesCollapsed', layout);

    return {
      provides: { rail: { syncFrame } },
      rendered() { sticky = null; focus = null; current = null; rowPivot = null; layout(); },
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
          updateViewportState();
        }
      },
      destroy() {
        off();
        offCollapse();
        ro.disconnect();
        scroller.removeEventListener('scroll', scheduleScroll);
        root.removeEventListener('click', onRootClick, true);
        root.removeEventListener('focusin', onComposerFocus);
        root.removeEventListener('focusout', onComposerFocus);
        document.removeEventListener('keydown', onKeyDown);
      },
    };
  };
})();
