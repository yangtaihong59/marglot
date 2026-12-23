// 窗口管理器渲染：把 WmState 画成 DOM，把指针手势翻译成回调。设计见 static/DESIGN.md 第 5 节。
// 只负责位置、动画、分隔条与拖动；窗口框架（标题栏、内容）由壳创建后经 frameOf(id) 交给这里。
'use strict';
(function (root) {
  const C = root.WmCore;
  const GAP_IN = 8;    // 窗间隙
  const GAP_OUT = 10;  // 工作区四周
  const MIN_W = 240;
  const MIN_H = 140;
  const ANIM_MS = 300; // 与 shell.css 的 --wm-dur 一致
  const reduced = () => root.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const same = (a, b) => a && b && Math.abs(a.x - b.x) < 0.5 && Math.abs(a.y - b.y) < 0.5 && Math.abs(a.w - b.w) < 0.5 && Math.abs(a.h - b.h) < 0.5;

  // handlers：frameOf(id) → 窗口元素；onFocus(id)；onRatio(path, ratio)；onFloatRect(id, rect)；onDock(id, target, side)；
  // onFloatAt(id, rect)；onMoveToWs(id, n)；canMoveTo(id, n)（别的论文的工作区不收）；isMainMod(ev)；onResized(ids)（动画结束后尺寸变了的窗口）；
  // mode()：'desk' | 'tablet' | 'phone'（§7）；sheet()：手机上显示在底部面板里的窗口（没有为 null）；
  // tabletRatio() / onTabletRatio(r)：平板两格中前一格占的比例。
  function mount(desk, handlers) {
    const layers = new Map();   // 工作区 → section.ws
    const last = new Map();     // 窗口 → 上次的矩形
    const recent = new Map();   // 工作区 → 窗口按最近获得焦点排序（平板取前两个并排显示）
    let shownWs = null;
    let visible = new Set();    // 当前工作区实际显示的格子，供跨窗导航复核
    let tabletSides = '';
    let state = null;
    let liveTablet = null;       // 拖平板分隔条期间的比例（松手才交给 onTabletRatio）

    // ---------------------------------------------------------------- 几何
    // 手机不留间隙（单窗占满）；桌面与平板四周留 GAP_OUT。
    function area() {
      const out = handlers.mode() === 'phone' ? 0 : GAP_OUT;
      return { x: out, y: out, w: desk.clientWidth - 2 * out, h: desk.clientHeight - 2 * out };
    }

    // 浮动窗放不进当前工作区时（换了小窗口）只在显示时夹回区域内，不改状态。
    function fitFloat(f, a) {
      const w = Math.min(f.w, a.w);
      const h = Math.min(f.h, a.h);
      return { x: Math.min(Math.max(f.x, a.x), a.x + a.w - w), y: Math.min(Math.max(f.y, a.y), a.y + a.h - h), w, h };
    }

    function layerOf(n) {
      if (!layers.has(n)) {
        const el = document.createElement('section');
        el.className = 'ws off';
        el.dataset.ws = String(n);
        el.inert = true;
        desk.appendChild(el);
        layers.set(n, el);
      }
      return layers.get(n);
    }

    // ---------------------------------------------------------------- 各形态的版面
    // 返回 { rects: Map(窗口 → 矩形), z: Map(窗口 → 层序), shown: Set(显示的窗口), splitters }。没显示的窗口也给矩形（尺寸合理，切过去不必重排）。

    // 桌面：dwindle 平铺 + 浮动层 + 全屏。
    function planDesk(ws, a) {
      const { rects, splitters } = C.layout(ws.tree, a, GAP_IN);
      const z = new Map(C.tiledIds(ws.tree).map((id) => [id, 1]));
      ws.floats.forEach((f, i) => { rects.set(f.id, fitFloat(f, a)); z.set(f.id, 10 + i); });
      if (ws.fullscreen) { rects.set(ws.fullscreen, a); z.set(ws.fullscreen, 100); }
      const shown = new Set(ws.fullscreen ? [ws.fullscreen] : C.allIds(ws));
      return { rects, z, shown, splitters: ws.fullscreen ? [] : splitters };
    }

    // 手机：每个窗口都占满工作区，只显示焦点窗口（全屏窗优先）。
    function planPhone(ws, a) {
      const ids = C.allIds(ws);
      const main = ws.fullscreen || ws.focus;
      return { rects: new Map(ids.map((id) => [id, a])), z: new Map(ids.map((id) => [id, 1])), shown: new Set(main ? [main] : []), splitters: [] };
    }

    // 平板：最多两格——焦点窗口与上一个获得焦点的窗口；横屏左右、竖屏上下各半，两格按树上的先后排（换焦点不换位置）。
    function planTablet(ws, a, n) {
      const ids = C.allIds(ws);
      const order = (recent.get(n) || []).filter((id) => ids.includes(id));
      const pair = ws.fullscreen ? [ws.fullscreen] : order.slice(0, 2).sort((x, y) => ids.indexOf(x) - ids.indexOf(y));
      const rects = new Map();
      const splitters = [];
      if (pair.length === 2) {
        // 两格的比例是平板版面自己的（不入布局树），拖中间的缝调整，双击恢复一半
        const side = a.w >= a.h;
        const first = Math.round(((side ? a.w : a.h) - GAP_IN) * (liveTablet ?? handlers.tabletRatio()));
        rects.set(pair[0], side ? { ...a, w: first } : { ...a, h: first });
        rects.set(pair[1], side ? { ...a, x: a.x + first + GAP_IN, w: a.w - first - GAP_IN } : { ...a, y: a.y + first + GAP_IN, h: a.h - first - GAP_IN });
        const rect = side ? { ...a, x: a.x + first, w: GAP_IN } : { ...a, y: a.y + first, h: GAP_IN };
        splitters.push({ tablet: true, split: side ? 'h' : 'v', rect, area: a });
      } else if (pair.length === 1) rects.set(pair[0], a);
      const main = rects.get(ws.focus) || a;
      for (const id of ids) if (!rects.has(id)) rects.set(id, main);
      return { rects, z: new Map(ids.map((id) => [id, 1])), shown: new Set(pair), splitters };
    }

    // 记下工作区里窗口获得焦点的先后（平板版面用）。
    function noteFocus(n, ws) {
      const ids = C.allIds(ws);
      const list = (recent.get(n) || []).filter((id) => ids.includes(id) && id !== ws.focus);
      if (ws.focus) list.unshift(ws.focus);
      for (const id of ids) if (!list.includes(id)) list.push(id);
      recent.set(n, list);
    }

    // ---------------------------------------------------------------- 渲染
    function render(next, { animate = true } = {}) {
      state = next;
      const n = state.active;
      const ws = state.workspaces[n] || C.emptyWorkspace();
      const mode = handlers.mode();
      const a = area();
      noteFocus(n, ws);
      const plan = mode === 'phone' ? planPhone(ws, a) : (mode === 'tablet' ? planTablet(ws, a, n) : planDesk(ws, a));
      const anim = animate && !reduced();
      const changed = [];
      const layer = layerOf(n);
      const sheet = handlers.sheet();
      visible = plan.shown;
      if (sheet) visible.add(sheet);
      tabletSides = mode === 'tablet' && visible.size === 2 ? (a.w >= a.h ? '左右' : '上下') : '';

      for (const id of C.allIds(ws)) {
        if (id === sheet) { placeSheet(id, layer); continue; }
        place(id, plan.rects.get(id), layer, { anim: anim && mode !== 'phone', changed, z: plan.z.get(id) });
      }
      for (const el of layer.querySelectorAll(':scope > .win')) {
        const id = el.dataset.id;
        const shown = visible.has(id);
        // 手机、平板上新露出来的窗口淡入（不移动位置，不重排正文）。
        if (shown && el.classList.contains('behind') && anim) replay(el, 'win-show');
        el.classList.toggle('behind', !shown);
        el.classList.toggle('focused', id === ws.focus);
        el.classList.toggle('floating', mode === 'desk' && C.isFloating(ws, id));
        el.classList.toggle('fullscreen', id === ws.fullscreen);
      }
      drawSplitters(layer, plan.splitters);
      showWorkspace(n, anim);
      if (changed.length) setTimeout(() => handlers.onResized(changed), anim ? ANIM_MS : 0);
      return changed;
    }

    // 重新播放一个只播一次的动画类。
    function replay(el, cls) { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); }

    // 放一个窗口：直接放到新矩形，再用 transform 从旧矩形过渡回来（FLIP：内容只重排一次，动画中只合成不重排）。
    function place(id, r, layer, { anim, changed, z }) {
      const el = handlers.frameOf(id);
      const fresh = !el.isConnected || el.parentElement !== layer;
      if (fresh) layer.appendChild(el);
      if (el.classList.contains('sheet')) { el.classList.remove('sheet'); last.delete(id); }
      const old = last.get(id);
      el.style.zIndex = String(z);
      if (same(old, r) && !fresh) return;
      Object.assign(el.style, { left: r.x + 'px', top: r.y + 'px', width: r.w + 'px', height: r.h + 'px' });
      changed.push(id);  // 换了父元素（移到别的工作区）也会丢滚动位置，同样通知
      last.set(id, r);
      if (!anim) return;
      if (!old || fresh) { replay(el, 'win-enter'); return; }
      el.style.transition = 'none';
      el.style.transformOrigin = '0 0';
      el.style.transform = `translate(${old.x - r.x}px, ${old.y - r.y}px) scale(${old.w / r.w}, ${old.h / r.h})`;
      void el.offsetWidth;
      el.style.transition = '';
      el.style.transform = '';
    }

    // 手机的底部面板：位置与尺寸交给 CSS（.win.sheet 贴底、跟随键盘），从下方滑入。
    function placeSheet(id, layer) {
      const el = handlers.frameOf(id);
      if (el.parentElement !== layer) layer.appendChild(el);
      if (el.classList.contains('sheet')) return;
      last.delete(id);
      for (const k of ['left', 'top', 'width', 'height', 'zIndex', 'transform']) el.style[k] = '';
      el.classList.add('sheet');
      if (!reduced()) replay(el, 'sheet-enter');
    }

    // 关窗：缩小淡出后移除。
    function remove(id, el) {
      last.delete(id);
      if (reduced() || !el.isConnected || el.classList.contains('behind')) { el.remove(); return; }
      el.classList.add(el.classList.contains('sheet') ? 'sheet-leave' : 'win-leave');
      setTimeout(() => el.remove(), 200);
    }

    // 切工作区：新旧两层横向滑动（编号大的在右）。
    function showWorkspace(n, anim) {
      if (shownWs === n) return;
      const prev = shownWs == null ? null : layerOf(shownWs);
      const cur = layerOf(n);
      const forward = shownWs == null || n > shownWs;
      cur.classList.remove('off', 'slide-out-l', 'slide-out-r');
      cur.inert = false;
      if (prev) {
        prev.inert = true;
        if (anim) {
          prev.classList.add(forward ? 'slide-out-l' : 'slide-out-r');
          cur.classList.add(forward ? 'slide-in-r' : 'slide-in-l');
          // 动画结束时若又切回了旧工作区（连续快速切换），不能再把它藏起来。
          setTimeout(() => {
            prev.classList.remove('slide-out-l', 'slide-out-r');
            cur.classList.remove('slide-in-r', 'slide-in-l');
            if (layerOf(shownWs) !== prev) prev.classList.add('off');
          }, ANIM_MS + 40);
        } else prev.classList.add('off');
      }
      shownWs = n;
    }

    // ---------------------------------------------------------------- 分隔条
    const splitOf = new WeakMap();   // 分隔条元素 → 当前的版面数据
    function drawSplitters(layer, splitters) {
      // 个数与方向没变时沿用原有元素（拖动中每帧都会走到这里）。
      const old = [...layer.querySelectorAll(':scope > .split')];
      const reuse = old.length === splitters.length && splitters.every((s, i) =>
        old[i].classList.contains(s.split) && old[i].dataset.path === (s.tablet ? undefined : String(s.path)));
      if (!reuse) old.forEach((el) => el.remove());
      for (const [i, s] of splitters.entries()) {
        if (reuse) {
          splitOf.set(old[i], s);
          Object.assign(old[i].style, { left: s.rect.x + 'px', top: s.rect.y + 'px', width: s.rect.w + 'px', height: s.rect.h + 'px' });
          continue;
        }
        const el = document.createElement('div');
        splitOf.set(el, s);
        el.className = 'split ' + s.split;
        if (!s.tablet) el.dataset.path = s.path;
        Object.assign(el.style, { left: s.rect.x + 'px', top: s.rect.y + 'px', width: s.rect.w + 'px', height: s.rect.h + 'px' });
        el.addEventListener('pointerdown', (ev) => dragSplit(ev, splitOf.get(el)));
        el.addEventListener('dblclick', () => setRatio(splitOf.get(el), 0.5));
        layer.appendChild(el);
      }
    }
    // 拖分隔条：监听挂在 window 上。
    // 拖动中每帧只按最新比例重画本工作区（不改壳的布局状态、不保存）；松手时交给 setRatio 一次，再通知拖动中变过尺寸的窗口。
    function dragSplit(ev, s) {
      const box = desk.getBoundingClientRect();
      const cls = s.split === 'h' ? 'drag-h' : 'drag-v';
      const resized = new Set();
      let ratio = null;
      const preview = () => {
        if (s.tablet) liveTablet = Math.min(0.75, Math.max(0.25, ratio));
        const next = s.tablet ? state : C.updateWorkspace(state, state.active, (ws) => C.setRatio(ws, s.path, ratio));
        for (const id of render(next, { animate: false })) resized.add(id);
      };
      document.body.classList.add(cls);
      track(ev, (dx, dy, e) => {
        const r = s.area;
        ratio = s.split === 'h' ? (e.clientX - box.left - r.x - GAP_IN / 2) / (r.w - GAP_IN)
          : (e.clientY - box.top - r.y - GAP_IN / 2) / (r.h - GAP_IN);
        preview();
      }, () => {
        document.body.classList.remove(cls);
        liveTablet = null;
        if (ratio === null) return;
        setRatio(s, ratio);
        if (resized.size) handlers.onResized([...resized]);
      }, s.split === 'h' ? 'col-resize' : 'row-resize');
    }
    function setRatio(s, ratio) {
      if (!s.tablet) { handlers.onRatio(s.path, ratio); return; }
      handlers.onTabletRatio(Math.min(0.75, Math.max(0.25, ratio)));
    }

    // ---------------------------------------------------------------- 指针：焦点、拖标题栏（停靠 / 浮动 / 移到工作区）、缩放浮动窗
    desk.addEventListener('pointerdown', (ev) => {
      const win = ev.target.closest('.win');
      if (!win || win.classList.contains('win-leave')) return;
      handlers.onFocus(win.dataset.id);
      if (handlers.mode() !== 'desk') return;  // 手机、平板：点按只给焦点，不拖动停靠（§7）
      const floating = win.classList.contains('floating');
      const main = handlers.isMainMod(ev);
      if (ev.button === 2 && main && floating) { startResize(ev, win, 'se'); return; }
      if (ev.button !== 0) return;
      const edge = ev.target.closest('.win-edge');
      if (edge && floating) { startResize(ev, win, edge.dataset.edge); return; }
      const onHead = ev.target.closest('.win-head') && !ev.target.closest('button, select, input, a, .seg, .picker');
      if (onHead || main) startDrag(ev, win, floating);
    }, true);
    desk.addEventListener('contextmenu', (ev) => { if (handlers.isMainMod(ev)) ev.preventDefault(); });

    // 跟手拖动：移动超过 4 px 才算拖动（标题栏的单击、双击照常）；松手时 onUp(e, moved)。
    // 拖动期间不许选中文字（指针扫过正文时浏览器会拉出一大片选区），开始时清掉已有选区。
    // onMove 每帧至多一次，松手前补上最后一次。拖动中的指针样式与“正文不响应指针”由一层透明遮罩承担：
    // cursor、pointer-events、user-select 都会继承，写在 body 上会让全部窗口的元素重算样式，起手和松手各卡一下。
    const noSelect = (e) => e.preventDefault();
    const shield = document.createElement('div');
    shield.className = 'drag-shield';
    function track(ev, onMove, onUp, cursor = '') {
      if (ev.pointerType === 'mouse') ev.preventDefault();
      const x0 = ev.clientX;
      const y0 = ev.clientY;
      let moved = false;
      let latest = null;
      let frame = 0;
      const flush = () => {
        cancelAnimationFrame(frame);
        frame = 0;
        const e = latest;
        latest = null;
        if (e) onMove(e.clientX - x0, e.clientY - y0, e);
      };
      window.getSelection().removeAllRanges();
      document.addEventListener('selectstart', noSelect);
      const move = (e) => {
        if (!moved && Math.hypot(e.clientX - x0, e.clientY - y0) < 4) return;
        if (!moved) {
          document.body.classList.add('wm-dragging');
          shield.style.cursor = cursor;
          document.body.appendChild(shield);
        }
        moved = true;
        latest = e;
        if (!frame) frame = requestAnimationFrame(flush);
      };
      const up = (e) => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        document.removeEventListener('selectstart', noSelect);
        flush();
        shield.remove();
        document.body.classList.remove('wm-dragging');
        onUp(e, moved);
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    }
    const rectOf = (el) => ({ x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight });

    // 拖动开始时记下可停靠的平铺窗矩形（拖动期间不变），之后按坐标判断，不必逐帧对整篇正文做命中测试。
    function dropTargets(win) {
      return [...win.parentElement.querySelectorAll(':scope > .win:not(.behind):not(.floating):not(.win-leave)')]
        .filter((el) => el !== win).map((el) => ({ el, r: rectOf(el) }));
    }
    const within = (r, x, y) => x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h;

    // 指针下的落点：工作区栏的编号、另一个平铺窗（含停靠方位）或空处。
    function dropAt(e, box, targets, own) {
      const x = e.clientX - box.left;
      const y = e.clientY - box.top;
      if (!within({ x: 0, y: 0, w: box.width, h: box.height }, x, y)) {
        const ws = document.elementsFromPoint(e.clientX, e.clientY).map((el) => el.closest('#ws-list [data-ws]')).find(Boolean);
        return ws ? { ws: +ws.dataset.ws, el: ws } : { inside: false };
      }
      const hit = targets.find((t) => within(t.r, x, y));
      if (!hit) return { inside: within(own, x, y) };
      const { el: target, r } = hit;
      const dx = (x - r.x) / r.w - 0.5;
      const dy = (y - r.y) / r.h - 0.5;
      const side = Math.abs(dx) < 0.2 && Math.abs(dy) < 0.2 ? 'c' : (Math.abs(dx) > Math.abs(dy) ? (dx < 0 ? 'l' : 'r') : (dy < 0 ? 'u' : 'd'));
      return { target, side };
    }

    // 停靠预览：目标窗口的对应半区（中间为整窗，表示交换）。
    const preview = document.createElement('div');
    preview.className = 'dock-preview';
    function showPreview(drop) {
      if (!drop || !drop.target) { preview.remove(); return; }
      const t = rectOf(drop.target);
      const half = { l: { w: t.w / 2 }, r: { x: t.x + t.w / 2, w: t.w / 2 }, u: { h: t.h / 2 }, d: { y: t.y + t.h / 2, h: t.h / 2 }, c: {} }[drop.side];
      const r = { ...t, ...half };
      Object.assign(preview.style, { left: r.x + 'px', top: r.y + 'px', width: r.w + 'px', height: r.h + 'px' });
      preview.classList.toggle('swap', drop.side === 'c');
      if (preview.parentElement !== drop.target.parentElement) drop.target.parentElement.appendChild(preview);
    }
    // 工作区编号的落点提示：能放的高亮；别的论文的工作区标“不可放”（drop-deny，CSS 显示该工作区的论文）。
    let wsHover = null;
    function markWs(drop, id) {
      const el = drop && drop.el ? drop.el : null;
      if (wsHover === el) return;
      if (wsHover) wsHover.classList.remove('drop-target', 'drop-deny');
      wsHover = el;
      if (el) el.classList.add(handlers.canMoveTo(id, drop.ws) ? 'drop-target' : 'drop-deny');
    }

    // 拖标题栏：浮动窗跟手移动；平铺窗显示停靠预览。松手：落在工作区编号上 → 移过去；平铺窗落在另一平铺窗上 → 停靠或交换；
    // 平铺窗落在空处 → 变为浮动窗（放在松手处）。
    function startDrag(ev, win, floating) {
      const id = win.dataset.id;
      const r0 = rectOf(win);
      const box = desk.getBoundingClientRect();
      const targets = dropTargets(win);
      let r = r0;
      let drop = null;
      track(ev, (dx, dy, e) => {
        if (floating) r = { ...r0, x: r0.x + dx, y: r0.y + dy };
        drop = dropAt(e, box, targets, r);
        markWs(drop, id);
        if (floating) {
          // 只移动合成层，松手才改位置，内容不重绘
          Object.assign(win.style, { transition: 'none', willChange: 'transform', transform: `translate(${dx}px, ${dy}px)` });
        } else {
          win.classList.add('dragging');
          showPreview(drop);
        }
      }, (e, moved) => {
        win.classList.remove('dragging');
        preview.remove();
        markWs(null);
        if (!moved) return;
        if (floating) {
          Object.assign(win.style, { left: r.x + 'px', top: r.y + 'px', transform: '', willChange: '' });
          void win.offsetWidth;
          win.style.transition = '';
        }
        if (drop && drop.ws) { if (handlers.canMoveTo(id, drop.ws)) handlers.onMoveToWs(id, drop.ws); return; }
        if (floating) { commitFloat(win, r); return; }
        if (drop && drop.target) { handlers.onDock(id, drop.target.dataset.id, drop.side); return; }
        if (drop && drop.inside) return;
        const w = Math.max(MIN_W, r0.w * 0.7);
        const h = Math.max(MIN_H, r0.h * 0.7);
        handlers.onFloatAt(id, { x: e.clientX - box.left - w / 2, y: Math.max(GAP_OUT, e.clientY - box.top - 12), w, h });
      });
    }

    // 缩放浮动窗：edge 为 n s e w ne nw se sw（拖边与角；mainMod+右键为 se）。
    function startResize(ev, win, edge) {
      const r0 = rectOf(win);
      let r = r0;
      // 与拖分隔条同样处理：拖动中只重排看得见的行，松手后通知窗口整篇重排。
      const cls = /[ew]/.test(edge) ? 'drag-h' : 'drag-v';
      track(ev, (dx, dy) => {
        document.body.classList.add(cls);
        r = { ...r0 };
        if (edge.includes('e')) r.w = Math.max(MIN_W, r0.w + dx);
        if (edge.includes('s')) r.h = Math.max(MIN_H, r0.h + dy);
        if (edge.includes('w')) { r.w = Math.max(MIN_W, r0.w - dx); r.x = r0.x + r0.w - r.w; }
        if (edge.includes('n')) { r.h = Math.max(MIN_H, r0.h - dy); r.y = r0.y + r0.h - r.h; }
        Object.assign(win.style, { left: r.x + 'px', top: r.y + 'px', width: r.w + 'px', height: r.h + 'px' });
      }, (e, moved) => {
        document.body.classList.remove(cls);
        if (!moved) return;
        commitFloat(win, r);
        handlers.onResized([win.dataset.id]);
      }, getComputedStyle(win.querySelector(`.win-edge[data-edge="${edge}"]`)).cursor);
    }
    function commitFloat(win, r) {
      last.set(win.dataset.id, r);
      handlers.onFloatRect(win.dataset.id, r);
    }

    // 工作区换了编号（拖动调整顺序）：各工作区的图层随内容改号，窗口留在原图层里，不重排、不丢滚动位置。
    function renumber(order) {
      for (const map of [layers, recent]) {
        const old = new Map(map);
        map.clear();
        order.forEach((src, i) => { if (old.has(src)) map.set(i + 1, old.get(src)); });
      }
      for (const [n, el] of layers) el.dataset.ws = String(n);
    }

    return { render, remove, area, gap: GAP_IN, layerOf, renumber,
      isVisible: (id) => visible.has(id),
      side: (id) => tabletSides.charAt([...visible].indexOf(id)) || '',
    };
  }

  root.WmView = Object.freeze({ mount });
})(window);
