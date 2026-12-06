// Marglot · 朱批（原 paper-review）前端（无构建步骤；KaTeX 为本地 vendor）。
'use strict';
(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  // 工具名由服务端按 marglot/branding.py 填进 <meta name="application-name">，前端不写死。
  const APP_SHORT = (() => { const v = document.querySelector('meta[name="application-name"]')?.dataset.short || '';
    return v && !v.startsWith('{{') ? v : '审阅'; })();
  const LANG_NAME = { zh: '中文', en: '英文', both: '中英' };
  const STATUS_NAME = { open: '待处理', addressed: '已处理', declined: '不采纳', closed: '已接受' };
  const TAGS = ['措辞', '逻辑', '数据核对', '删减', '引用'];
  const LEVEL = { part: 0, section: 1, subsection: 2, subsubsection: 3 };

  const S = {
    papers: [], pid: null, doc: null, base: null, supp: false, docId: 'main', docs: [], docsInfo: null, docCounts: {},
    allNotes: [], notes: [], notesBy: new Map(), rounds: [], notesStamp: '',
    view: 'dual', filters: { notes: false, status: '' },  // 插件的筛选键由插件声明（PLUG.filters）
    rowEls: [], scopes: [], selection: null, observer: null, refOptions: [], loading: false,
  };

  // 界面状态（每个浏览器各自记住，见 prefs）。默认只露出一行极简顶栏，其余都在“设置”里。插件可以在这里放自己的开关。
  const UI = { autohide: true, barHidden: false, notes: false, width: 'm', away: false, settings: false, swipe: true };
  // 触屏界面（底部工具栏、段落操作条、底部抽屉）：手机与窄窗（≤ 900 px），以及平板。
  // 平板 = 触屏 + 视口宽 600–1500 px + 屏幕两边都 ≥ 600 px（不看视口高度：键盘弹出会压矮视口）。与 app.css 的媒体查询一致。
  const TABLET_Q = '(hover: none) and (pointer: coarse) and (min-width: 600px) and (max-width: 1500px) and (min-device-width: 600px) and (min-device-height: 600px)';
  const TOUCH_Q = `(max-width: 900px), ${TABLET_Q}`;
  // 平板横屏（≥ 1000 px）：单语视图目录常驻左侧，双栏视图中英并排。
  const WIDE_Q = `${TABLET_Q} and (orientation: landscape) and (min-width: 1000px)`;
  const isMobile = () => window.matchMedia(TOUCH_Q).matches;
  const isTablet = () => window.matchMedia(TABLET_Q).matches;
  const isTabletWide = () => window.matchMedia(WIDE_Q).matches;
  const canHover = () => !window.matchMedia('(hover: none)').matches;
  // 没有记过视图时：桌面默认双栏；手机默认中文单语（双栏在手机上是中英上下堆叠，篇幅翻倍），段内可“对照”英文。
  const defaultView = () => (isMobile() ? 'zh' : 'dual');
  // 程序触发的滚动（跳到未读、跳到批注、目录跳转）期间不自动收起工具栏，否则刚点的按钮会滑走。
  let quietUntil = 0;
  const quietScroll = (ms = 700) => { quietUntil = Date.now() + ms; };

  const prefs = {
    get(key, fallback) {
      try { const v = localStorage.getItem('paper-review:' + key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
    },
    set(key, value) { try { localStorage.setItem('paper-review:' + key, JSON.stringify(value)); } catch { /* 浏览器禁用存储时忽略 */ } },
  };

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const pidOf = (row) => row.id || row.key;
  const rowDomId = (row, i) => (row.id ? 'p-' + row.id : 'r-' + i);
  const anchorId = (lang, key) => `L-${lang}-${key}`;

  // retries：仅对幂等请求（带 client_request_id 的新建批注）使用；超时或网络错误时用同一个 body 重试。
  async function api(path, { method = 'GET', body, retries = 0, timeoutMs = 0 } = {}) {
    const opts = { method, headers: {} };
    if (method !== 'GET') {
      opts.headers['X-Paper-Review'] = '1';
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body || {});
    }
    let res;
    for (let attempt = 0; ; attempt++) {
      const ctrl = timeoutMs ? new AbortController() : null;
      const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
      try {
        res = await fetch('api/' + path, ctrl ? { ...opts, signal: ctrl.signal } : opts);
        break;
      } catch (err) {
        if (attempt >= retries) { const e = new Error(ctrl && ctrl.signal.aborted ? '请求超时，请检查网络后重试' : `网络错误：${err.message}`); e.network = true; throw e; }
        await new Promise((r) => setTimeout(r, 500 * (attempt + 1)));
      } finally { if (timer) clearTimeout(timer); }
    }
    let data = null;
    try { data = await res.json(); } catch { data = null; }
    if (!res.ok) throw new Error((data && data.detail) || `${res.status} ${res.statusText}`);
    return data;
  }

  function fmtTime(value) {
    if (value === null || value === undefined || value === '') return '–';
    const d = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  // 当天的时间只显示时分。
  function fmtShort(value) {
    if (value === null || value === undefined || value === '') return '–';
    const d = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    const now = new Date();
    if (d.toDateString() !== now.toDateString()) return fmtTime(value);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }

  let toastTimer = null;
  function toast(message, error = false) {
    const t = $('#toast');
    t.textContent = message;
    t.className = error ? 'error' : '';
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, error ? 6000 : 2600);
  }

  function showBanner(text, action, handler) {
    const b = $('#banner');
    b.innerHTML = `<span>${esc(text)}</span>` + (action ? `<button class="btn small" type="button">${esc(action)}</button>` : '');
    b.hidden = false;
    if (action) b.querySelector('button').addEventListener('click', handler, { once: true });
    syncHeaderHeight();
  }
  function hideBanner() { $('#banner').hidden = true; syncHeaderHeight(); }

  // ---------------------------------------------------------------- 偏好
  function applyPrefs() {
    loadNv();
    S.view = prefs.get('view', defaultView());
    setView(S.view, false);
    setTheme(prefs.get('theme', 'auto'), false);
    setFont(prefs.get('font', 'serif'), false);
    setSize(prefs.get('size', 'm'), false);
    setWidth(prefs.get('width', 'm'), false);
    $('#s-ids').checked = prefs.get('ids', true);
    document.body.classList.toggle('hide-ids', !$('#s-ids').checked);
    UI.autohide = prefs.get('autohide', true) !== false;
    UI.barHidden = prefs.get('barHidden', false) === true;
    UI.notes = prefs.get('notesCollapsed', false) === true;
    UI.swipe = prefs.get('swipe', true) !== false;
    $('#s-swipe').checked = UI.swipe;
    calibrateMeasure();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { calibrateMeasure(); applyLayout(); });
    applyUi();
  }
  // 同一设置可能有两组按钮（顶栏与设置面板），按 data-属性统一标出当前值。
  function pressed(attr, value) {
    $$(`button[data-${attr}]`).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset[attr] === value)));
  }
  function setView(view, save = true) {
    const next = ['dual', 'zh', 'en'].includes(view) ? view : 'dual';
    // 切换语言时保持阅读位置：记下视口顶部那一段，换完版式后把它放回原处。
    const anchor = S.doc && S.rowEls && S.rowEls.length && next !== S.view ? topVisibleRow() : null;
    const anchorEl = anchor && document.getElementById(anchor.id);
    const oldHeight = anchorEl ? anchorEl.getBoundingClientRect().height : 0;
    S.view = next;
    document.body.classList.remove('view-dual', 'view-zh', 'view-en');
    document.body.classList.add('view-' + S.view);
    pressed('view', S.view);
    if (save) prefs.set('view', S.view);
    PLUG.each('viewChanged', { save });
    if (S.doc) selectPara(null);
    applyLayout();
    if (anchorEl && anchorEl.offsetParent !== null) {
      const ratio = oldHeight ? anchorEl.getBoundingClientRect().height / oldHeight : 1;
      quietScroll();
      scrollToRow(anchor.id, anchor.offset < 0 ? anchor.offset * ratio : anchor.offset);
    }
  }
  function setTheme(theme, save = true) {
    if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', theme);
    pressed('theme', theme);
    if (save) prefs.set('theme', theme);
    syncThemeColor();
  }
  // iOS Safari 用 theme-color 给状态栏和地址栏着色：取当前主题的桌面底色（顶栏画在桌面上）。
  function syncThemeColor() {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    meta.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--desk').trim());
  }
  // 行顺序：服务端给的是逻辑顺序；插件可以给出另一种（钩子 rowOrder，如按 LaTeX 源码顺序），并经
  // rowsReordered 更新自己记的行下标。
  function orderRows(doc) {
    if (!doc._logical) doc._logical = doc.rows.slice();
    const logical = doc._logical;
    const rows = PLUG.collect('rowOrder', logical).find(Boolean) || logical.slice();
    PLUG.each('rowsReordered', new Map(rows.map((r, i) => [r, i])), doc);
    let section = -1;
    rows.forEach((r, i) => {
      if (r.type === 'heading' && ['part', 'section', 'subsection', 'subsubsection'].includes(r.level)) section = i;
      else if (r.type === 'block') r.section = section;
    });
    doc.rows = rows;
  }
  // 插件改了行顺序的依据之后调用：保持阅读位置重排正文。
  function reorderRows() {
    if (!S.doc) return;
    const anchor = topVisibleRow();
    orderRows(S.doc);
    renderDoc();
    PLUG.each('rendered');
    applyFilters();
    if (anchor) scrollToRow(anchor.id, anchor.offset);
  }
  function setFont(font, save = true) {
    document.body.classList.toggle('font-sans', font === 'sans');
    pressed('font', font);
    if (save) { prefs.set('font', font); calibrateMeasure(); applyLayout(); }
  }
  function setSize(size, save = true) {
    document.body.classList.remove('size-s', 'size-l');
    if (size !== 'm') document.body.classList.add('size-' + size);
    pressed('size', size);
    if (save) { prefs.set('size', size); calibrateMeasure(); applyLayout(); }
  }
  function setWidth(width, save = true) {
    UI.width = ['s', 'm', 'l'].includes(width) ? width : 'm';
    document.body.classList.remove('width-s', 'width-l');
    if (UI.width !== 'm') document.body.classList.add('width-' + UI.width);
    pressed('width', UI.width);
    if (save) { prefs.set('width', UI.width); calibrateMeasure(); applyLayout(); }
  }

  // ---------------------------------------------------------------- 卡片：可拖动的缝、停靠面板、卡片关闭按钮
  // 桌面上卡片之间的缝是分隔条（index.html 里的 .splitter）：拖动或方向键调宽度，双击恢复默认，宽度记在本浏览器。
  //   data-var      调的是 body 上的哪个 CSS 变量；不写时调当前停靠在右侧的面板（插件经 mountDrawer 挂载的抽屉）
  //   data-dir      1：卡片在缝的左侧（向右拖变宽）；-1：卡片在缝的右侧
  //   data-squeeze  卡片变宽会挤占正文卡片：正文卡片不窄于 --doc-min
  //   data-needs    拖动后 body 必须仍有这个类（例如侧栏放不下会退回段下），否则退回上一个宽度
  // 手机与平板（触屏界面）不显示分隔条，面板仍是底部抽屉。
  const docMin = () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--doc-min')) || 560;
  const PANELS = [];
  let panelOpen = null;  // 最近打开、仍开着的停靠面板
  const panelKey = (el) => 'panelW:' + el.id;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function dockPanel(el) {
    if (!el.id || PANELS.includes(el)) return;
    PANELS.push(el);
    el.classList.add('card-panel');
    new MutationObserver(() => syncPanels(el)).observe(el, { attributes: true, attributeFilter: ['hidden'] });
    new ResizeObserver(() => syncPanels()).observe(el);
    syncPanels(el);
  }
  // 停靠面板开着时（桌面），正文卡片让出右侧：body.panel-open 与 --panel-w（开着的面板里最宽的那个）。
  function syncPanels(changed) {
    const open = PANELS.filter((el) => !el.hidden);
    if (changed && !changed.hidden) panelOpen = changed;
    if (!open.includes(panelOpen)) panelOpen = open[open.length - 1] || null;
    const docked = !isMobile() && open.length > 0;
    for (const el of PANELS) {
      const w = prefs.get(panelKey(el), null);
      const want = docked && !el.hidden && w ? `${w}px` : '';
      if (el.style.width !== want) el.style.width = want;
    }
    const width = docked ? Math.max(...open.map((el) => el.getBoundingClientRect().width)) : 0;
    const body = document.body;
    const before = body.style.getPropertyValue('--panel-w');
    body.classList.toggle('panel-open', docked);
    if (docked) body.style.setProperty('--panel-w', `${Math.round(width)}px`);
    else body.style.removeProperty('--panel-w');
    if (body.style.getPropertyValue('--panel-w') !== before) scheduleCardLayout();
  }
  let cardLayoutQueued = false;
  function scheduleCardLayout() {
    if (cardLayoutQueued) return;
    cardLayoutQueued = true;
    requestAnimationFrame(() => { cardLayoutQueued = false; applyLayout(); });
  }
  function splitWidth(sp) {
    if (!sp.dataset.var) return panelOpen ? panelOpen.getBoundingClientRect().width : 0;
    return parseFloat(getComputedStyle(document.body).getPropertyValue(sp.dataset.var)) || 0;
  }
  function setSplitWidth(sp, w) {
    const value = w == null ? null : Math.round(w);
    if (sp.dataset.var) {
      if (value == null) document.body.style.removeProperty(sp.dataset.var);
      else document.body.style.setProperty(sp.dataset.var, `${value}px`);
      prefs.set('cardW:' + sp.id, value);
      applyLayout();
    } else if (panelOpen) {
      prefs.set(panelKey(panelOpen), value);
      syncPanels();
    }
  }
  // 一次调整：限制在最小 / 最大值与正文最小宽度之内；破坏 data-needs 时退回。
  function resizeSplit(sp, w, start) {
    const lo = +sp.dataset.min || 200;
    let hi = +sp.dataset.max || 1200;
    if (sp.hasAttribute('data-squeeze')) hi = Math.min(hi, start.w + start.doc - docMin());
    const prev = splitWidth(sp);
    setSplitWidth(sp, clamp(w, lo, Math.max(lo, hi)));
    const need = sp.dataset.needs;
    if (need && !document.body.classList.contains(need)) setSplitWidth(sp, prev);
  }
  function initSplitters() {
    for (const sp of $$('.splitter')) {
      if (sp.dataset.var) {
        const w = prefs.get('cardW:' + sp.id, null);
        if (w) document.body.style.setProperty(sp.dataset.var, `${w}px`);
      }
      const dir = +sp.dataset.dir || 1;
      const begin = () => ({ w: splitWidth(sp), doc: $('#doc').getBoundingClientRect().width });
      sp.addEventListener('pointerdown', (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        sp.setPointerCapture(ev.pointerId);
        sp.classList.add('dragging');
        document.body.classList.add('splitting');
        const start = { ...begin(), x: ev.clientX };
        let raf = 0;
        let lastX = ev.clientX;
        const step = () => { raf = 0; resizeSplit(sp, start.w + dir * (lastX - start.x), start); };
        const move = (e) => { lastX = e.clientX; if (!raf) raf = requestAnimationFrame(step); };
        const end = () => {
          sp.removeEventListener('pointermove', move);
          sp.classList.remove('dragging');
          document.body.classList.remove('splitting');
          if (raf) { cancelAnimationFrame(raf); step(); }
        };
        sp.addEventListener('pointermove', move);
        sp.addEventListener('pointerup', end, { once: true });
        sp.addEventListener('pointercancel', end, { once: true });
      });
      sp.addEventListener('dblclick', () => setSplitWidth(sp, null));
      sp.addEventListener('keydown', (ev) => {
        const d = { ArrowLeft: -16, ArrowRight: 16 }[ev.key];
        if (d) { ev.preventDefault(); const start = begin(); resizeSplit(sp, start.w + dir * d * (ev.shiftKey ? 4 : 1), start); }
        else if (ev.key === 'Home') { ev.preventDefault(); setSplitWidth(sp, null); }
      });
    }
    // 卡片关闭按钮：data-for 指向已有的开合按钮，点它等于点那个按钮（入口、快捷键、状态都不变）。
    document.addEventListener('click', (ev) => {
      const b = ev.target instanceof Element ? ev.target.closest('.card-close[data-for]') : null;
      const target = b && document.getElementById(b.dataset.for);
      if (target) target.click();
    });
  }

  // 顶栏当前遮住的高度（自动隐藏或手动隐藏、滑出视野时为 0）。
  const barGone = () => UI.away || (UI.barHidden && !document.body.classList.contains('bar-peek'));
  const headerOffset = () => (barGone() ? 0 : $('#top').getBoundingClientRect().height);

  function syncHeaderHeight() {
    document.documentElement.style.setProperty('--header-h', Math.round(headerOffset()) + 'px');
  }

  // ---------------------------------------------------------------- 界面开关与快捷键
  function applyUi() {
    const body = document.body;
    body.classList.toggle('autohide', UI.autohide);
    body.classList.toggle('bar-hidden', UI.barHidden);
    body.classList.toggle('notes-collapsed', UI.notes);
    pressed('fold', UI.notes ? 'fold' : 'open');
    $$('.opt-autohide').forEach((box) => { box.checked = UI.autohide; });
    if (!UI.autohide) setAway(false);
    PLUG.each('applyUi');  // 插件给 body 加减自己的类（在测量版式之前）
    syncHeaderHeight();
    applyLayout();
  }

  // 英文版心按实际字体校准：每行约 95 个字符（中文为每行 44 个汉字，按 em 计即可）；“版心”设置按比例缩放。
  const MEASURE_SAMPLE = 'Ground truth in simulation plays the role of privileged information for the policy. ';
  const WIDTH_SCALE = { s: 0.76, m: 1, l: 1.18 };  // 窄档英文约 72 字符
  function calibrateMeasure() {
    const probe = document.createElement('span');
    probe.className = 'cell en';
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;left:-99999px;top:0;';
    probe.textContent = MEASURE_SAMPLE.repeat(4);
    document.body.appendChild(probe);
    const avg = probe.getBoundingClientRect().width / probe.textContent.length;
    probe.remove();
    // 平板一行约 72 字符（手持阅读距离近、版心窄）；“版心”设置在平板上不出现，不缩放。
    const chars = isTablet() ? 72 : 95 * WIDTH_SCALE[UI.width || 'm'];
    if (avg > 2) document.body.style.setProperty('--measure-en', `${Math.round(avg * chars)}px`);
  }

  // 批注默认显示在段落下方；版式插件（如批注侧栏）在 layout 钩子里改版式，relayout 钩子里重排卡片。
  const applyLayout = () => PLUG.each('layout');
  const relayout = () => PLUG.each('relayout');
  // 卡片位置由插件在下一帧重排，所以等布局稳定后再执行 fn（如把卡片滚入视野）。
  function afterLayout(fn) { relayout(); requestAnimationFrame(() => requestAnimationFrame(fn)); }

  function setUi(key, value, pref) {
    UI[key] = value;
    prefs.set(pref, value);
    applyUi();
  }

  function toggleBar() {
    setUi('barHidden', !UI.barHidden, 'barHidden');
    document.body.classList.remove('bar-peek');
    syncHeaderHeight();
    if (UI.barHidden) toast('顶栏已隐藏；按 h 或把鼠标移到页面顶端时显示');
  }

  // 手机上有底部抽屉打开时（设置，或插件的抽屉，钩子 sheetOpen），页面不随手势滚动。
  const syncSheetState = () => document.body.classList.toggle('sheet-open',
    isMobile() && (UI.settings || PLUG.collect('sheetOpen').some(Boolean)));

  function toggleNotes() {
    $$('.row.notes-open').forEach((el) => el.classList.remove('notes-open'));
    setUi('notes', !UI.notes, 'notesCollapsed');
    toast(UI.notes ? '批注已全部收起；点段落旁的“批注 n”可单独展开' : '批注已全部展开');
  }

  function openSettings(section) {
    const panel = $('#settings-panel');
    if (isMobile()) { PLUG.each('sheetsClose'); selectPara(null); }
    panel.style.transform = '';
    panel.hidden = false;
    UI.settings = true;
    $('#settings-btn').setAttribute('aria-expanded', 'true');
    $('#sheet-scrim').hidden = !isMobile();
    syncSheetState();
    if (!isMobile()) setAway(false);
    if (section) {
      const el = panel.querySelector(`[data-section="${section}"]`);
      if (el) panel.scrollTop = Math.max(0, el.offsetTop - 44);
    }
  }
  function closeSettings() {
    if (!UI.settings) return;
    $('#settings-panel').hidden = true;
    UI.settings = false;
    $('#settings-btn').setAttribute('aria-expanded', 'false');
    $('#sheet-scrim').hidden = true;
    syncSheetState();
  }
  function toggleSettings(section) { if (UI.settings) closeSettings(); else openSettings(section); }

  // 自动隐藏（默认开）：向下滚动时顶栏滑出，向上滚动或鼠标碰到页面顶端时回来。
  let lastScrollY = 0;
  function setAway(value) {
    if (UI.away === value) return;
    UI.away = value;
    document.body.classList.toggle('header-away', value);
    syncHeaderHeight();
  }
  function setPeek(value) {
    if (document.body.classList.contains('bar-peek') === value) return;
    document.body.classList.toggle('bar-peek', value);
    syncHeaderHeight();
  }

  function autohideOnScroll() {
    const y = window.scrollY;
    const dy = y - lastScrollY;
    lastScrollY = y;
    if (!UI.autohide) return;
    if (y < 60) { setAway(false); return; }
    // 读到页尾时把工具栏放回来（Safari 的做法）。
    if (y + window.innerHeight >= document.documentElement.scrollHeight - 24) { setAway(false); return; }
    if (Date.now() < quietUntil) return;
    const top = $('#top');
    const active = document.activeElement;
    // 触屏上 :hover 会“粘”在最后点过的元素上，只在有悬停能力的设备上把“指针停在顶栏”当作忙。
    const hovering = window.matchMedia('(hover: hover)').matches && top.matches(':hover');
    const busy = UI.settings || hovering || document.body.classList.contains('p-active')
      || (active && top.contains(active) && /^(SELECT|INPUT|TEXTAREA)$/.test(active.tagName));
    if (dy > 4 && !busy) setAway(true);
    else if (dy < -4) setAway(false);
  }

  function onShortcut(ev) {
    if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const t = ev.target;
    if (t instanceof Element && (t.isContentEditable || t.closest('input, textarea, select'))) return;
    if (document.querySelector('dialog[open], .zoom')) return;
    if (ev.key === 'Escape') { closeSettings(); PLUG.each('sheetsClose'); selectPara(null); return; }
    const actions = {
      h: toggleBar, b: () => toggleSettings(), ',': () => toggleSettings(), n: toggleNotes,
      j: () => jumpPending(1), k: () => jumpPending(-1),
      ...PLUG.hotkeys,
    };
    const action = actions[ev.key];
    if (!action) return;
    ev.preventDefault();
    action();
  }

  // 前端插件（static/plugins.js；插件脚本由服务端按已启用插件注入）。核心只按钩子、插槽与服务名调用插件。
  // 核心已用的单键快捷键，插件不能覆盖。
  const CORE_KEYS = ['h', 'b', ',', 'n', 'j', 'k', 'Escape'];
  // 核心快捷键的说明（交给提供快捷键说明的插件；插件自己的键在各自的 keyHelp 里，按 order 排在一起）。
  const CORE_KEY_HELP = [
    { order: 10, keys: '<kbd>h</kbd>', text: '隐藏 / 显示顶栏' },
    { order: 20, keys: '<kbd>b</kbd>', text: '打开 / 关闭设置' },
    { order: 40, keys: '<kbd>n</kbd>', text: '收起 / 展开全部批注' },
    { order: 60, keys: '<kbd>j</kbd> / <kbd>k</kbd>', text: '跳到下一条 / 上一条待处理批注' },
    { order: 90, keys: '<kbd>Esc</kbd>', text: '关闭设置或批注编辑框' },
    { order: 100, keys: '<kbd>Ctrl</kbd>+<kbd>Enter</kbd>', text: '保存批注' },
  ];
  // 交给前端插件的核心服务。函数声明会提升，这里可以先引用；插件在初始化时只登记，不立即调用。
  const PLUG = window.Marglot.start({
    api, esc, findQuote, toast, S, UI, prefs, fmtTime: (t) => fmtTime(t), LANG_NAME, STATUS_NAME, $, $$,
    loadNotes: () => loadNotes(), rerenderAllNotes: () => rerenderAllNotes(),
    isChanged: (row) => isChanged(row), noteVisible: (n) => noteVisible(n), pidOf: (row) => pidOf(row),
    rowDomId: (row, i) => rowDomId(row, i), roundOf: (n) => roundOf(n),
    fmtNum: (n) => fmtNum(n), headerOffset: () => headerOffset(), isMobile: () => isMobile(), isTablet: () => isTablet(),
    isTabletWide: () => isTabletWide(), applyFilters: () => applyFilters(), docQuery: () => docQuery(),
    setFilter: (key, value) => { S.filters[key] = value; if (S.doc) applyFilters(); },
    pulse: (el, c) => pulse(el, c), quietScroll: (ms) => quietScroll(ms), selectPara: (el) => selectPara(el),
    syncPbar: () => syncPbar(), openSettings: (section) => openSettings(section), closeSettings: () => closeSettings(),
    syncSheetState: () => syncSheetState(), applyUi: () => applyUi(), relayout: () => relayout(), zoom: (src, node) => zoom(src, node), revealRow: (el) => revealRow(el),
    setActive: (id, opts) => setActive(id, opts), marksFor: (id) => marksFor(id), pressed: (a, v) => pressed(a, v),
    renderMath: (el) => renderMath(el), reorderRows: () => reorderRows(), scrollToHash: (h) => scrollToHash(h),
    setBase: (ref) => { S.base = ref; updateUrl(); loadDoc({ keep: true }); },
    countsChanged: () => PLUG.each('countsChanged'), keyHelp: () => [...CORE_KEY_HELP, ...PLUG.fields('keyHelp').flat()],
    attachSheetDrag: (sheet, grab) => attachSheetDrag(sheet, grab),
    // 抽屉挂载点（插槽 drawer）：插件的抽屉与浮层放在这里，而不是随意 append 到 body 末尾。
    mountDrawer: (el) => { const mark = document.querySelector('template[data-slot="drawer"]'); if (mark) mark.before(el); else document.body.appendChild(el); dockPanel(el); },
    reload: async () => { await PLUG.eachAsync('load', { pid: S.pid, docId: S.docId }); renderDoc(); applyFilters(); },
    scrollToPara: (pid) => { const el = S.rowEls && S.rowEls.find((x) => x.dataset.pid === pid); if (el) revealRow(el).scrollIntoView({ block: 'center' }); },
  }, CORE_KEYS);
  for (const pf of PLUG.filters) S.filters[pf.key] = '';
  const pluginFilter = (key) => PLUG.filters.find((pf) => pf.key === key);
  // 插件在段落与批注卡片里的按钮（选择器 → 处理函数），以及手机上轻点不算“选中段落”的元素。
  const ROW_CLICKS = PLUG.handlersOf('rowClicks');
  const NOTE_CLICKS = PLUG.handlersOf('noteClicks');
  const TAP_IGNORE = ['a, button, [role="button"], input, textarea, select, .notes, .fold-bar, mark.qmark', ...PLUG.fields('tapIgnore')].join(', ');

  // 插件声明的下拉筛选（带 options 的）放进“对比与筛选”的 filters 插槽；其余筛选的控件与插槽内容由插件自己提供。
  function mountPlugins() {
    const mark = document.querySelector('template[data-slot="filters"]');
    if (mark) {
      for (const pf of PLUG.filters.filter((f) => f.options)) {
        mark.insertAdjacentHTML('beforebegin', `<div class="set-row"><span class="set-label">${esc(pf.label)}</span>` +
          `<select id="f-${esc(pf.key)}" aria-label="${esc(pf.aria || pf.label)}">` +
          pf.options.map(([v, name]) => `<option value="${esc(v)}">${esc(name)}</option>`).join('') + '</select></div>');
        $('#f-' + pf.key).addEventListener('change', (ev) => { S.filters[pf.key] = ev.target.value; if (S.doc) applyFilters(); });
      }
    }
    PLUG.mountSlots();
  }

  // ---------------------------------------------------------------- 载入
  async function init() {
    window.Marglot.hideDisabled();  // 标了 data-plugin 的界面只在对应插件启用时显示
    mountPlugins();
    applyPrefs();
    bindChrome();
    bindMobile();
    PLUG.each('breakpoint');
    syncThemeColor();
    new ResizeObserver(syncHeaderHeight).observe($('#top'));
    try {
      const info = await api('papers');
      S.papers = info.papers;
      const params = new URLSearchParams(location.search);
      const wanted = params.get('paper');
      const match = wanted && S.papers.find((p) => p.id === wanted || p.dir === wanted);
      S.pid = match ? match.id : info.default;
      if (wanted && !match) toast(`没有找到论文 ${wanted}，已打开 ${S.pid}`, true);
      S.base = params.get('base') || null;
      S.supp = params.get('supp') === '1';
      for (const sel of [$('#paper-select'), $('#work-select')]) {
        sel.innerHTML = S.papers.map((p) => `<option value="${esc(p.id)}" title="${esc(p.dir)}">${esc(paperName(p))}</option>`).join('');
        sel.value = S.pid;
      }
      // 论文名本身就是工作切换器：多于一篇时，名字后出现箭头，点击打开叠在上面的下拉框。
      const multi = S.papers.length > 1;
      $('#work-picker').classList.toggle('multi', multi);
      $('#short-name').tabIndex = multi ? -1 : 0;
      const cur = S.papers.find((p) => p.id === S.pid);
      if (cur) $('#short-name').textContent = paperName(cur);
      await loadDocs();
      const wantedDoc = params.get('doc');
      S.docId = wantedDoc && S.docs.some((d) => d.id === wantedDoc) ? wantedDoc
        : (S.docs.some((d) => d.id === 'main') ? 'main' : (S.docs[0] || { id: 'main' }).id);
      if (wantedDoc && wantedDoc !== S.docId) toast(`没有找到文档 ${wantedDoc}，已打开 ${S.docId}`, true);
      if (S.docId !== 'main') S.supp = false;
      fillDocSelect();
      updateUrl();
      await loadDoc();
    } catch (err) {
      showDocError(err);
    }
    setInterval(poll, 20000);
  }

  function query(extra = {}) {
    const q = new URLSearchParams();
    if (S.base) q.set('base', S.base);
    if (S.supp) q.set('supp', '1');
    if (S.docId && S.docId !== 'main') q.set('doc', S.docId);
    for (const [k, v] of Object.entries(extra)) q.set(k, v);
    return q.toString();
  }

  function updateUrl() {
    const q = new URLSearchParams();
    q.set('paper', S.pid);
    if (S.docId && S.docId !== 'main') q.set('doc', S.docId);
    if (S.base) q.set('base', S.base);
    if (S.supp) q.set('supp', '1');
    history.replaceState(null, '', '?' + q.toString() + location.hash);
  }

  function showDocError(err) {
    $('#doc').innerHTML = `<div class="doc-error">载入失败：${esc(err && err.message ? err.message : err)}</div>`;
  }

  async function loadDoc({ keep = false, refresh = false } = {}) {
    if (S.loading) return;
    S.loading = true;
    const anchor = keep ? topVisibleRow() : null;
    if (!keep) $('#doc').innerHTML = '<div class="loading">正在解析稿件…</div>';
    try {
      const doc = await api(`papers/${S.pid}/document?${query(refresh ? { refresh: '1' } : {})}`);
      S.doc = doc;
      orderRows(doc);
      applyDocMode();
      renderHeader();
      PLUG.each('docLoaded', S.doc);
      await Promise.all([loadNotes(), PLUG.eachAsync('load', { pid: S.pid, docId: S.docId })]);
      renderDoc();
      PLUG.each('rendered');
      applyFilters();
      updateSubmit();
      hideBanner();
      if (doc.header.base.note) showBanner(doc.header.base.note);
      if (anchor) scrollToRow(anchor.id, anchor.offset);
      else if (location.hash) scrollToHash(location.hash);
    } catch (err) {
      showDocError(err);
    } finally {
      S.loading = false;
    }
  }

  function renderHeader() {
    const h = S.doc.header;
    const dname = (S.doc.document && S.doc.document.id !== 'main') ? `${S.doc.document.name} · ` : '';
    document.title = `${dname}${S.doc.paper.name || h.title.zh || h.title.en || S.doc.paper.dir} · ${APP_SHORT}`;
    const name = $('#short-name');
    name.textContent = shortName(S.doc);
    name.title = [h.title.zh, h.title.en].filter(Boolean).join('\n') + '\n（点击回到开头）';
    const dirtyFiles = [...h.dirty.zh, ...h.dirty.en];
    // 插件的附加行（同步点、对比基准、页数…）按 order 排在提交之后。
    const extra = PLUG.collect('metaLines', S.doc).flat().map((x) => (typeof x === 'string' ? { order: 50, html: x } : x))
      .map((x, i) => ({ ...x, i })).sort((a, b) => (a.order ?? 50) - (b.order ?? 50) || a.i - b.i).map((x) => x.html);
    const lines = [
      `提交 <code title="${esc(h.commit.subject)}">${esc(h.commit.short)}</code>` +
        (dirtyFiles.length ? ` <span class="warn" title="未提交的改动：\n${esc(dirtyFiles.join('\n'))}">+${dirtyFiles.length} 未提交</span>` : ''),
      ...extra,
      `渲染 ${fmtTime(h.build.rendered_at)}，耗时 ${h.build.seconds}s`,
      `PDF 中 ${fmtTime(h.build.pdf.zh)} · 英 ${fmtTime(h.build.pdf.en)}（编号取自 .aux）`,
    ];
    renderDocsPanel();
    PLUG.each('header', S.doc);
    $('#meta-info').innerHTML = lines.map((line) => `<div>${line}</div>`).join('');
  }

  function paperName(p) {
    if (p.name) return p.name;
    return p.dir;
  }
  function shortName(doc) {
    if (doc.paper.name) return doc.paper.name;
    const title = doc.header.title || {};
    const en = (title.en || '').split(':')[0].trim();
    if (en && en.length <= 20) return en;
    const zh = (title.zh || '').split('：')[0].trim();
    if (zh && zh.length <= 14) return zh;
    return doc.paper.dir || doc.paper.id;
  }

  // ---------------------------------------------------------------- 工作与文档
  const docQuery = () => (S.docId && S.docId !== 'main' ? 'doc=' + encodeURIComponent(S.docId) : '');

  async function loadDocs() {
    try {
      S.docsInfo = await api(`papers/${S.pid}/docs`);
      S.docs = S.docsInfo.docs;
      for (const d of S.docs) if (d.counts && !S.docCounts[d.id]) S.docCounts[d.id] = d.counts;
    } catch (err) {
      S.docsInfo = null;
      S.docs = [];
      toast('读取文档清单失败：' + err.message, true);
    }
  }

  // 本轮条数与已提交待处理条数（切换器上显示）。
  function docCountText(id) {
    const c = S.docCounts[id] || {};
    const parts = [];
    if (c.current) parts.push(`本轮 ${c.current}`);
    if (c.pending) parts.push(`待处理 ${c.pending}`);
    return parts.join(' · ');
  }

  // 文档切换器：顶栏只显示文档名（“正文”），下拉列表里才带上语言与本轮/待处理条数。
  function fillDocSelect() {
    const sel = $('#doc-select');
    if (!sel) return;
    const picker = $('#doc-picker');
    const show = (on) => { sel.hidden = !on; picker.hidden = !on; $('#doc-crumb').hidden = !on; };
    if (!S.docs.length) { show(false); return; }
    show(true);
    sel.innerHTML = S.docs.map((d) => {
      const langs = d.langs.length === 2 ? '' : `（仅${LANG_NAME[d.langs[0]] || d.langs[0]}）`;
      const counts = docCountText(d.id);
      return `<option value="${esc(d.id)}">${esc(d.name)}${langs}${counts ? ' · ' + esc(counts) : ''}</option>`;
    }).join('');
    sel.value = S.docId;
    const guessed = !!(S.docsInfo && !S.docsInfo.declared);
    sel.title = guessed ? '切换文档（清单为自动识别，没有 paper-review.toml）' : '切换文档（清单取自 paper-review.toml）';
    sel.classList.toggle('guessed', guessed);
    const cur = S.docs.find((d) => d.id === S.docId);
    $('#doc-name').textContent = cur ? cur.name : S.docId;
    picker.title = sel.title;
  }

  function switchTo(pid, docId) {
    const q = new URLSearchParams();
    q.set('paper', pid);
    if (docId && docId !== 'main') q.set('doc', docId);
    location.search = q.toString();
  }

  // 只有一种语言的文档：视图固定为该语言（缺失一侧整体折叠），另一侧按钮禁用。
  function applyDocMode() {
    const mono = S.doc.document && S.doc.document.monolingual;
    document.body.classList.toggle('doc-mono', !!mono);
    $$('button[data-view]').forEach((b) => { b.disabled = !!mono && b.dataset.view !== mono; });
    if (mono && S.view !== mono) setView(mono, false);
    else if (!mono && S.view !== prefs.get('view', defaultView())) setView(prefs.get('view', defaultView()), false);
  }

  function renderDocsPanel() {
    const box = $('#docs-panel');
    if (!box || !S.docsInfo) return;
    const info = S.docsInfo;
    const rows = info.docs.map((d) => {
      const ext = PLUG.collect('docItem', d);  // 插件给的构建状态、时间与按钮
      const langs = d.langs.map((l) => LANG_NAME[l] || l).join(' / ');
      const parts = [...ext.flatMap((e) => e.parts || []), docCountText(d.id)].filter(Boolean);
      return `<div class="doc-item${d.id === S.docId ? ' current' : ''}" data-doc="${esc(d.id)}">` +
        `<div class="doc-line"><a class="doc-open" href="?${esc(new URLSearchParams(d.id === 'main' ? { paper: S.pid } : { paper: S.pid, doc: d.id }).toString())}">${esc(d.name)}</a>` +
        `<span class="muted small">${esc(d.kind_name)} · ${esc(langs)}${d.sync ? ' · 同步检查' : ''}</span>` +
        ext.map((e) => e.badge || '').join('') + '</div>' +
        (parts.length ? `<div class="doc-line muted small">${parts.map(esc).join(' · ')}</div>` : '') +
        ext.map((e) => e.extra || '').join('') +
        `<div class="doc-line"><button class="link" type="button" data-act="rebuild">重新解析</button>` +
        ext.map((e) => e.buttons || '').join('') + '</div></div>';
    }).join('');
    const orphans = Object.entries(info.orphans || {});
    box.innerHTML = rows +
      (orphans.length ? `<div class="warn small">批注库中还有不在清单里的文档：${orphans.map(([k, v]) => `${esc(k)}（${v.total} 条）`).join('、')}</div>` : '') +
      (info.errors || []).map((e) => `<div class="warn small">${esc(e)}</div>`).join('') +
      (info.declared ? `<div class="muted small">清单取自 <code>${esc(info.declaration)}</code></div>`
        : `<div class="muted small">没有 <code>${esc(info.declaration)}</code>，以上文档为自动识别。</div>`) +
      `<div class="doc-line"><button class="link" type="button" data-act="rebuild-all">重新解析全部文档</button>` +
      PLUG.collect('docsFoot', info).join('') + '</div>';
  }

  async function onDocsPanelClick(ev) {
    const b = ev.target instanceof Element ? ev.target.closest('button[data-act]') : null;
    if (!b) return;
    const act = b.dataset.act;
    const item = b.closest('.doc-item');
    const did = item && item.dataset.doc;
    const ext = PLUG.actions[act];
    if (ext && !ext.refresh) { ext.run({ did, item, button: b }); return; }
    b.disabled = true;
    try {
      if (ext) await ext.run({ did, item, button: b });
      else if (act === 'rebuild-all') {
        const res = await api(`papers/${S.pid}/rebuild?doc=all`, { method: 'POST' });
        const bad = res.results.filter((r) => !r.ok);
        toast(bad.length ? `有 ${bad.length} 个文档解析失败：${bad.map((r) => r.doc).join('、')}` : `已重新解析全部 ${res.results.length} 个文档`, bad.length > 0);
      } else {
        const q = new URLSearchParams();
        if (did !== 'main') q.set('doc', did);
        toast('正在重新解析…');
        await api(`papers/${S.pid}/rebuild?${q.toString()}`, { method: 'POST' });
        toast('已重新解析');
      }
      if (act === 'rebuild-all' || did === S.docId) await loadDoc({ keep: true });
    } catch (err) { toast(err.message, true); } finally {
      b.disabled = false;
      await loadDocs();
      fillDocSelect();
      renderDocsPanel();
    }
  }

  // 提交页：当前文档按段落分组，其他文档各列一组（点编号跳到该文档）。
  function submitListHtml(all, here) {
    const names = new Map(S.docs.map((d) => [d.id, d.name]));
    const docsWith = [...new Set(all.map((n) => n.doc || 'main'))];
    if (docsWith.length === 1 && docsWith[0] === S.docId) return roundNotesHtml(here);
    const order = [S.docId, ...S.docs.map((d) => d.id).filter((id) => id !== S.docId), ...docsWith];
    let html = '';
    for (const did of [...new Set(order)]) {
      const notes = all.filter((n) => (n.doc || 'main') === did);
      if (!notes.length) continue;
      html += `<div class="sl-doc"><h4>${esc(names.get(did) || did)}（${notes.length} 条）</h4>`;
      if (did === S.docId) html += roundNotesHtml(here);
      else {
        const href = (p) => '?' + new URLSearchParams(did === 'main' ? { paper: S.pid } : { paper: S.pid, doc: did }).toString() + '#p-' + p;
        html += notes.map((n) => `<div class="sl-group"><div class="sl-head"><a class="sl-jump" data-doc="${esc(did)}" href="${esc(href(n.para_id))}">${esc(n.para_id)}</a></div>` +
          `<div class="sl-note">${n.quote ? `<div class="sl-quote">“${esc(n.quote.length > 90 ? n.quote.slice(0, 90) + '…' : n.quote)}”</div>` : ''}` +
          `<div class="sl-text">${esc(n.text)}</div><span class="sl-status st-${esc(n.status)}">#${n.id} · ${esc(STATUS_NAME[n.status] || n.status)}</span></div></div>`).join('');
      }
      html += '</div>';
    }
    return html;
  }

  async function loadNotes() {
    const data = await api(`papers/${S.pid}/annotations`);
    S.allNotes = data.annotations;
    S.notes = S.allNotes.filter((n) => (n.doc || 'main') === S.docId);
    S.rounds = data.rounds;
    S.docCounts = data.doc_counts || {};
    S.notesStamp = notesStamp(S.allNotes, S.rounds);
    fillDocSelect();
    S.notesBy = new Map();
    S.childrenOf = new Map();  // 追问（子回复）挂在根批注卡片里，不单独成卡
    for (const n of S.notes) {
      if (n.parent_id) {
        if (!S.childrenOf.has(n.parent_id)) S.childrenOf.set(n.parent_id, []);
        S.childrenOf.get(n.parent_id).push(n);
        continue;
      }
      if (!S.notesBy.has(n.para_id)) S.notesBy.set(n.para_id, []);
      S.notesBy.get(n.para_id).push(n);
    }
    fillNvSelects();
    updateNvChip();
  }
  const notesStamp = (notes, rounds) => notes.length + '|' + notes.map((n) => n.updated_at).sort().pop() + '|' +
    rounds.map((r) => r.round + ':' + (r.submitted_at || '')).join(',');

  // ---------------------------------------------------------------- 渲染
  function isChanged(row) { return !!row.deleted || ['zh', 'en'].some((l) => row.changed && row.changed[l]); }

  // 段头（插槽 para-head）：徽标区与操作区的内容由插件按插件顺序给出（改动、同步状态、已读…），核心只放批注。
  const badgeHtml = (row) => PLUG.collect('rowBadges', row).join('');
  const actionsHtml = (row) => `<span class="row-actions">${PLUG.collect('rowActions', row).join('')}` +
    '<button class="btn ghost act-note" type="button">+ 批注</button></span>';

  const noteCountHtml = () => '<button class="badge note-count" type="button" hidden></button><button class="badge hist-count" type="button" hidden></button>';

  // 节号：单独的罗马/阿拉伯数字（I、II、3）后面加句点，否则无衬线体的“I”看起来像一条竖线；III-A 这类保持原样。
  const fmtNum = (n) => (/^([IVXLC]+|\d+)$/.test(String(n)) ? `${n}.` : String(n));

  function headingHtml(row, i) {
    const tag = { part: 'h2', section: 'h2', subsection: 'h3', subsubsection: 'h4' }[row.level] || 'h4';
    const cell = (lang) => {
      const c = row[lang];
      const L = lang === 'zh' ? 'zh-CN' : 'en';
      if (!c) return `<${tag} class="${lang} missing" data-lang="${lang}">（${lang === 'zh' ? '中文' : '英文'}稿无此标题）</${tag}>`;
      const id = c.anchor ? ` id="${esc(anchorId(lang, c.anchor))}"` : '';
      const num = c.number ? `<span class="hnum">${esc(fmtNum(c.number))}</span>` : '';
      return `<${tag} class="${lang}" lang="${L}" data-lang="${lang}"${id}>${num}${c.html}</${tag}>`;
    };
    const pid = pidOf(row);
    const pidLink = row.id ? `<a class="pid" href="#${esc(rowDomId(row, i))}">${esc(row.id)}</a>` : '';
    const missing = !row.zh || !row.en ? ' missing-side' : '';
    return `<section class="row heading lvl-${row.level}${missing}${isChanged(row) ? ' is-changed' : ''}" data-index="${i}" data-pid="${esc(pid)}" id="${esc(rowDomId(row, i))}">` +
      `<div class="row-head">${pidLink}<span class="badges">${badgeHtml(row)}${noteCountHtml()}</span>` +
      '<span class="row-actions"><button class="btn ghost act-note" type="button">+ 批注</button></span></div>' +
      `<div class="heading-cells">${cell('zh')}${cell('en')}</div><div class="notes"></div></section>`;
  }

  function cellHtml(row, lang) {
    const c = row[lang];
    const L = lang === 'zh' ? 'zh-CN' : 'en';
    if (row.deleted) {
      const d = row.diff && row.diff[lang];
      return `<div class="cell ${lang}" data-lang="${lang}" lang="${L}">` +
        (d ? `<div class="diff"><div class="diff-legend">已删除（基准 ${esc(S.doc.header.base.ref)} 中的原文）</div>${d}</div>` : `<div class="cell missing">（${LANG_NAME[lang]}基准中也没有）</div>`) + '</div>';
    }
    if (!c && row.changed && row.changed[lang] === 'deleted' && row.diff && row.diff[lang]) {
      // 只在这一种语言里删掉的段：显示基准中的原文。
      return `<div class="cell ${lang} cut" data-lang="${lang}" lang="${L}"><div class="diff">` +
        `<div class="diff-legend">${LANG_NAME[lang]}本轮已删除（基准 ${esc(S.doc.header.base.ref)} 中的原文）</div>${row.diff[lang]}</div></div>`;
    }
    if (!c) return `<div class="cell ${lang} missing" data-lang="${lang}">${lang === 'zh' ? '中文稿中没有这个编号' : '英文稿中没有这个编号'}</div>`;
    return `<div class="cell ${lang}" data-lang="${lang}" lang="${L}"><div class="content">${c.html}</div></div>`;
  }

  function blockHtml(row, i) {
    const cls = ['row', 'block', 'kind-' + row.kind];
    if (row.wide) cls.push('wide');
    if (row.deleted) cls.push('deleted');
    if (row.media_shared && row.media && row.media.length) cls.push('media-shared');
    if (isChanged(row)) cls.push('is-changed');
    const where = ['zh', 'en'].filter((l) => row[l]).map((l) => `${LANG_NAME[l]} ${row[l].file}:${row[l].line}`).join('\n');
    const label = row.unmarked ? '未编号' : pidOf(row);
    const head = `<div class="row-head"><a class="pid" href="#${esc(rowDomId(row, i))}" title="${esc(where)}">${esc(label)}</a>` +
      `<span class="badges">${badgeHtml(row)}${noteCountHtml()}</span>${row.deleted ? '' : actionsHtml(row)}</div>`;
    const moved = PLUG.collect('rowPrefix', row).join('');  // 段头之后的说明行（如图表在 PDF 中的位置）
    const media = row.media_shared && row.media && row.media.length
      ? `<div class="media">${row.media.map((m) => (m.pdf  // PDF 图：占位元素，由提供 PDF 渲染的插件按显示宽度画出来
        ? `<span class="fig-img fig-pdf" data-src="${esc(m.url)}" role="img" aria-label="${esc(m.name)}"></span>`
        : `<img src="${esc(m.url)}" alt="${esc(m.name)}" loading="lazy" data-zoom="1">`)).join('')}</div>` : '';
    return `<section class="${cls.join(' ')}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `${head}${moved}${media}<div class="cells">${cellHtml(row, 'zh')}${cellHtml(row, 'en')}</div><div class="notes"></div></section>`;
  }

  function foldBarHtml(rows, info) {
    const list = rows.slice(info.first, info.last + 1);
    const ids = list.map((r) => String(pidOf(r)).replace(/^h:[a-z]*:/, ''));
    const n = list.length;
    const missing = info.side === 'en' ? '英文' : '中文';
    const range = n > 1 ? `（${ids[0]}…${ids[n - 1]}）` : `（${ids[0]}）`;
    const marks = PLUG.collect('foldMarks', list).join('');  // 折叠条右侧的标记（如这些段的同步状态）
    return `<div class="fold-bar" data-run="${info.run}" data-miss="${info.side}"><button type="button" class="fold-toggle" aria-expanded="false">` +
      `<span class="fold-caret">▸</span><span class="fold-label">${missing}缺 ${n} 段${esc(range)}，点击展开</span></button><span class="fold-marks">${marks}</span></div>`;
  }

  function renderDoc() {
    selectPara(null);
    const rows = S.doc.rows;
    // 单侧段落：连续只有中文或只有英文的段落合并成一个折叠条，缺失一侧默认不留空白占位。
    // 缺失一侧是本轮删掉的（基准中有）不折叠，否则“本轮删除”会藏在折叠条里。
    const cutSide = (row, l) => !!(row.changed && row.changed[l] === 'deleted');
    const sideOf = (row) => (row.deleted || row.part === 'supp' ? null
      : (!row.zh && row.en && !cutSide(row, 'zh') ? 'zh' : (row.zh && !row.en && !cutSide(row, 'en') ? 'en' : null)));
    const runs = new Map();  // 行下标 -> { run, start, side, first, last }
    let runNo = 0;
    for (let i = 0; i < rows.length;) {
      const side = sideOf(rows[i]);
      if (!side) { i += 1; continue; }
      let j = i;
      while (j + 1 < rows.length && sideOf(rows[j + 1]) === side) j += 1;
      runNo += 1;
      for (let k = i; k <= j; k += 1) runs.set(k, { run: runNo, start: k === i, side, first: i, last: j });
      i = j + 1;
    }
    $('#doc').innerHTML = rows.map((row, i) => {
      const info = runs.get(i);
      let html = row.type === 'heading' ? headingHtml(row, i) : blockHtml(row, i);
      if (info) {
        html = html.replace('<section class="row ', `<section data-run="${info.run}" class="row one-sided miss-${info.side} `);
        if (info.start) html = foldBarHtml(rows, info) + html;
      }
      return html;
    }).join('');
    S.rowEls = $$('#doc > .row');
    S.stickyNote = null;
    S.hoverNote = null;
    computeScopes();
    for (const el of S.rowEls) { renderNotes(el); PLUG.each('decorateRow', el, rows[+el.dataset.index]); }
    setupObserver();
    PLUG.each('docRendered');
    relayout();
  }

  function computeScopes() {
    const rows = S.doc.rows;
    S.scopes = rows.map((row, i) => {
      if (row.type !== 'heading') return null;
      const level = LEVEL[row.level] ?? 9;
      let end = rows.length;
      for (let j = i + 1; j < rows.length; j += 1) {
        if (rows[j].type === 'heading' && (LEVEL[rows[j].level] ?? 9) <= level) { end = j; break; }
      }
      return [i + 1, end];
    });
  }

  // KaTeX：行进入视口附近时才渲染，长稿件也能快速打开。
  function setupObserver() {
    if (S.observer) S.observer.disconnect();
    S.observer = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (e.isIntersecting) { renderMath(e.target); S.observer.unobserve(e.target); }
      }
    }, { rootMargin: '900px 0px' });
    S.rowEls.forEach((el) => S.observer.observe(el));
  }

  // 公式由排版引擎插件排（钩子 math: {ready(), render(el, tex, {display, lang})}，宏表由引擎自己取）；
  // 没有排版引擎时显示 TeX 源码。
  function renderMath(root) {
    const eng = PLUG.first('math');
    if (eng && !eng.ready()) { setTimeout(() => renderMath(root), 150); return; }
    root.querySelectorAll('.math:not([data-done])').forEach((m) => {
      const holder = m.closest('[data-lang]');
      const lang = holder ? holder.dataset.lang : 'en';
      if (!eng) {
        m.textContent = m.classList.contains('display') ? m.dataset.tex : '$' + m.dataset.tex + '$';
        m.classList.add('math-source');
      } else {
        try {
          eng.render(m, m.dataset.tex, { display: m.classList.contains('display'), lang });
        } catch (err) {
          m.classList.add('math-error');
          m.title = String(err && err.message ? err.message : err);
        }
      }
      m.dataset.done = '1';
    });
  }

  // ---------------------------------------------------------------- 引文高亮、批注与段落的关联
  // 把段落内容展平成文字（数学式整体记为 $tex$，与选区引文的写法一致），记下每段文字对应的 DOM 节点。
  function flatten(root) {
    const parts = [];
    let text = '';
    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === Node.TEXT_NODE) {
          parts.push({ node: child, start: text.length, end: text.length + child.data.length });
          text += child.data;
        } else if (child.nodeType === Node.ELEMENT_NODE) {
          if (child.classList.contains('math')) {
            const tex = `$${child.dataset.tex || ''}$`;
            parts.push({ math: child, start: text.length, end: text.length + tex.length });
            text += tex;
          } else if (!child.classList.contains('anchor')) {  // 公式（含排版引擎的输出）整体在 .math 里，上面已处理
            walk(child);
          }
        }
      }
    };
    walk(root);
    return { text, parts };
  }

  function normalizeMap(text, dropSpaces) {
    let out = '';
    const map = [];
    let space = true;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (/\s/.test(ch)) {
        if (dropSpaces || space) continue;
        out += ' ';
        map.push(i);
        space = true;
      } else {
        out += ch;
        map.push(i);
        space = false;
      }
    }
    if (out.endsWith(' ')) { out = out.slice(0, -1); map.pop(); }
    return { out, map };
  }

  // 按忽略规则改写文字，记下每个字符在原文中的起止。ignore = {rules: [{re, keep, text}], protect}：每条规则的命中处换成
  // “第 1 组（keep 时）+ text”；protect 命中的片段（数学式）原样保留。证据插件用它忽略引用编号与交叉引用编号
  // （规则由后端给出，与锚点判定同一份）。
  function rewriteMap(text, ignore) {
    const rewrite = (seg, base) => {
      let cur = seg;
      let starts = Array.from(cur, (_, i) => base + i);
      let ends = starts.map((i) => i + 1);
      for (const rule of ignore.rules) {
        const re = new RegExp(rule.re, 'g');
        let out = '';
        const s2 = [];
        const e2 = [];
        let last = 0;
        for (const m of cur.matchAll(re)) {
          if (!m[0].length) continue;
          const at = m.index;
          const stop = at + m[0].length;
          for (let i = last; i < at; i += 1) { out += cur[i]; s2.push(starts[i]); e2.push(ends[i]); }
          const kept = rule.keep ? m[1] || '' : '';
          for (let i = 0; i < kept.length; i += 1) { out += kept[i]; s2.push(starts[at + i]); e2.push(ends[at + i]); }
          for (const ch of rule.text) { out += ch; s2.push(starts[Math.min(at + kept.length, stop - 1)]); e2.push(ends[stop - 1]); }
          last = stop;
        }
        for (let i = last; i < cur.length; i += 1) { out += cur[i]; s2.push(starts[i]); e2.push(ends[i]); }
        cur = out; starts = s2; ends = e2;
      }
      return { out: cur, starts, ends };
    };
    const res = { out: '', starts: [], ends: [] };
    const add = (part) => { res.out += part.out; res.starts.push(...part.starts); res.ends.push(...part.ends); };
    let last = 0;
    for (const m of ignore.protect ? text.matchAll(new RegExp(ignore.protect, 'g')) : []) {
      add(rewrite(text.slice(last, m.index), last));
      const keep = Array.from(m[0], (_, i) => m.index + i);
      add({ out: m[0], starts: keep, ends: keep.map((i) => i + 1) });
      last = m.index + m[0].length;
    }
    add(rewrite(text.slice(last), last));
    return res;
  }

  // opts.ignore：忽略规则（见 rewriteMap）；给出时两边都按规则改写并删去空白后比对。
  function findQuote(root, quote, opts = {}) {
    if (!root || !quote || !quote.trim()) return null;
    const flat = flatten(root);
    if (opts.ignore && opts.ignore.rules && opts.ignore.rules.length) {
      const hay0 = rewriteMap(flat.text, opts.ignore);
      const hay = normalizeMap(hay0.out, true);
      const needle = normalizeMap(rewriteMap(quote, opts.ignore).out, true).out;
      if (!needle) return null;
      const at = hay.out.indexOf(needle);
      if (at < 0) return null;
      return { flat, start: hay0.starts[hay.map[at]], end: hay0.ends[hay.map[at + needle.length - 1]] };
    }
    for (const drop of [false, true]) {
      const hay = normalizeMap(flat.text, drop);
      const needle = normalizeMap(quote, drop).out;
      if (!needle) return null;
      const at = hay.out.indexOf(needle);
      if (at >= 0) return { flat, start: hay.map[at], end: hay.map[at + needle.length - 1] + 1 };
    }
    return null;
  }

  function wrapFound(found, cls, noteId) {
    const marks = [];
    for (const part of found.flat.parts) {
      const s0 = Math.max(found.start, part.start);
      const e0 = Math.min(found.end, part.end);
      if (s0 >= e0) continue;
      if (part.math) {
        part.math.classList.add('qmark-math');
        if (cls.includes('live')) part.math.classList.add('live');
        part.math.dataset.notes = `${part.math.dataset.notes || ''} ${noteId}`.trim();
        marks.push(part.math);
        continue;
      }
      let node = part.node;
      const a = s0 - part.start;
      const b = e0 - part.start;
      if (b < node.data.length) node.splitText(b);
      if (a > 0) node = node.splitText(a);
      const mark = document.createElement('mark');
      mark.className = cls;
      mark.dataset.note = noteId;
      // 嵌套层数（重叠引文的内层另画一条下划线以便区分）。
      let depth = 1;
      for (let p = node.parentElement; p; p = p.parentElement) if (p.matches && p.matches('mark.qmark')) depth += 1;
      mark.dataset.depth = String(depth);
      node.parentNode.insertBefore(mark, node);
      mark.appendChild(node);
      marks.push(mark);
    }
    return marks;
  }

  function clearMarks(root, liveOnly = false) {
    root.querySelectorAll(liveOnly ? 'mark.qmark.live' : 'mark.qmark').forEach((m) => {
      const parent = m.parentNode;
      while (m.firstChild) parent.insertBefore(m.firstChild, m);
      parent.removeChild(m);
      parent.normalize();
    });
    root.querySelectorAll('.math.qmark-math').forEach((m) => {
      const ids = (m.dataset.notes || '').split(' ').filter((x) => x && (liveOnly ? x !== 'live' : false));
      if (ids.length) { m.dataset.notes = ids.join(' '); m.classList.remove('live'); return; }
      m.classList.remove('qmark-math', 'live', 'active');
      delete m.dataset.notes;
    });
  }

  function quoteRoots(rowEl, lang) {
    const langs = lang === 'zh' || lang === 'en' ? [lang] : ['zh', 'en'];
    return langs.map((l) => rowEl.querySelector(`.cells > .cell[data-lang="${l}"] > .content, .heading-cells > [data-lang="${l}"]`))
      .filter(Boolean);
  }

  // 已保存批注的引文：每次重绘批注时先清掉再按当前段落重新标出；找不到时批注上显示提示。
  function applyMarks(rowEl, notes) {
    rowEl.querySelectorAll('.cells > .cell > .content, .heading-cells > [data-lang]').forEach((root) => clearMarks(root));
    // 先标长引文、后标短引文：重叠时短的在内层，悬停时取最内层（最短）的那条。
    const ordered = notes.filter((n) => n.quote).sort((a, b) => b.quote.length - a.quote.length || a.id - b.id);
    for (const note of ordered) {
      let found = null;
      for (const root of quoteRoots(rowEl, note.lang)) {
        const hit = findQuote(root, note.quote);
        if (hit) {
          const ms = wrapFound(hit, 'qmark', String(note.id));
          if (!noteVisible(note)) ms.forEach((m) => m.classList.add('dim'));
          found = root.closest('[data-lang]').dataset.lang; break;
        }
      }
      const art = rowEl.querySelector(`.note[data-id="${note.id}"]`);
      if (art) {
        art.classList.toggle('no-quote-match', !found);
        // 双栏时卡片落在引文所在的那一栏下（英文引文在右栏）。
        art.classList.toggle('q-en', found === 'en' || (!found && note.lang === 'en'));
      }
    }
    for (const note of notes) {
      if (note.quote) continue;
      const art = rowEl.querySelector(`.note[data-id="${note.id}"]`);
      if (art) art.classList.toggle('q-en', note.lang === 'en');
    }
  }

  function markLive(rowEl, lang, quote) {
    rowEl.querySelectorAll('.cells > .cell > .content, .heading-cells > [data-lang]').forEach((root) => clearMarks(root, true));
    if (!quote) return;
    for (const root of quoteRoots(rowEl, lang)) {
      const hit = findQuote(root, quote);
      if (hit) { wrapFound(hit, 'qmark live', 'live'); return; }
    }
  }

  const marksFor = (id) => $$(`mark.qmark[data-note="${id}"]`).concat(
    $$('.math.qmark-math').filter((m) => (m.dataset.notes || '').split(' ').includes(String(id))));

  // ---------------------------------------------------------------- 批注焦点
  // 焦点只由核心维护：S.stickyNote（点选粘住的批注）与 S.hoverNote（悬停的批注）。版式插件经钩子跟随：
  // focusChanged（焦点变了，如重画连线）、pin(id)（点选粘住某条批注或编辑框，null 为取消）、hover(id)（悬停引文）。
  // 悬停或点选一条批注时，标出它的段落与引文。
  function setActive(id, { sticky = false, force = false } = {}) {
    if (!force && !sticky && S.stickyNote != null) return;
    if (sticky || force) S.stickyNote = sticky ? id : null;
    S.hoverNote = id;
    $$('.note.active').forEach((n) => n.classList.remove('active'));
    $$('mark.qmark.active, .math.qmark-math.active').forEach((m) => m.classList.remove('active'));
    $$('.row.linked').forEach((r) => r.classList.remove('linked'));
    if (id != null) {
      const art = $(`.note[data-id="${id}"]`);
      if (art) {
        art.classList.add('active');
        marksFor(id).forEach((m) => m.classList.add('active'));
        const row = art.closest('.row');
        if (row) row.classList.add('linked');
      }
    }
    PLUG.each('focusChanged');
  }

  function pulse(el, cls) {
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
  }

  const quoteLen = (id) => ((S.notes.find((n) => String(n.id) === String(id)) || {}).quote || '').length;
  // 指针下的全部引文批注，从最内层（最短）到最外层。
  function notesAt(target) {
    const ids = [];
    for (let m = target.closest('mark.qmark:not(.live)'); m; m = m.parentElement && m.parentElement.closest('mark.qmark:not(.live)')) {
      ids.push(m.dataset.note);
    }
    const math = target.closest('.math.qmark-math');
    if (math) {
      const extra = (math.dataset.notes || '').split(' ').filter((x) => x && x !== 'live');
      extra.sort((a, b) => quoteLen(a) - quoteLen(b));
      ids.push(...extra);
    }
    return [...new Set(ids)];
  }

  // 把元素滚到视口中部（不在可见区内才滚）。卡片随正文一起滚动（整页是唯一的滚动容器），
  // 所以按元素的实际位置计算，批注再多也能准确定位。
  function ensureVisible(el, { force = false } = {}) {
    if (!el) return;
    const r = el.getBoundingClientRect();
    const top = headerOffset() + 12;
    const bottom = window.innerHeight - 24;
    if (!force && r.top >= top && r.bottom <= bottom) return;
    const target = window.scrollY + r.top + Math.min(r.height, 200) / 2 - (top + bottom) / 2;
    window.scrollTo({ top: Math.max(0, target), behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }
  // 点一条批注：它粘住并对齐到引文，滚到引文（不在视野内时）并闪一下段落与引文。
  function focusNote(id) {
    let art = $(`.note[data-id="${id}"]`);
    if (!art) return;
    const wasFolded = art.classList.contains('folded');
    if (wasFolded) { NV.reveal.add(+id); const n = S.notes.find((x) => x.id === +id); const el = n && rowElOfNote(n); if (el) renderNotes(el); art = $(`.note[data-id="${id}"]`); }
    const row = art ? art.closest('#doc > .row') : null;
    if (!row) return;
    PLUG.each('pin', id);
    setActive(id, { sticky: true });
    const marks = marksFor(id);
    afterLayout(() => ensureVisible(marks[0] || row));
    pulse(row, 'flash');
    marks.forEach((m) => pulse(m, 'pulse'));
  }
  // 点正文里的高亮：对应卡片（必要时先临时显示）滚入视野并闪一下。
  function focusFromMark(id, row) {
    const revealed = revealNote(id);
    if (UI.notes && !row.classList.contains('notes-open')) row.classList.add('notes-open');
    const art = $(`.note[data-id="${id}"]`);
    if (!art) return false;
    PLUG.each('pin', id);
    setActive(+id, { sticky: true });
    afterLayout(() => { ensureVisible($(`.note[data-id="${id}"]`)); const a = $(`.note[data-id="${id}"]`); if (a) pulse(a, 'flash'); });
    return revealed || true;
  }

  // 按正文顺序在可见的待处理批注间跳转（j 下一条，k 上一条）：从当前粘住的批注（没有时从视口顶部）出发，
  // 到头循环；与版式无关（段下或侧栏都一样），对准由 focusNote 完成。
  function jumpPending(dir) {
    const order = new Map(S.doc.rows.map((r, i) => [pidOf(r), i]));
    const list = S.notes.filter((n) => n.status === 'open' && !editable(n) && order.has(n.para_id))
      .sort((a, b) => order.get(a.para_id) - order.get(b.para_id) || a.id - b.id);
    if (!list.length) { toast('没有待处理的批注'); return; }
    const cur = S.stickyNote != null ? list.findIndex((n) => n.id === +S.stickyNote) : -1;
    let k;
    if (cur >= 0) k = (cur + dir + list.length) % list.length;
    else {
      const line = window.scrollY + headerOffset();
      k = dir > 0 ? list.findIndex((n) => { const el = rowElOfNote(n); return el && el.getBoundingClientRect().top + window.scrollY > line + 4; }) : -1;
      if (dir < 0) { for (let i = list.length - 1; i >= 0; i -= 1) { const el = rowElOfNote(list[i]); if (el && el.getBoundingClientRect().top + window.scrollY < line - 4) { k = i; break; } } if (k < 0) k = list.length - 1; }
      else if (k < 0) k = 0;
    }
    const n = list[k];
    const el = rowElOfNote(n);
    if (el && el.hidden) { toast('该批注所在段落被筛选隐藏，请先清除筛选'); return; }
    revealRow(el);
    revealNote(n.id, false);
    toast(`待处理 ${k + 1}/${list.length}：#${n.id}`);
    quietScroll(900);
    focusNote(n.id);
  }

  // ---------------------------------------------------------------- 批注
  function roundOf(number) { return S.rounds.find((r) => r.round === number); }
  function currentRound() { return S.rounds.find((r) => !r.submitted_at) || S.doc.round; }
  function editable(note) { const r = roundOf(note.round); return !r || !r.submitted_at; }
  function noteStale(note, row) {
    return ['zh', 'en'].some((l) => note[l + '_sha'] && row[l] && row[l].sha && note[l + '_sha'] !== row[l].sha);
  }

  // ---- 批注可见性：轮次 + 状态筛选（默认“本轮 + 待处理”）。被筛掉的批注只在段落旁留一行“历史 n”，可展开；
  // 点正文里被筛掉批注的高亮，会临时显示它（reveal）。
  const NV = { round: 'focus', status: '', reveal: new Set(), hist: new Set() };
  const NV_ROUNDS = { focus: '本轮 + 待处理', cur: '仅本轮', all: '全部轮次' };
  function curRoundNo() { const c = currentRound(); return c && typeof c === 'object' ? c.round : c; }
  function noteMatches(n) {
    let ok;
    if (NV.round === 'focus') ok = n.round === curRoundNo() || n.status === 'open';
    else if (NV.round === 'cur') ok = n.round === curRoundNo();
    else if (NV.round === 'all') ok = true;
    else ok = n.round === Number(NV.round);
    return ok && (!NV.status || n.status === NV.status);
  }
  const noteVisible = (n) => NV.reveal.has(n.id) || noteMatches(n);
  function saveNv() { prefs.set('noteFilter', { round: NV.round, status: NV.status }); }
  function loadNv() {
    const v = prefs.get('noteFilter', null);
    if (v && typeof v === 'object') {
      if (typeof v.round === 'string' || typeof v.round === 'number') NV.round = String(v.round);
      if (['', 'open', 'addressed', 'declined', 'closed'].includes(v.status)) NV.status = v.status;
    }
  }
  function fillNvSelects() {
    const r = $('#nv-round');
    const opts = Object.entries(NV_ROUNDS).map(([k, v]) => `<option value="${k}">${v}</option>`);
    for (const rd of S.rounds) opts.push(`<option value="${rd.round}">第 ${rd.round} 轮${rd.submitted_at ? '' : '（本轮）'}</option>`);
    r.innerHTML = opts.join('');
    if (![...r.options].some((o) => o.value === String(NV.round))) NV.round = 'focus';
    r.value = String(NV.round);
    $('#nv-status').value = NV.status;
  }
  function updateNvChip() {
    const chip = $('#nv-chip');
    if (!chip) return;
    const open = S.notes.filter((n) => n.status === 'open' && !editable(n)).length;
    const shown = S.notes.filter(noteVisible).length;
    // 顶栏只说“还有几条等统筹处理”，并且只在有的时候出现；显示了多少条等细节放在悬停说明里。
    chip.hidden = S.notes.length === 0;
    chip.textContent = `待处理 ${open}`;
    chip.title = `已提交且待统筹处理 ${open} 条；当前显示 ${shown}/${S.notes.length} 条（${NV_ROUNDS[NV.round] || '第 ' + NV.round + ' 轮'}${NV.status ? '，' + STATUS_NAME[NV.status] : ''}）。点击调整筛选`;
    chip.classList.toggle('filtered', NV.round !== 'focus' || !!NV.status);
    $('#pending-group').hidden = open === 0;
  }
  function setNv(round, status) {
    NV.round = round; NV.status = status;
    NV.reveal.clear();
    saveNv();
    $('#nv-round').value = String(NV.round);
    $('#nv-status').value = NV.status;
    rerenderAllNotes();
  }
  const firstLine = (s, n = 46) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n) + '…' : t; };
  function foldedHtml(note) {
    return `<article class="note folded st-${note.status}" data-id="${note.id}" title="点击展开这条批注">` +
      `<span class="chip st-${note.status}">${STATUS_NAME[note.status] || note.status}</span> ` +
      `<span class="fold-meta">#${note.id} · 第 ${note.round} 轮</span> <span class="fold-text">${esc(firstLine(note.text))}</span></article>`;
  }
  // 段落收在“某语言缺 N 段”折叠条里（不占位置）时先展开那一段，跳转、定位才能落到它上面。
  function revealRow(el) {
    if (!el || el.getClientRects().length || !el.dataset.run) return el;
    const toggle = document.querySelector(`#doc > .fold-bar[data-run="${el.dataset.run}"] .fold-toggle[aria-expanded="false"]`);
    if (toggle) toggle.click();
    return el;
  }
  function rowElOfNote(n) {
    return S.rowEls.find((el) => { const r = S.doc.rows[+el.dataset.index]; return r && pidOf(r) === n.para_id; });
  }
  function revealNote(id, message) {
    const n = S.notes.find((x) => x.id === +id);
    if (!n || noteVisible(n)) return false;
    NV.reveal.add(n.id);
    const rowEl = rowElOfNote(n);
    if (rowEl) { renderNotes(rowEl); PLUG.each('countsChanged'); }
    updateNvChip();
    relayout();
    if (message !== false) toast('已切换显示：这条批注被当前筛选隐藏（第 ' + n.round + ' 轮，' + (STATUS_NAME[n.status] || n.status) + '）');
    return true;
  }

  function replyHtml(note) {
    // 有回复署名（模型名）时显示“<reply_by> 回复”，旧回复留空时只显示“回复”。
    const by = note.reply_by ? esc(note.reply_by) : '';
    if (note.reply) return `<div class="note-reply${note.reply.length > 140 ? ' clamp' : ''}"><span class="who">${by ? `${by} 回复` : '回复'}</span>${esc(note.reply)}</div>` +
      (note.reply.length > 140 ? '<button class="link reply-more" type="button">展开回复</button>' : '');
    if (note.status !== 'open') return `<div class="note-reply">${by ? `<span class="who">${by}</span>` : ''}标记为${STATUS_NAME[note.status]}</div>`;
    return '';
  }
  function threadHtml(note) {
    return (S.childrenOf.get(note.id) || []).map((k) =>
      `<div class="note-child st-${k.status}" data-cid="${k.id}"><div class="nc-meta"><span class="chip st-${k.status}">${STATUS_NAME[k.status] || k.status}</span>` +
      `<span>#${k.id} · 追问 · 第 ${k.round} 轮 · ${fmtTime(k.created_at)}</span><span class="grow"></span>` +
      (editable(k) ? '<button class="link danger act-del-child" type="button">删除</button>' : '') + '</div>' +
      `<div class="note-text">${esc(k.text)}</div>${replyHtml(k)}</div>`).join('');
  }
  // 卡片底行：左边是标签与提示（段落已改、引文未在段中、跨段），右边是接受 / 再改与“改前 / 改后”。
  function threadActionsHtml(note, extras = '') {
    const kids = S.childrenOf.get(note.id) || [];
    const last = kids.length ? kids[kids.length - 1] : note;
    const judge = note.status !== 'closed' && last.reply && ['addressed', 'declined'].includes(last.status)
      ? '<button class="btn small act-accept" type="button" title="接受统筹的处理，这条批注标为已接受">接受</button>' +
        '<button class="btn small act-redo" type="button" title="追问或要求再改：作为这条批注的子回复，状态回到待处理">再改</button>' : '';
    const more = PLUG.collect('noteActions', note).join('');  // 插件的按钮（如“改前 / 改后”）
    return `<div class="note-actions">${extras}<span class="grow"></span>${judge}${more}</div>`;
  }

  const LOCK_SVG = '<svg viewBox="0 0 16 16" width="11" height="11" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M5.6 7V5.3a2.4 2.4 0 0 1 4.8 0V7" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
  function noteHtml(note, row) {
    const tools = editable(note)
      ? '<span class="note-tools"><button class="link act-edit" type="button">编辑</button><button class="link danger act-delete" type="button">删除</button></span>'
      : `<span class="chip locked" title="本轮已提交，批注只读；可另加新批注">${LOCK_SVG}已提交</span>`;
    const multi = (note.para_ids || []).length > 1
      ? `<span class="chip span" title="${esc(note.para_ids.join('、'))}">跨 ${note.para_ids.length} 段</span>` : '';
    const stale = (noteStale(note, row) ? '<span class="chip stale" title="批注之后这一段已经修改">段落已改</span>' : '') +
      (note.quote ? '<span class="chip stale quote-missing" title="引文在当前段落中找不到（段落可能已改）">引文未在段中</span>' : '');
    const tags = (note.tags || []).map((t) => `<span class="tagchip">${esc(t)}</span>`).join('');
    const extras = (tags ? `<span class="note-tags">${tags}</span>` : '') + (multi || stale ? `<span class="flags">${multi}${stale}</span>` : '');
    return `<article class="note st-${note.status}" data-id="${note.id}">` +
      `<div class="note-meta"><span class="chip st-${note.status}">${STATUS_NAME[note.status] || note.status}</span>` +
      `<span class="when" title="${esc(fmtTime(note.created_at))}">#${note.id} · 第 ${note.round} 轮 · ${fmtShort(note.created_at)}</span><span class="grow"></span>${tools}</div>` +
      (note.quote ? `<blockquote>${esc(note.quote)}</blockquote>` : '') +
      `<div class="note-text">${esc(note.text)}</div>${replyHtml(note)}${threadHtml(note)}${threadActionsHtml(note, extras)}</article>`;
  }

  function renderNotes(el) {
    const row = S.doc.rows[+el.dataset.index];
    const list = S.notesBy.get(pidOf(row)) || [];
    const box = el.querySelector('.notes');
    const editor = box.querySelector('.note-editor');
    const editingId = editor ? editor.dataset.noteId : null;
    const shownList = list.filter(noteVisible);
    const hiddenList = list.filter((n) => !noteVisible(n));
    const histOpen = NV.hist.has(pidOf(row));
    box.innerHTML = shownList.map((n) => noteHtml(n, row)).join('') + (histOpen ? hiddenList.map(foldedHtml).join('') : '');
    if (editor) {
      box.appendChild(editor);
      if (editingId) { const art = box.querySelector(`.note[data-id="${editingId}"]`); if (art) art.hidden = true; }
    }
    el.classList.toggle('has-notes', list.length > 0);
    const hist = el.querySelector('.hist-count');
    if (hist) {
      hist.hidden = hiddenList.length === 0;
      if (hiddenList.length) {
        const by = {};
        hiddenList.forEach((n) => { by[n.status] = (by[n.status] || 0) + 1; });
        hist.textContent = `${histOpen ? '▾' : '▸'} 历史批注 ${hiddenList.length}`;
        hist.title = '被当前筛选隐藏：' + Object.entries(by).map(([k, v]) => `${STATUS_NAME[k] || k} ${v}`).join('、') + '；点击展开或收起';
      }
    }
    PLUG.each('cardsChanged', box);
    const badge = el.querySelector('.note-count');
    if (badge) {
      const open = list.filter((n) => n.status === 'open').length;
      badge.hidden = shownList.length === 0;
      badge.textContent = `批注 ${shownList.length}`;
      badge.title = `${list.length} 条批注（待处理 ${open}）；点击展开或收起本段批注`;
    }
    applyMarks(el, list);
  }

  function rerenderAllNotes() {
    for (const el of S.rowEls) renderNotes(el);
    PLUG.each('countsChanged');
    applyFilters();
    updateSubmit();
    updateNvChip();
    if (S.stickyNote != null && !$(`.note[data-id="${S.stickyNote}"]`)) setActive(null, { force: true });
    relayout();
  }

  function closeEditor(form) {
    const box = form.parentElement;
    const id = form.dataset.noteId;
    form.remove();
    if (id && box) { const art = box.querySelector(`.note[data-id="${id}"]`); if (art) art.hidden = false; }
    const rowEl = box && box.closest('.row');
    if (rowEl) {
      rowEl.classList.remove('has-editor');
      markLive(rowEl, null, '');
    }
    document.body.classList.toggle('editor-open', !!$('.note-editor'));
    relayout();
  }

  function openEditor(el, { lang = null, quote = '', note = null, paras = [] } = {}) {
    $$('.note-editor').forEach((f) => { if (!f.querySelector('textarea[name="text"]').value.trim()) closeEditor(f); });
    const box = el.querySelector('.notes');
    const existing = box.querySelector('.note-editor');
    if (existing) closeEditor(existing);
    // 只有一个文本框；引文取自选中的文字（编辑时沿用原引文），不再选语言和类别。
    const captured = note ? note.quote || '' : quote || '';
    const form = document.createElement('form');
    form.className = 'note-editor';
    if (note) form.dataset.noteId = note.id;
    form.dataset.quote = captured;
    form.dataset.paras = JSON.stringify(note ? [] : paras);
    form.dataset.tags = JSON.stringify(note ? (note.tags || []) : []);
    const spanHint = !note && paras.length > 1 ? `<div class="ed-span">跨 ${paras.length} 段：${esc(paras.join('、'))}</div>` : '';
    const tagRow = '<div class="ed-tags" role="group" aria-label="分类标签（可多选）">' + TAGS.map((t) =>
      `<button type="button" class="tag-pick" data-tag="${esc(t)}" aria-pressed="${note && (note.tags || []).includes(t) ? 'true' : 'false'}">${esc(t)}</button>`).join('') + '</div>';
    // 手机上编辑框是底部抽屉：抽屉头放“取消 / 标题 / 保存”（iOS 撰写页的写法），键盘弹出时也够得着。
    const where = el.dataset.pid && !String(el.dataset.pid).startsWith('h:') ? el.dataset.pid : '';
    const head = `<div class="ed-head sheet-grab"><button type="button" class="btn ed-cancel" data-sheet-close>取消</button>` +
      `<div class="ed-title">${note ? `编辑批注 #${note.id}` : '新批注'}${where ? `<span class="ed-sub">${esc(where)}</span>` : ''}</div>` +
      '<button type="submit" class="btn ed-save">保存</button></div>';
    form.innerHTML = head + spanHint +
      (captured ? `<blockquote class="ed-quote" title="引文（选中的文字）">${esc(captured)}</blockquote>` : '') +
      `<textarea name="text" rows="3" placeholder="写批注…" aria-label="批注内容" required>${esc(note ? note.text : '')}</textarea>` + tagRow +
      '<div class="ed-actions"><span class="hint">Enter 保存 · Shift+Enter 换行 · Esc 取消</span>' +
      '<button type="button" class="btn ghost cancel">取消</button><button type="submit" class="btn primary">保存</button></div>';
    if (note) { const art = box.querySelector(`.note[data-id="${note.id}"]`); if (art) art.hidden = true; }
    form.classList.toggle('q-en', (note ? note.lang : lang) === 'en');
    box.appendChild(form);
    PLUG.each('cardsChanged', box);
    el.classList.add('has-editor');
    selectPara(null);
    document.body.classList.add('editor-open');
    if (isMobile()) attachSheetDrag(form, '.ed-head');
    form.querySelectorAll('.cancel, .ed-cancel').forEach((b) => b.addEventListener('click', () => closeEditor(form)));
    const syncSave = () => { form.querySelector('.ed-save').disabled = !form.querySelector('textarea[name="text"]').value.trim(); };
    form.querySelector('textarea[name="text"]').addEventListener('input', syncSave);
    syncSave();
    form.querySelectorAll('.tag-pick').forEach((b) => b.addEventListener('click', () => {
      const on = b.getAttribute('aria-pressed') !== 'true';
      b.setAttribute('aria-pressed', String(on));
      form.dataset.tags = JSON.stringify([...form.querySelectorAll('.tag-pick[aria-pressed="true"]')].map((x) => x.dataset.tag));
    }));
    form.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); closeEditor(form); return; }
      // Enter 保存（输入法确认候选词时不算），Shift+Enter 换行；Ctrl/Cmd+Enter 也保存。
      if (ev.key === 'Enter' && !ev.shiftKey && !ev.altKey && !ev.isComposing && ev.keyCode !== 229) {
        ev.preventDefault();
        form.requestSubmit();
      }
    });
    form.addEventListener('submit', (ev) => { ev.preventDefault(); saveNote(el, form, note); });
    // 新批注：在段落中标出选中的引文。
    if (!note && captured) markLive(el, lang || 'auto', captured);
    form.dataset.paraId = el.dataset.pid;
    relayout();
    const text = form.querySelector('textarea[name="text"]');
    if (isMobile()) {
      // 抽屉盖住下半屏：把引文（没有引文就是段首）挪到顶栏下方，写批注时还能看到原文。
      const live = el.querySelector('mark.qmark.live') || el;
      setAway(false);
      quietScroll(900);
      window.scrollTo({ top: Math.max(0, window.scrollY + live.getBoundingClientRect().top - headerOffset() - 16) });
      text.focus({ preventScroll: true });
    } else {
      text.focus();
      form.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
    text.setSelectionRange(text.value.length, text.value.length);
  }

  function newRequestId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  async function saveNote(el, form, note) {
    if (form.dataset.saving) return;  // 提交中：忽略重复点击与回车
    const row = S.doc.rows[+el.dataset.index];
    const text = form.querySelector('textarea[name="text"]').value;
    if (!text.trim()) { toast('批注内容不能为空', true); return; }
    const buttons = form.querySelectorAll('button');
    form.dataset.saving = '1';
    buttons.forEach((b) => { b.disabled = true; });
    try {
      if (note) {
        await api(`papers/${S.pid}/annotations/${note.id}`, { method: 'PATCH', body: { text, tags: JSON.parse(form.dataset.tags || '[]') } });
      } else {
        // 同一内容的重试沿用同一个请求 ID；内容改了才换新 ID。
        if (!form.dataset.rid || form.dataset.ridText !== text) { form.dataset.rid = newRequestId(); form.dataset.ridText = text; }
        const body = { doc: S.docId, text, quote: form.dataset.quote || null, para_id: pidOf(row), zh_sha: row.zh && row.zh.sha,
                       en_sha: row.en && row.en.sha, client_request_id: form.dataset.rid,
                       tags: JSON.parse(form.dataset.tags || '[]') };
        const paras = JSON.parse(form.dataset.paras || '[]');
        if (paras.length > 1) body.para_ids = paras;
        try {
          await api(`papers/${S.pid}/annotations`, { method: 'POST', retries: 2, timeoutMs: 15000, body });
        } catch (err) {
          const offline = PLUG.first('offline');  // 离线草稿（单一提供者）
          if (!err.network || !offline) throw err;
          // 网络失败：暂存到浏览器，恢复后用原请求 ID 补发
          offline.add({ pid: S.pid, rid: form.dataset.rid, body, text: firstLine(text), at: Date.now() });
          closeEditor(form);
          toast('网络失败，批注已暂存，恢复后自动补发（顶栏“待发送”）', true);
          return;
        }
      }
      await loadNotes();
      closeEditor(form);
      rerenderAllNotes();
      if (UI.notes) el.classList.add('notes-open');
      toast(note ? '批注已更新' : '批注已保存');
    } catch (err) {
      toast(err.message, true);
      delete form.dataset.saving;
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  async function deleteNote(el, id) {
    if (!window.confirm(`删除批注 #${id}？`)) return;
    try {
      await api(`papers/${S.pid}/annotations/${id}`, { method: 'DELETE' });
      await loadNotes();
      rerenderAllNotes();
      toast('批注已删除');
    } catch (err) { toast(err.message, true); }
  }

  // ---- 接受 / 再改 / 改前改后
  async function acceptThread(id) {
    try {
      await api(`papers/${S.pid}/annotations/${id}/accept`, { method: 'POST' });
      await loadNotes();
      rerenderAllNotes();
      toast('已接受，这条批注标为已接受');
    } catch (err) { toast(err.message, true); }
  }
  function openFollowup(noteEl, note) {
    let form = noteEl.querySelector('.followup-form');
    if (form) { form.querySelector('textarea').focus(); return; }
    form = document.createElement('form');
    form.className = 'followup-form';
    form.innerHTML = '<textarea rows="2" placeholder="继续追问或说明还要怎么改…" aria-label="追问内容" required></textarea>' +
      '<div class="ed-actions"><span class="hint">Enter 发送 · Shift+Enter 换行 · Esc 取消</span><button type="button" class="btn ghost cancel">取消</button><button type="submit" class="btn primary">发送</button></div>';
    noteEl.appendChild(form);
    const ta = form.querySelector('textarea');
    ta.focus();
    relayout();
    form.querySelector('.cancel').addEventListener('click', () => { form.remove(); relayout(); });
    form.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); form.remove(); relayout(); return; }
      if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); form.requestSubmit(); }
    });
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (form.dataset.saving) return;
      const text = ta.value.trim();
      if (!text) return;
      if (!form.dataset.rid || form.dataset.ridText !== text) { form.dataset.rid = newRequestId(); form.dataset.ridText = text; }
      form.dataset.saving = '1';
      form.querySelectorAll('button').forEach((b) => { b.disabled = true; });
      try {
        await api(`papers/${S.pid}/annotations/${note.id}/followup`, { method: 'POST', retries: 2, timeoutMs: 15000,
          body: { text, client_request_id: form.dataset.rid } });
        await loadNotes();
        rerenderAllNotes();
        toast('追问已保存（本轮提交后交给统筹），这条批注回到待处理');
      } catch (err) {
        toast(err.message, true);
        delete form.dataset.saving;
        form.querySelectorAll('button').forEach((b) => { b.disabled = false; });
      }
    });
  }
  function updateSubmit() {
    const btn = $('#submit-round');
    const cur = currentRound();
    if (!cur) { btn.disabled = true; return; }
    const count = S.allNotes.filter((n) => n.round === cur.round).length;
    // 手机上只显示“提交 (n)”（.lbl-long 隐藏）；桌面完整文字仍是“提交批注 (n)”。
    btn.innerHTML = `提交<span class="lbl-long">批注</span> (${count})`;
    btn.disabled = count === 0;
    const last = [...S.rounds].reverse().find((r) => r.submitted_at);
    btn.title = `提交第 ${cur.round} 轮批注（${count} 条）` + (last ? `；第 ${last.round} 轮已于 ${fmtTime(last.submitted_at)} 提交` : '；提交后本轮锁定，交给统筹批量处理');
  }

  // 提交页：按文档顺序、按段落分组列出本轮全部批注。
  function roundNotesHtml(notes) {
    const rows = S.doc.rows;
    const info = new Map();
    let section = '';
    rows.forEach((row, i) => {
      if (row.type === 'heading') {
        const c = row.zh || row.en;
        section = c ? `${c.number || ''} ${c.text || ''}`.trim() : '';
      }
      info.set(pidOf(row), { index: i, dom: rowDomId(row, i), label: row.unmarked ? '未编号' : pidOf(row), section });
    });
    const groups = new Map();
    for (const n of notes) {
      const g = groups.get(n.para_id) || { info: info.get(n.para_id) || { index: 1e9, dom: '', label: n.para_id, section: '' }, notes: [] };
      g.notes.push(n);
      groups.set(n.para_id, g);
    }
    const ordered = [...groups.values()].sort((a, b) => a.info.index - b.info.index);
    return ordered.map((g) => {
      const head = `<div class="sl-head"><a class="sl-jump" href="#${esc(g.info.dom)}" data-dom="${esc(g.info.dom)}" title="跳到该段落">${esc(g.info.label)}</a>` +
        (g.info.section ? `<span class="sl-sec">${esc(g.info.section)}</span>` : '') + `<span class="sl-n">${g.notes.length} 条</span></div>`;
      const items = g.notes.map((n) => {
        const quote = n.quote ? `<div class="sl-quote">“${esc(n.quote.length > 90 ? n.quote.slice(0, 90) + '…' : n.quote)}”</div>` : '';
        return `<div class="sl-note">${quote}<div class="sl-text">${esc(n.text)}</div>` +
          `<span class="sl-status st-${esc(n.status)}">#${n.id} · ${esc(STATUS_NAME[n.status] || n.status)}</span></div>`;
      }).join('');
      return `<div class="sl-group">${head}${items}</div>`;
    }).join('');
  }

  async function submitRound() {
    const btn = $('#submit-round');
    if (btn.disabled) return;
    const cur = currentRound();
    const all = S.allNotes.filter((n) => n.round === cur.round);
    const notes = all.filter((n) => (n.doc || 'main') === S.docId);
    const count = all.length;
    if (!count) return;
    const dialog = $('#submit-dialog');
    $('#submit-title').textContent = `提交第 ${cur.round} 轮批注（${count} 条）`;
    const open = notes.filter((n) => n.status === 'open').length;
    $('#submit-desc').textContent = `提交后本轮批注锁定（不再能编辑或删除），统筹据此批量修改；其中待处理 ${open} 条。之后新加的批注进入第 ${cur.round + 1} 轮。`;
    const list = $('#submit-list');
    list.innerHTML = submitListHtml(all, notes);
    list.scrollTop = 0;
    list.onclick = (ev) => {
      const a = ev.target.closest('.sl-jump');
      if (!a) return;
      if (a.dataset.doc) return;  // 其他文档的链接：正常跳转（换文档）
      ev.preventDefault();
      dialog.returnValue = 'cancel';
      dialog.close();
      if (a.dataset.dom) scrollToHash('#' + a.dataset.dom);
    };
    $('#submit-note').value = '';
    dialog.returnValue = '';
    dialog.style.transform = '';
    dialog.showModal();
    $('#submit-title').focus();  // 不让引文列表抢到焦点（否则一打开就是一圈蓝色焦点框；手机上也不会弹键盘）
    if (isMobile()) attachSheetDrag(dialog, '.sheet-grab');
    dialog.addEventListener('close', async () => {
      if (dialog.returnValue !== 'ok') return;
      btn.disabled = true;  // 提交中禁用，防止重复点击
      try {
        const res = await api(`papers/${S.pid}/rounds/submit`, { method: 'POST', body: { note: $('#submit-note').value } });
        await loadNotes();
        rerenderAllNotes();
        toast(`第 ${res.submitted.round} 轮已提交（${res.submitted.count} 条）；新批注进入第 ${res.current.round} 轮`);
      } catch (err) { toast(err.message, true); }
      updateSubmit();
    }, { once: true });
  }

  // ---------------------------------------------------------------- 筛选
  // 核心筛选：有批注、批注状态；其余（本轮改动、未读、证据…）是插件声明的筛选（PLUG.filters）。

  function rowMatches(row) {
    const f = S.filters;
    let notes = S.notesBy.get(pidOf(row)) || [];
    if (f.status) notes = notes.filter((n) => n.status === f.status);
    if ((f.notes || f.status) && notes.length === 0) return false;
    for (const pf of PLUG.filters) if (f[pf.key] && !pf.test(row, f[pf.key])) return false;
    return true;
  }

  function applyFilters() {
    const f = S.filters;
    const active = f.notes || !!f.status || PLUG.filters.some((pf) => !!f[pf.key]);
    const rows = S.doc.rows;
    const visible = rows.map((row) => row.type === 'block' && (!active || rowMatches(row)));
    rows.forEach((row, i) => {
      if (row.type !== 'heading') return;
      if (!active) { visible[i] = true; return; }
      const [start, end] = S.scopes[i];
      let any = rowMatches(row) && (row.id || (S.notesBy.get(pidOf(row)) || []).length || isChanged(row));
      for (let j = start; j < end && !any; j += 1) if (rows[j].type === 'block' && visible[j]) any = true;
      visible[i] = !!any;
    });
    S.rowEls.forEach((el, i) => { el.hidden = !visible[i]; });
    const blocks = rows.filter((r) => r.type === 'block');
    const shown = rows.filter((r, i) => r.type === 'block' && visible[i]).length;
    $('#filter-count').textContent = active ? `显示 ${shown}/${blocks.length} 段` : '';
    renderFilterChips(active ? `显示 ${shown}/${blocks.length} 段` : '');
    relayout();
    PLUG.each('filtered', visible, active);
  }

  // 顶栏的筛选小标签：有筛选时才出现，点 × 去掉对应条件。核心与插件的标签按 order 排在一起。
  function renderFilterChips(summary) {
    const f = S.filters;
    const chips = [];
    if (f.notes) chips.push([20, 'notes', '有批注']);
    if (f.status) chips.push([40, 'status', `状态 ${STATUS_NAME[f.status] || f.status}`]);
    for (const pf of PLUG.filters) if (f[pf.key]) chips.push([pf.order, pf.key, pf.chip(f[pf.key])]);
    chips.sort((a, b) => a[0] - b[0]);
    const box = $('#filter-chips');
    box.innerHTML = chips.map(([, key, label]) => `<span class="chip-f" data-filter="${key}" title="${esc(summary)}">${esc(label)}` +
      `<button type="button" aria-label="取消筛选：${esc(label)}">×</button></span>`).join('');
  }
  // 去掉一个插件筛选：插件给了 reset 就交给它（它的控件由它自己复位），否则复位核心生成的下拉框。
  function resetPluginFilter(pf, all) {
    if (pf.reset) { pf.reset(all); return; }
    S.filters[pf.key] = '';
    const el = $('#f-' + pf.key);
    if (el) el.value = '';
  }
  function clearFilter(key) {
    const pf = pluginFilter(key);
    if (pf) resetPluginFilter(pf, false);
    else if (key === 'status') {
      S.filters.status = '';
      $('#f-status').value = '';
    } else {
      S.filters[key] = false;
      $('#f-' + key).checked = false;
    }
    applyFilters();
  }

  function topVisibleRow() {
    const limit = headerOffset();
    for (const el of S.rowEls) {
      const r = el.getBoundingClientRect();
      if (r.bottom > limit + 4) return { id: el.id, offset: r.top - limit };
    }
    return null;
  }
  // 阅读位置（触屏）：滚动停下后记下视口顶部那一段及读到它的几分之几；转屏或窗口变宽 / 变窄后，
  // 版式重排、段落高度改变，按同一比例把这一段放回顶栏下方。程序放回期间不再记录，免得记成中间状态。
  const READ = { anchor: null, width: 0, timer: null, until: 0 };
  function saveAnchor() {
    if (Date.now() < READ.until || !S.rowEls || !S.rowEls.length) return;
    const limit = headerOffset();
    for (const el of S.rowEls) {
      const r = el.getBoundingClientRect();
      if (!r.height || r.bottom <= limit + 4) continue;
      READ.anchor = { id: el.id, frac: r.top < limit ? (limit - r.top) / r.height : 0, gap: Math.max(0, r.top - limit) };
      READ.width = window.innerWidth;
      return;
    }
  }
  function scheduleAnchor() {
    if (!isMobile()) return;
    clearTimeout(READ.timer);
    READ.timer = setTimeout(saveAnchor, 120);
  }
  function restoreAnchor() {
    const a = READ.anchor;
    if (!a || !isMobile() || !READ.width || window.innerWidth === READ.width) return;
    clearTimeout(READ.timer);
    READ.until = Date.now() + 700;
    quietScroll(700);
    const put = () => {
      const el = document.getElementById(a.id);
      if (!el || !el.getClientRects().length) return;
      const r = el.getBoundingClientRect();
      const y = window.scrollY + r.top - headerOffset() + (a.frac ? a.frac * r.height : -a.gap);
      window.scrollTo({ top: Math.max(0, y), behavior: 'instant' });
    };
    put();
    requestAnimationFrame(put);
    // Android 转屏时视口分几步变化，等版式稳定后再放一次，之后以新宽度为准
    setTimeout(() => { put(); READ.width = window.innerWidth; }, 320);
  }
  function scrollToRow(id, offset = 0) {
    const el = document.getElementById(id);
    if (!el) return;
    const limit = headerOffset();
    window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - limit - offset });
  }
  function scrollToHash(hash) {
    const id = decodeURIComponent(hash.slice(1));
    const el = document.getElementById(id);
    if (!el) return;
    el.scrollIntoView({ block: 'start' });
    const row = el.closest('.row');
    if (row) { row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash'); }
  }

  // ---------------------------------------------------------------- 选区 → 引文
  function cellOf(node) {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    return el ? el.closest('.cells > .cell[data-lang], .heading-cells > [data-lang]') : null;
  }
  function quoteOf(range) {
    const r = range.cloneRange();
    const startEl = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    const endEl = r.endContainer.nodeType === 1 ? r.endContainer : r.endContainer.parentElement;
    const sm = startEl && startEl.closest('.math');
    const em = endEl && endEl.closest('.math');
    if (sm) r.setStartBefore(sm);
    if (em) r.setEndAfter(em);
    const frag = r.cloneContents();
    frag.querySelectorAll('.math').forEach((m) => m.replaceWith(document.createTextNode(`$${m.dataset.tex || ''}$`)));
    frag.querySelectorAll('.anchor, .diff-legend').forEach((m) => m.remove());  // 公式已整体换成 $tex$
    return frag.textContent.replace(/\s+/g, ' ').trim().slice(0, 2000);
  }
  function checkSelection() {
    const btn = $('#sel-note');
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) { btn.hidden = true; S.selection = null; return; }
    const range = sel.getRangeAt(0);
    const a = cellOf(range.startContainer);
    const b = cellOf(range.endContainer);
    if (!a || !b) { btn.hidden = true; S.selection = null; return; }
    const rowEl = a.closest('.row');
    const rowB = b.closest('.row');
    let paras = [];
    let quote;
    if (a === b) {
      quote = quoteOf(range);
    } else if (rowEl && rowB && rowEl !== rowB && a.dataset.lang === b.dataset.lang) {
      // 跨段：引文取第一段里被选中的部分；段落列表为起止之间所有可见段
      const first = range.cloneRange();
      first.setEnd(a, a.childNodes.length);
      quote = quoteOf(first);
      const i = +rowEl.dataset.index;
      const j = +rowB.dataset.index;
      for (let k = i; k <= j; k += 1) {
        const r = S.doc.rows[k];
        if (r && !r.deleted && !S.rowEls[k].hidden && (r.id || r.key)) paras.push(pidOf(r));
      }
      paras = paras.slice(0, 60);
    } else { btn.hidden = true; S.selection = null; return; }
    if (!quote && paras.length < 2) { btn.hidden = true; S.selection = null; return; }
    S.selection = { index: +rowEl.dataset.index, lang: a.dataset.lang, quote, paras };
    const rect = range.getBoundingClientRect();
    btn.hidden = false;
    const w = btn.offsetWidth || 70;
    btn.style.left = `${Math.min(Math.max(8, rect.right - w), window.innerWidth - w - 8)}px`;
    btn.style.top = `${Math.min(rect.bottom + 8, window.innerHeight - 40)}px`;
  }

  // ---------------------------------------------------------------- 提示框
  const tip = () => $('#tooltip');
  function showCite(el) {
    const holder = el.closest('[data-lang]');
    const lang = holder ? holder.dataset.lang : 'en';
    const rowEl = el.closest('.row');
    const row = rowEl ? S.doc.rows[+rowEl.dataset.index] : null;
    const keys = el.dataset.cites ? el.dataset.cites.split(',') : [el.dataset.cite];
    const table = (row && row.part === 'supp' && S.doc.bib[lang + '-supp']) || S.doc.bib[lang] || {};
    const t = tip();
    t.innerHTML = keys.map((key) => {
      const info = table[key];
      return '<div class="tt-item">' +
        `<div class="tt-key">[${esc(info && info.n ? info.n : '?')}] ${esc(key)}</div>` +
        (info && info.title ? `<div class="tt-title">${esc(info.title)}</div>` : '') +
        `<div class="tt-text">${esc(info && info.text ? info.text : '（.bbl 中没有这条文献）')}</div></div>`;
    }).join('');
    t.hidden = false;
    const r = el.getBoundingClientRect();
    const w = t.offsetWidth;
    t.style.left = `${Math.min(Math.max(8, r.left), window.innerWidth - w - 8)}px`;
    const below = r.bottom + 8;
    t.style.top = (below + t.offsetHeight > window.innerHeight ? Math.max(8, r.top - t.offsetHeight - 8) : below) + 'px';
  }
  function hideTip() { tip().hidden = true; }

  // 全屏查看图或表。桌面：点任意处关闭。触屏：双指缩放、单指拖动、双击放大 / 复原；点空白处或右上角关闭。
  function zoom(src, node) {
    const overlay = document.createElement('div');
    overlay.className = 'zoom';
    const stage = document.createElement('div');
    stage.className = 'zoom-stage';
    if (node) { stage.classList.add('zoom-table'); stage.appendChild(node); } else stage.innerHTML = `<img src="${esc(src)}" alt="">`;
    overlay.appendChild(stage);
    const touch = isMobile();
    const close = () => { overlay.remove(); document.removeEventListener('keydown', onKey); };
    const onKey = (ev) => { if (ev.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey);
    if (!touch) {
      overlay.addEventListener('click', close);
      document.body.appendChild(overlay);
      return;
    }
    overlay.classList.add('touch');
    overlay.insertAdjacentHTML('beforeend', '<button type="button" class="zoom-close" aria-label="关闭"><svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></button>' +
      '<div class="zoom-hint">双指缩放 · 双击放大</div>');
    let k = 1; let tx = 0; let ty = 0; let kMin = 1;
    const apply = () => { stage.style.transform = `translate(${tx}px, ${ty}px) scale(${k})`; overlay.classList.toggle('zoomed', k > kMin * 1.01); };
    const clamp = () => { k = Math.min(6, Math.max(kMin, k)); if (k <= kMin * 1.01) { k = kMin; tx = 0; ty = 0; } };
    let g = null;  // 手势起点
    const dist = (a, b) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
    const mid = (a, b) => [(a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2];
    let moved = false;
    overlay.addEventListener('touchstart', (ev) => {
      const t = ev.touches;
      if (t.length === 2) g = { d: dist(t[0], t[1]), m: mid(t[0], t[1]), k, tx, ty };
      else if (t.length === 1) g = { x: t[0].clientX, y: t[0].clientY, tx, ty };
      moved = false;
    }, { passive: true });
    overlay.addEventListener('touchmove', (ev) => {
      if (!g) return;
      const t = ev.touches;
      ev.preventDefault();
      if (t.length === 2 && g.d) {
        // 以两指中点为不动点缩放（stage 以中心为变换原点）
        const r = overlay.getBoundingClientRect();
        const cx = r.left + r.width / 2; const cy = r.top + r.height / 2;
        const [mx, my] = mid(t[0], t[1]);
        const nk = Math.min(6, Math.max(kMin * 0.85, g.k * dist(t[0], t[1]) / g.d));
        tx = mx - cx - (g.m[0] - cx - g.tx) * nk / g.k;
        ty = my - cy - (g.m[1] - cy - g.ty) * nk / g.k;
        k = nk;
        moved = true;
      } else if (t.length === 1 && g.x != null && k > kMin * 1.01) {
        tx = g.tx + t[0].clientX - g.x;
        ty = g.ty + t[0].clientY - g.y;
        moved = true;
      }
      apply();
    }, { passive: false });
    overlay.addEventListener('touchend', (ev) => { if (!ev.touches.length) { g = null; clamp(); apply(); } });
    let lastTap = 0;
    overlay.addEventListener('click', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (moved) { moved = false; return; }
      if (t && t.closest('.zoom-close')) { close(); return; }
      if (t && stage.contains(t)) {
        const now = Date.now();
        if (now - lastTap < 320) {
          if (k > kMin * 1.01) { k = kMin; tx = 0; ty = 0; } else {
            const r = overlay.getBoundingClientRect();
            k = kMin * 2.5; tx = -(ev.clientX - r.left - r.width / 2) * 1.5; ty = -(ev.clientY - r.top - r.height / 2) * 1.5;
          }
          apply();
          lastTap = 0;
        } else lastTap = now;
        return;
      }
      close();
    });
    document.body.appendChild(overlay);
    // 比屏幕宽的表格先整体缩到放得下（最小缩放即此值），再按需放大
    if (node) {
      const w = Math.max(stage.offsetWidth, node.scrollWidth + 2); const h = Math.max(stage.offsetHeight, node.scrollHeight);
      const fit = Math.min(1, (overlay.clientWidth - 32) / w, (overlay.clientHeight - 104) / h);
      if (fit > 0 && fit < 1) { kMin = fit; k = fit; apply(); }
    }
  }
  // 表格全屏：复制表格（含已渲染的公式）放进全屏层，按阅读字号放大，可双指缩放。
  function zoomTable(wrap) {
    const fig = wrap.closest('figure.float');
    const box = document.createElement('div');
    box.className = 'zoom-doc ' + ((wrap.closest('.cell') && wrap.closest('.cell').classList.contains('zh')) ? 'cell zh' : 'cell en');
    const cap = fig && fig.querySelector('.caption');
    if (cap) box.appendChild(cap.cloneNode(true));
    box.appendChild(wrap.cloneNode(true));
    box.querySelectorAll('mark.qmark').forEach((m) => m.replaceWith(...m.childNodes));
    zoom(null, box);
  }

  // ---------------------------------------------------------------- 轮询
  async function poll() {
    if (!S.doc || document.hidden || S.loading) return;
    try {
      const v = await api(`papers/${S.pid}/version?${query()}`);
      if (v.signature !== S.doc.signature) showBanner('稿件、构建或 Git 状态已更新。', '重新载入', () => loadDoc({ keep: true }));
    } catch { /* 服务暂不可用时下次再试 */ }
    try {
      const data = await api(`papers/${S.pid}/annotations`);
      if (notesStamp(data.annotations, data.rounds) !== S.notesStamp && !$('.note-editor')) {
        await loadNotes();
        rerenderAllNotes();
      }
    } catch { /* 同上 */ }
  }

  // ---------------------------------------------------------------- 手机：段落操作条、底部抽屉、键盘、手势
  // 底部工具栏等随断点搬动的界面由插件在 breakpoint 钩子里处理。

  // 段落选中（手机）：轻点段落后浮出操作条（插槽 pbar：插件的按钮按 order 排在“批注”与“对照”之间），按钮作用于选中的这一段。
  function selectPara(el) {
    const prev = S.selRow;
    if (prev && prev !== el) prev.classList.remove('p-selected');
    S.selRow = el && isMobile() ? el : null;
    const bar = $('#pbar');
    if (!S.selRow) {
      document.body.classList.remove('p-active');
      if (bar) bar.hidden = true;
      return;
    }
    S.selRow.classList.add('p-selected');
    document.body.classList.add('p-active');
    bar.hidden = false;
    setAway(false);
    syncPbar();
  }
  function syncPbar() {
    const el = S.selRow;
    if (!el || !S.doc) return;
    const row = S.doc.rows[+el.dataset.index];
    PLUG.each('pbar', el, row);
    const peek = $('#pbar-peek');
    const other = S.view === 'zh' ? 'en' : S.view === 'en' ? 'zh' : null;
    peek.hidden = !other || !row || !row[other] || row.type !== 'block';
    if (other) peek.querySelector('.pbar-label').textContent = other === 'en' ? '看英文' : '看中文';
    peek.setAttribute('aria-pressed', String(el.classList.contains('peek')));
    $('#pbar-note').hidden = !!(row && row.deleted);
  }
  // 选中的段落滚出视口时自动取消选中（操作条不再对应屏幕上的内容）。
  function keepSelection() {
    const el = S.selRow;
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (r.bottom < headerOffset() + 8 || r.top > window.innerHeight - 40) selectPara(null);
  }

  // 底部抽屉：按住拖动条（或抽屉内容已滚到顶时）往下拖，超过 1/4 或快速下滑即关闭；否则弹回。
  // 关闭时点抽屉里带 data-sheet-close 的按钮，各抽屉沿用自己的关闭逻辑。
  // grab：拖动条所在的元素或选择器（抽屉内容会重绘时用选择器）。
  function attachSheetDrag(sheet, grab) {
    if (!sheet || sheet.dataset.drag) return;
    sheet.dataset.drag = '1';
    let y0 = null; let t0 = 0; let dy = 0; let dragging = false;
    // 触点到抽屉之间有任何已向下滚动的容器（例如提交页的批注列表）时，手势交给滚动。
    const scrolled = (t) => { for (let e = t; e && e !== sheet.parentElement; e = e.parentElement) if (e.scrollTop > 0) return true; return false; };
    sheet.addEventListener('touchstart', (ev) => {
      if (!isMobile() || ev.touches.length !== 1) return;
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t) return;
      const grabEl = typeof grab === 'string' ? t.closest(grab) : (grab && grab.contains(t) ? grab : null);
      const onGrab = grabEl && sheet.contains(grabEl) && !t.closest('button, select, input, textarea');
      const atTop = !scrolled(t) && !t.closest('textarea, input, select, .seg, .btn-row, .ed-tags');
      if (!onGrab && !atTop) return;
      y0 = ev.touches[0].clientY; t0 = Date.now(); dy = 0; dragging = false;
    }, { passive: true });
    sheet.addEventListener('touchmove', (ev) => {
      if (y0 == null) return;
      dy = ev.touches[0].clientY - y0;
      if (!dragging && dy > 8) dragging = true;
      if (!dragging) { if (dy < -4) y0 = null; return; }
      ev.preventDefault();
      sheet.style.transition = 'none';
      sheet.style.transform = `translateY(${Math.max(0, dy)}px)`;
    }, { passive: false });
    const end = () => {
      if (y0 == null) return;
      const fast = dy > 30 && dy / Math.max(1, Date.now() - t0) > 0.6;
      const close = dragging && (dy > sheet.offsetHeight * 0.25 || fast);
      y0 = null;
      sheet.style.transition = '';
      if (!dragging) return;
      dragging = false;
      const draft = sheet.matches('.note-editor') && sheet.querySelector('textarea').value.trim();
      if (close && draft && !window.confirm('放弃这条未保存的批注？')) { sheet.style.transform = ''; return; }
      if (close) {
        sheet.style.transform = 'translateY(100%)';
        setTimeout(() => {
          const btn = sheet.querySelector('[data-sheet-close]');
          if (btn) btn.click();
          sheet.style.transform = '';
        }, 160);
      } else {
        sheet.style.transform = '';
      }
    };
    sheet.addEventListener('touchend', end);
    sheet.addEventListener('touchcancel', end);
  }

  // 键盘：iOS 弹出键盘时布局视口不变、可视视口变矮。按可视视口算出被键盘挡住的高度，
  // 写进 --kb，编辑抽屉贴在键盘上沿；--vvh 限制抽屉最大高度。
  function trackKeyboard() {
    const vv = window.visualViewport;
    if (!vv) return;
    const sync = () => {
      const kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      document.documentElement.style.setProperty('--kb', `${Math.round(kb)}px`);
      document.documentElement.style.setProperty('--vvh', `${Math.round(vv.height)}px`);
      document.body.classList.toggle('kb-open', kb > 80);
    };
    vv.addEventListener('resize', sync);
    vv.addEventListener('scroll', sync);
    sync();
  }

  // 手势（可在设置里关闭）：在正文上左右滑动切换 中 / 双 / 英（顺序同分段控件）。
  // 屏幕两侧 24 px 内起手的滑动留给系统的返回 / 前进手势；横向可滚动的表格、公式里不触发。
  function bindSwipe() {
    const VIEWS = ['zh', 'dual', 'en'];
    let s = null;
    const doc = $('#doc');
    doc.addEventListener('touchstart', (ev) => {
      s = null;
      if (!UI.swipe || !isMobile() || ev.touches.length !== 1) return;
      const t = ev.touches[0];
      const target = ev.target instanceof Element ? ev.target : null;
      if (t.clientX < 24 || t.clientX > window.innerWidth - 24) return;
      if (target && target.closest('.table-wrap, .math, .math-wrap, pre, .note-editor, textarea, .media img')) return;
      if (document.body.classList.contains('doc-mono')) return;
      s = { x: t.clientX, y: t.clientY, t: Date.now() };
    }, { passive: true });
    doc.addEventListener('touchend', (ev) => {
      if (!s) return;
      const t = ev.changedTouches[0];
      const dx = t.clientX - s.x;
      const dy = t.clientY - s.y;
      const quick = Date.now() - s.t < 600;
      s = null;
      const sel = window.getSelection();
      if (!quick || Math.abs(dx) < 70 || Math.abs(dx) < 2.2 * Math.abs(dy) || (sel && !sel.isCollapsed)) return;
      const k = VIEWS.indexOf(S.view) + (dx < 0 ? 1 : -1);
      if (k < 0 || k >= VIEWS.length) return;
      setView(VIEWS[k]);
      toast({ zh: '中文', dual: '双栏', en: '英文' }[VIEWS[k]]);
    }, { passive: true });
  }

  function bindMobile() {
    const act = (fn) => () => { const el = S.selRow; if (el) fn(el); };
    $('#pbar-note').addEventListener('click', act((el) => {
      const sel = S.selection && S.selection.index === +el.dataset.index ? S.selection : null;
      openEditor(el, sel ? { lang: sel.lang, quote: sel.quote, paras: sel.paras || [] } : {});
    }));
    $('#pbar-peek').addEventListener('click', act((el) => {
      el.classList.toggle('peek');
      if (el.classList.contains('peek')) renderMath(el);
      syncPbar();
    }));
    attachSheetDrag($('#settings-panel'), '.set-head');
    trackKeyboard();
    bindSwipe();
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncThemeColor);
  }

  // ---------------------------------------------------------------- 事件
  function bindChrome() {
    // 同一设置的按钮组可能在顶栏和设置面板各有一组：按 data-属性统一分派。
    document.addEventListener('click', (ev) => {
      const b = ev.target instanceof Element ? ev.target.closest('button') : null;
      if (!b) return;
      const d = b.dataset;
      if (d.view) setView(d.view);
      else if (d.theme) setTheme(d.theme);
      else if (d.font) setFont(d.font);
      else if (d.size) setSize(d.size);
      else if (d.width) setWidth(d.width);
      else if (d.fold) { if ((d.fold === 'fold') !== UI.notes) toggleNotes(); }
    });
    $('#s-ids').addEventListener('change', (ev) => { document.body.classList.toggle('hide-ids', !ev.target.checked); prefs.set('ids', ev.target.checked); });
    $$('.opt-autohide').forEach((box) => box.addEventListener('change', () => setUi('autohide', box.checked, 'autohide')));
    $('#f-notes').addEventListener('change', (ev) => { S.filters.notes = ev.target.checked; if (S.doc) applyFilters(); });
    $('#nv-round').addEventListener('change', (ev) => setNv(ev.target.value, NV.status));
    $('#nv-status').addEventListener('change', (ev) => setNv(NV.round, ev.target.value));
    $('#nv-reset').addEventListener('click', () => setNv('focus', ''));
    $('#nv-chip').addEventListener('click', (ev) => { ev.stopPropagation(); openSettings('notes'); });
    $('#f-status').addEventListener('change', (ev) => { S.filters.status = ev.target.value; if (S.doc) applyFilters(); });
    $('#f-clear').addEventListener('click', () => {
      S.filters.notes = false;
      S.filters.status = '';
      for (const pf of PLUG.filters) resetPluginFilter(pf, true);
      $('#f-notes').checked = false;
      $('#f-status').value = '';
      if (S.doc) applyFilters();
    });
    $('#filter-chips').addEventListener('click', (ev) => {
      const chip = ev.target instanceof Element ? ev.target.closest('.chip-f') : null;
      if (chip && ev.target.closest('button')) clearFilter(chip.dataset.filter);
    });
    for (const id of ['#paper-select', '#work-select']) {
      $(id).addEventListener('change', (ev) => switchTo(ev.target.value, null));
    }
    $('#doc-select').addEventListener('change', (ev) => switchTo(S.pid, ev.target.value));
    $('#docs-panel').addEventListener('click', onDocsPanelClick);
    $('#rebuild').addEventListener('click', async () => {
      try {
        $('#rebuild').disabled = true;
        await api(`papers/${S.pid}/rebuild?${query()}`, { method: 'POST' });
        await loadDoc({ keep: true });
        loadDocs().then(fillDocSelect);
        toast('已重新解析稿件');
      } catch (err) { toast(err.message, true); } finally { $('#rebuild').disabled = false; }
    });
    $('#submit-round').addEventListener('click', submitRound);
    $('#settings-btn').addEventListener('click', (ev) => { ev.stopPropagation(); toggleSettings(); });
    $('#settings-close').addEventListener('click', closeSettings);
    $('#sheet-scrim').addEventListener('click', closeSettings);
    document.addEventListener('click', (ev) => {
      if (UI.settings && ev.target instanceof Element && !ev.target.closest('#settings-panel, #settings-btn')) closeSettings();
    });
    $('#short-name').addEventListener('click', () => { if (!$('#work-picker').classList.contains('multi')) window.scrollTo({ top: 0, behavior: 'smooth' }); });
    $('#bar-handle').addEventListener('click', toggleBar);
    $('#act-bar').addEventListener('click', toggleBar);
    $('#pending-prev').addEventListener('click', () => jumpPending(-1));
    $('#pending-next').addEventListener('click', () => jumpPending(1));
    $('#act-pend-prev').addEventListener('click', () => jumpPending(-1));
    $('#act-pend-next').addEventListener('click', () => jumpPending(1));
    // 插件的跳转按钮（如未读、证据 ↑↓）由插件自己绑定。
    $('#s-swipe').addEventListener('change', (ev) => { UI.swipe = ev.target.checked; prefs.set('swipe', UI.swipe); });
    let resizeTimer = null;
    window.addEventListener('resize', () => { restoreAnchor(); clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { syncPanels(); applyLayout(); }, 120); });
    initSplitters();
    document.addEventListener('keydown', onShortcut);
    document.addEventListener('mousemove', (ev) => {
      if (ev.clientY > 6) return;
      if (UI.autohide && UI.away) setAway(false);
      if (UI.barHidden) setPeek(true);
    }, { passive: true });
    $('#top').addEventListener('mouseleave', () => { if (UI.barHidden && !UI.settings) setPeek(false); });

    const doc = $('#doc');
    const elOf = (t) => (t instanceof Element ? t : (t && t.parentElement) || null);
    doc.addEventListener('click', (ev) => {
      const target = elOf(ev.target);
      if (!target) return;
      const rowEl = target.closest('#doc > .row');
      if (target.closest('.act-note') && rowEl) {
        const sel = S.selection && S.selection.index === +rowEl.dataset.index ? S.selection : null;
        openEditor(rowEl, sel ? { lang: sel.lang, quote: sel.quote, paras: sel.paras || [] } : {});
        return;
      }
      const fold = target.closest('.fold-toggle');
      if (fold) {
        const bar = fold.closest('.fold-bar');
        const open = fold.getAttribute('aria-expanded') !== 'true';
        fold.setAttribute('aria-expanded', String(open));
        fold.querySelector('.fold-caret').textContent = open ? '▾' : '▸';
        const label = fold.querySelector('.fold-label');
        label.textContent = label.textContent.replace(open ? '点击展开' : '点击收起', open ? '点击收起' : '点击展开');
        $$(`#doc > .row[data-run="${bar.dataset.run}"]`).forEach((r) => r.classList.toggle('run-open', open));
        relayout();
        return;
      }
      // 插件在段落里的按钮（如“标为已读”“对比”）。
      for (const { sel, fn } of ROW_CLICKS) if (rowEl && target.closest(sel)) { fn(rowEl, target, ev); return; }
      if (target.closest('.note-count') && rowEl) { rowEl.classList.toggle('notes-open'); relayout(); return; }
      if (target.closest('.hist-count') && rowEl) {
        const pid = rowEl.dataset.pid;
        if (NV.hist.has(pid)) NV.hist.delete(pid); else NV.hist.add(pid);
        renderNotes(rowEl);
        relayout();
        return;
      }
      if (target.closest('.reply-more')) {
        const btn = target.closest('.reply-more');
        const box = btn.previousElementSibling;
        if (box) { const open = box.classList.toggle('clamp'); btn.textContent = open ? '展开回复' : '收起回复'; relayout(); }
        return;
      }
      const noteEl = target.closest('.note');
      if (noteEl && rowEl) {
        const note = S.notes.find((n) => n.id === +noteEl.dataset.id);
        const child = target.closest('.act-del-child');
        if (child) { const cid = +child.closest('.note-child').dataset.cid; deleteNote(rowEl, cid); return; }
        if (target.closest('.act-accept') && note) { acceptThread(note.id); return; }
        if (target.closest('.act-redo') && note) { openFollowup(noteEl, note); return; }
        for (const { sel, fn } of NOTE_CLICKS) if (note && target.closest(sel)) { fn(noteEl, note); return; }
        if (target.closest('.act-edit') && note) { openEditor(rowEl, { note }); return; }
        if (target.closest('.act-delete') && note) { deleteNote(rowEl, note.id); return; }
        const sel = window.getSelection();
        if (note && !target.closest('button, a') && (!sel || sel.isCollapsed)) { focusNote(note.id); return; }
      }
      // 点引文：这条批注粘住；同一处有多条重叠引文时，再点依次切换到外层。
      const ids = rowEl ? notesAt(target) : [];
      if (ids.length) {
        const at = S.stickyNote == null ? -1 : ids.indexOf(String(S.stickyNote));
        const id = at >= 0 ? ids[(at + 1) % ids.length] : ids[0];
        if (focusFromMark(id, rowEl)) return;
      }
      if (!target.closest('.notes')) PLUG.each('pin', null);
      if (S.stickyNote != null) setActive(null, { force: true });
      const img = target.closest('img[data-zoom], img.fig-img');
      if (img) { zoom(img.getAttribute('src')); return; }
      // 平板：轻点表格全屏查看（手机上表格本身可横向滑动，轻点仍是选中段落）
      const tw = isTablet() && target.closest('.table-wrap');
      if (tw && !tw.closest('.zoom') && (!window.getSelection() || window.getSelection().isCollapsed)) { zoomTable(tw); return; }
      const xref = target.closest('a.xref[href^="#"], a.pid[href^="#"]');
      if (xref) {
        ev.preventDefault();
        const href = xref.getAttribute('href');
        history.replaceState(null, '', href);
        scrollToHash(href);
        return;
      }
      const cite = target.closest('.cite[data-cite]');
      if (cite && window.matchMedia('(hover: none)').matches) { showCite(cite); return; }
      hideTip();
      // 手机：轻点段落正文选中这一段，底部浮出段落操作条（批注 / 已读 / 对比 / 对照）；再点一次取消。
      if (isMobile() && rowEl && !target.closest(TAP_IGNORE)) {
        const sel = window.getSelection();
        if (sel && !sel.isCollapsed) return;
        if (target.closest('.cells, .heading-cells, .row-head, .media')) { selectPara(S.selRow === rowEl ? null : rowEl); return; }
      }
      if (isMobile() && !target.closest('.row')) selectPara(null);
    });
    doc.addEventListener('mouseover', (ev) => {
      const t = elOf(ev.target);
      if (!t) return;
      const c = t.closest('.cite[data-cite]');
      // 触屏上引用只认轻点（click 里处理）：轻点产生的模拟 mouseover / mouseout 会让刚弹出的文献框立刻消失
      if (c && canHover()) showCite(c);
      const art = t.closest('.note[data-id]');
      const quoteIds = art ? [] : notesAt(t);
      const id = art ? +art.dataset.id : quoteIds.length ? +quoteIds[0] : null;
      if (id && id !== S.hoverNote && S.stickyNote == null) setActive(id);
      else if (!id && S.hoverNote != null && S.stickyNote == null) setActive(null);
      // 只有悬停引文才移动卡片（取最内层、最短的那条）；悬停段落其余部分或卡片本身不动。
      if (quoteIds.length) PLUG.each('hover', quoteIds[0]);
    });
    doc.addEventListener('mouseleave', () => PLUG.each('hover', null));
    doc.addEventListener('focusin', (ev) => {
      const t = elOf(ev.target);
      if (t && t.closest('#doc > .row > .notes > .note-editor')) PLUG.each('pin', 'editor');
    });
    doc.addEventListener('mouseout', (ev) => { const t = elOf(ev.target); if (t && canHover() && t.closest('.cite[data-cite]')) hideTip(); });
    document.addEventListener('mouseup', (ev) => {
      const t = elOf(ev.target);
      if (!t || !t.closest('#sel-note, .note-editor')) setTimeout(checkSelection, 0);
    });
    document.addEventListener('keyup', (ev) => { if (ev.shiftKey) setTimeout(checkSelection, 0); });
    let selTimer = null;
    document.addEventListener('selectionchange', () => { clearTimeout(selTimer); selTimer = setTimeout(checkSelection, 300); });
    const selBtn = $('#sel-note');
    selBtn.addEventListener('mousedown', (ev) => ev.preventDefault());
    selBtn.addEventListener('click', () => {
      if (!S.selection) return;
      const el = S.rowEls[S.selection.index];
      const sel = S.selection;
      openEditor(el, { lang: sel.lang, quote: sel.quote, paras: sel.paras || [] });
      window.getSelection().removeAllRanges();
      selBtn.hidden = true;
      S.selection = null;
    });
    window.addEventListener('scroll', () => { PLUG.each('scrolled'); hideTip(); autohideOnScroll(); keepSelection(); scheduleAnchor(); }, { passive: true });
    window.matchMedia(TOUCH_Q).addEventListener('change', () => { closeSettings(); PLUG.each('sheetsClose'); selectPara(null); PLUG.each('breakpoint'); applyUi(); });
    // 平板转屏：横 / 竖版式切换（插件的常驻栏或抽屉、双栏并排或堆叠），英文版心重新校准；阅读位置由 restoreAnchor 放回。
    window.matchMedia(WIDE_Q).addEventListener('change', () => { PLUG.each('sheetsClose'); calibrateMeasure(); applyUi(); restoreAnchor(); });
    window.matchMedia(TABLET_Q).addEventListener('change', () => { calibrateMeasure(); applyLayout(); });
    window.addEventListener('hashchange', () => scrollToHash(location.hash));
  }

  // 给插件用的界面工具（旧名，插件请用 ctx.attachSheetDrag / ctx.isMobile）：手机底部抽屉的下滑关闭。
  window.PRUI = Object.freeze({ attachSheetDrag, isMobile });

  document.addEventListener('DOMContentLoaded', init);
})();
