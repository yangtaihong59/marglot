// 宿主 UI。静态内容通过 DOM 节点组合，插件传入的字符串一律作为文本。
'use strict';
(function ({ env }) {
  const node = (tag, cls, children = []) => {
    const el = document.createElement(tag);
    el.className = cls;
    el.append(...[children].flat().filter((x) => x != null && x !== false));
    return el;
  };
  const labelOf = (el, label) => { if (label) el.setAttribute('aria-label', label); return el; };
  const busy = (el, on) => {
    if (on) el.setAttribute('aria-busy', 'true');
    else el.removeAttribute('aria-busy');
    el.disabled = on;
  };
  function button({ label, kind = '', icon, title, className = '', disabled, busy: pending,
    onClick, type = 'button', data, selected, plain = false } = {}) {
    const el = node('button', ['ui-button', plain ? '' : 'btn', kind, className].filter(Boolean).join(' '), [icon, label]);
    el.type = type;
    if (title) el.title = title;
    if (data) Object.assign(el.dataset, data);
    if (selected != null) el.setAttribute('aria-pressed', String(selected));
    if (pending) busy(el, true);
    else el.disabled = !!disabled;
    if (onClick) el.addEventListener('click', async (event) => {
      if (el.disabled) return;
      let waiting = false;
      try {
        const result = onClick(event, el);
        if (typeof result?.then === 'function') {
          waiting = true;
          busy(el, true);
          await result;
        }
      } catch (e) { env.toast(e.message || String(e), true); }
      finally { if (waiting) busy(el, false); }
    });
    return el;
  }
  function iconButton({ label, icon, ...opts }) {
    if (!label) throw new Error('图标按钮需要名称');
    return labelOf(button({ title: label, ...opts, icon }), label);
  }
  function field(tag, { label, value = '', options = [], onChange, onInput, type = 'text', ...props }) {
    const el = labelOf(node(tag, 'ui-field'), label);
    if (tag === 'select') for (const option of options) {
      const opt = new Option(option.label ?? option, option.value ?? option);
      opt.disabled = !!option.disabled;
      el.add(opt);
    }
    if (tag === 'input') el.type = type;
    for (const key of ['placeholder', 'required', 'disabled', 'min', 'max', 'step', 'maxLength', 'name', 'rows', 'readOnly']) {
      if (props[key] != null) el[key] = props[key];
    }
    if (tag !== 'select' || [...el.options].some((o) => o.value === String(value))) el.value = value;
    if (onChange) el.onchange = (e) => onChange(el.value, e);
    if (onInput) el.oninput = (e) => { if (!e.isComposing) onInput(el.value, e); };
    return el;
  }
  function container(tag, cls, { title, children = [], label } = {}) {
    return labelOf(node(tag, 'ui-' + cls, [title && node('h3', 'ui-heading', title), ...children]), label);
  }
  function group({ items = [], children, label }) {
    const el = container('div', 'row', { children: children || items.map((x) => x instanceof Node ? x : button(x)), label });
    el.setAttribute('role', 'group');
    return el;
  }
  function list({ items, render = (item) => item.label ?? item, label, tree = false }) {
    const el = labelOf(node('ul', tree ? 'ui-tree' : 'ui-list'), label);
    for (const item of items) {
      let content = render(item);
      if (tree && item.children?.length) {
        content = node('details', '', [node('summary', '', content), list({ items: item.children, render, tree })]);
        content.open = !!item.open;
      }
      el.append(node('li', '', content));
    }
    return el;
  }
  let nextId = 0;
  function tabs({ items, value, label, onChange }) {
    const strip = labelOf(node('div', 'ui-row ui-tablist'), label);
    strip.setAttribute('role', 'tablist');
    const root = node('div', 'ui-tabs', strip);
    const views = [];
    const select = (index, focus) => {
      views.forEach(({ tab, panel }, i) => {
        tab.tabIndex = i === index ? 0 : -1;
        tab.setAttribute('aria-selected', String(i === index));
        panel.hidden = i !== index;
      });
      if (focus) { views[index].tab.focus(); onChange?.(items[index].value); }
    };
    items.forEach((item, i) => {
      const tab = button({ label: item.label, onClick: () => select(i, true) });
      const panel = node('div', 'ui-tabpanel', item.children ?? item.content);
      tab.id = 'ui-tab-' + (++nextId);
      panel.id = tab.id + '-panel';
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', panel.id);
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tab.id);
      tab.onkeydown = (e) => {
        const n = items.length;
        const index = { ArrowRight: (i + 1) % n, ArrowLeft: (i + n - 1) % n, Home: 0, End: n - 1 }[e.key];
        if (index != null) { e.preventDefault(); select(index, true); }
      };
      strip.append(tab);
      root.append(panel);
      views.push({ tab, panel });
    });
    select(Math.max(0, items.findIndex((x) => x.value === value)), false);
    return root;
  }
  function dialog({ title, children, onClose, initialFocus, dismiss = true }) {
    const prev = document.activeElement;
    const el = container('dialog', 'dialog', { title, label: title, children });
    if (dismiss) el.prepend(iconButton({ label: '关闭', icon: '×', kind: 'ghost', className: 'ui-dismiss', onClick: () => el.close() }));
    el.addEventListener('close', () => {
      el.remove();
      if (prev?.isConnected && !document.querySelector('dialog[open]:not(:focus-within)')) prev.focus({ preventScroll: true });
      onClose?.(el.returnValue);
    }, { once: true });
    document.body.append(el);
    el.showModal();
    initialFocus?.focus({ preventScroll: true });
    return el;
  }
  const confirm = ({ title = '请确认', message, accept = '确认', danger = false }) => new Promise((resolve) => {
    const no = button({ label: '取消', kind: 'ghost', onClick: () => el.close() });
    const yes = button({ label: accept, kind: danger ? 'danger' : 'primary', onClick: () => el.close('ok') });
    const el = dialog({ title, children: [node('p', '', message), group({ items: [no, yes] })], dismiss: false,
      initialFocus: no, onClose: (result) => resolve(result === 'ok') });
  });

  // 使用单个宿主浮层。关闭或锚点卸载时释放事件，点外部控件不抢回焦点。
  let current;
  function popover({ anchor, title, children, onClose, point, menu = false }) {
    current?.close(false);
    const el = container('div', 'popover', { title, label: title, children });
    const controller = new AbortController();
    const { signal } = controller;
    el.setAttribute('role', menu ? 'menu' : 'dialog');
    el.tabIndex = -1;
    anchor?.setAttribute('aria-expanded', 'true');
    (anchor?.closest('dialog') || document.body).append(el);
    const watch = new MutationObserver(() => { if (anchor && !anchor.isConnected) el.close(false); });
    watch.observe(document.body, { childList: true, subtree: true });
    el.close = (restore = true) => {
      if (signal.aborted) return;
      controller.abort();
      watch.disconnect();
      current = null;
      el.remove();
      anchor?.setAttribute('aria-expanded', 'false');
      if (restore) anchor?.focus({ preventScroll: true });
      onClose?.();
    };
    current = el;
    const place = () => {
      const r = anchor?.getBoundingClientRect();
      const x = point?.x ?? r?.left ?? 8, y = point?.y ?? r?.bottom ?? 8;
      const top = y + el.offsetHeight + 12 > innerHeight ? (point?.y ?? r?.top ?? y) - el.offsetHeight - 4 : y + 4;
      el.style.left = Math.max(8, Math.min(x, innerWidth - 8 - el.offsetWidth)) + 'px';
      el.style.top = Math.max(8, Math.min(top, innerHeight - 8 - el.offsetHeight)) + 'px';
    };
    const outside = (e) => { if (!el.contains(e.target) && !anchor?.contains(e.target)) el.close(false); };
    document.addEventListener('pointerdown', outside, { capture: true, signal });
    document.addEventListener('focusin', outside, { capture: true, signal });
    document.addEventListener('scroll', place, { capture: true, signal });
    window.addEventListener('resize', place, { signal });
    el.addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Escape') { e.preventDefault(); el.close(); return; }
      if (!menu) return;
      const all = [...el.querySelectorAll('button:enabled')];
      const n = all.length, i = all.indexOf(document.activeElement);
      const next = { ArrowDown: (i + 1) % n, ArrowUp: (i + n - 1) % n, Home: 0, End: n - 1 }[e.key];
      if (all[next]) { e.preventDefault(); all[next].focus(); }
    });
    place();
    (el.querySelector('input,button:enabled,select,textarea') || el).focus({ preventScroll: true });
    return el;
  }
  function dropdown({ items, ...opts }) {
    const children = items.map(({ onClick, ...item }) => {
      const btn = button({ ...item, onClick: (e) => { el.close(); return onClick?.(e); } });
      btn.setAttribute('role', 'menuitem');
      return btn;
    });
    const el = popover({ ...opts, menu: true, children });
    return el;
  }
  function tooltip(anchor, text) {
    const ctrl = new AbortController();
    const show = () => env.tooltip.show(anchor, env.esc(text));
    const hide = () => { if (env.tooltip.anchor === anchor) env.tooltip.hide(); };
    for (const [name, fn] of Object.entries({ mouseenter: show, focus: show, mouseleave: hide, blur: hide })) {
      anchor.addEventListener(name, fn, { signal: ctrl.signal });
    }
    return () => { ctrl.abort(); hide(); };
  }

  const message = (kind, { message, retry }) => {
    const el = node('div', 'ui-feedback ui-' + kind, message);
    el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    if (retry) el.append(button({ label: '重试', onClick: retry }));
    return el;
  };
  // 只转换展示名，筛选值和对象标识保持插件原值。
  const sources = new Map(Object.entries({
    manual: '手动', doc: '正文', task: '任务', tasks: '任务', video: '视频', pdf: 'PDF', ref: '参考文献',
    manuscript: '正文', manuscripts: '稿件', annotation: '批注', annotations: '批注', history: '历史',
    subtitle: '字幕', subtitles: '字幕', image: '图片', skeleton: '骨架', reference: '参考文献',
    brief: '简报', briefs: '简报', evidence: '证据', note: '批注', general: '常规', review: '评阅', check: '核查',
  }));
  const ui = {
    sourceName: key => sources.get(key) || key,
    version: 1, button, iconButton, buttonGroup: group, input: (opts) => field('input', opts),
    textarea: (opts) => field('textarea', opts), select: (opts) => field('select', opts),
    badge: ({ label }) => node('span', 'ui-badge', label), tag: ({ label }) => node('span', 'ui-tag', label),
    codeBlock: ({ code }) => node('pre', 'ui-code', node('code', '', code)), tooltip,
    tabs, list, tree: (opts) => list({ ...opts, tree: true }), dialog, confirm, popover, dropdown,
    contextMenu: ({ event, ...opts }) => {
      event.preventDefault();
      return dropdown({ anchor: event.currentTarget, point: { x: event.clientX, y: event.clientY }, ...opts });
    },
    toast: env.toast, undo: ({ message, run, label = '撤销' }) => env.toast(message, false, { label, run }),
    loading: (opts = { message: '正在载入…' }) => message('loading', opts),
    empty: (opts = { message: '暂无内容' }) => message('empty', opts), error: (opts) => message('error', opts),
    progress: ({ label, value, max = 100 }) => {
      const el = labelOf(node('progress', 'ui-progress'), label);
      el.max = max;
      if (value != null) el.value = value;
      return el;
    },
    composer: window.Composer, get noteCards() { return window.NoteCards; }, get marginLayout() { return window.MarginLayout; },
    split: ({ app, state = {}, target, from, dir = 'h', keepFocus }) => env.showApp(app, state, target, from, { dir, keepFocus }),
  };
  for (const name of ['panel', 'section', 'card', 'row', 'stack', 'actionBar', 'filterBar']) {
    ui[name] = (opts) => container(({ card: 'article', section: 'section' })[name] || 'div', name, opts);
  }
  Object.defineProperty(env, 'ui', { value: Object.freeze(ui), enumerable: true });
})(window.Tiling);
