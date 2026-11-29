// 前端插件核心（无构建步骤）。加载顺序：plugins.js → 各插件脚本（服务端按已启用插件注入）→ app.js。
//
// 插件脚本只做一件事：Marglot.plugin(name, factory)。app.js 在求值时调用 Marglot.start(ctx) 创建宿主，
// 宿主按注册顺序调用 factory(ctx)，factory 返回一个钩子对象（字段都可选）。核心只按钩子名、插槽名与服务名
// 调用插件，从不按插件名；同一钩子按插件顺序（服务端的插件依赖顺序）依次调用。
//
// 载入与渲染
//   load({pid, docId})        文档载入（与批注并行）；可返回 Promise
//   docLoaded(doc)            /document 响应到手、顶栏重绘之后
//   decorateRow(el, row)      每次渲染正文后逐段调用
//   docRendered()             正文重绘、逐段装饰之后
//   rendered()                载入或换行顺序后正文已就绪（之后核心应用筛选）
//   rowOrder(rows) -> rows    给出另一种行顺序（如按 LaTeX 源码顺序）；返回 null 表示不改；第一个非空的生效
//   rowsReordered(newIndex)   行顺序变了：newIndex 是 Map(行 → 新下标)，插件据此更新自己记的下标
// 段头与段落（插槽 para-head：每段段头的徽标区与操作区，按插件顺序）
//   rowBadges(row) -> html    段头徽标（标题行也调用）
//   rowActions(row) -> html   段头操作按钮（正文块，排在“+ 批注”之前）
//   rowPrefix(row) -> html    段头之后、图片与正文之前的说明行
//   foldMarks(rows) -> html   单侧段落折叠条右侧的标记
//   rowClicks: {selector: fn(rowEl, target, ev)}     正文里段落内的点击（命中即由插件处理）
//   noteActions(note) -> html  批注卡片底行的按钮；noteClicks: {selector: fn(noteEl, note)}
//   pbar(el, row)             手机段落操作条（插槽 pbar）对准某段时，插件同步自己的按钮
// 版式与界面
//   applyUi()                 核心重新应用界面开关时（插件给 body 加减自己的类）
//   layout()                  版式可能变了（视图、字号、窗口宽度…）；relayout()  卡片位置可能变了
//   viewChanged({save})       语言视图切换后
//   breakpoint()              手机 / 桌面断点切换（以及初始化）时
//   sheetsClose()             关掉插件自己的底部抽屉；sheetOpen() -> bool  插件的抽屉是否打开
//   scrolled()                滚动时
//   filtered(visible, active) 应用筛选之后（visible[i] 为第 i 行是否显示）
//   countsChanged()           批注或已读变化（如目录里的计数）
//   cardsChanged(box)         某段批注区重绘；focusChanged()  批注焦点变化；pin(id) / hover(id)  点选粘住 / 悬停
//   header(doc)               每次渲染顶栏与“信息”时调用（如页数胶囊）
//   metaLines(doc) -> [html | {order, html}]   “信息”里的附加行（order 默认 50，按 order 排）
//   docItem(d) -> {badge, parts, extra, buttons}   文档面板每一项的附加内容
//   docsFoot(info) -> html    文档面板底部“重新解析全部文档”之后的按钮
//   actions: {act: {run({did, item, button}), refresh}}   文档面板按钮 data-act=act 的处理
// 其他
//   filters: [{key, label, options, test(row, value), chip(value), order, reset(all)}]
//             有 options 的由核心在“对比与筛选”生成下拉框；没有的由插件自己的控件经 ctx.setFilter(key, value) 设置
//   hotkeys: {key: fn}        单键快捷键（不覆盖核心已用的键）；keyHelp: [{order, keys, text}]  快捷键说明
//   slots: {slotName: html | {html, order}}   插到 index.html 中 <template data-slot="slotName"> 之前（按 order，
//             同 order 按插件顺序）；插槽内容里也可以有插槽
//   mount()                   插槽插入后调用一次，绑定插件自己的按钮
//   math: {ready(), render(el, tex, {display, lang})}   公式排版引擎（单一提供者）
//   offline: {add(draft)}     网络失败时暂存新批注（单一提供者）
//   provides: {name: api}     按能力名提供服务（ctx.service(name) 取，没有提供者时为 null）
//   api                       对其他插件公开的接口（经 ctx.plugin(name) 取，须在 requires 中声明）
// ctx 由 app.js 提供核心服务（api、esc、toast、S、UI、prefs、reload、setFilter、openSettings…），另加 on/emit 事件总线。
'use strict';
(() => {
  const registered = [];
  const names = new Set();

  function plugin(name, factory, { requires = [] } = {}) {
    if (!/^[a-z][a-z0-9-]{0,39}$/.test(name)) throw new Error(`插件名不合法：${name}`);
    if (names.has(name)) throw new Error(`插件重名：${name}`);
    names.add(name);
    registered.push({ name, factory, requires });
  }

  function start(core, reserved = []) {
    const handlers = new Map();
    const hooks = [];
    const byName = new Map();
    const errors = [];
    const report = (name, what, err) => {
      errors.push({ plugin: name, what, error: String(err && err.message || err) });
      console.error(`插件 ${name} ${what} 失败`, err);
    };
    const on = (event, fn) => { (handlers.get(event) || handlers.set(event, []).get(event)).push(fn); };
    const emit = (event, payload) => {
      for (const fn of handlers.get(event) || []) {
        try { fn(payload); } catch (err) { report('?', `事件 ${event}`, err); }
      }
    };
    // 按能力名取服务（任何插件都可以提供；取用时才查，factory 里先拿到函数也没关系）。
    const service = (key) => {
      for (const h of hooks) if (h.provides && h.provides[key] != null) return h.provides[key];
      return null;
    };
    for (const { name, factory, requires } of registered) {
      const missing = requires.filter((r) => !byName.has(r));
      if (missing.length) { report(name, '加载', `缺少依赖 ${missing.join(', ')}`); continue; }
      const ctx = Object.freeze({ ...core, name, on, emit, service,
        plugin: (other) => { if (!requires.includes(other)) throw new Error(`插件 ${name} 未声明依赖 ${other}`); return byName.get(other).api; } });
      try {
        const h = factory(ctx) || {};
        h.name = name;
        hooks.push(h);
        byName.set(name, h);
      } catch (err) { report(name, '初始化', err); }
    }
    // 同步钩子：逐个调用，单个插件出错不影响其他插件与核心。
    const each = (hook, ...args) => {
      for (const h of hooks) if (typeof h[hook] === 'function') {
        try { h[hook](...args); } catch (err) { report(h.name, hook, err); }
      }
    };
    const eachAsync = (hook, ...args) => Promise.all(hooks.filter((h) => typeof h[hook] === 'function').map((h) =>
      Promise.resolve().then(() => h[hook](...args)).catch((err) => report(h.name, hook, err))));
    // 收集型钩子：各插件返回值按顺序放进数组（返回 null/undefined 的跳过）。
    const collect = (hook, ...args) => {
      const out = [];
      for (const h of hooks) if (typeof h[hook] === 'function') {
        try { const v = h[hook](...args); if (v != null) out.push(v); } catch (err) { report(h.name, hook, err); }
      }
      return out;
    };
    // 声明型字段（如 keyHelp）：按插件顺序列出各插件的值。
    const fields = (field) => hooks.filter((h) => h[field] != null && typeof h[field] !== 'function').map((h) => h[field]);
    // 选择器 → 处理函数的表（rowClicks、noteClicks），按插件顺序展开。
    const handlersOf = (field) => hooks.flatMap((h) => Object.entries(h[field] || {}).map(([sel, fn]) => ({ sel, fn, plugin: h.name })));
    const actions = {};
    for (const h of hooks) for (const [k, a] of Object.entries(h.actions || {})) {
      if (k in actions) report(h.name, `动作 ${k}`, '已被占用');
      else actions[k] = { ...a, plugin: h.name };
    }
    const filters = hooks.flatMap((h) => (h.filters || []).map((f) => ({ order: 50, ...f, plugin: h.name })));
    const hotkeys = {};
    for (const h of hooks) for (const [k, fn] of Object.entries(h.hotkeys || {})) {
      if (reserved.includes(k) || k in hotkeys) report(h.name, `快捷键 ${k}`, '已被占用');
      else hotkeys[k] = fn;
    }
    // 插槽：同一插槽的内容按 order（默认 50）排，同 order 按插件顺序；插入的内容里若还有插槽，下一轮再填。
    function mountSlots(root = document) {
      let pending = [];
      hooks.forEach((h, index) => {
        for (const [slot, value] of Object.entries(h.slots || {})) {
          const item = typeof value === 'string' ? { html: value } : value;
          pending.push({ plugin: h.name, slot, html: item.html, order: item.order ?? 50, index });
        }
      });
      pending.sort((a, b) => a.order - b.order || a.index - b.index);
      for (let round = 0; pending.length && round < 4; round += 1) {
        const next = [];
        for (const item of pending) {
          const marks = root.querySelectorAll(`template[data-slot="${item.slot}"]`);
          if (!marks.length) { next.push(item); continue; }
          marks.forEach((m) => m.insertAdjacentHTML('beforebegin', item.html));
        }
        if (next.length === pending.length) break;
        pending = next;
      }
      for (const item of pending) report(item.plugin, `插槽 ${item.slot}`, '页面上没有这个插槽');
      each('mount');
    }
    // 单一提供者的钩子值（如 math 排版引擎）：取第一个提供了该字段的插件。
    const first = (field) => { const h = hooks.find((x) => x[field] != null); return h ? h[field] : null; };
    // 插件对外的接口（api 字段）；未启用时为 null。
    const api = (name) => { const h = byName.get(name); return h ? h.api || null : null; };
    return Object.freeze({ each, eachAsync, collect, fields, handlersOf, first, api, service, actions, filters, hotkeys,
      mountSlots, on, emit, errors, names: hooks.map((h) => h.name), has: (n) => byName.has(n) });
  }

  // 服务端已启用的插件（含纯后端插件），来自 <meta name="marglot-plugins">；前端据此隐藏标了 data-plugin 的界面。
  const meta = document.querySelector('meta[name="marglot-plugins"]');
  const enabledSet = new Set(((meta && meta.content) || '').split(/\s+/).filter(Boolean));
  const enabled = (name) => enabledSet.has(name);
  // 标了 data-plugin="<名字>" 的界面只在该插件（可能是纯后端插件）启用时显示。
  const hideDisabled = (root = document) => root.querySelectorAll('[data-plugin]').forEach((el) => {
    if (!enabled(el.dataset.plugin)) el.hidden = true;
  });

  window.Marglot = Object.freeze({ plugin, start, enabled, hideDisabled });
})();
