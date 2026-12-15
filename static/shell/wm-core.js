// 平铺窗口管理器核心（纯函数，不碰 DOM）。设计见 static/DESIGN.md 第 2 节。
// 状态：WmState = { version, active, nextId, windows: {id: {app, state}}, workspaces: {n: Workspace} }
//       Workspace = { tree, floats: [{id, x, y, w, h}], focus, fullscreen, paper }（paper：工作区绑定的论文，见 §2.3）
//       Node = { win } | { split: 'h' | 'v', ratio, a, b }   h：左右切（a 在左）；v：上下切（a 在上）
// 所有操作返回新对象，不改入参。
'use strict';
(function (root) {
  const VERSION = 2;
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  // ---------------------------------------------------------------- 状态
  const emptyWorkspace = () => ({ tree: null, floats: [], focus: null, fullscreen: null, paper: null });
  const emptyState = () => ({ version: VERSION, active: 1, nextId: 1, windows: {}, workspaces: { 1: emptyWorkspace() } });

  function serialize(state) { return JSON.stringify(state); }
  function deserialize(text) {
    try {
      const state = JSON.parse(text);
      return state && state.version === VERSION ? state : emptyState();
    } catch { return emptyState(); }
  }

  // ---------------------------------------------------------------- 树的查询
  function tiledIds(node) {
    if (!node) return [];
    return node.win ? [node.win] : [...tiledIds(node.a), ...tiledIds(node.b)];
  }
  const allIds = (ws) => [...tiledIds(ws.tree), ...ws.floats.map((f) => f.id)];
  const isFloating = (ws, id) => ws.floats.some((f) => f.id === id);
  function workspaceOf(state, id) {
    for (const [n, ws] of Object.entries(state.workspaces)) if (allIds(ws).includes(id)) return +n;
    return null;
  }

  // 把树上满足 test 的叶换成 fn(叶) 的结果（返回 null 表示删掉该叶，兄弟顶替父结点）。
  function mapLeaf(node, test, fn) {
    if (!node) return null;
    if (node.win) return test(node) ? fn(node) : node;
    const a = mapLeaf(node.a, test, fn);
    const b = mapLeaf(node.b, test, fn);
    if (!a) return b;
    if (!b) return a;
    return { ...node, a, b };
  }

  // ---------------------------------------------------------------- 几何
  // 树 → 每个窗口的矩形与每条分隔条的位置。切口两侧各让半个 gap。
  function layout(tree, area, gap = 0) {
    const rects = new Map();
    const splitters = [];
    const walk = (node, r, path) => {
      if (!node) return;
      if (node.win) { rects.set(node.win, r); return; }
      const [ra, rb, line] = cut(r, node.split, node.ratio, gap);
      splitters.push({ path, split: node.split, rect: line, area: r });
      walk(node.a, ra, path + 'a');
      walk(node.b, rb, path + 'b');
    };
    walk(tree, area, '');
    return { rects, splitters };
  }
  function cut(r, split, ratio, gap) {
    if (split === 'h') {
      const wa = (r.w - gap) * ratio;
      return [{ x: r.x, y: r.y, w: wa, h: r.h }, { x: r.x + wa + gap, y: r.y, w: r.w - gap - wa, h: r.h },
        { x: r.x + wa, y: r.y, w: gap, h: r.h }];
    }
    const ha = (r.h - gap) * ratio;
    return [{ x: r.x, y: r.y, w: r.w, h: ha }, { x: r.x, y: r.y + ha + gap, w: r.w, h: r.h - gap - ha },
      { x: r.x, y: r.y + ha, w: r.w, h: gap }];
  }

  // 工作区里所有窗口的矩形：平铺的按树算，浮动的取自身矩形。
  function rectsOf(ws, area, gap) {
    const rects = layout(ws.tree, area, gap).rects;
    for (const f of ws.floats) rects.set(f.id, { x: f.x, y: f.y, w: f.w, h: f.h });
    return rects;
  }

  // ---------------------------------------------------------------- 平铺层
  // dwindle 插入：焦点叶一分为二，新窗口在 b 侧；方向缺省按焦点叶的长宽比（宽 ≥ 高 → 左右切）。
  function insertTiled(ws, id, area, { dir = null, gap = 0 } = {}) {
    const next = clone(ws);
    const leaf = { win: id };
    const ids = tiledIds(ws.tree);
    if (!ids.length) { next.tree = leaf; next.focus = id; return next; }
    const target = ids.includes(ws.focus) ? ws.focus : ids[ids.length - 1];
    const r = layout(ws.tree, area, gap).rects.get(target);
    const split = dir || (r.w >= r.h ? 'h' : 'v');
    next.tree = mapLeaf(ws.tree, (n) => n.win === target, (n) => ({ split, ratio: 0.5, a: n, b: leaf }));
    next.focus = id;
    return next;
  }

  // 第一个叶（被删叶的兄弟顶替后，焦点移到它的第一个叶）。
  const firstLeaf = (node) => (node.win ? node.win : firstLeaf(node.a));

  // 删掉窗口所在叶：返回 { tree, sibling }，sibling 是顶替父结点的子树；id 不在此子树时返回 null。
  function cutLeaf(node, id) {
    if (!node || node.win) return node && node.win === id ? { tree: null, sibling: null } : null;
    if (node.a.win === id) return { tree: node.b, sibling: node.b };
    if (node.b.win === id) return { tree: node.a, sibling: node.a };
    const left = cutLeaf(node.a, id);
    if (left) return { tree: { ...node, a: left.tree }, sibling: left.sibling };
    const right = cutLeaf(node.b, id);
    return right ? { tree: { ...node, b: right.tree }, sibling: right.sibling } : null;
  }

  function removeWindow(ws, id) {
    const next = clone(ws);
    const { tree, sibling } = cutLeaf(next.tree, id) || { tree: next.tree, sibling: null };
    next.tree = tree;
    next.floats = next.floats.filter((f) => f.id !== id);
    if (next.fullscreen === id) next.fullscreen = null;
    if (next.focus === id) {
      const top = next.floats[next.floats.length - 1];
      next.focus = sibling ? firstLeaf(sibling) : (tree ? firstLeaf(tree) : (top ? top.id : null));
    }
    return next;
  }

  function swapWindows(ws, a, b) {
    const next = clone(ws);
    next.tree = mapLeaf(next.tree, (n) => n.win === a || n.win === b, (n) => ({ win: n.win === a ? b : a }));
    return next;
  }

  // 按路径找结点并替换（路径：'' 根，'a' / 'b' 逐层往下）。
  function mapPath(node, path, fn) {
    if (!path) return fn(node);
    const side = path[0];
    return { ...node, [side]: mapPath(node[side], path.slice(1), fn) };
  }
  function setRatio(ws, path, ratio) {
    const next = clone(ws);
    next.tree = mapPath(next.tree, path, (n) => ({ ...n, ratio: clamp(ratio, 0.1, 0.9) }));
    return next;
  }

  // 焦点叶所在结点的路径（父结点路径即去掉最后一位）。
  function pathOf(node, id, path = '') {
    if (!node) return null;
    if (node.win) return node.win === id ? path : null;
    return pathOf(node.a, id, path + 'a') ?? pathOf(node.b, id, path + 'b');
  }
  function toggleSplit(ws, id) {
    const path = pathOf(ws.tree, id);
    if (!path) return ws;  // 根叶或不在树上：没有可切换的分割
    const next = clone(ws);
    next.tree = mapPath(next.tree, path.slice(0, -1), (n) => ({ ...n, split: n.split === 'h' ? 'v' : 'h' }));
    return next;
  }

  // ---------------------------------------------------------------- 焦点
  function focusWindow(ws, id) {
    const next = clone(ws);
    next.focus = id;
    const i = next.floats.findIndex((f) => f.id === id);
    if (i >= 0) next.floats.push(next.floats.splice(i, 1)[0]);  // 浮动窗置顶
    if (next.fullscreen && next.fullscreen !== id) next.fullscreen = null;
    return next;
  }

  // 方向焦点：在 dir 方向上、垂直轴与当前窗口有重叠的窗口里，取边距最近的；距离相同取重叠多的。
  function neighbor(ws, id, dir, area, gap = 0) {
    const rects = rectsOf(ws, area, gap);
    const cur = rects.get(id);
    if (!cur) return null;
    let best = null;
    for (const [other, r] of rects) {
      if (other === id) continue;
      const dist = edgeDistance(cur, r, dir);
      const overlap = axisOverlap(cur, r, dir);
      if (dist < -1 || overlap <= 0) continue;
      if (!best || dist < best.dist - 1 || (Math.abs(dist - best.dist) <= 1 && overlap > best.overlap)) {
        best = { id: other, dist, overlap };
      }
    }
    return best ? best.id : null;
  }
  function edgeDistance(a, b, dir) {
    if (dir === 'l') return a.x - (b.x + b.w);
    if (dir === 'r') return b.x - (a.x + a.w);
    if (dir === 'u') return a.y - (b.y + b.h);
    return b.y - (a.y + a.h);
  }
  function axisOverlap(a, b, dir) {
    if (dir === 'l' || dir === 'r') return Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    return Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
  }

  // ---------------------------------------------------------------- 浮动与全屏
  // 平铺 → 浮动：取原位置缩到 70% 居中；浮动 → 平铺：按 dwindle 插回（以当前焦点为切分对象）。
  function toggleFloat(ws, id, area, gap = 0) {
    if (isFloating(ws, id)) {
      const without = { ...clone(ws), floats: ws.floats.filter((f) => f.id !== id) };
      const lastTiled = tiledIds(ws.tree).pop() || null;
      return insertTiled({ ...without, focus: lastTiled }, id, area, { gap });
    }
    const r = layout(ws.tree, area, gap).rects.get(id) || area;
    const next = removeWindow(ws, id);
    next.floats.push(shrink(r, 0.7));
    next.floats[next.floats.length - 1].id = id;
    next.focus = id;
    return next;
  }
  const shrink = (r, k) => ({ x: r.x + (r.w * (1 - k)) / 2, y: r.y + (r.h * (1 - k)) / 2, w: r.w * k, h: r.h * k });

  function toggleFullscreen(ws, id) {
    return { ...clone(ws), fullscreen: ws.fullscreen === id ? null : id, focus: id };
  }

  function moveFloat(ws, id, rect) {
    const next = clone(ws);
    next.floats = next.floats.map((f) => (f.id === id ? { id, x: rect.x, y: rect.y, w: rect.w, h: rect.h } : f));
    return next;
  }

  // 停靠（鼠标拖标题栏）：把窗口从原处摘下，贴到目标平铺窗的 side 一侧（l r u d，目标一分为二）；side 为 'c' 时两者交换。
  function dockWindow(ws, id, target, side) {
    if (id === target) return ws;
    if (side === 'c') return isFloating(ws, id) ? ws : swapWindows(ws, id, target);
    const next = removeWindow(ws, id);
    const split = side === 'l' || side === 'r' ? 'h' : 'v';
    const first = side === 'l' || side === 'u';
    next.tree = mapLeaf(next.tree, (n) => n.win === target, (n) => ({ split, ratio: 0.5, a: first ? { win: id } : n, b: first ? n : { win: id } }));
    next.focus = id;
    return next;
  }

  // 平铺窗拖到空处：变为浮动窗，放在给定矩形。
  function floatWindow(ws, id, rect) {
    const next = removeWindow(ws, id);
    next.floats.push({ id, x: rect.x, y: rect.y, w: rect.w, h: rect.h });
    next.focus = id;
    return next;
  }

  // ---------------------------------------------------------------- 窗口与工作区
  // 新开窗口：平铺时以当前焦点为切分对象；浮动时 rect 缺省为工作区中央 60%。
  function openWindow(state, app, appState, { area, gap = 0, float = false, rect = null, dir = null } = {}) {
    const next = clone(state);
    const id = 'w' + next.nextId;
    next.nextId += 1;
    next.windows[id] = { app, state: appState };
    const ws = next.workspaces[next.active] || emptyWorkspace();
    if (float) {
      const f = rect || shrink(area, 0.6);
      next.workspaces[next.active] = { ...ws, floats: [...ws.floats, { id, x: f.x, y: f.y, w: f.w, h: f.h }], focus: id, fullscreen: null };
    } else {
      next.workspaces[next.active] = { ...insertTiled(ws, id, area, { dir, gap }), fullscreen: null };
    }
    return { state: next, id };
  }

  function closeWindow(state, id) {
    const n = workspaceOf(state, id);
    const next = clone(state);
    delete next.windows[id];
    if (n != null) next.workspaces[n] = removeWindow(state.workspaces[n], id);
    return next;
  }

  // 关闭整个工作区 n：窗口（平铺、浮动、全屏）连同论文绑定一并清掉，回到空工作区。
  function closeWorkspace(state, n) {
    const next = clone(state);
    for (const id of allIds(state.workspaces[n] || emptyWorkspace())) delete next.windows[id];
    next.workspaces[n] = emptyWorkspace();
    return next;
  }

  function switchWorkspace(state, n) {
    const next = clone(state);
    next.active = n;
    if (!next.workspaces[n]) next.workspaces[n] = emptyWorkspace();
    return next;
  }

  // ---------------------------------------------------------------- 工作区与论文
  // 窗口所属论文即应用状态里的 pid（文档类窗口有；帮助、设置、简报阅读等没有，可放在任何工作区）。
  const paperOfWindow = (state, id) => {
    const pid = (state.windows[id].state || {}).pid || null;
    return pid && pid !== '_briefs' ? pid : null;
  };
  const paperOf = (state, n) => (state.workspaces[n] || {}).paper || null;
  function canMoveTo(state, id, n) {
    const pid = paperOfWindow(state, id);
    return !pid || !paperOf(state, n) || paperOf(state, n) === pid;
  }
  function setPaper(state, n, pid) {
    const next = clone(state);
    next.workspaces[n] = { ...(next.workspaces[n] || emptyWorkspace()), paper: pid };
    return next;
  }

  // 移到工作区 n：保持原形态（平铺 / 浮动），在目标工作区获得焦点，并跟到目标工作区（Hyprland 的 movetoworkspace）。
  // 别的论文的工作区不收；未选论文的工作区随之绑定为窗口的论文。
  function moveToWorkspace(state, id, n, area, gap = 0) {
    const from = workspaceOf(state, id);
    if (from == null || from === n || !canMoveTo(state, id, n)) return state;
    const src = state.workspaces[from];
    const float = src.floats.find((f) => f.id === id);
    const next = clone(state);
    next.workspaces[from] = removeWindow(src, id);
    const dst = next.workspaces[n] || emptyWorkspace();
    next.workspaces[n] = float
      ? { ...dst, floats: [...dst.floats, { ...float }], focus: id, fullscreen: null }
      : { ...insertTiled(dst, id, area, { gap }), fullscreen: null };
    next.workspaces[n].paper = paperOf(state, n) || paperOfWindow(state, id);
    next.active = n;
    return next;
  }

  // 调整工作区顺序：把工作区 from 整个（窗口、论文、布局）挪到编号 to，中间的依次让位；编号 1..count 本身不变。
  // 当前工作区跟着内容走。
  // order[k-1] = 挪动后编号 k 原来的编号。
  function workspaceOrder(from, to, count = 9) {
    const order = Array.from({ length: count }, (_, i) => i + 1);
    order.splice(to - 1, 0, ...order.splice(from - 1, 1));
    return order;
  }
  function moveWorkspace(state, from, to, count = 9) {
    if (from === to) return state;
    const next = clone(state);
    const order = workspaceOrder(from, to, count);
    const old = next.workspaces;
    next.workspaces = {};
    order.forEach((src, i) => { if (old[src]) next.workspaces[i + 1] = old[src]; });
    next.active = order.indexOf(state.active) + 1 || state.active;
    return next;
  }

  // 改某个工作区（便于渲染层写 state = update(state, n, ws => …)）。
  function updateWorkspace(state, n, fn) {
    const next = clone(state);
    next.workspaces[n] = fn(next.workspaces[n] || emptyWorkspace());
    return next;
  }

  root.WmCore = Object.freeze({
    VERSION, emptyState, emptyWorkspace, serialize, deserialize,
    tiledIds, allIds, isFloating, workspaceOf, pathOf,
    layout, rectsOf, insertTiled, removeWindow, swapWindows, setRatio, toggleSplit,
    focusWindow, neighbor, moveWorkspace, workspaceOrder, toggleFloat, toggleFullscreen, moveFloat, dockWindow, floatWindow,
    openWindow, closeWindow, closeWorkspace, switchWorkspace, moveToWorkspace, updateWorkspace,
    paperOfWindow, paperOf, canMoveTo, setPaper,
  });
})(typeof window !== 'undefined' ? window : globalThis);
