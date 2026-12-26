// 平铺窗口壳：应用注册、窗口实例、持久化、快捷键分发、启动器、引用路由、顶栏。设计见 static/DESIGN.md。
// 加载顺序（index.html，均 defer）：wm-core → wm-keys → wm-view → shell → doc-render → 文档扩展 → 应用。
// 应用与扩展在各自脚本里登记（Tiling.app / Tiling.docExt），DOMContentLoaded 时壳启动。
'use strict';
(function () {
  const C = window.WmCore;
  const K = window.WmKeys;
  const $ = (sel, root = document) => root.querySelector(sel);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const APPS = new Map();
  const EXTS = [];
  const STORE_KEY = 'tiling';

  // ---------------------------------------------------------------- 登记
  // 应用：依赖的服务端插件（spec.plugin）未启用时不登记，启动器里也就没有它。
  function app(name, spec) { if (!spec.plugin || enabledPlugins().has(spec.plugin)) APPS.set(name, { name, ...spec }); }
  // 文档扩展：名字即服务端插件名，插件未启用时不加载。
  const readers = new Map([['document', EXTS]]);
  function readerExt(surface, owner, spec) {
    if (!enabledPlugins().has(owner)) return;
    const list = readers.get(surface) || [];
    const name = spec.name || owner;
    if (list.some((x) => x.name === name)) throw new Error(`阅读扩展重名：${surface}/${name}`);
    const entry = { ...spec, name, owner };
    list.push(entry);
    readers.set(surface, list);
    return () => { const i = list.indexOf(entry); if (i >= 0) list.splice(i, 1); };
  }
  function docExt(name, spec) { return readerExt('document', name, spec); }
  function capabilities(parts) {
    const map = Object.create(null);
    for (const part of parts) {
      for (const [key, value] of Object.entries(part.provides || {})) {
        if (key in map) throw new Error(`阅读能力重名：${key}`);
        map[key] = value;
      }
    }
    return map;
  }
  function attachReader(surface, view) {
    const parts = [];
    const destroy = () => { for (const p of parts.splice(0).reverse()) p.destroy?.(); };
    try {
      for (const name of [].concat(surface)) {
        for (const ext of readers.get(name) || []) parts.push(ext.attach?.(view) || {});
      }
      const provided = capabilities(parts);
      return {
        part: (key) => provided[key] ?? null,
        call: (hook, ...args) => parts.map((p) => p[hook]?.(...args)),
        destroy,
      };
    } catch (err) { destroy(); throw err; }
  }
  function enabledPlugins() {
    const meta = document.querySelector('meta[name="marglot-plugins"]');
    return new Set(((meta && meta.content) || '').split(/\s+/).filter(Boolean));
  }

  // ---------------------------------------------------------------- 共享服务（env）
  const prefs = {
    get(key, fallback) {
      try { const v = localStorage.getItem('paper-review:' + key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
    },
    set(key, value) { try { localStorage.setItem('paper-review:' + key, JSON.stringify(value)); } catch { /* 浏览器禁用存储时忽略 */ } },
  };

  // retries：只给幂等请求（带 client_request_id 的新建批注、追问）用；超时或网络错误时用同一个 body 重试。
  async function api(path, { method = 'GET', body, retries = 0, timeoutMs = 0, signal } = {}) {
    const opts = { method, headers: {}, signal };
    if (method !== 'GET') {
      opts.headers['X-Paper-Review'] = '1';
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body || {});
    }
    let res;
    for (let attempt = 0; ; attempt += 1) {
      const ctrl = timeoutMs ? new AbortController() : null;
      const cancel = () => ctrl?.abort();
      signal?.throwIfAborted?.();
      if (ctrl) signal?.addEventListener('abort', cancel, { once: true });
      const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
      try {
        res = await fetch('api/' + path, ctrl ? { ...opts, signal: ctrl.signal } : opts);
        break;
      } catch (err) {
        if (signal?.aborted) throw err;
        if (attempt >= retries) {
          const e = new Error(ctrl && ctrl.signal.aborted ? '请求超时，请检查网络后重试' : `网络错误：${err.message}`);
          e.network = true;  // 离线草稿据此判断
          throw e;
        }
        await new Promise((r) => setTimeout(r, 500 * (attempt + 1)));
      } finally {
        if (timer) clearTimeout(timer);
        if (ctrl) signal?.removeEventListener('abort', cancel);
      }
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const e = new Error((data && data.detail) || `${res.status} ${res.statusText}`);
      e.status = res.status;
      throw e;
    }
    return data;
  }

  // 壳内事件：'focus'（焦点窗口变了，参数为窗口编号）、'review'（批注 / 已读变了，见 review.js）、'progress'（阅读进度变了）、
  // 'doc-select'（窗内切换文档）、'doc'（阅读窗口 { id, kind: render | scroll | view | filter }，目录、PDF 等配套应用据此跟随）、
  // 'reload'（{ pid, doc }：该文档要重新载入，如重新解析之后、点了更新提示条）、'evidence'（{ pid }：证据数据变了）、
  // 'wm'（布局变了）、'mode'（形态变了）、'dpr'（屏幕像素比变了）、'ready'（壳启动完毕，遥控据此连接）。
  const listeners = new Map();
  function on(name, fn) {
    if (!listeners.has(name)) listeners.set(name, new Set());
    listeners.get(name).add(fn);
    return () => listeners.get(name).delete(fn);
  }
  function emit(name, data) { for (const fn of listeners.get(name) || []) fn(data); }

  // 同一论文的文档清单、同一文档的 /document 只请求一次，多个窗口共用。
  const cache = new Map();
  const once = (key, fn) => { if (!cache.has(key)) cache.set(key, fn().catch((err) => { cache.delete(key); throw err; })); return cache.get(key); };
  const docsOf = (pid) => once('docs:' + pid, () => api(`papers/${pid}/docs`).then((d) => d.docs));
  // base：对比基准（缺省为后端默认）；不同基准是不同的载入结果。
  function fetchDocument(pid, doc, base, publication) {
    const q = new URLSearchParams();
    if (doc && (doc !== 'main' || pid === '_briefs')) q.set('doc', doc);
    if (base) q.set('base', base);
    if (publication) q.set('publication', publication);
    return api(`papers/${pid}/document?${q}`);
  }
  function loadDocument(pid, doc, base = '') {
    return once(`doc:${pid}:${doc}:${base}`, () => fetchDocument(pid, doc, base));
  }
  const refreshes = new Map();
  function refreshDocument(pid, doc, base, publication) {
    const loaded = `doc:${pid}:${doc}:${base}`;
    const key = `${loaded}:${publication}`;
    if (!refreshes.has(key)) {
      cache.delete(loaded);
      cache.delete('docs:' + pid);
      refreshes.set(key, fetchDocument(pid, doc, base, publication).finally(() => refreshes.delete(key)));
    }
    return refreshes.get(key);
  }
  // 重新载入一篇文档（doc 为空时是这篇论文的全部文档）：丢掉缓存，打开着它的窗口收到 'reload' 后重载。
  function reloadDoc(pid, doc = '') {
    for (const key of [...cache.keys()]) {
      if (key === 'docs:' + pid || key.startsWith(`doc:${pid}:${doc ? doc + ':' : ''}`)) cache.delete(key);
    }
    emit('reload', { pid, doc });
  }

  // 时间：月-日 时:分（接口给秒或 ISO 字符串）。
  function fmtTime(value) {
    if (value === null || value === undefined || value === '') return '–';
    const d = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  let toastTimer = 0;
  // action：{ label, run } 时提示末尾带一个按钮（如“撤销”），停留 8 秒；点了就收起提示并执行。
  function toast(message, error = false, action = null) {
    const t = $('#toast');
    t.textContent = message;
    t.className = error ? 'error' : '';
    if (action) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = action.label;
      b.addEventListener('click', () => { t.hidden = true; action.run(); });
      t.append(b);
    }
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, action ? 8000 : error ? 6000 : 2600);
  }

  // 单一提示框（文献引用等）：贴着元素下方，放不下时放上方。
  const tooltip = {
    show(el, html, onSelect = null) {
      const t = $('#tooltip');
      if (!onSelect && t.onclick) return;
      t.classList.toggle('interactive', !!onSelect);
      this.anchor = el;
      t.onclick = onSelect;
      t.innerHTML = html;
      t.hidden = false;
      t.scrollTop = 0;
      this.place();
    },
    place() {
      const t = $('#tooltip');
      const r = this.anchor.getBoundingClientRect();
      t.style.left = `${Math.min(Math.max(8, r.left), window.innerWidth - t.offsetWidth - 8)}px`;
      const below = r.bottom + 8;
      const above = Math.max(8, r.top - t.offsetHeight - 8);
      t.style.top = `${below + t.offsetHeight > window.innerHeight ? above : below}px`;
    },
    // 旁开时正文会自动恢复锚点。只要引用仍可见，点开的选择框就跟着它移动。
    onScroll(scroller) {
      if (!this.anchor || !scroller.contains(this.anchor)) return;
      const r = this.anchor.getBoundingClientRect();
      const box = scroller.getBoundingClientRect();
      if ($('#tooltip').onclick && r.bottom > box.top && r.top < box.bottom) this.place();
      else this.hide();
    },
    hide(hoverOnly = false) {
      const t = $('#tooltip');
      if (hoverOnly && t.onclick) return;
      this.anchor = null;
      t.onclick = null;
      t.hidden = true;
    },
  };

  document.addEventListener('pointerdown', (e) => {
    if (!e.target.closest('#tooltip') && $('#tooltip')?.onclick) tooltip.hide();
  }, true);

  // ---------------------------------------------------------------- 壳的状态
  const W = {
    state: null,          // WmState
    frames: new Map(),    // 窗口 → { el, host, inst }
    view: null,           // WmView
    papers: [],
    mainMod: 'alt',
    keymap: {},           // 用户改过的快捷键：命令 id → [组合…]（WmKeys.bindings 的 overrides）
    lastDoc: null,        // 最近获得焦点的阅读窗口
    mode: 'desk',         // 'desk' | 'tablet' | 'phone'（§7）
    sheet: null,          // 手机底部面板里的窗口 { id, temp }；temp 为面板专门开的（收起即关窗），否则是借来显示的已有窗口
  };
  const env = {
    hasLaunchIcon, api, esc, prefs, fmtTime, toast, tooltip, docsOf, loadDocument, refreshDocument, reloadDoc, on, emit, exts: EXTS, capabilities, attachReader,
    persist: () => persist(),
    plugins: enabledPlugins(),
    paperName: (pid) => paperName(pid),
    paper: () => wsPaper(),   // 当前工作区的论文（§2.3）
    review: (pid) => window.Review.of(pid, env),
    instance: (id) => (W.frames.get(id) || {}).inst || null,
    focusedDoc, isVisible, urlDoc,
    showDoc: (pid, doc, target) => showDoc(pid, doc, target),
    showApp,
    whenDoc: (pid, doc, fn) => whenDoc(pid, doc, fn),
    showNote(pid, doc, id, reply) {
      if (showDoc(pid, doc, null) === false) return false;
      whenDoc(pid, doc, (inst) => inst.win.part('notes').show(id, reply));
    },
    openLink, clickLink, copyLink, linkMenu, copyText,
    openBriefs: (opts) => openBriefs(opts),
    windows: () => windows(),
    papersInUse: () => [...new Set(WS_NUMBERS.map((n) => wsPaper(n)).filter(Boolean))],
    mode: () => W.mode,
    get mainMod() { return W.mainMod; },
    // 快捷键自定义：读当前覆盖、整条设置（null 恢复默认）、全部恢复默认；改完通知 'keymap'。
    keymap: {
      get: () => W.keymap,
      set(id, chords) {
        const next = { ...W.keymap };
        if (chords == null || K.sameBindings(chords, K.defaults(id, W.mainMod))) delete next[id];
        else next[id] = [...chords];
        setKeymap(next);
      },
      reset: () => setKeymap({}),
    },
  };
  function setKeymap(next) { W.keymap = next; prefs.set('keymap', next); emit('keymap', next); }
  const curWs = () => W.state.workspaces[W.state.active] || C.emptyWorkspace();
  const focused = () => curWs().focus;
  const wsPaper = (n = W.state.active) => C.paperOf(W.state, n);

  function load() {
    let text = null;
    try { text = localStorage.getItem('paper-review:' + STORE_KEY); } catch { /* 无存储时从空状态开始 */ }
    return text ? C.deserialize(text) : C.emptyState();
  }
  function persist() {
    for (const [id, f] of W.frames) if (f.inst && W.state.windows[id]) W.state.windows[id].state = f.inst.serialize();
    try { localStorage.setItem('paper-review:' + STORE_KEY, C.serialize(W.state)); } catch { /* 浏览器禁用存储时忽略 */ }
  }
  let saveTimer = 0;
  const saveSoon = () => { clearTimeout(saveTimer); saveTimer = setTimeout(persist, 400); };

  // 新状态生效：关掉消失的窗口，画出当前工作区，通知焦点变化，保存。
  function commit(next, { animate = true } = {}) {
    const before = focused();
    const beforePaper = wsPaper();
    W.state = next;
    // 底部面板里的窗口关掉了、成了焦点窗口或不在当前工作区了：面板随之收起。
    if (W.sheet && C.workspaceOf(next, W.sheet.id) !== next.active) W.sheet = null;
    if (W.sheet && W.sheet.id === focused()) W.sheet = null;
    for (const [id, f] of [...W.frames]) {
      if (next.windows[id]) continue;
      if (f.inst && f.inst.destroy) f.inst.destroy();
      W.view.remove(id, f.el);
      W.frames.delete(id);
    }
    W.view.render(next, { animate });
    renderBar();
    const now = focused();
    if (now && now !== before) {
      const f = W.frames.get(now);
      if (f && f.inst && f.inst.focused) f.inst.focused();
      if (next.windows[now].app === 'doc') W.lastDoc = now;
    }
    if (now !== before || wsPaper() !== beforePaper) emit('focus', now);
    emit('wm');
    persist();
  }

  // 工作区切换和全屏、平板换格均以渲染器实际显示的窗口为准。
  function isVisible(id) { return W.view.isVisible(id); }
  function focusedDoc() {
    const ids = C.allIds(curWs()).filter((id) => W.state.windows[id].app === 'doc' && isVisible(id));
    const id = [focused(), W.lastDoc].find((x) => ids.includes(x)) || ids[0];
    return id ? { id, inst: env.instance(id), side: ids.length === 2 ? W.view.side(id) : '' } : null;
  }

  // 在某文档里显示目标（提交清单、目录、批注列表的跳转）：当前工作区里已开着这篇文档的窗口就用它，否则在旁边新开。
  // target 为空时只把阅读窗口找出来或开出来（调用方等它载入后自己定位）。
  function showDoc(pid, doc, target) {
    if (dismissSheet() === false) return false;  // 手机：从面板里的目录、批注列表跳到文档，面板收起
    const matches = C.allIds(curWs()).filter((x) => {
      const s = env.instance(x)?.info?.();
      return s && s.pid === pid && s.doc === doc;
    });
    const id = matches.includes(focused()) ? focused() : matches.find(isVisible) || matches[0];
    if (!id) { openWindow({ app: 'doc', state: { pid, doc }, target }, { from: (focusedDoc() || {}).id }); return; }
    focusId(id);
    if (target) env.instance(id).open(target);
  }

  // 当前工作区里这篇文档的窗口载入好以后调用 fn(inst)（已载入则立即调用）：批注列表、证据跳到具体批注或主张时用。
  function whenDoc(pid, doc, fn) {
    const id = [focused(), ...C.allIds(curWs())].find((x) => {
      const i = env.instance(x)?.info?.();
      return i && i.pid === pid && i.doc === doc && isVisible(x);
    });
    if (!id) return;
    const inst = env.instance(id);
    if (inst.info().data) { fn(inst); return; }
    const off = on('doc', (e) => {
      if (e.kind !== 'render' || e.id !== id) return;
      off();
      if (isVisible(id) && inst.info().doc === doc) fn(inst);
    });
  }

  // 配套应用（证据等）在当前工作区只开一个：已开着就把焦点给它并在里面打开目标，否则在 from 旁边新开。
  // 手机上从窗口里发起时（from）显示在底部面板里。返回窗口编号。
  function showApp(appName, state, target, from, { dir = null, keepFocus = false } = {}) {
    const id = C.allIds(curWs()).find((x) => W.state.windows[x].app === appName);
    if (!id) return openWindow({ app: appName, state, target }, { from, beside: true, dir, keepFocus });
    if (W.mode === 'phone' && from && id !== focused()) showSheet(id, false);
    else if (!keepFocus || !isVisible(id)) focusId(id);
    // 已有窗口可以同步拒绝切换（例如尚有草稿）。保留原导航地址。
    if (target !== undefined && env.instance(id).open(target) === false) return false;
    return id;
  }
  const focusId = (id) => commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.focusWindow(ws, id)), { animate: false });

  // ---------------------------------------------------------------- 手机的底部面板（§7）
  // 引用、PDF、证据、目录等从窗口里打开的窗口不占满屏，而是从底部滑出；焦点留在原窗口。
  // 收起：面板专门开的窗口关掉，借来显示的已有窗口回到后面。“在新窗口打开”：成为焦点窗口（占满屏）。
  function showSheet(id, temp) {
    const old = W.sheet;
    if (old?.temp && old.id !== id && !canClose(old.id)) {
      if (temp) commit(C.closeWindow(W.state, id));
      return;
    }
    W.sheet = { id, temp };
    if (old && old.temp && old.id !== id) commit(C.closeWindow(W.state, old.id));
    else commit(W.state, { animate: false });
  }
  function dismissSheet() {
    const sh = W.sheet;
    if (!sh) return;
    if (sh.temp && !canClose(sh.id)) return false;
    W.sheet = null;
    if (sh.temp) commit(C.closeWindow(W.state, sh.id));
    else commit(W.state);
  }
  function promoteSheet() {
    const sh = W.sheet;
    if (!sh) return;
    W.sheet = null;
    commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.focusWindow(ws, sh.id)));
  }

  // 已实例化的全部窗口（各工作区；没去过的工作区里的窗口还没有实例）。
  const windows = () => [...W.frames].filter(([, f]) => f.inst).map(([id, f]) => ({ id, app: W.state.windows[id].app, inst: f.inst }));

  // ---------------------------------------------------------------- 工作区与论文（§2.3）
  const WS_NUMBERS = Array.from({ length: 9 }, (_, i) => i + 1);
  const windowCount = (n) => (W.state.workspaces[n] ? C.allIds(W.state.workspaces[n]).length : 0);
  // 即使窄窗收起应用名，窗口切换和关闭确认仍用完整标题。
  function windowTitle(el) {
    return [$('.win-title', el).textContent, $('.win-current:not(:empty)', el)?.textContent].filter(Boolean).join(' · ');
  }
  function canClose(id) {
    if (!env.instance(id)?.dirty?.()) return true;
    const el = W.frames.get(id).el;
    const title = windowTitle(el);
    return confirm(`「${title}」有未保存的修改，关闭后会丢失。仍要关闭？`);
  }
  // 整个工作区只确认一次。返回关掉的窗口数。
  function closeWorkspace(n) {
    const ids = C.allIds(W.state.workspaces[n] || C.emptyWorkspace());
    if (!ids.length && !wsPaper(n)) return 0;
    if (ids.some((id) => env.instance(id)?.dirty?.()) &&
        !window.confirm(`工作区 ${n} 里有未保存的修改，关闭后会丢失。仍要关闭？`)) return 0;
    persist();  // 先收回各窗口最新的应用状态，撤销时按它重新建窗口
    const saved = { ws: W.state.workspaces[n], windows: Object.fromEntries(ids.map((id) => [id, W.state.windows[id]])) };
    commit(C.closeWorkspace(W.state, n));
    toast(`已关闭工作区 ${n}（${ids.length} 个窗口）· `, false, {
      label: '撤销',
      run() {
        const current = C.allIds(W.state.workspaces[n] || C.emptyWorkspace());
        if (current.some((id) => env.instance(id)?.dirty?.()) && !confirm('恢复工作区将丢失刚才未保存的修改，仍要恢复？')) return;
        const next = C.closeWorkspace(W.state, n);   // 这几秒里又往里开了窗口的话先清掉，不留孤儿
        Object.assign(next.windows, saved.windows);
        next.workspaces[n] = saved.ws;
        commit(next, { animate: false });
      },
    });
    return ids.length;
  }

  // 论文的工作区：已绑定该论文的；没有则第一个没有窗口的。
  function workspaceFor(pid) {
    return WS_NUMBERS.find((n) => wsPaper(n) === pid) || WS_NUMBERS.find((n) => !windowCount(n)) || null;
  }

  function urlDoc(q) {
    return q.get('doc') || (q.get('supp') === '1' ? 'supp' : null);  // supp=1 是早先链接的写法
  }

  // 与交叉引用链接一致：正文省略 doc。只在论文或文档改变时清除原来的段落锚点。
  function syncLocation() {
    if (navigating) return;
    const active = history.state?.destination;
    // 并排或底部面板打开链接时，来源窗口可以继续保留焦点。点入目标窗也属于本次导航。
    if (active && active.ws === W.state.active && (!active.panel || W.state.windows[active.panel])) {
      if (active.panel && active.panel === focused()) return;
      if (active.id === focused() && active.doc === position().doc) return;
    }

    const url = new URL(location.href);
    const q = url.searchParams;
    if (q.has('to')) { url.search = ''; url.hash = ''; }
    const pid = wsPaper();
    const fd = focusedDoc()?.inst.serialize();
    const doc = (fd && fd.pid === pid ? fd.doc : null) || 'main';
    if (q.get('paper') !== pid || (urlDoc(q) || 'main') !== doc) url.hash = '';
    if (pid) q.set('paper', pid); else q.delete('paper');
    if (doc !== 'main') q.set('doc', doc); else q.delete('doc');
    q.delete('supp');
    if (url.href !== location.href) history.replaceState(null, '', url);
  }

  // 打开论文（URL ?paper=…&doc=…#目标）：切到它的工作区；还没有就占一个空工作区并开文档（默认正文）。
  // 给了文档或目标（段落 id、L-… 锚点）时在该工作区里显示它（已开着这篇文档的窗口就用它）。
  // 新占的工作区：声明了 startLeft（所占宽度比例）的应用（目录）默认开在文档左侧，焦点留在文档（§6）。
  function openPaper(pid, doc, target) {
    const n = wsPaper() === pid ? W.state.active : WS_NUMBERS.find((k) => wsPaper(k) === pid);
    if (!n) {
      // 当前工作区未绑定论文但已有窗口（如简报工作区）时，优先占空工作区，不打乱原工作区。
      if (!wsPaper() && windowCount(W.state.active)) {
        const free = WS_NUMBERS.find((k) => !windowCount(k) && !wsPaper(k));
        if (free) commit(C.switchWorkspace(W.state, free), { animate: false });
      }
      firstLayout(pid, doc, target);
      return;
    }
    commit(C.switchWorkspace(W.state, n));
    if (doc || target) showDoc(pid, doc || 'main', target);
  }
  // 切到该论文的工作区（已有则切换，没有则占空工作区并绑定），不强行开默认文档。
  function ensurePaperWorkspace(pid) {
    const existing = wsPaper() === pid ? W.state.active : WS_NUMBERS.find((k) => wsPaper(k) === pid);
    if (existing) {
      if (existing !== W.state.active) commit(C.switchWorkspace(W.state, existing));
      return existing;
    }
    const free = (!windowCount(W.state.active) && !wsPaper())
      ? W.state.active
      : WS_NUMBERS.find((k) => !windowCount(k) && !wsPaper(k));
    if (!free) { toast(`没有空的工作区可放 ${paperName(pid)}`, true); return null; }
    commit(C.setPaper(C.switchWorkspace(W.state, free), free, pid));
    return free;
  }
  // 只分派服务端校验过的内容目标。窗口布局、草稿与历史恢复信息只留在浏览器。
  const handlers = new Map();
  let navigating = false;
  let lastRequest = 0;
  function registerLink(kind, open) {
    if (handlers.has(kind)) throw new Error(`链接类型重名：${kind}`);
    if (typeof open !== 'function') throw new TypeError('需要链接打开函数');
    handlers.set(kind, open);
  }
  registerLink('doc', ({ link }) => showDoc(link.paper, link.doc));
  registerLink('paper', ({ link }) => showDoc(link.paper, link.doc, link.para ? 'p-' + link.para : null));
  registerLink('label', ({ link }) => showDoc(link.paper, link.doc, `L-${link.lang}-${link.label}`));
  registerLink('note', ({ link }) => env.showNote(link.paper, link.doc, +link.note, link.reply));
  registerLink('round', ({ link }) => {
    if (!APPS.has('notes')) throw new Error('未启用批注列表应用');
    const filter = { round: String(link.round), status: '' };
    showApp('notes', filter, filter);
  });
  registerLink('brief', ({ link }) => {
    const existing = Object.entries(W.state.windows).find(([, w]) =>
      w.app === 'doc' && w.state.pid === '_briefs' && w.state.doc === link.brief);
    const n = existing && C.workspaceOf(W.state, existing[0]);
    if (n && n !== W.state.active) commit(C.switchWorkspace(W.state, n));
    return showDoc('_briefs', link.brief, link.para ? 'p-' + link.para : null);
  });

  function clickLink(ev, anchor) {
    if (anchor.classList.contains('is-broken')) {
      ev.preventDefault();
      toast(`链接失效：${anchor.dataset.brokenReason || '目标不存在'}`, true);
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    if (!window.getSelection().isCollapsed) return;
    openLink(anchor.dataset.short || anchor.href);
  }
  const resolveLink = (input) => typeof input === 'string'
    ? api('links/resolve?' + new URLSearchParams({ url: input }))
    : input?.identity ? env.objects.resolve(input) : api('links/make', { method: 'POST', body: input });
  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try { await navigator.clipboard.writeText(text); return true; } catch { /* 退回 execCommand */ }
    }
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;top:-9999px;left:-9999px;opacity:0';
    const back = document.activeElement;   // 复制完把焦点还回去，键盘用户不丢位置
    document.body.append(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);   // iOS Safari 只认 setSelectionRange
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    if (back && back !== document.body && back.focus) back.focus({ preventScroll: true });
    return ok;
  }

  async function copyLink(input, format = 'web', title = '') {
    try {
      const result = await resolveLink(input);
      if (!result.ok) throw new Error(result.reason);
      const label = (title || result.short).replace(/[\\[\]]/g, '\\$&').replace(/[\r\n]/g, ' ');
      const text = format === 'markdown' ? `[${label}](${result.short})` : format === 'short' ? result.short : result.web;
      if (!await copyText(text)) throw new Error('浏览器不支持剪贴板');
      toast('链接已复制');
      return true;
    } catch (err) { toast(`复制链接失败：${err.message}`, true); return false; }
  }
  function linkMenu(link, title, object = '') {
    return [['web', '复制网页链接'], ['short', '复制短链接'], ['markdown', '复制 Markdown 链接']]
      .map(([format, label]) => ({ label: object ? label.replace('复制', '复制' + object + '的') : label,
        run: () => copyLink(link, format, title) })).concat({
        label: object ? '查看' + object + '的历史' : '查看对象历史',
        async run() {
          try {
            const result = await resolveLink(link);
            if (!result.ok) throw new Error(result.reason);
            showApp('history', { url: result.short }, { url: result.short }, focused());
          } catch (err) { toast(err.message, true); }
        },
      });
  }

  const position = () => ({
    ws: W.state.active, id: focused(),
    doc: W.state.windows[focused()]?.app === 'doc' ? env.instance(focused())?.info?.()?.doc : undefined,
  });
  async function openLink(input, { replace = false } = {}) {
    const request = ++lastRequest;
    const before = position();
    const source = location.href;
    try {
      const result = await resolveLink(input);
      if (request !== lastRequest || W.state.active !== before.ws || focused() !== before.id || source !== location.href) return false;
      if (!result.ok) throw new Error(result.reason);
      const { link } = result;
      const open = handlers.get(link.kind);
      if (!open) throw new Error('未启用这个链接的窗口插件');
      const web = new URL(result.web, location.href);
      if (web.origin !== location.origin || web.pathname !== location.pathname) throw new Error('链接不属于当前站点');
      navigating = true;
      if (link.paper && link.paper !== '_briefs' && !ensurePaperWorkspace(link.paper)) return false;
      const opened = await open({ env, link, from: focused() });
      if (opened === false) return false;
      if (request !== lastRequest || location.href !== source) return false;
      const state = { ...(replace ? history.state : {}), destination: position() };
      // 插件可返回 showApp 的窗口编号，手机底部面板也会自动记录。
      const panel = typeof opened === 'string' ? opened : W.sheet?.id;
      if (panel && C.workspaceOf(W.state, panel) === W.state.active) state.destination.panel = panel;
      if (!replace && web.href !== source) {
        history.replaceState({ ...history.state, source: before, moved: before.id !== state.destination.id }, '', source);
        history.pushState(state, '', web);
      } else history.replaceState(state, '', web);
      return true;
    } catch (err) {
      if (request === lastRequest) toast(`链接失效：${err.message || err}`, true);
      return false;
    } finally { if (request === lastRequest) navigating = false; }
  }

  function restoreLink(ev) {
    const from = ev.state?.source;
    if (from?.id && W.state.windows[from.id] && C.workspaceOf(W.state, from.id) === from.ws) {
      lastRequest++;
      navigating = true;
      try {
        commit(C.updateWorkspace(C.switchWorkspace(W.state, from.ws), from.ws,
          (ws) => C.focusWindow(ws, from.id)), { animate: false });
      } finally { navigating = false; }
      // 来源窗口仍在时保留其当前位置和未发送内容。只有同一窗口内跳段才重新定位旧地址。
      if (!ev.state.destination || ev.state.moved) return;
    }
    const q = new URLSearchParams(location.search);
    if (q.has('to') || q.has('paper')) openLink(location.href, { replace: true });
  }

  // 打开简报：左简报列表，右首条 waiting 简报（没有则只开列表）；已开着简报列表时只聚焦，不重复开窗。
  async function openBriefs({ workspace } = {}) {
    const sourcePaper = wsPaper() || null;
    const pickWs = () => {
      if (workspace) {
        if (wsPaper(workspace) && windowCount(workspace)) {
          throw new Error(`工作区 ${workspace} 放的是 ${paperName(wsPaper(workspace))}`);
        }
        return workspace;
      }
      const hasBriefs = (k) => C.allIds(W.state.workspaces[k] || C.emptyWorkspace())
        .some((id) => W.state.windows[id]?.app === 'briefs');
      return WS_NUMBERS.find((k) => !wsPaper(k) && hasBriefs(k))
        || WS_NUMBERS.find((k) => wsPaper(k) === sourcePaper && hasBriefs(k))
        || (!windowCount(W.state.active) && !wsPaper() ? W.state.active : null)
        || WS_NUMBERS.find((k) => !windowCount(k) && !wsPaper(k))
        || W.state.active;
    };
    const existingIn = (n) => {
      const ids = C.allIds(W.state.workspaces[n] || C.emptyWorkspace());
      const briefsId = ids.find((id) => W.state.windows[id]?.app === 'briefs') || null;
      const docId = ids.find((id) => W.state.windows[id]?.app === 'doc' && W.state.windows[id]?.state?.pid === '_briefs') || null;
      return { ids, briefsId, docId };
    };
    const focusExisting = (briefsId, docId) => {
      focusId(briefsId);
      env.instance(briefsId)?.open?.({ sourcePaper });
      const brief = docId ? (env.instance(docId)?.info?.()?.doc || W.state.windows[docId]?.state?.doc || null) : null;
      return { workspace: W.state.active, briefs: briefsId, doc: docId || null, brief };
    };
    let targetWs = pickWs();
    let { ids, briefsId, docId } = existingIn(targetWs);
    if (briefsId) {
      if (targetWs !== W.state.active) commit(C.switchWorkspace(W.state, targetWs), { animate: false });
      return focusExisting(briefsId, docId);
    }
    const data = await api('briefs');
    const firstWaiting = (data.briefs || []).find((b) => b.state === 'waiting') || null;
    targetWs = pickWs();
    if (targetWs !== W.state.active) commit(C.switchWorkspace(W.state, targetWs), { animate: false });
    ({ ids, briefsId, docId } = existingIn(W.state.active));
    if (briefsId) return focusExisting(briefsId, docId);
    if (!ids.length) {
      const area = W.view.area();
      const gap = W.view.gap;
      const res1 = C.openWindow(W.state, 'briefs', { sourcePaper }, { area, gap });
      briefsId = res1.id;
      if (firstWaiting) {
        const res2 = C.openWindow(res1.state, 'doc', { pid: '_briefs', doc: firstWaiting.id }, { area, gap, dir: 'h' });
        docId = res2.id;
        commit(C.updateWorkspace(res2.state, res2.state.active, (ws) =>
          C.focusWindow({ ...ws, tree: { split: 'h', ratio: 0.36, a: { win: briefsId }, b: { win: docId } } }, docId)), { animate: false });
      } else {
        commit(res1.state, { animate: false });
      }
    } else {
      briefsId = openWindow({ app: 'briefs', state: { sourcePaper } });
      if (firstWaiting) {
        if (docId) {
          const inst = env.instance(docId);
          if (inst?.info?.().doc !== firstWaiting.id) inst?.switchDoc?.(firstWaiting.id);
          focusId(docId);
        } else {
          docId = openWindow({ app: 'doc', state: { pid: '_briefs', doc: firstWaiting.id } }, { from: briefsId, dir: 'h' });
        }
      } else if (briefsId) {
        focusId(briefsId);
      }
    }
    env.instance(briefsId)?.open?.({ sourcePaper });
    return { workspace: W.state.active, briefs: briefsId, doc: docId || null, brief: firstWaiting ? firstWaiting.id : null };
  }
  // 首次打开的版面：开文档（openWindow 按论文找工作区），左侧是声明了 startLeft 的应用，焦点在文档。
  function firstLayout(pid, doc, target) {
    const id = openWindow({ app: 'doc', state: { pid, doc: doc || 'main' }, target });
    const side = [...APPS.values()].find((spec) => spec.startLeft);
    if (id && side && C.allIds(curWs()).length === 1) {
      const res = C.openWindow(W.state, side.name, {}, { area: W.view.area(), gap: W.view.gap });
      commit(C.updateWorkspace(res.state, res.state.active, (ws) =>
        C.focusWindow({ ...ws, tree: { split: 'h', ratio: side.startLeft, a: { win: res.id }, b: { win: id } } }, id)), { animate: false });
    }
  }

  // 切到工作区 n（遥控用，不弹启动器）：n 为空时取论文的工作区（已绑定的，没有则第一个空的）。给了论文时绑定；
  // 工作区放着别的论文的窗口时报错。layout 为真且工作区还空着时按首次打开的版面开文档。
  function showWorkspace(n, pid, layout = false) {
    n = n || workspaceFor(pid);
    if (!n) throw new Error(`没有空的工作区可放 ${paperName(pid)}`);
    if (pid && wsPaper(n) && wsPaper(n) !== pid && windowCount(n)) throw new Error(`工作区 ${n} 放的是 ${paperName(wsPaper(n))}`);
    const next = C.switchWorkspace(W.state, n);
    commit(pid ? C.setPaper(next, n, pid) : next);
    if (layout && pid && !windowCount(n)) firstLayout(pid);
    return n;
  }

  // 顶栏论文选择器：换当前工作区的论文。空工作区弹启动器选文档；有阅读窗口时原位改开新论文的同名文档（没有则正文）。
  async function changePaper(pid) {
    const ids = C.allIds(curWs()).filter((id) => C.paperOfWindow(W.state, id));
    if (ids.some((id) => env.instance(id)?.dirty?.()) && !confirm('切换论文将丢失未保存的修改，仍要切换？')) {
      renderBar();
      return;
    }
    if (!ids.length) { commit(C.setPaper(W.state, W.state.active, pid)); openLauncher(); return; }
    persist();  // 先收回各窗口最新的应用状态
    const docs = new Set((await docsOf(pid)).map((d) => d.id));
    const next = C.setPaper(W.state, W.state.active, pid);
    for (const id of ids) {
      const s = next.windows[id].state;
      next.windows[id].state = { ...s, pid, doc: docs.has(s.doc) ? s.doc : 'main', base: '', anchor: null };
      dropFrame(id);
    }
    commit(next, { animate: false });
  }

  // 丢掉窗口的框架与应用实例（下次渲染时按新状态重建）。
  function dropFrame(id) {
    const f = W.frames.get(id);
    if (f.inst && f.inst.destroy) f.inst.destroy();
    f.el.remove();
    W.frames.delete(id);
  }

  // ---------------------------------------------------------------- 窗口框架与应用实例
  function systemButton(action, label, icon, cls = '', attrs = '') {
    return `<button type="button" class="ib ${cls}" data-wm="${action}" title="${label}" aria-label="${label}"${attrs}>` +
      `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">${icon}</svg></button>`;
  }
  const splitIcon = (divider) => '<g fill="none" stroke="currentColor" stroke-width="1.3">' +
    `<rect x="1.5" y="2.5" width="13" height="11" rx="1.5"/><path d="${divider}"/></g>`;
  const moreIcon = '<g fill="currentColor"><circle cx="3" cy="8" r="1.4"/><circle cx="8" cy="8" r="1.4"/><circle cx="13" cy="8" r="1.4"/></g>';
  const closeIcon = '<path d="M3.5 3.5l9 9M12.5 3.5l-9 9" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>';
  const controls = '<span class="win-ctl">' +
    systemButton('split-h', '左右切开新开…', splitIcon('M8 2.5v11'), 'win-split') +
    systemButton('split-v', '上下切开新开…', splitIcon('M1.5 8h13'), 'win-split') +
    systemButton('menu', '窗口操作', moreIcon, 'win-more', ' aria-haspopup="dialog" aria-expanded="false"') +
    systemButton('close', '关闭', closeIcon) +
    systemButton('sheet-close', '收起', closeIcon, '', ' data-sheet-close') + '</span>';

  // 窗口元素（懒创建：第一次被渲染时才建框架、实例化应用）。
  function frameOf(id) {
    if (W.frames.has(id)) return W.frames.get(id).el;
    const el = document.createElement('div');
    el.className = 'win';
    el.dataset.id = id;
    el.innerHTML = '<div class="win-head"><span class="win-title"></span><span class="win-current"></span><span class="win-tools"></span><span class="win-sub"></span>' +
      controls + '</div><div class="win-body"></div>' +
      ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'].map((e) => `<div class="win-edge" data-edge="${e}" aria-hidden="true"></div>`).join('');
    const frame = { el, host: null, inst: null };
    W.frames.set(id, frame);
    const head = el.querySelector('.win-head');
    head.addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-wm]');
      if (!b) return;
      if (b.dataset.wm === 'menu') { openMenu(id); return; }
      run({ action: b.dataset.wm }, id);
    });
    // 双击标题栏切换全屏；右键标题栏打开窗口菜单。
    head.addEventListener('dblclick', (ev) => { if (W.mode !== 'phone' && !ev.target.closest('button, select, .seg, .picker')) run({ action: 'fullscreen' }, id); });
    head.addEventListener('contextmenu', (ev) => { if (!K.isMainMod(ev, W.mainMod)) { ev.preventDefault(); openMenu(id, ev.clientX, ev.clientY); } });
    instantiate(id, frame);
    return el;
  }

  function instantiate(id, frame) {
    const rec = W.state.windows[id];
    const spec = APPS.get(rec.app);
    const host = {
      id,
      state: rec.state || {},
      paper() {
        const n = C.workspaceOf(W.state, id);
        return n ? wsPaper(n) : null;
      },
      body: frame.el.querySelector('.win-body'),
      tools: frame.el.querySelector('.win-tools'),
      env,
      setTitle: (text) => { frame.el.querySelector('.win-title').textContent = text; },
      setObject: (text) => { frame.el.querySelector('.win-current').textContent = text; },
      setSub: (text) => { frame.el.querySelector('.win-sub').textContent = text; },
      get menu() { return opener && frame.el.contains(opener) ? menu : null; },
      setMenuActive(active) {
        const more = frame.el.querySelector('.win-more');
        more.classList.toggle('filtered', active);
        more.title = active ? '窗口操作（已筛选）' : '窗口操作';
        more.setAttribute('aria-label', more.title);
      },
      save: saveSoon,
      openBeside: (req, opts) => openWindow(req, { ...opts, from: id, beside: true }),
    };
    frame.host = host;
    if (!spec) { host.setTitle(rec.app); host.body.textContent = `没有应用 ${rec.app}`; frame.inst = { serialize: () => rec.state }; return; }
    host.setTitle(spec.label);
    const head = frame.el.querySelector('.win-head');
    head.setAttribute('role', 'group');
    head.setAttribute('aria-label', spec.label);
    frame.inst = spec.create(host);
    if (rec.target && frame.inst.open) { frame.inst.open(rec.target); delete rec.target; }
  }

  // 新开窗口（启动器、引用）：req = { app, state, target }；from 给出时以发起窗口为切分对象。
  // beside：从窗口里打开的（引用、配套应用）；手机上放进底部面板，焦点留在原窗口。
  // 属于论文的窗口（state.pid）开在该论文的工作区：当前工作区放的是别的论文时，转到该论文的工作区（没有则占一个空的）；
  // 当前工作区未选论文时随之绑定。
  function openWindow(req, { float = false, from = null, dir = null, beside = false, keepFocus = false } = {}) {
    let state = W.state;
    const pid = req.state.pid && req.state.pid !== '_briefs' ? req.state.pid : null;
    if (pid && wsPaper() && wsPaper() !== pid) {
      const n = workspaceFor(pid);
      if (!n) { toast(`没有空的工作区可放 ${paperName(pid)}`, true); return null; }
      state = C.switchWorkspace(state, n);
      from = null;
    }
    if (pid) state = C.setPaper(state, state.active, pid);
    if (from && C.workspaceOf(state, from) === state.active) state = C.updateWorkspace(state, state.active, (ws) => C.focusWindow(ws, from));
    const area = W.view.area();
    let rect = null;
    if (float) {
      const base = (from && W.frames.get(from)) ? W.frames.get(from).el : null;
      const w = Math.min(area.w * 0.55, 900);
      const h = Math.min(area.h * 0.7, 760);
      const x = base ? base.offsetLeft + base.offsetWidth / 2 - w / 2 + 40 : area.x + (area.w - w) / 2;
      const y = base ? base.offsetTop + base.offsetHeight / 2 - h / 2 + 40 : area.y + (area.h - h) / 2;
      rect = { x: Math.max(area.x, Math.min(x, area.x + area.w - w)), y: Math.max(area.y, Math.min(y, area.y + area.h - h)), w, h };
    }
    const res = C.openWindow(state, req.app, req.state, { area, gap: W.view.gap, float, rect, dir });
    if (req.target) res.state.windows[res.id].target = req.target;
    if (W.mode === 'phone' && beside && from && state.active === W.state.active) {
      const main = focused();
      W.state = C.updateWorkspace(res.state, res.state.active, (ws) => C.focusWindow(ws, main));
      showSheet(res.id, true);
    } else if (keepFocus && from && W.mode === 'desk' && C.workspaceOf(res.state, from) === res.state.active) {
      commit(C.updateWorkspace(res.state, res.state.active, (ws) => C.focusWindow(ws, from)));
    } else commit(res.state);
    return res.id;
  }

  // ---------------------------------------------------------------- 动作（快捷键、按钮共用）
  function run({ action, arg }, id = focused()) {
    const area = W.view.area();
    const gap = W.view.gap;
    const n = W.state.active;
    const ws = curWs();
    const upd = (fn) => commit(C.updateWorkspace(W.state, n, fn));
    switch (action) {
      case 'workspace':
        commit(C.switchWorkspace(W.state, arg));
        if (!windowCount(arg) && !wsPaper()) openLauncher();  // 新的空工作区先选论文
        return;
      case 'launcher': openLauncher(); return;
      case 'help': openSingleton('help'); return;
      case 'select': focusId(arg); return;          // 手机窗口列表：切到这个窗口
      case 'promote': promoteSheet(); return;       // 底部面板 → 正式窗口
      case 'sheet-close': dismissSheet(); return;
      case 'briefs': openBriefs().catch((err) => toast(err.message, true)); return;
    }
    if (action === 'split-h' || action === 'split-v') { openLauncher({ from: id, dir: action === 'split-h' ? 'h' : 'v' }); return; }
    if (!id) return;
    switch (action) {
      case 'focus': { const to = C.neighbor(ws, id, arg, area, gap); if (to) upd((w) => C.focusWindow(w, to)); break; }
      case 'swap': {
        const to = C.neighbor(ws, id, arg, area, gap);
        if (to && !C.isFloating(ws, id) && !C.isFloating(ws, to)) upd((w) => C.swapWindows(w, id, to));
        break;
      }
      case 'movetows':
        if (C.canMoveTo(W.state, id, arg)) commit(C.moveToWorkspace(W.state, id, arg, area, gap));
        else toast(`工作区 ${arg} 放的是 ${paperName(wsPaper(arg))}，窗口只能移到同一论文的工作区`, true);
        break;
      case 'fullscreen': upd((w) => C.toggleFullscreen(w, id)); break;
      case 'float': upd((w) => C.toggleFloat(w, id, area, gap)); break;
      case 'togglesplit': upd((w) => C.toggleSplit(w, id)); break;
      case 'close':
        if (id === W.sheet?.id) return dismissSheet();
        if (!canClose(id)) return;
        {
          const rec = W.state.windows[id], floating = C.isFloating(ws, id);
          const saved = env.instance(id)?.serialize?.() || rec.state;
          commit(C.closeWindow(W.state, id));
          env.activity.closed(rec.app, saved, floating);
        }
        break;
    }
  }

  // ---------------------------------------------------------------- 快捷键
  const POPUP_SEL = 'dialog[open], .zoom, .unk-menu, [role="menu"]:not([hidden]), #launcher:not([hidden]), #win-menu:not([hidden]), #update-pop:not([hidden]), #m-sheet:not([hidden]), #restart-overlay:not([hidden])';
  function onKey(ev) {
    if (ev.defaultPrevented || ev.isComposing || ev.keyCode === 229 || ev.target.closest?.('.ui-dialog[open],.ui-popover')) return;
    if (env.search && (ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey &&
        ev.key?.toLowerCase() === 'k' && !document.querySelector('dialog[open]')) {
      ev.preventDefault();
      ev.stopPropagation();
      closeLauncher();
      closeMenu();
      env.search();
      return;
    }
    if (opener && ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeMenu(); return; }
    const editable = K.isEditable(ev.target);
    // 带 Ctrl / Alt 的全局组合在输入框、启动器、菜单、弹层里也生效；其余按键遇到这些都让路
    const blocked = editable || !!document.querySelector(POPUP_SEL);
    const hit = K.match(ev, W.mainMod, W.keymap, { editable: blocked });
    if (hit) {
      ev.preventDefault();
      ev.stopPropagation();
      closeLauncher();
      run(hit, hit.action === 'close' && W.sheet ? W.sheet.id : focused());
      return;
    }
    if (editable || menu.contains(ev.target)) return;
    // 系统键和可激活控件保留原生行为，避免 PDF 用空格翻页。
    if (ev.target.closest('.win-ctl, .pdf-app :is(button,summary,a[href],[role=button])') && (ev.key === ' ' || ev.key === 'Enter')) return;
    if (ev.key === 'Escape') { closeLauncher(); closeMenu(); tooltip.hide(); return; }
    if (blocked) return;
    // 应用命令只发给对应应用的焦点窗口：按用户的快捷键找到应用 keys 表里的键名（默认组合，如 'KeyJ'、'Shift+KeyE'）。
    const fid = W.sheet?.id || focused();
    const app = fid && W.state.windows[fid]?.app;
    const name = K.matchApp(ev, W.mainMod, W.keymap, { app });
    const inst = name && env.instance(fid);
    const fn = inst && inst.keys && inst.keys[name];
    if (fn) { ev.preventDefault(); fn(); }
  }

  // 帮助、设置这类应用同一工作区只开一个：已开着就把焦点给它。
  // 设置从启动器以外的地方打开时默认浮动；启动器里 Enter 平铺、Shift+Enter 浮动。
  function openSingleton(appName, opts = { float: appName === 'settings' }) {
    const ws = curWs();
    const open = C.allIds(ws).find((id) => W.state.windows[id].app === appName);
    if (open) commit(C.updateWorkspace(W.state, W.state.active, (w) => C.focusWindow(w, open)));
    else openWindow({ app: appName, state: {} }, opts);
  }

  // ---------------------------------------------------------------- 启动器（mainMod+Enter）
  // 启动器只接受本地字典中的图标名。第三方条目不能插入 SVG、路径或外部资源。
  const launchIcons = window.LauncherIcons;
  function hasLaunchIcon(key) { return typeof key === 'string' && Object.hasOwn(launchIcons, key); }
  function launcherIcon(key) {
    const name = hasLaunchIcon(key) ? key : 'plugin';
    return `<svg class="li-icon" data-icon="${name}" aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${launchIcons[name]}"/></svg>`;
  }
  let launchItems = [];
  let launchOpts = {};   // 从标题栏切开新开时记录 { from, dir }
  async function openLauncher(opts = {}) {
    launchOpts = opts;
    closeMenu();
    const box = $('#launcher');
    const entries = [];
    // 属于论文的应用（spec.paper）按论文列条目：已选论文的工作区只列该论文，未选的列全部论文。
    const pids = wsPaper() ? [wsPaper()] : W.papers.map((p) => p.id);
    for (const spec of APPS.values()) {
      const lists = spec.paper ? await Promise.all(pids.map((pid) => spec.launchItems(env, pid)))
        : [spec.launchItems ? spec.launchItems(env) : [{ label: spec.label, state: {} }]];
      for (const it of lists.flat()) {
        const label = it.object ? `${spec.label} · ${it.object}` : it.label || spec.label;
        entries.push({ ...it, label, icon: it.icon ?? spec.icon ?? spec.name, app: spec.name, tail: spec.launchTail ?? 0 });
      }
    }
    // 保持同组应用及插件自定义条目的原顺序。桌面、手机和分屏共用此入口。
    launchItems = entries.sort((a, b) => a.tail - b.tail);
    box.hidden = false;
    const input = $('#launcher-input');
    input.placeholder = { h: '在右侧新开…', v: '在下方新开…' }[opts.dir] ||
      (wsPaper() ? '打开…（Enter 平铺，Shift+Enter 浮动）' : '先选论文：打开哪篇论文的哪个文档…');
    input.value = '';
    fillLauncher('');
    input.focus();
  }
  // 收起时让出焦点：隐藏的输入框在浏览器真正失焦前仍是 activeElement，紧接着的单键（如 ?）会被当成输入而忽略。
  function closeLauncher() { $('#launcher').hidden = true; if (document.activeElement === $('#launcher-input')) $('#launcher-input').blur(); }
  function fillLauncher(q) {
    const list = $('#launcher-list');
    const hit = (it) => `${it.label} ${it.hint || ''}`.toLowerCase().includes(q.toLowerCase());
    const items = launchItems.filter((it) => !q || hit(it));
    list.innerHTML = items.map((it, i) => `<li role="option" data-i="${launchItems.indexOf(it)}" aria-selected="${i === 0}">` +
      launcherIcon(it.icon) + `<span class="li-label">${esc(it.label)}</span><span class="li-hint">${esc(it.hint || '')}</span></li>`).join('');
  }
  function pickLauncher(li, float) {
    const it = launchItems[+li.dataset.i];
    closeLauncher();
    if (it.run) { Promise.resolve(it.run()).catch((err) => toast(err.message, true)); return; }
    const opts = { ...launchOpts, float };
    if (it.single) openSingleton(it.app, opts);
    else openWindow({ app: it.app, state: it.state }, opts);
  }
  function bindLauncher() {
    const input = $('#launcher-input');
    const list = $('#launcher-list');
    input.addEventListener('input', () => fillLauncher(input.value.trim()));
    input.addEventListener('keydown', (ev) => {
      const items = [...list.children];
      const cur = items.findIndex((li) => li.getAttribute('aria-selected') === 'true');
      const sel = (i) => items.forEach((li, k) => li.setAttribute('aria-selected', String(k === i)));
      if (ev.key === 'ArrowDown') { ev.preventDefault(); sel(Math.min(items.length - 1, cur + 1)); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); sel(Math.max(0, cur - 1)); }
      else if (ev.key === 'Enter' && items[cur] && !K.match(ev, W.mainMod, W.keymap, { editable: true })) { ev.preventDefault(); pickLauncher(items[cur], ev.shiftKey); }
      else if (ev.key === 'Escape') {
        closeLauncher();
        const { from, dir } = launchOpts;
        if (from) W.frames.get(from)?.el.querySelector(`[data-wm="split-${dir}"]`)?.focus({ preventScroll: true });
      }
    });
    list.addEventListener('click', (ev) => { const li = ev.target.closest('li'); if (li) pickLauncher(li, ev.shiftKey); });
    $('#launcher').addEventListener('click', (ev) => { if (ev.target.id === 'launcher') closeLauncher(); });
  }

  // ⋯ 与右键共用。应用按当前格宽提供收纳项，命令始终绑定开菜单的窗口。
  const menu = $('#win-menu');
  let opener = null;
  const menuTargets = 'button:enabled, a, select:enabled, input:enabled';
  const menuButton = (action, text, arg = '', off = false) =>
    `<button type="button" data-wm="${action}" data-arg="${arg}"${off ? ' disabled' : ''}>${esc(text)}</button>`;

  function windowCommands(id) {
    if (id === W.sheet?.id) return menuButton('promote', '在新窗口打开') + menuButton('sheet-close', '收起');
    const ws = curWs();
    const desk = W.mode === 'desk';
    const floating = C.isFloating(ws, id);
    const bChip = $('#briefs-chip');
    const briefEntry = bChip && !bChip.hidden && getComputedStyle(bChip).display === 'none' && W.state.windows[id]?.app !== 'briefs'
      ? menuButton('briefs', bChip.textContent)
      : '';
    return (desk ? menuButton('float', floating ? '取消浮动' : '浮动') : '') +
      (W.mode === 'phone' ? '' : menuButton('fullscreen', ws.fullscreen === id ? '还原' : '全屏')) +
      (desk && !floating ? menuButton('togglesplit', '切换分割方向') : '') +
      '<div class="menu-ws"><span>移到工作区</span>' +
      WS_NUMBERS.map((n) => menuButton('movetows', String(n), n, !C.canMoveTo(W.state, id, n))).join('') +
      '</div>' + briefEntry + menuButton('close', '关闭');
  }

  // 下节中收纳的控件复用窗头动作。切换视图或文件可能改变可用命令，重新读取并保留焦点。
  function appCommands(frame, box) {
    const commands = [...(frame.inst.menuItems?.() || [])];
    const seg = frame.host.tools.querySelector('.seg');
    if (seg && !seg.offsetWidth) {
      const buttons = [...seg.querySelectorAll('button')];
      commands.unshift({ label: seg.getAttribute('aria-label') || '视图', buttons, refresh: true });
    }
    box.innerHTML = commands.map(({ label, disabled, href, info, select, buttons, checked }, i) => {
      if (info) return `<div class="menu-info">${esc(info)}</div>`;
      if (href) return `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(label)}</a>`;
      if (select || buttons) return `<label class="set-row">${esc(label)}<select data-index="${i}"></select></label>`;
      if (checked != null) return `<label class="check set-row"><span>${esc(label)}</span><input type="checkbox" data-index="${i}"${checked ? ' checked' : ''}${disabled ? ' disabled' : ''}></label>`;
      return menuButton('app', label, i, disabled);
    }).join('');
    box.querySelectorAll('[data-index]').forEach((control) => {
      const i = control.dataset.index;
      const { select, buttons, run, refresh } = commands[i];
      if (buttons) {
        buttons.forEach((b, index) => {
          const option = new Option(b.textContent, index, false, b.getAttribute('aria-pressed') === 'true');
          option.disabled = b.disabled;
          control.add(option);
        });
      } else if (select) {
        control.innerHTML = select.innerHTML;
        control.value = select.value;
        control.disabled = select.disabled;
      }
      control.onchange = () => {
        if (buttons) buttons[control.value].click();
        else if (select) {
          select.value = control.value;
          select.dispatchEvent(new Event('change'));
        } else run(control.checked);
        if (refresh && box.isConnected) {
          appCommands(frame, box);
          box.querySelector(`[data-index="${i}"]`)?.focus({ preventScroll: true });
        }
      };
    });
    box.onclick = (ev) => {
      const button = ev.target.closest('[data-wm="app"]');
      if (!button || !isVisible(frame.host.id)) return;
      closeMenu();
      commands[button.dataset.arg].run();
    };
  }

  function openMenu(id, x, y) {
    const frame = W.frames.get(id);
    const button = frame.el.querySelector('.win-more');
    if (opener === button && x == null) { closeMenu(); return; }
    closeMenu();
    const app = W.state.windows[id].app;
    const name = APPS.get(app)?.label || app;
    menu.innerHTML = `<section class="menu-window" aria-label="窗口命令">${windowCommands(id)}</section>` +
      `<section class="menu-app" aria-label="${esc(name)}"><h3>${esc(name)}</h3><div class="menu-commands"></div></section>`;
    const lower = menu.querySelector('.menu-app');
    appCommands(frame, lower.querySelector('.menu-commands'));
    frame.inst.menuSettings?.(lower);
    if (!lower.querySelector('.menu-commands').childElementCount && !frame.inst.menuSettings) {
      lower.insertAdjacentHTML('beforeend', '<div class="menu-info">暂无其他操作</div>');
    }
    menu.onclick = (ev) => {
      const b = ev.target.closest('.menu-window button, a');
      if (!b) return;
      closeMenu();
      if (!isVisible(id) || b.tagName === 'A') return;
      const { wm, arg } = b.dataset;
      run({ action: wm, arg: arg ? +arg : null }, id);
    };
    opener = button;
    opener.setAttribute('aria-expanded', 'true');
    menu.hidden = false;
    menu.scrollTop = 0;
    const r = button.getBoundingClientRect();
    menu.style.maxHeight = '';
    if (W.mode === 'phone') {
      menu.style.inset = 'auto 0 0';
      menu.style.maxHeight = (innerHeight - r.bottom - 4) + 'px';
    } else {
      menu.style.inset = 'auto';
      menu.style.left = Math.max(8, Math.min(x ?? r.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + 'px';
      if (y != null) {
        menu.style.top = Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8)) + 'px';
      } else {
        // 长菜单朝空间大的一侧展开，保留 ⋯ 再次点按收起的位置。
        const below = innerHeight - r.bottom - 12;
        const above = r.top - 12;
        const down = menu.offsetHeight <= below || below >= above;
        menu.style.maxHeight = (down ? below : above) + 'px';
        if (down) menu.style.top = (r.bottom + 4) + 'px';
        else menu.style.bottom = (innerHeight - r.top + 4) + 'px';
      }
    }
    menu.querySelector(menuTargets)?.focus({ preventScroll: true });
  }
  function closeMenu(restore = true) {
    if (!opener) return;
    const button = opener;
    opener = null;
    menu.hidden = true;
    menu.onclick = null;
    menu.replaceChildren();
    button.setAttribute('aria-expanded', 'false');
    if (restore) button.focus({ preventScroll: true });
  }
  function bindMenu() {
    const closeIfOutside = (target) => {
      if (target && opener && !opener.contains(target) && !menu.contains(target)) closeMenu(false);
    };
    menu.addEventListener('keydown', (ev) => {
      // Tab 进入浏览器工具栏时没有下一次 focusin，等默认跳转完成再检查焦点。
      if (ev.key === 'Tab') setTimeout(() => closeIfOutside(document.activeElement), 0);
      if (ev.altKey || !['ArrowDown', 'ArrowUp'].includes(ev.key)) return;
      ev.preventDefault();
      const items = [...menu.querySelectorAll(menuTargets)];
      items[(items.indexOf(ev.target) + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
    });
    const outside = (ev) => closeIfOutside(ev.target);
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside);
    // Safari 按下菜单按钮时原项会失焦，relatedTarget 为空，需等 click 执行命令。
    menu.addEventListener('focusout', (ev) => closeIfOutside(ev.relatedTarget));
    window.addEventListener('resize', () => closeMenu(false));
    on('wm', () => closeMenu(false));
  }

  // ---------------------------------------------------------------- 顶栏（工作区、论文、按钮）
  // 工作区编号：窗口数 + 论文简称（论文 id，悬停显示全名）；论文选择器显示当前工作区的论文。
  function renderBar() {
    // 空着的工作区里只有第一个不算“备用”（spare）；窄屏只显示用着的、当前的和这一个
    const firstFree = WS_NUMBERS.find((k) => !windowCount(k) && k !== W.state.active);
    $('#ws-list').innerHTML = WS_NUMBERS.map((n) => {
      const c = windowCount(n);
      const pid = wsPaper(n);
      const name = pid ? paperName(pid) : '未选论文';
      const spare = !c && !pid && n !== W.state.active && n !== firstFree;
      const close = c || pid ? `<span class="ws-close" role="button" data-close-ws="${n}" aria-label="关闭工作区 ${n}" title="关闭工作区 ${n}">×</span>` : '';
      return `<button type="button" class="ws-dot${n === W.state.active ? ' current' : ''}${c ? ' used' : ''}${spare ? ' spare' : ''}" data-ws="${n}" ` +
        `data-paper-name="${esc(name)}" aria-label="工作区 ${n}（${esc(name)}，${c} 个窗口）" ` +
        `title="工作区 ${n}：${esc(name)}，${c} 个窗口（可把窗口标题栏拖到这里；拖动编号调整顺序）" aria-pressed="${n === W.state.active}">` +
        `${n}${pid ? `<span class="ws-paper">${esc(paperShort(pid))}</span>` : ''}${c ? `<span class="ws-count">${c}</span>` : ''}${close}</button>`;
    }).join('');
    $('#paper-select').value = wsPaper() || '';
    $('#paper-name').textContent = wsPaper() ? paperName(wsPaper()) : '选择论文';
  }
  const paperShort = (pid) => { if (pid === '_briefs') return '简报'; const p = W.papers.find((x) => x.id === pid); return (p && p.short) || pid; };
  const paperName = (pid) => { if (pid === '_briefs') return '简报'; const p = W.papers.find((x) => x.id === pid); return p ? (p.name || p.dir) : pid; };
  function bindBar() {
    const list = $('#ws-list');
    let dragged = false;   // 刚拖完：吞掉随后的 click，不当成切换
    list.addEventListener('click', (ev) => {
      if (dragged) { dragged = false; return; }
      const x = ev.target.closest('[data-close-ws]');
      if (x) { closeWorkspace(+x.dataset.closeWs); return; }
      const b = ev.target.closest('[data-ws]');
      if (b) run({ action: 'workspace', arg: +b.dataset.ws });
    });
    // 拖动编号调整工作区顺序：编号位置不变，内容挪到松手处，其余依次让位。
    list.addEventListener('pointerdown', (ev) => {
      const src = ev.target.closest('[data-ws]');
      if (!src || ev.button !== 0 || ev.target.closest('[data-close-ws]')) return;
      const from = +src.dataset.ws;
      const x0 = ev.clientX;
      let on = false;
      let to = from;
      const over = (e) => {
        const b = document.elementsFromPoint(e.clientX, e.clientY).map((el) => el.closest('#ws-list [data-ws]')).find(Boolean);
        if (b) return +b.dataset.ws;
        const dots = [...list.querySelectorAll('[data-ws]')];   // 越过两端时落在首尾
        if (e.clientX < dots[0].getBoundingClientRect().left) return 1;
        if (e.clientX > dots[dots.length - 1].getBoundingClientRect().right) return dots.length;
        return to;
      };
      const mark = () => list.querySelectorAll('[data-ws]').forEach((b) => {
        b.classList.toggle('ws-drag-src', on && +b.dataset.ws === from);
        b.classList.toggle('ws-drag-to', on && +b.dataset.ws === to && to !== from);
        b.classList.toggle('ws-drag-before', on && +b.dataset.ws === to && to < from);
      });
      const move = (e) => {
        if (!on && Math.abs(e.clientX - x0) < 5) return;
        if (!on) { on = true; document.body.classList.add('ws-reordering'); }
        to = over(e);
        mark();
      };
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        if (!on) return;
        dragged = true;
        setTimeout(() => { dragged = false; }, 0);
        document.body.classList.remove('ws-reordering');
        on = false;
        mark();
        if (to === from) return;
        W.view.renumber(C.workspaceOrder(from, to, WS_NUMBERS.length));
        commit(C.moveWorkspace(W.state, from, to, WS_NUMBERS.length), { animate: false });
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    });
    $('#launch-btn').addEventListener('click', () => openLauncher());
    $('#help-btn').addEventListener('click', () => openSingleton('help'));
    $('#settings-btn').addEventListener('click', () => openSingleton('settings'));
    const sel = $('#paper-select');
    sel.innerHTML = '<option value="" disabled>选择论文…</option>' +
      W.papers.map((p) => `<option value="${esc(p.id)}">${esc(p.name || p.dir)}</option>`).join('');
    sel.addEventListener('change', () => changePaper(sel.value).catch((err) => toast(err.message, true)));
  }

  // ---------------------------------------------------------------- 设置（主题、mainMod）
  function setTheme(theme) {
    if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', theme);
    prefs.set('theme', theme);
  }
  function setMainMod(mod) { W.mainMod = K.MODS.includes(mod) ? mod : 'alt'; prefs.set('mainMod', W.mainMod); }

  // ---------------------------------------------------------------- 形态：桌面 / 平板 / 手机（§7）
  // 平板：触屏、视口宽 600–1500 px、屏幕两边都 ≥ 600 px（不看视口高度：键盘弹出不换版式；与 content.css 的平板媒体查询一致）。
  // 手机：其余 ≤ 900 px 的视口（含窄的桌面浏览器窗口）。
  const TABLET_Q = '(hover: none) and (pointer: coarse) and (min-width: 600px) and (max-width: 1500px) and (min-device-width: 600px) and (min-device-height: 600px)';
  const PHONE_Q = '(max-width: 900px)';
  const modeNow = () => (matchMedia(TABLET_Q).matches ? 'tablet' : (matchMedia(PHONE_Q).matches ? 'phone' : 'desk'));
  function applyMode() {
    W.mode = modeNow();
    const cls = document.body.classList;
    for (const m of ['desk', 'tablet', 'phone']) cls.toggle('wm-' + m, W.mode === m);
    cls.toggle('wm-touch', W.mode !== 'desk');
  }
  // 换形态（转屏、拉宽窗口）：面板里的窗口留作普通窗口，按新形态重画。
  function onModeChange() {
    applyMode();
    W.sheet = null;
    commit(W.state, { animate: false });
    emit('mode', W.mode);
  }
  let lastDpr = window.devicePixelRatio || 1;
  let dprQuery = null;
  function watchDpr() {
    if (typeof window.matchMedia !== 'function') return;
    if (dprQuery) dprQuery.removeEventListener('change', onDprChange);
    const dpr = window.devicePixelRatio || 1;
    dprQuery = window.matchMedia(`(resolution: ${dpr}dppx)`);
    dprQuery.addEventListener('change', onDprChange, { once: true });
  }
  function checkDpr() {
    const dpr = window.devicePixelRatio || 1;
    if (dpr === lastDpr) return;
    lastDpr = dpr;
    watchDpr();
    emit('dpr', dpr);
  }
  function onDprChange() {
    const dpr = window.devicePixelRatio || 1;
    watchDpr();
    scheduleViewportSync();
    if (dpr !== lastDpr) {
      lastDpr = dpr;
      emit('dpr', dpr);
    }
  }
  function syncViewport() {
    checkDpr();
    if (modeNow() !== W.mode) { onModeChange(); return; }
    if (W.view && W.state) W.view.render(W.state, { animate: false });
  }
  let viewportFrame = 0;
  function scheduleViewportSync() {
    if (viewportFrame) return;
    viewportFrame = requestAnimationFrame(() => {
      viewportFrame = 0;
      syncViewport();
    });
  }

  // ---------------------------------------------------------------- 启动
  async function start() {
    applyMode();
    W.mainMod = prefs.get('mainMod', 'alt');
    const km = prefs.get('keymap', {});
    W.keymap = km && typeof km === 'object' && !Array.isArray(km) ? km : {};
    setTheme(prefs.get('theme', 'auto'));
    const info = await api('papers');
    W.papers = info.papers;
    const q = new URLSearchParams(location.search);
    const wanted = q.get('paper');
    const match = W.papers.find((p) => p.id === wanted || p.dir === wanted);
    W.state = load();
    // 旧任务窗沿用所在工作区的论文。已有简报窗则合并，不重复占用分屏。
    for (const [id, rec] of Object.entries(W.state.windows)) {
      if (rec.app !== 'tasks') continue;
      const n = C.workspaceOf(W.state, id);
      if (n && C.allIds(W.state.workspaces[n]).some(x => W.state.windows[x]?.app === 'briefs')) {
        W.state = C.closeWindow(W.state, id);
      } else {
        rec.app = 'briefs';
        rec.state = { sourcePaper: n ? wsPaper(n) : null };
      }
    }
    // 停用插件后清理已卸载应用的窗口，避免恢复出空白格子。
    for (const [id, rec] of Object.entries(W.state.windows)) {
      if (!APPS.has(rec.app)) W.state = C.closeWindow(W.state, id);
    }
    const desk = $('#desk');
    W.view = window.WmView.mount(desk, {
      frameOf,
      onFocus: (id) => { if (id !== focused() && !(W.sheet && W.sheet.id === id)) commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.focusWindow(ws, id)), { animate: false }); },
      onRatio: (path, ratio) => commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.setRatio(ws, path, ratio)), { animate: false }),
      onFloatRect: (id, rect) => commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.moveFloat(ws, id, rect)), { animate: false }),
      onDock: (id, target, side) => commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.dockWindow(ws, id, target, side))),
      onFloatAt: (id, rect) => commit(C.updateWorkspace(W.state, W.state.active, (ws) => C.floatWindow(ws, id, rect))),
      onMoveToWs: (id, n) => run({ action: 'movetows', arg: n }, id),
      canMoveTo: (id, n) => C.canMoveTo(W.state, id, n),
      isMainMod: (ev) => K.isMainMod(ev, W.mainMod),
      onResized: (ids) => ids.forEach((id) => { const f = W.frames.get(id); if (f && f.inst && f.inst.resized) f.inst.resized(); }),
      mode: () => W.mode,
      tabletRatio: () => prefs.get('tabletRatio', 0.5),
      onTabletRatio: (r) => { prefs.set('tabletRatio', r); W.view.render(W.state, { animate: false }); },
      sheet: () => (W.sheet ? W.sheet.id : null),
    });
    bindBar();
    bindLauncher();
    bindMenu();
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', syncViewport);
    let deskW = desk.clientWidth;
    let deskH = desk.clientHeight;
    if (typeof ResizeObserver === 'function') {
      new ResizeObserver(() => {
        if (desk.clientWidth === deskW && desk.clientHeight === deskH) return;
        deskW = desk.clientWidth;
        deskH = desk.clientHeight;
        scheduleViewportSync();
      }).observe(desk);
    }
    window.visualViewport?.addEventListener('resize', scheduleViewportSync);
    document.addEventListener('fullscreenchange', scheduleViewportSync);
    document.addEventListener('webkitfullscreenchange', scheduleViewportSync);
    window.addEventListener('pageshow', scheduleViewportSync);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) scheduleViewportSync(); });
    watchDpr();
    matchMedia(TABLET_Q).addEventListener('change', onModeChange);
    matchMedia(PHONE_Q).addEventListener('change', onModeChange);
    window.addEventListener('pagehide', persist);
    if (!Object.keys(W.state.windows).length) W.state = C.emptyState();
    commit(W.state, { animate: false });
    const hasTarget = q.has('to');
    if (hasTarget) await openLink(location.href, { replace: true });
    else if (match) {
      let anchor = '';
      try { anchor = decodeURIComponent(location.hash.slice(1)); } catch { toast('链接锚点编码无效', true); }
      openPaper(match.id, urlDoc(q), anchor || undefined);
    }
    else if (!Object.keys(W.state.windows).length) openPaper(info.default);
    // 先消费启动链接，再跟随工作区、窗口焦点与窗内的文档选择。
    on('wm', syncLocation);
    on('doc-select', syncLocation);
    window.addEventListener('popstate', restoreLink);
    if (!hasTarget) syncLocation();
    emit('ready');
  }

  window.Tiling = Object.freeze({
    app, docExt, readerExt, env, windowTitle, registerLink,
    // 给测试与调试用：当前状态、执行动作、设置
    get state() { return W.state; },
    run: (action, arg, id) => run({ action, arg }, id),
    get mode() { return W.mode; },
    get sheet() { return W.sheet ? W.sheet.id : null; },
    workspaces: () => WS_NUMBERS.map((n) => ({ n, pid: wsPaper(n), short: wsPaper(n) ? paperShort(wsPaper(n)) : '', name: wsPaper(n) ? paperName(wsPaper(n)) : '', count: windowCount(n), current: n === W.state.active })),
    open: (req, opts) => openWindow(req, opts),
    showWorkspace, closeWorkspace,
    setTheme, setMainMod,
    get mainMod() { return W.mainMod; },
    apps: () => [...APPS.values()].filter((a) => !a.internal),
  });
  document.addEventListener('DOMContentLoaded', () => start().catch((err) => toast('启动失败：' + err.message, true)));
})();
