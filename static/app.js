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
  const SYNC_BADGE = {
    aligned: ['英文已同步', 'ok synced', '中英指纹一致（zh_en_sync check）'],
    'en-pending': ['英文过期', 'warn', '中文已改，英文编号行的 zh= 指纹未更新'],
    'zh-only': ['英文缺失', 'bad', '仅中文：英文稿没有这个编号'],
    'en-only': ['中文缺失', 'bad', '仅英文：中文稿没有这个编号'],
    'en-drift': ['英文单边改动', 'warn', '中文未变而英文变了（需回写中文或登记仅英文润色）'],
    unmarked: ['未编号', 'plain', '没有 %%¶ 编号行的文字'],
    monolingual: ['单语', 'plain', '本文档只有一种语言'],
  };
  const LEVEL = { part: 0, section: 1, subsection: 2, subsubsection: 3 };

  const S = {
    papers: [], pid: null, doc: null, base: null, supp: false, docId: 'main', docs: [], docsInfo: null, docCounts: {},
    allNotes: [], notes: [], notesBy: new Map(), rounds: [], reads: {}, notesStamp: '',
    view: 'dual', filters: { changed: false, changedSide: '', notes: false, unread: false, status: '', diff: false, evidence: '' },
    rowEls: [], scopes: [], selection: null, observer: null, refOptions: [], loading: false,
  };

  // 界面状态（每个浏览器各自记住，见 prefs）。默认只露出一行极简顶栏，其余都在“设置”里。
  const UI = {
    autohide: true, barHidden: false, toc: false, notes: false, legend: true, width: 'm',
    sideSingle: true, sideDual: false, away: false, settings: false, autoNext: false, swipe: true, floats: 'logical',
  };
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
    setFloats(prefs.get('floats', 'logical'), false);
    setSize(prefs.get('size', 'm'), false);
    setWidth(prefs.get('width', 'm'), false);
    $('#s-ids').checked = prefs.get('ids', true);
    $('#s-synced').checked = prefs.get('synced', true);
    document.body.classList.toggle('hide-ids', !$('#s-ids').checked);
    document.body.classList.toggle('show-synced', $('#s-synced').checked);
    UI.autohide = prefs.get('autohide', true) !== false;
    UI.barHidden = prefs.get('barHidden', false) === true;
    UI.toc = prefs.get('tocCollapsed', false) === true;
    UI.notes = prefs.get('notesCollapsed', false) === true;
    UI.legend = prefs.get('legendShown', true) !== false;
    UI.sideSingle = prefs.get('notesSideSingle', true) !== false;
    UI.sideDual = prefs.get('notesSideDual', false) === true;
    UI.autoNext = prefs.get('autoNextUnread', false) === true;
    $('#s-autonext').checked = UI.autoNext;
    UI.hlUnread = prefs.get('hlUnread', true) !== false;
    $('#s-hlunread').checked = UI.hlUnread;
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
    if (save) { prefs.set('view', S.view); if (S.doc) renderToc(); }
    if (S.doc) { S.jumpIndex = null; updateProgress(); renderTocCounts(); selectPara(null); }
    if (document.getElementById('notes-layout')) { syncTocPin(); applyLayout(); }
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
  // iOS Safari 用 theme-color 给状态栏和地址栏着色：跟随当前实际主题。
  function syncThemeColor() {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    const set = document.documentElement.getAttribute('data-theme');
    const dark = set ? set === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
    meta.setAttribute('content', dark ? '#1c1c1e' : '#ffffff');
  }
  // 图表位置：logical 按段落逻辑（服务端已排好），source 按 LaTeX 源码顺序（行带 source_order）。
  function setFloats(mode, save = true) {
    UI.floats = mode === 'source' ? 'source' : 'logical';
    pressed('floats', UI.floats);
    if (!save) return;
    prefs.set('floats', UI.floats);
    if (S.doc) {
      const anchor = topVisibleRow();
      orderRows(S.doc);
      renderDoc();
      renderToc();
      applyFilters();
      updateProgress();
      if (anchor) scrollToRow(anchor.id, anchor.offset);
    }
  }
  function orderRows(doc) {
    if (!doc._logical) doc._logical = doc.rows.slice();
    const logical = doc._logical;
    const rows = UI.floats === 'source' && logical.some((r) => r.relocated)
      ? logical.slice().sort((a, b) => (a.source_order ?? 0) - (b.source_order ?? 0)) : logical.slice();
    const oldIndex = new Map(doc.rows.map((r, i) => [r, i]));
    const newIndex = new Map(rows.map((r, i) => [r, i]));
    (doc.toc || []).forEach((t) => { const r = doc.rows[t.index]; if (r && newIndex.has(r)) t.index = newIndex.get(r); });
    let section = -1;
    rows.forEach((r, i) => {
      if (r.type === 'heading' && ['part', 'section', 'subsection', 'subsubsection'].includes(r.level)) section = i;
      else if (r.type === 'block') r.section = section;
    });
    doc.rows = rows;
    return oldIndex;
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
    body.classList.toggle('toc-collapsed', UI.toc);
    body.classList.toggle('hl-unread', UI.hlUnread !== false);
    body.classList.toggle('notes-collapsed', UI.notes);
    body.classList.toggle('legend-hidden', !UI.legend);
    pressed('toc', UI.toc ? 'hide' : 'show');
    pressed('fold', UI.notes ? 'fold' : 'open');
    $$('.opt-autohide').forEach((box) => { box.checked = UI.autohide; });
    $('#s-legend').checked = UI.legend;
    if (!UI.autohide) setAway(false);
    syncTocPin();
    syncHeaderHeight();
    applyLayout();
  }
  // 平板横屏、单语视图：目录常驻左侧（可收起，沿用桌面的“目录收起”偏好）；双栏或竖屏时目录是底部抽屉。
  function syncTocPin() {
    const pin = isTabletWide() && S.view !== 'dual' && !UI.toc;
    const body = document.body;
    if (pin && body.classList.contains('toc-open')) { body.classList.remove('toc-open'); syncSheetState(); }
    body.classList.toggle('toc-pinned', pin);
    const handle = document.getElementById('toc-handle');
    if (handle) {
      const label = isTabletWide() && S.view !== 'dual' ? (pin ? '收起目录（t）' : '展开目录（t）') : '目录（t）';
      handle.title = label;
      handle.setAttribute('aria-label', label);
      handle.setAttribute('aria-expanded', String(pin));
    }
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

  // 批注位置：单语视图默认放在右侧栏，双栏视图可选；窗口不够三栏舒适宽度时退回段下，手机上总在段下。
  const sidePref = () => (S.view === 'dual' ? UI.sideDual : UI.sideSingle);
  function sideFits() {
    if (isMobile()) return false;
    const doc = $('#doc');
    const style = getComputedStyle(doc);
    const width = doc.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const root = getComputedStyle(document.body);
    const fs = parseFloat(root.getPropertyValue('--fs')) || 16.5;
    const rail = parseFloat(root.getPropertyValue('--rail-w')) || 300;
    const gap = parseFloat(root.getPropertyValue('--rail-gap')) || 36;
    const text = S.view === 'dual' ? 2 * 28 * fs + 40 : 30 * fs;
    return width >= text + rail + gap;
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
    const rail = $('#rail-toggle');
    if (rail) {
      rail.setAttribute('aria-pressed', String(want));
      rail.classList.toggle('fallback', want && !side);
      rail.title = want && !side ? '批注侧栏（s）：窗口太窄，暂时显示在段下' : want ? '批注在右侧栏（s）' : '批注在段落下方（s）';
      rail.setAttribute('aria-label', rail.title);
    }
    if (changed) setActive(null, { force: true });
    scheduleRail();
  }
  function toggleNotesLayout() {
    if (S.view === 'dual') setUi('sideDual', !UI.sideDual, 'notesSideDual');
    else setUi('sideSingle', !UI.sideSingle, 'notesSideSingle');
    if (sidePref() && !document.body.classList.contains('notes-side')) toast('窗口太窄，批注暂时显示在段下；加宽窗口或收起目录（t）后显示在侧栏');
  }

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

  function toggleToc() {
    if (isTabletWide() && S.view !== 'dual') { setUi('toc', !UI.toc, 'tocCollapsed'); return; }
    if (isMobile()) {
      setTocSheet(!document.body.classList.contains('toc-open'));
      return;
    }
    setUi('toc', !UI.toc, 'tocCollapsed');
  }
  // 手机：目录是底部抽屉。打开时把当前节滚到抽屉中部。
  function setTocSheet(open) {
    const body = document.body;
    if (open) { closeSettings(); selectPara(null); }
    body.classList.toggle('toc-open', open);
    syncSheetState();
    if (open) {
      const active = $('#toc a.active');
      const toc = $('#toc');
      toc.style.transform = '';
      if (active) toc.scrollTop = Math.max(0, active.offsetTop - toc.clientHeight / 2 + active.offsetHeight / 2);
    }
  }
  const syncSheetState = () => document.body.classList.toggle('sheet-open',
    isMobile() && (UI.settings || document.body.classList.contains('toc-open')));

  function toggleNotes() {
    $$('.row.notes-open').forEach((el) => el.classList.remove('notes-open'));
    setUi('notes', !UI.notes, 'notesCollapsed');
    toast(UI.notes ? '批注已全部收起；点段落旁的“批注 n”可单独展开' : '批注已全部展开');
  }

  function openSettings(section) {
    const panel = $('#settings-panel');
    if (isMobile()) { document.body.classList.remove('toc-open'); selectPara(null); }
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
    if (ev.key === 'Escape') { closeSettings(); setTocSheet(false); selectPara(null); return; }
    const actions = {
      h: toggleBar, b: () => toggleSettings(), ',': () => toggleSettings(), t: toggleToc, n: toggleNotes,
      s: toggleNotesLayout, '?': () => openSettings('keys'),
      j: () => jumpPending(1), k: () => jumpPending(-1),
      u: () => jumpUnread(1), p: () => jumpUnread(-1),
      e: () => EV && EV.jump(1), E: () => EV && EV.jump(-1),
    };
    const action = actions[ev.key];
    if (!action) return;
    ev.preventDefault();
    action();
  }

  // 证据与双重核实（static/evidence.js）。
  const EV = window.PREvidence ? window.PREvidence({
    api, esc, findQuote, toast, S,
    reload: async () => { await EV.load(S.pid, S.docId); renderDoc(); applyFilters(); },
    scrollToPara: (pid) => { const el = S.rowEls && S.rowEls.find((x) => x.dataset.pid === pid); if (el) el.scrollIntoView({ block: 'center' }); },
  }) : null;

  // ---------------------------------------------------------------- 载入
  async function init() {
    applyPrefs();
    bindChrome();
    bindMobile();
    placeChrome();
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
      updateDraftChip();
      flushDrafts();
      loadRefs();
      await Promise.all([loadNotes(), loadReads(), EV ? EV.load(S.pid, S.docId) : null]);
      renderDoc();
      renderToc();
      applyFilters();
      updateProgress();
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

  function pagesLine() {
    const pg = S.doc.pages;
    if (pg && S.docId !== 'main') {
      const n = pg.current[pg.lang || 'en'].main;
      return n == null ? '页数 –' : `页数 ${n}` + (pg.limit ? `/${pg.limit}` : '');
    }
    if (!pg || pg.current.en.main == null) return '页数 –';
    const d = pg.delta && pg.delta['en.main'];
    return `页数 正文 ${pg.current.en.main}/${pg.limit}（余量 ${pg.margin}）` + (d === undefined ? '' : ` · 较上轮 ${d > 0 ? '+' : ''}${d}`) +
      (pg.current.en.supp != null ? ` · 补充 ${pg.current.en.supp}` : '');
  }

  function renderPages() {
    const chip = $('#pages-chip');
    const pg = S.doc.pages;
    if (!chip || !pg) return;
    const en = pg.current.en;
    const zh = pg.current.zh;
    if (S.docId !== 'main') {
      const lang = pg.lang || 'en';
      const n = pg.current[lang].main;
      if (n == null) { chip.hidden = true; return; }
      chip.hidden = false;
      const d = pg.delta && pg.delta[lang + '.main'];
      chip.textContent = pg.limit ? `${n}/${pg.limit} 页` : `${n} 页`;
      chip.classList.toggle('over', pg.margin != null && pg.margin < 0);
      chip.classList.toggle('tight', pg.margin != null && pg.margin >= 0 && pg.margin <= 0.5);
      chip.title = `${LANG_NAME[lang] || lang}稿 ${n} 页` + (pg.limit ? `，上限 ${pg.limit} 页` : '') +
        (d === undefined ? '' : `（较上轮 ${d > 0 ? '+' : ''}${d}）`) +
        (lang === 'en' && zh.main != null ? `\n中文稿 ${zh.main} 页` : '');
      return;
    }
    if (en.main == null) { chip.hidden = true; return; }
    const fmt = (n) => (n == null ? '–' : n);
    const delta = (key) => {
      const d = pg.delta && pg.delta[key];
      return d === undefined ? '' : (d === 0 ? '（与上轮持平）' : `（较上轮 ${d > 0 ? '+' : ''}${d}）`);
    };
    const margin = pg.margin;
    chip.hidden = false;
    chip.textContent = `${en.main}/${pg.limit} 页`;  // 补充材料与中文稿页数在悬停说明里
    chip.classList.toggle('over', margin < 0);
    chip.classList.toggle('tight', margin >= 0 && margin <= 0.5);
    chip.title = `英文稿正文 ${en.main} 页，上限 ${pg.limit} 页，` + (margin >= 0 ? `余量 ${margin} 页` : `超出 ${-margin} 页`) + `${delta('en.main')}
` +
      `英文补充材料 ${fmt(en.supp)} 页${delta('en.supp')}
中文稿正文 ${fmt(zh.main)} 页${delta('zh.main')}，补充 ${fmt(zh.supp)} 页${delta('zh.supp')}
` +
      (pg.previous ? '“上轮”为上一轮提交时的 PDF 页数' : '尚无上一轮的页数记录（提交下一轮时开始记录）');
  }

  function renderHeader() {
    const h = S.doc.header;
    const dname = (S.doc.document && S.doc.document.id !== 'main') ? `${S.doc.document.name} · ` : '';
    document.title = `${dname}${S.doc.paper.name || h.title.zh || h.title.en || S.doc.paper.dir} · ${APP_SHORT}`;
    const name = $('#short-name');
    name.textContent = shortName(S.doc);
    name.title = [h.title.zh, h.title.en].filter(Boolean).join('\n') + '\n（点击回到开头）';
    const dirtyFiles = [...h.dirty.zh, ...h.dirty.en];
    const s = h.sync || {};
    let sync = s.tag ? `同步点 <code title="${esc(s.utc || '')}">${esc(s.tag)}</code>` : '尚未同步';
    if (s.tag && s.exists === false) sync += ' <span class="warn">本地无此 tag</span>';
    if (s.check_ok === false) sync += ` <span class="warn" title="${esc(s.check_error || '')}">同步检查不可用</span>`;
    else if (s.warnings) sync += ` <span class="warn" title="zh_en_sync check --json 的告警数">告警 ${s.warnings}</span>`;
    const lines = [
      `提交 <code title="${esc(h.commit.subject)}">${esc(h.commit.short)}</code>` +
        (dirtyFiles.length ? ` <span class="warn" title="未提交的改动：\n${esc(dirtyFiles.join('\n'))}">+${dirtyFiles.length} 未提交</span>` : ''),
      sync,
      `对比基准 <code>${esc(h.base.ref)}</code>${h.base.short ? `（${esc(h.base.short)}）` : ''}`,
      pagesLine(),
      `渲染 ${fmtTime(h.build.rendered_at)}，耗时 ${h.build.seconds}s`,
      `PDF 中 ${fmtTime(h.build.pdf.zh)} · 英 ${fmtTime(h.build.pdf.en)}（编号取自 .aux）`,
    ];
    renderDocsPanel();
    renderPages();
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

  const BUILD_STATE = { ok: ['已构建', 'ok'], stale: ['PDF 比源文件旧', 'warn'], missing: ['无 PDF', 'warn'],
    failed: ['编译失败', 'bad'], building: ['编译中', 'warn'], 'parse-error': ['解析失败', 'bad'] };

  function renderDocsPanel() {
    const box = $('#docs-panel');
    if (!box || !S.docsInfo) return;
    const info = S.docsInfo;
    const rows = info.docs.map((d) => {
      const st = d.status || {};
      const [label, cls] = BUILD_STATE[st.state] || [st.state || '–', ''];
      const langs = d.langs.map((l) => LANG_NAME[l] || l).join(' / ');
      const parsed = st.parsed && st.parsed.parsed_at ? `解析 ${fmtTime(st.parsed.parsed_at)}` : '';
      const compiled = st.compile && st.compile.finished_at ? `编译 ${fmtTime(st.compile.finished_at)}${st.compile.ok ? '' : '（失败）'}` : '';
      const err = st.parsed && st.parsed.ok === false ? `<div class="warn small">${esc(st.parsed.error)}</div>` : '';
      const counts = docCountText(d.id);
      return `<div class="doc-item${d.id === S.docId ? ' current' : ''}" data-doc="${esc(d.id)}">` +
        `<div class="doc-line"><a class="doc-open" href="?${esc(new URLSearchParams(d.id === 'main' ? { paper: S.pid } : { paper: S.pid, doc: d.id }).toString())}">${esc(d.name)}</a>` +
        `<span class="muted small">${esc(d.kind_name)} · ${esc(langs)}${d.sync ? ' · 同步检查' : ''}</span>` +
        `<span class="bstate ${cls}" title="${esc(Object.entries(st.pdf || {}).map(([l, p]) => `${l}: ${p.pdf || ''}`).join('\n'))}">${esc(label)}</span></div>` +
        `<div class="doc-line muted small">PDF ${esc(fmtTime(st.last_built) || '–')}${parsed ? ' · ' + esc(parsed) : ''}${compiled ? ' · ' + esc(compiled) : ''}${counts ? ' · ' + esc(counts) : ''}</div>` + err +
        `<div class="doc-line"><button class="link" type="button" data-act="rebuild">重新解析</button>` +
        (st.can_compile ? `<button class="link" type="button" data-act="compile">编译并解析</button>` : '') + '</div></div>';
    }).join('');
    const orphans = Object.entries(info.orphans || {});
    box.innerHTML = rows +
      (orphans.length ? `<div class="warn small">批注库中还有不在清单里的文档：${orphans.map(([k, v]) => `${esc(k)}（${v.total} 条）`).join('、')}</div>` : '') +
      (info.errors || []).map((e) => `<div class="warn small">${esc(e)}</div>`).join('') +
      (info.declared ? `<div class="muted small">清单取自 <code>${esc(info.declaration)}</code></div>`
        : `<div class="muted small">没有 <code>${esc(info.declaration)}</code>，以上文档为自动识别。</div>`) +
      `<div class="doc-line"><button class="link" type="button" data-act="rebuild-all">重新解析全部文档</button>` +
      `<button class="link" type="button" data-act="declaration">${info.declared ? '查看' : '生成'} paper-review.toml</button></div>`;
  }

  async function onDocsPanelClick(ev) {
    const b = ev.target instanceof Element ? ev.target.closest('button[data-act]') : null;
    if (!b) return;
    const act = b.dataset.act;
    const item = b.closest('.doc-item');
    const did = item && item.dataset.doc;
    if (act === 'declaration') { showDeclaration(); return; }
    b.disabled = true;
    try {
      if (act === 'rebuild-all') {
        const res = await api(`papers/${S.pid}/rebuild?doc=all`, { method: 'POST' });
        const bad = res.results.filter((r) => !r.ok);
        toast(bad.length ? `有 ${bad.length} 个文档解析失败：${bad.map((r) => r.doc).join('、')}` : `已重新解析全部 ${res.results.length} 个文档`, bad.length > 0);
      } else {
        const q = new URLSearchParams();
        if (did !== 'main') q.set('doc', did);
        if (act === 'compile') q.set('compile', '1');
        toast(act === 'compile' ? '正在编译，完成后自动刷新…' : '正在重新解析…');
        const res = await api(`papers/${S.pid}/rebuild?${q.toString()}`, { method: 'POST' });
        if (res.compile && !res.compile.skipped && !res.compile.ok) toast('编译失败，日志见 paper-session/review/builds/', true);
        else toast(act === 'compile' ? '已编译并重新解析' : '已重新解析');
      }
      if (act === 'rebuild-all' || did === S.docId) await loadDoc({ keep: true });
    } catch (err) { toast(err.message, true); } finally {
      b.disabled = false;
      await loadDocs();
      fillDocSelect();
      renderDocsPanel();
    }
  }

  async function showDeclaration() {
    try {
      const d = await api(`papers/${S.pid}/docs/declaration`);
      $('#toml-path').textContent = d.path;
      $('#toml-text').value = d.toml;
      $('#toml-cmd').textContent = d.command;
      $('#toml-dialog').showModal();
    } catch (err) { toast(err.message, true); }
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

  async function loadRefs() {
    try { S.refOptions = (await api(`papers/${S.pid}/refs`)).options; } catch { S.refOptions = []; }
    fillBaseSelect();
  }

  function fillBaseSelect() {
    const sel = $('#base-select');
    const base = S.doc.header.base;
    const groups = new Map();
    let found = false;
    for (const o of S.refOptions) {
      if (!groups.has(o.group)) groups.set(o.group, []);
      groups.get(o.group).push(o);
      if (o.ref === base.ref) found = true;
    }
    let html = '';
    if (!found) html += `<option value="${esc(base.ref)}">${esc(base.ref)}</option>`;
    for (const [group, options] of groups) {
      html += `<optgroup label="${esc(group)}">` + options.map((o) =>
        `<option value="${esc(o.ref)}"${o.available ? '' : ' disabled'}>${esc(o.label)}</option>`).join('') + '</optgroup>';
    }
    html += '<option value="__custom">其他 ref…</option>';
    sel.innerHTML = html;
    sel.value = base.ref;
    sel.title = `“本轮修改”相对 ${base.ref}（${base.short}）` + (base.note ? '；' + base.note : '');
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

  async function loadReads() {
    S.reads = (await api(`papers/${S.pid}/reads?${docQuery()}`)).reads;
  }

  // ---------------------------------------------------------------- 渲染
  function isChanged(row) { return !!row.deleted || ['zh', 'en'].some((l) => row.changed && row.changed[l]); }

  function badgeHtml(row) {
    const out = [];
    if (row.deleted) {
      out.push('<span class="badge del" title="对比基准中有、当前稿件已删除">本轮删除</span>');
    } else {
      const ch = row.changed || {};
      const langs = ['zh', 'en'].filter((l) => ch[l]);
      if (langs.length) {
        const added = langs.every((l) => ch[l] === 'added');
        const removed = langs.every((l) => ch[l] === 'deleted');
        const which = langs.length === 2 ? '中英' : (langs[0] === 'zh' ? '中' : '英');
        const label = added ? '本轮新增' : (removed ? '本轮删除' : '本轮修改');
        out.push(`<span class="badge chg" title="相对对比基准 ${esc(S.doc.header.base.ref)}">${label} · ${which}</span>`);
      }
    }
    if (row.sync && row.sync.state !== 'deleted') {
      const [label, cls, tip] = SYNC_BADGE[row.sync.state] || [row.sync.state, 'plain', ''];
      out.push(`<span class="badge sync ${cls}" title="${esc(tip)}">${label}</span>`);
      const warnings = row.sync.warnings || [];
      if (warnings.length) {
        const text = warnings.map((w) => JSON.stringify(w)).join('\n');
        out.push(`<span class="badge chk warn" title="${esc(text)}">检查 ${warnings.length}</span>`);
      }
    }
    out.push('<span class="badge read read-mark" hidden>已读</span>');
    return out.join('');
  }

  function actionsHtml(row) {
    const diff = isChanged(row) && !row.deleted ? '<button class="btn ghost act-diff" type="button" aria-pressed="false" title="显示相对对比基准的改动">对比</button>' : '';
    return `<span class="row-actions">${diff}<button class="btn ghost act-read" type="button">标为已读</button>` +
      '<button class="btn ghost act-note" type="button">+ 批注</button></span>';
  }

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
    const moved = row.relocated && UI.floats !== 'source'
      ? `<div class="relocated-note" title="前端按段落逻辑位置显示图表；LaTeX 与 PDF 不变。可在 设置 → 视图 → 图表位置 切回源码顺序">` +
        `PDF 中位于 ${esc(row.relocated.source_after || '开头')} 之后 · ${esc(row.relocated.rule_name)}</div>` : '';
    const media = row.media_shared && row.media && row.media.length
      ? `<div class="media">${row.media.map((m) => `<img src="${esc(m.url)}" alt="${esc(m.name)}" loading="lazy" data-zoom="1">`).join('')}</div>` : '';
    return `<section class="${cls.join(' ')}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `${head}${moved}${media}<div class="cells">${cellHtml(row, 'zh')}${cellHtml(row, 'en')}</div><div class="notes"></div></section>`;
  }

  function foldBarHtml(rows, info) {
    const list = rows.slice(info.first, info.last + 1);
    const ids = list.map((r) => String(pidOf(r)).replace(/^h:[a-z]*:/, ''));
    const n = list.length;
    const missing = info.side === 'en' ? '英文' : '中文';
    const range = n > 1 ? `（${ids[0]}…${ids[n - 1]}）` : `（${ids[0]}）`;
    const states = {};
    list.forEach((r) => { const st = r.sync && r.sync.state; if (st) states[st] = (states[st] || 0) + 1; });
    const warns = list.reduce((c, r) => c + ((r.sync && r.sync.warnings) || []).length, 0);
    const marks = Object.entries(states).map(([st, c]) => {
      const [label, cls, tip] = SYNC_BADGE[st] || [st, 'plain', ''];
      return `<span class="badge ${cls}" title="${esc(tip)}">${label}${c > 1 ? ' ×' + c : ''}</span>`;
    }).join('') + (warns ? `<span class="badge warn" title="同步检查告警">检查 ${warns}</span>` : '');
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
    $('#doc').insertAdjacentHTML('beforeend',
      '<svg id="connector" aria-hidden="true" hidden><path d=""></path><circle r="3" cx="0" cy="0"></circle></svg>');
    S.stickyNote = null;
    S.hoverNote = null;
    RAIL.sticky = null;
    RAIL.hover = null;
    RAIL.scroll = null;
    RAIL.cards = [];
    computeScopes();
    for (const el of S.rowEls) { renderNotes(el); updateReadState(el); if (EV) EV.decorate(el, rows[+el.dataset.index]); }
    setupObserver();
    if (S.railObserver) S.railObserver.disconnect();
    S.railObserver = new ResizeObserver(scheduleRail);
    for (const el of S.rowEls) {
      S.railObserver.observe(el);
      el.querySelectorAll(':scope > .notes > *').forEach((card) => S.railObserver.observe(card));
    }
    scheduleRail();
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

  function renderMath(root) {
    if (!window.katex) { setTimeout(() => renderMath(root), 150); return; }
    const all = S.doc.katex_macros || {};
    root.querySelectorAll('.math:not([data-done])').forEach((m) => {
      const holder = m.closest('[data-lang]');
      const lang = holder ? holder.dataset.lang : 'en';
      try {
        window.katex.render(m.dataset.tex, m, {
          displayMode: m.classList.contains('display'),
          throwOnError: false,
          strict: 'ignore',
          trust: (ctx) => ctx.command === '\\htmlClass',
          macros: Object.assign({}, all[lang] || {}),
        });
      } catch (err) {
        m.classList.add('math-error');
        m.title = String(err && err.message ? err.message : err);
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
          } else if (!child.classList.contains('anchor') && !child.classList.contains('katex-mathml')) {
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

  function findQuote(root, quote) {
    if (!root || !quote || !quote.trim()) return null;
    const flat = flatten(root);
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

  // 悬停或点选一条批注时，标出它的段落与引文（连线由侧栏布局统一绘制）。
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
    drawConnectors();
  }

  function pulse(el, cls) {
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
  }

  // ---------------------------------------------------------------- 批注侧栏：每张卡片贴着自己的引文（Google Docs 式）
  // 锚点：批注引文高亮第一行的顶端；没有引文的批注锚在段落顶端；编辑框锚在实时引文（或所编辑批注的引文）处。
  // 排布：按锚点顺序，在互不重叠的前提下使各卡片离锚点的平方偏移之和最小（带权保序回归，PAV 算法）。
  // 当前批注（点选粘住 > 悬停引文 80 ms > 都没有时取最靠近视口 35% 阅读线的锚点）权重极大，精确对齐，其余卡片在上下让位。
  const RAIL = { sticky: null, hover: null, scroll: null, timer: null, cards: [], activeId: null };
  const RAIL_GAP = 10;
  const docTop = () => $('#doc').getBoundingClientRect().top;
  const quoteLen = (id) => ((S.notes.find((n) => String(n.id) === String(id)) || {}).quote || '').length;

  function rowHasCards(row) {
    return !!(row && row.querySelector(':scope > .notes > .note:not([hidden]), :scope > .notes > .note-editor'));
  }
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

  // 把元素滚到视口中部（不在可见区内才滚）。侧栏卡片随正文一起滚动（整页是唯一的滚动容器），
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
  // 卡片位置在 rAF 里按锚点重排，所以等布局稳定后再对准。
  function afterRail(fn) { scheduleRail(); requestAnimationFrame(() => requestAnimationFrame(fn)); }

  // 点一条批注：它粘住并对齐到引文，滚到引文（不在视野内时）并闪一下段落与引文。
  function focusNote(id) {
    let art = $(`.note[data-id="${id}"]`);
    if (!art) return;
    const wasFolded = art.classList.contains('folded');
    if (wasFolded) { NV.reveal.add(+id); const n = S.notes.find((x) => x.id === +id); const el = n && rowElOfNote(n); if (el) renderNotes(el); art = $(`.note[data-id="${id}"]`); }
    const row = art ? art.closest('#doc > .row') : null;
    if (!row) return;
    setRailSticky(id);
    setActive(id, { sticky: true });
    const marks = marksFor(id);
    afterRail(() => ensureVisible(marks[0] || row));
    pulse(row, 'flash');
    marks.forEach((m) => pulse(m, 'pulse'));
  }
  // 点正文里的高亮：右栏卡片（必要时先临时显示）滚入视野并闪一下。
  function focusFromMark(id, row) {
    const revealed = revealNote(id);
    if (UI.notes && !row.classList.contains('notes-open')) row.classList.add('notes-open');
    const art = $(`.note[data-id="${id}"]`);
    if (!art) return false;
    setRailSticky(id);
    setActive(+id, { sticky: true });
    afterRail(() => { ensureVisible($(`.note[data-id="${id}"]`)); const a = $(`.note[data-id="${id}"]`); if (a) pulse(a, 'flash'); });
    return revealed || true;
  }

  // 按正文顺序在可见的待处理批注间跳转（j 下一条，k 上一条）。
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
    revealNote(n.id, false);
    toast(`待处理 ${k + 1}/${list.length}：#${n.id}`);
    quietScroll(900);
    focusNote(n.id);
  }

  // ---------------------------------------------------------------- 已读
  function readState(row) {
    const mark = S.reads[pidOf(row)];
    if (!mark) return 'unread';
    const okZh = !row.zh || mark.zh_sha === row.zh.sha || !row.zh.sha;
    const okEn = !row.en || mark.en_sha === row.en.sha || !row.en.sha;
    return okZh && okEn ? 'read' : 'stale';
  }
  const isRead = (row) => readState(row) === 'read';
  // 计入进度/未读的段：当前视图下可阅读的正文段（判定见 readscope.js）。
  const countable = (row) => ReadScope.readable(row, S.view);

  function updateReadState(el) {
    const row = S.doc.rows[+el.dataset.index];
    if (row.type !== 'block' || row.deleted) return;
    const state = readState(row);
    el.classList.toggle('is-read', state === 'read');
    el.classList.toggle('is-unread', state !== 'read' && countable(row));
    // 已读不再单独挂徽标（没有未读蓝点就是读过了）；只有“读后有改动”值得提示。
    const badge = el.querySelector('.read-mark');
    if (badge) {
      badge.hidden = state !== 'stale';
      badge.textContent = state === 'stale' ? '读后有改动' : '已读';
      badge.title = state === 'stale' ? '标记已读之后此段已修改，按未读计' : '';
    }
    const btn = el.querySelector('.act-read');
    if (btn) btn.textContent = state === 'read' ? '取消已读' : '标为已读';
    if (el === S.selRow) syncPbar();
  }

  function updateProgress() {
    if (S.rowEls) S.rowEls.forEach((el) => { if (el.classList.contains('block')) updateReadState(el); });
    const { read, total } = ReadScope.progress(S.doc.rows, S.view, isRead);
    const pct = total ? (100 * read / total) : 0;
    $('#progress-text').textContent = `${read}/${total}`;
    $('#progress').title = `已读 ${read} 段，共 ${total} 段（不含当前视图下读不到的缺失段）`;
    $('#progress-fill').style.width = `${pct.toFixed(1)}%`;
    $('#progress-ring').setAttribute('stroke-dasharray', `${pct.toFixed(1)} 100`);
    $('#progress-ring').style.opacity = read ? '' : '0';  // 0% 时圆头线帽会画出一个点
    $('#unread-group').title = `未读 ${total - read} 段 · 已读 ${read}/${total}`;
  }

  // 跳到下一/上一段未读：从当前位置（上次跳到的段还在视口顶部附近则以它为准，否则以视口顶部第一段为准）出发，
  // 跳过缺失/不可读和被筛选隐藏的段，到头后循环；全部读完时提示。
  function currentRowIndex(dir) {
    const limit = headerOffset();
    if (S.jumpIndex != null) {
      const el = S.rowEls[S.jumpIndex];
      if (el) { const r = el.getBoundingClientRect(); if (r.top < window.innerHeight && r.bottom > limit) return S.jumpIndex; }
    }
    const i = S.rowEls.findIndex((el) => !el.hidden && el.getBoundingClientRect().bottom > limit + 4);
    if (i < 0) return -1;
    return dir > 0 ? i - 1 : i;  // 视口顶部的段本身：向后找时算在内，向前找时不算
  }
  function jumpUnread(dir, fromIndex) {
    if (!S.doc) return;
    const rows = S.doc.rows;
    const from = fromIndex != null ? fromIndex : currentRowIndex(dir);
    const hiddenRow = (row, i) => S.rowEls[i] && S.rowEls[i].hidden;
    const i = ReadScope.nextUnread(rows, S.view, isRead, from, dir, hiddenRow);
    if (i < 0) { toast(progressDone() ? '本视图下的段落已全部读完' : '没有可跳转的未读段落（可能被筛选隐藏）'); return; }
    const el = S.rowEls[i];
    S.jumpIndex = i;
    quietScroll();
    window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - headerOffset() - 12 });
    pulse(el, 'flash');
    const { read, total } = ReadScope.progress(rows, S.view, isRead);
    toast(`未读 ${total - read} 段 · 已读 ${read}/${total}`);
    return el;
  }
  const progressDone = () => { const p = ReadScope.progress(S.doc.rows, S.view, isRead); return p.read >= p.total; };

  async function toggleRead(el) {
    const row = S.doc.rows[+el.dataset.index];
    const read = !isRead(row);
    try {
      const data = await api(`papers/${S.pid}/reads?${docQuery()}`, {
        method: 'PUT',
        body: { para_id: pidOf(row), read, zh_sha: row.zh && row.zh.sha, en_sha: row.en && row.en.sha },
      });
      S.reads = data.reads;
      updateReadState(el);
      updateProgress();
      renderTocCounts();
      if (S.filters.unread) applyFilters();
      if (read && UI.autoNext) {
        const next = jumpUnread(1, +el.dataset.index);
        // 手机：选中跟着跳到下一段，操作条留在拇指下，“读完一段点一下已读”可以连续进行。
        if (S.selRow === el) selectPara(next || null);
      }
    } catch (err) { toast(err.message, true); }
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
  function rowElOfNote(n) {
    return S.rowEls.find((el) => { const r = S.doc.rows[+el.dataset.index]; return r && pidOf(r) === n.para_id; });
  }
  function revealNote(id, message) {
    const n = S.notes.find((x) => x.id === +id);
    if (!n || noteVisible(n)) return false;
    NV.reveal.add(n.id);
    const rowEl = rowElOfNote(n);
    if (rowEl) { renderNotes(rowEl); renderTocCounts(); }
    updateNvChip();
    scheduleRail();
    if (message !== false) toast('已切换显示：这条批注被当前筛选隐藏（第 ' + n.round + ' 轮，' + (STATUS_NAME[n.status] || n.status) + '）');
    return true;
  }

  function replyHtml(note) {
    if (note.reply) return `<div class="note-reply${note.reply.length > 140 ? ' clamp' : ''}"><span class="who">统筹回复</span>${esc(note.reply)}</div>` +
      (note.reply.length > 140 ? '<button class="link reply-more" type="button">展开回复</button>' : '');
    if (note.status !== 'open') return `<div class="note-reply"><span class="who">统筹</span>标记为${STATUS_NAME[note.status]}</div>`;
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
    const r = roundOf(note.round);
    const base = r && r.submitted_at ? (r.snapshot_sha || r.commit_sha || r.sync_tag) : '';
    const diff = `<button class="link act-ndiff" type="button"${base ? '' : ' disabled'} title="${base ? `该段在第 ${note.round} 轮提交时（${esc(String(base).slice(0, 8))}）与现在的差异` : '本轮尚未提交，没有可对比的快照'}">改前 / 改后</button>`;
    return `<div class="note-actions">${extras}<span class="grow"></span>${judge}${diff}</div>`;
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
    if (S.railObserver) box.querySelectorAll(':scope > *').forEach((card) => S.railObserver.observe(card));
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
    renderTocCounts();
    applyFilters();
    updateSubmit();
    updateNvChip();
    if (S.stickyNote != null && !$(`.note[data-id="${S.stickyNote}"]`)) setActive(null, { force: true });
    scheduleRail();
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
    scheduleRail();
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
    if (S.railObserver) S.railObserver.observe(form);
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
    scheduleRail();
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
          if (!err.network) throw err;
          // 网络失败：暂存到浏览器，恢复后用原请求 ID 补发
          addDraft({ pid: S.pid, rid: form.dataset.rid, body, text: firstLine(text), at: Date.now() });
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

  // ---- 离线草稿：网络失败时把新批注暂存在 localStorage（读写都 try/catch），恢复后用原请求 ID 补发。
  let memDrafts = [];
  function drafts() {
    const stored = prefs.get('drafts', null);
    return Array.isArray(stored) ? stored : memDrafts;
  }
  function saveDrafts(list) { memDrafts = list; prefs.set('drafts', list); updateDraftChip(); }
  function addDraft(d) { saveDrafts([...drafts().filter((x) => x.rid !== d.rid), d]); }
  function updateDraftChip() {
    const chip = $('#draft-chip');
    if (!chip) return;
    const n = drafts().filter((d) => d.pid === S.pid).length;
    chip.hidden = n === 0;
    chip.textContent = `待发送 ${n} 条`;
    chip.title = '网络失败时暂存在本浏览器的批注；恢复后自动补发（沿用原请求 ID，不会重复），点击立即重试';
  }
  let flushing = false;
  async function flushDrafts() {
    if (flushing || !S.pid) return;
    const mine = drafts().filter((d) => d.pid === S.pid);
    if (!mine.length) return;
    flushing = true;
    let sent = 0;
    try {
      for (const d of mine) {
        try {
          await api(`papers/${d.pid}/annotations`, { method: 'POST', timeoutMs: 15000, body: d.body });
          saveDrafts(drafts().filter((x) => x.rid !== d.rid));
          sent += 1;
        } catch (err) {
          if (err.network) break;  // 还没恢复：下次再试
          saveDrafts(drafts().filter((x) => x.rid !== d.rid));  // 服务端拒绝（如本轮已提交的段落被删）：丢弃并提示
          toast(`暂存批注被服务端拒绝：${err.message}`, true);
        }
      }
    } finally { flushing = false; }
    if (sent) {
      await loadNotes();
      rerenderAllNotes();
      toast(`已补发 ${sent} 条暂存批注`);
    }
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
    scheduleRail();
    form.querySelector('.cancel').addEventListener('click', () => { form.remove(); scheduleRail(); });
    form.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); form.remove(); scheduleRail(); return; }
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
  async function toggleNoteDiff(noteEl, note) {
    let box = noteEl.querySelector('.note-diff');
    if (box) { box.hidden = !box.hidden; scheduleRail(); return; }
    box = document.createElement('div');
    box.className = 'note-diff';
    box.textContent = '载入中…（首次需要按当时的提交解析稿件，约数秒）';
    noteEl.appendChild(box);
    scheduleRail();
    const r = roundOf(note.round);
    const base = r && (r.snapshot_sha || r.commit_sha || r.sync_tag);
    try {
      const d = await api(`papers/${S.pid}/para-diff?para=${encodeURIComponent(note.para_id)}&base=${encodeURIComponent(base)}&${docQuery()}`);
      const parts = ['zh', 'en'].filter((l) => d.diff && d.diff[l]).map((l) =>
        `<div class="nd-lang">${LANG_NAME[l]}</div><div class="diff">${d.diff[l]}</div>`);
      box.innerHTML = `<div class="nd-head">第 ${note.round} 轮提交时（${esc(String(base).slice(0, 8))}）→ 现在：<del class="d">删去</del> <ins class="d">新增</ins></div>` +
        (parts.join('') || '<div class="muted">该段自那一轮提交以来没有改动。</div>');
    } catch (err) {
      box.innerHTML = `<span class="warn">${esc(err.message)}</span>`;
    }
    scheduleRail();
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

  // ---------------------------------------------------------------- 对比
  function ensureDiff(el) {
    if (el.querySelector('.cell .diff')) return;
    const row = S.doc.rows[+el.dataset.index];
    for (const cell of el.querySelectorAll('.cells > .cell')) {
      const lang = cell.dataset.lang;
      if (!row[lang]) continue;
      const d = row.diff && row.diff[lang];
      const div = document.createElement('div');
      div.className = 'diff';
      div.innerHTML = d
        ? `<div class="diff-legend">相对 ${esc(S.doc.header.base.ref)}：<del class="d">删去</del> <ins class="d">新增</ins></div>${d}`
        : `<div class="diff-legend">相对 ${esc(S.doc.header.base.ref)} 无改动</div>${row[lang].html}`;
      cell.appendChild(div);
    }
    renderMath(el);
  }

  function setDiff(el, on) {
    if (on) ensureDiff(el);
    el.classList.toggle('view-diff', on);
    const btn = el.querySelector('.act-diff');
    if (btn) btn.setAttribute('aria-pressed', String(on));
    scheduleRail();
  }

  // ---------------------------------------------------------------- 目录与筛选
  // 目录只用当前视图的语言：中文视图与双栏用中文标题（缺中文时才用英文），英文视图用英文标题。
  function tocTitle(entry) {
    if (S.view === 'en') return entry.en || entry.zh;
    return entry.zh || entry.en;
  }
  // 目录条目对应的标题行：中英标题错位（两侧各成一行）合并后，各视图跳到自己语言的那一行。
  const entryIndex = (e) => (e.index < 0 ? -1 : S.view === 'en' ? e.enIndex : S.view === 'zh' ? e.zhIndex : Math.min(e.zhIndex, e.enIndex));
  // 目录节号：节“I.”，小节只显示字母“A.”（缩进已经表明从属关系）。
  function tocNum(e) {
    const n = String(e.number || '');
    if (!n) return '';
    const tail = e.level === 'subsection' || e.level === 'subsubsection' ? n.split('-').pop() : n;
    return /^[A-Z]$/.test(tail) ? `${tail}.` : fmtNum(tail);
  }

  // 中文稿重组后常见：同一节在中英两侧的首段编号不同，解析出两条相邻、同级、同节号、一条只有中文一条只有英文的标题。
  // 目录里把它们并成一条（例如“相关工作 / Related Work”），不再中英各占一行。
  function tocEntries() {
    const rows = S.doc.rows;
    const raw = [];
    const firstHeading = rows.findIndex((r) => r.type === 'heading');
    if (firstHeading !== 0 && rows.length) raw.push({ index: -1, level: 'front', number: '', zh: '标题与摘要', en: 'Front matter' });
    raw.push(...S.doc.toc);
    const out = [];
    for (const e of raw) {
      const prev = out[out.length - 1];
      const pair = prev && !prev.merged && prev.index >= 0 && e.index >= 0 && prev.level === e.level &&
        (prev.number || '') === (e.number || '') &&
        ((prev.zh && !prev.en && e.en && !e.zh) || (prev.en && !prev.zh && e.zh && !e.en));
      if (pair) {
        if (e.zh) { prev.zh = e.zh; prev.zhIndex = e.index; } else { prev.en = e.en; prev.enIndex = e.index; }
        prev.merged = true;
        continue;
      }
      out.push({ ...e, zhIndex: e.index, enIndex: e.index });
    }
    return out;
  }

  const SIDEBAR_SVG = '<svg class="ico-side" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="2.75" y="3.75" width="14.5" height="12.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M7.75 3.75v12.5" stroke="currentColor" stroke-width="1.5"/></svg>' +
    '<svg class="ico-close" viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';

  function renderToc() {
    const rows = S.doc.rows;
    const entries = tocEntries();
    S.tocEntries = entries;
    const items = entries.map((e, k) => {
      const idx = entryIndex(e);
      const target = idx < 0 ? rowDomId(rows[0], 0) : rowDomId(rows[idx], idx);
      return `<a href="#${esc(target)}" class="lvl-${e.level}" data-index="${idx}" data-k="${k}"><span class="tnum">${esc(tocNum(e))}</span>` +
        `<span class="ttl">${esc(tocTitle(e))}</span><span class="tun"></span><span class="cnts"></span></a>`;
    }).join('');
    $('#toc').innerHTML = `<div class="toc-head sheet-grab"><span>目录</span><button id="toc-collapse" class="ib" type="button" title="收起目录（t）" aria-label="收起目录（t）" data-sheet-close>${SIDEBAR_SVG}</button></div><div class="toc">${items}</div>` +
      '<div class="toc-legend">右侧<span class="cnt cnt-unread">蓝色数字</span>是本节未读段数；“改 n”“注 n”是本轮修改的段数和批注条数。' +
      '<button class="link legend-toggle" type="button" title="收起这段说明">收起</button></div>' +
      '<button class="link legend-show" type="button">显示说明</button>';
    renderTocCounts();
    spy();
  }

  function tocScope(entry) {
    if (entry.index < 0) {
      const end = S.doc.rows.findIndex((r) => r.type === 'heading');
      return [0, end < 0 ? S.doc.rows.length : end];
    }
    const first = Math.min(entry.zhIndex, entry.enIndex);
    const last = Math.max(entry.zhIndex, entry.enIndex);
    const scope = S.scopes[last] || [last + 1, last + 1];
    return [first + 1, scope[1]];
  }

  function renderTocCounts() {
    if (!S.tocEntries) return;
    $$('#toc a[data-k]').forEach((a) => {
      const entry = S.tocEntries[+a.dataset.k];
      if (!entry) return;
      const [start, end] = tocScope(entry);
      let changed = 0; let notes = 0; let read = 0; let total = 0;
      const own = entry.index >= 0 ? [entry.zhIndex, entry.enIndex] : [];
      for (const i of new Set([...own, ...range(start, end)])) {
        const row = S.doc.rows[i];
        if (!row) continue;
        if (isChanged(row) && row.type === 'block') changed += 1;
        notes += (S.notesBy.get(pidOf(row)) || []).filter(noteVisible).length;
        if (countable(row)) { total += 1; if (isRead(row)) read += 1; }
      }
      // 右侧只放“本节未读”一个数字（蓝色）；改动与批注数在标题下一行，用次要色，不再三色并列。
      const left = total - read;
      const un = a.querySelector('.tun');
      un.className = 'tun' + (left > 0 ? ' cnt cnt-unread' : '');
      un.textContent = left > 0 ? String(left) : '';
      un.title = left > 0 ? `本节还有 ${left} 段未读` : '';
      a.querySelector('.cnts').innerHTML = (changed ? `<span class="cnt cnt-chg" title="本轮修改 ${changed} 段">改 ${changed}</span>` : '') +
        (notes ? `<span class="cnt cnt-note" title="批注 ${notes} 条">注 ${notes}</span>` : '');
      const other = S.view === 'en' ? entry.zh : entry.en;
      a.title = `${tocTitle(entry)}${other && other !== tocTitle(entry) ? ` / ${other}` : ''}：${total} 段，已读 ${read}，未读 ${left}`;
    });
  }
  const range = (a, b) => Array.from({ length: Math.max(0, b - a) }, (_, k) => a + k);

  function rowMatches(row) {
    const f = S.filters;
    let notes = S.notesBy.get(pidOf(row)) || [];
    if (f.status) notes = notes.filter((n) => n.status === f.status);
    if (f.changed) {
      if (f.changedSide === 'zh' || f.changedSide === 'en') { if (!(row.changed && row.changed[f.changedSide])) return false; }
      else if (!isChanged(row)) return false;
    }
    if ((f.notes || f.status) && notes.length === 0) return false;
    if (f.unread && (!countable(row) || isRead(row))) return false;
    if (f.evidence && !(EV && EV.rowHas(row, f.evidence))) return false;
    return true;
  }

  function applyFilters() {
    const f = S.filters;
    const active = f.changed || f.notes || f.unread || !!f.status || !!f.evidence;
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
    scheduleRail();
    $$('#toc a[data-k]').forEach((a) => {
      const entry = S.tocEntries[+a.dataset.k];
      if (!entry) return;
      const [start, end] = tocScope(entry);
      let any = false;
      for (let j = start; j < end && !any; j += 1) if (visible[j]) any = true;
      const heads = entry.index >= 0 ? [entry.zhIndex, entry.enIndex] : [];
      a.classList.toggle('filtered-out', active && !any && !heads.some((h) => visible[h]));
    });
    S.rowEls.forEach((el) => {
      const row = S.doc.rows[+el.dataset.index];
      if (row.type === 'block' && !row.deleted && isChanged(row)) {
        if (f.diff) setDiff(el, true);
        else if (el.dataset.manualDiff !== '1') setDiff(el, false);
      }
    });
  }

  // 顶栏的筛选小标签：有筛选时才出现，点 × 去掉对应条件。
  const FILTER_LABEL = { changed: '只看本轮改过的段落', notes: '有批注', unread: '未读' };
  function renderFilterChips(summary) {
    const f = S.filters;
    const chips = [];
    for (const key of ['changed', 'notes', 'unread']) if (f[key]) chips.push([key, FILTER_LABEL[key] + (key === 'changed' && f.changedSide ? `（仅${f.changedSide === 'zh' ? '中文' : '英文'}）` : '')]);
    if (f.status) chips.push(['status', `状态 ${STATUS_NAME[f.status] || f.status}`]);
    if (f.evidence && EV) chips.push(['evidence', `证据 ${(EV.FILTERS.find(([v]) => v === f.evidence) || [0, f.evidence])[1]}`]);
    const box = $('#filter-chips');
    box.innerHTML = chips.map(([key, label]) => `<span class="chip-f" data-filter="${key}" title="${esc(summary)}">${esc(label)}` +
      `<button type="button" aria-label="取消筛选：${esc(label)}">×</button></span>`).join('');
  }
  function clearFilter(key) {
    if (key === 'status' || key === 'evidence') {
      S.filters[key] = '';
      $('#f-' + key).value = '';
    } else {
      S.filters[key] = false;
      $('#f-' + key).checked = false;
    }
    applyFilters();
  }

  // 目录高亮当前节。
  let spyQueued = false;
  function spy() {
    if (spyQueued) return;
    spyQueued = true;
    requestAnimationFrame(() => {
      spyQueued = false;
      if (!S.tocEntries) return;
      const limit = headerOffset() + 40;
      let current = 0;
      S.tocEntries.forEach((e, k) => {
        const i = entryIndex(e);
        const el = i < 0 ? S.rowEls[0] : S.rowEls[i];
        // 当前视图下收起不显示的行（offsetParent 为空）不参与判断。
        if (el && !el.hidden && el.offsetParent !== null && el.getBoundingClientRect().top <= limit) current = k;
      });
      $$('#toc a[data-k]').forEach((a) => a.classList.toggle('active', +a.dataset.k === current));
    });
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
    frag.querySelectorAll('.katex-mathml, .anchor, .diff-legend').forEach((m) => m.remove());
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

  // ---------------------------------------------------------------- 手机：底部工具栏、段落操作条、底部抽屉、键盘、手势
  // 同一个控件在桌面放在顶栏，在手机放进底部工具栏（拇指够得着）。元素本身不复制，按断点搬家，
  // 原位置用 <span class="slot" data-slot="id"> 占位，回到桌面时按原顺序放回。
  const DOCK = ['toc-handle', 'view-toggle', 'unread-group', 'settings-btn'];
  function placeChrome() {
    const dock = $('#dock');
    const mobile = isMobile();
    for (const id of DOCK) {
      const el = document.getElementById(id);
      const slot = document.querySelector(`.slot[data-slot="${id}"]`);
      if (!el || !slot) continue;
      if (mobile && el.parentElement !== dock) dock.appendChild(el);
      else if (!mobile && el.parentElement === dock) slot.after(el);
    }
  }

  // 段落选中（手机）：轻点段落后浮出操作条，按钮作用于选中的这一段。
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
    const block = row && row.type === 'block' && !row.deleted;
    const readBtn = $('#pbar-read');
    readBtn.hidden = !block || !countable(row);
    const done = block && isRead(row);
    readBtn.classList.toggle('on', !!done);
    readBtn.querySelector('.pbar-label').textContent = done ? '取消已读' : '已读';
    readBtn.setAttribute('aria-label', done ? '取消已读' : '标为已读');
    const diff = $('#pbar-diff');
    diff.hidden = !block || !isChanged(row);
    diff.setAttribute('aria-pressed', String(el.classList.contains('view-diff')));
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
      if (target && target.closest('.table-wrap, .math, .math-wrap, pre, .note-editor, textarea, .media img, .katex-display')) return;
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
    $('#pbar-read').addEventListener('click', act((el) => toggleRead(el)));
    $('#pbar-diff').addEventListener('click', act((el) => {
      const on = !el.classList.contains('view-diff');
      el.dataset.manualDiff = on ? '1' : '';
      setDiff(el, on);
      syncPbar();
    }));
    $('#pbar-peek').addEventListener('click', act((el) => {
      el.classList.toggle('peek');
      if (el.classList.contains('peek')) renderMath(el);
      syncPbar();
    }));
    attachSheetDrag($('#settings-panel'), '.set-head');
    attachSheetDrag($('#toc'), '.toc-head');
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
      else if (d.floats) setFloats(d.floats);
      else if (d.size) setSize(d.size);
      else if (d.width) setWidth(d.width);
      else if (d.layout) { if ((d.layout === 'side') !== sidePref()) toggleNotesLayout(); }
      else if (d.fold) { if ((d.fold === 'fold') !== UI.notes) toggleNotes(); }
      else if (d.toc) {
        const hide = d.toc === 'hide';
        if (isTabletWide() && S.view !== 'dual') {
          if (hide !== UI.toc) toggleToc();
        } else if (isMobile()) {
          document.body.classList.toggle('toc-open', !hide);
          if (!hide) closeSettings();
        } else if (hide !== UI.toc) {
          toggleToc();
        }
      }
    });
    $('#s-ids').addEventListener('change', (ev) => { document.body.classList.toggle('hide-ids', !ev.target.checked); prefs.set('ids', ev.target.checked); });
    $('#s-synced').addEventListener('change', (ev) => { document.body.classList.toggle('show-synced', ev.target.checked); prefs.set('synced', ev.target.checked); });
    $('#s-autonext').addEventListener('change', (ev) => setUi('autoNext', ev.target.checked, 'autoNextUnread'));
    $('#unread-prev').addEventListener('click', () => jumpUnread(-1));
    $('#unread-next').addEventListener('click', () => jumpUnread(1));
    $('#s-legend').addEventListener('change', (ev) => setUi('legend', ev.target.checked, 'legendShown'));
    $$('.opt-autohide').forEach((box) => box.addEventListener('change', () => setUi('autohide', box.checked, 'autohide')));
    const filterInputs = { 'f-changed': 'changed', 'f-notes': 'notes', 'f-unread': 'unread', 'f-diff': 'diff' };
    for (const [id, key] of Object.entries(filterInputs)) {
      $('#' + id).addEventListener('change', (ev) => { S.filters[key] = ev.target.checked; if (S.doc) applyFilters(); });
    }
    $('#nv-round').addEventListener('change', (ev) => setNv(ev.target.value, NV.status));
    $('#nv-status').addEventListener('change', (ev) => setNv(NV.round, ev.target.value));
    $('#nv-reset').addEventListener('click', () => setNv('focus', ''));
    $('#draft-chip').addEventListener('click', () => flushDrafts());
    window.addEventListener('online', () => flushDrafts());
    setInterval(() => flushDrafts(), 15000);
    $('#nv-chip').addEventListener('click', (ev) => { ev.stopPropagation(); openSettings('notes'); });
    $('#f-changed-side').addEventListener('change', (ev) => { S.filters.changedSide = ev.target.value; if (S.doc) applyFilters(); });
    $('#f-status').addEventListener('change', (ev) => { S.filters.status = ev.target.value; if (S.doc) applyFilters(); });
    if ($('#f-evidence') && EV) {
      $('#f-evidence').innerHTML = EV.FILTERS.map(([v, name]) => `<option value="${v}">${name}</option>`).join('');
      $('#f-evidence').addEventListener('change', (ev) => { S.filters.evidence = ev.target.value; if (S.doc) applyFilters(); });
      $('#ev-overview-btn').addEventListener('click', () => { closeSettings(); EV.overview(); });
    }
    $('#f-clear').addEventListener('click', () => {
      S.filters = { changed: false, changedSide: '', notes: false, unread: false, status: '', diff: S.filters.diff, evidence: '' };
      if ($('#f-evidence')) $('#f-evidence').value = '';
      $('#f-changed-side').value = '';
      ['f-changed', 'f-notes', 'f-unread'].forEach((id) => { $('#' + id).checked = false; });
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
    $('#base-select').addEventListener('change', (ev) => {
      let value = ev.target.value;
      if (value === '__custom') {
        value = (window.prompt('对比基准：输入 Git tag、分支或提交号', S.doc.header.base.ref) || '').trim();
        if (!value) { fillBaseSelect(); return; }
      }
      S.base = value;
      updateUrl();
      loadDoc({ keep: true });
    });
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
    $('#rail-toggle').addEventListener('click', toggleNotesLayout);
    $('#short-name').addEventListener('click', () => { if (!$('#work-picker').classList.contains('multi')) window.scrollTo({ top: 0, behavior: 'smooth' }); });
    $('#toc-handle').addEventListener('click', toggleToc);
    $('#toc').addEventListener('click', (ev) => {
      if (!(ev.target instanceof Element) || !ev.target.closest('#toc-collapse')) return;
      if (isMobile() && !document.body.classList.contains('toc-pinned')) setTocSheet(false); else toggleToc();
    });
    $('#bar-handle').addEventListener('click', toggleBar);
    $('#act-bar').addEventListener('click', toggleBar);
    $('#pending-prev').addEventListener('click', () => jumpPending(-1));
    $('#pending-next').addEventListener('click', () => jumpPending(1));
    $('#act-unread-prev').addEventListener('click', () => jumpUnread(-1));
    $('#act-unread-next').addEventListener('click', () => jumpUnread(1));
    $('#act-pend-prev').addEventListener('click', () => jumpPending(-1));
    $('#act-pend-next').addEventListener('click', () => jumpPending(1));
    // 证据跳转（快捷键 e / E）：触屏上没有键盘，放在设置的“跳转”行里
    if (EV) {
      $('#act-ev-prev').addEventListener('click', () => { closeSettings(); EV.jump(-1); });
      $('#act-ev-next').addEventListener('click', () => { closeSettings(); EV.jump(1); });
    } else { $('#act-ev-prev').hidden = true; $('#act-ev-next').hidden = true; }
    $('#open-keys').addEventListener('click', () => openSettings('keys'));
    $('#s-hlunread').addEventListener('change', (ev) => setUi('hlUnread', ev.target.checked, 'hlUnread'));
    $('#toc-scrim').addEventListener('click', () => setTocSheet(false));
    $('#s-swipe').addEventListener('change', (ev) => { UI.swipe = ev.target.checked; prefs.set('swipe', UI.swipe); });
    let resizeTimer = null;
    window.addEventListener('resize', () => { restoreAnchor(); clearTimeout(resizeTimer); resizeTimer = setTimeout(applyLayout, 120); });
    document.addEventListener('keydown', onShortcut);
    document.addEventListener('mousemove', (ev) => {
      if (ev.clientY > 6) return;
      if (UI.autohide && UI.away) setAway(false);
      if (UI.barHidden) setPeek(true);
    }, { passive: true });
    $('#top').addEventListener('mouseleave', () => { if (UI.barHidden && !UI.settings) setPeek(false); });
    $('#toc').addEventListener('click', (ev) => {
      if (!(ev.target instanceof Element)) return;
      if (ev.target.closest('.legend-toggle, .legend-show')) { setUi('legend', !UI.legend, 'legendShown'); return; }
      const a = ev.target.closest('a[href^="#"]');
      if (!a) return;
      ev.preventDefault();
      if (isMobile()) setTocSheet(false);
      history.replaceState(null, '', a.getAttribute('href'));
      quietScroll();
      scrollToHash(a.getAttribute('href'));
    });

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
        scheduleRail();
        return;
      }
      if (target.closest('.act-read') && rowEl) { toggleRead(rowEl); return; }
      if (target.closest('.note-count') && rowEl) { rowEl.classList.toggle('notes-open'); scheduleRail(); return; }
      if (target.closest('.act-diff') && rowEl) {
        const on = !rowEl.classList.contains('view-diff');
        rowEl.dataset.manualDiff = on ? '1' : '';
        setDiff(rowEl, on);
        return;
      }
      if (target.closest('.hist-count') && rowEl) {
        const pid = rowEl.dataset.pid;
        if (NV.hist.has(pid)) NV.hist.delete(pid); else NV.hist.add(pid);
        renderNotes(rowEl);
        scheduleRail();
        return;
      }
      if (target.closest('.reply-more')) {
        const btn = target.closest('.reply-more');
        const box = btn.previousElementSibling;
        if (box) { const open = box.classList.toggle('clamp'); btn.textContent = open ? '展开回复' : '收起回复'; scheduleRail(); }
        return;
      }
      const noteEl = target.closest('.note');
      if (noteEl && rowEl) {
        const note = S.notes.find((n) => n.id === +noteEl.dataset.id);
        const child = target.closest('.act-del-child');
        if (child) { const cid = +child.closest('.note-child').dataset.cid; deleteNote(rowEl, cid); return; }
        if (target.closest('.act-accept') && note) { acceptThread(note.id); return; }
        if (target.closest('.act-redo') && note) { openFollowup(noteEl, note); return; }
        if (target.closest('.act-ndiff') && note) { toggleNoteDiff(noteEl, note); return; }
        if (target.closest('.act-edit') && note) { openEditor(rowEl, { note }); return; }
        if (target.closest('.act-delete') && note) { deleteNote(rowEl, note.id); return; }
        const sel = window.getSelection();
        if (note && !target.closest('button, a') && (!sel || sel.isCollapsed)) { focusNote(note.id); return; }
      }
      // 点引文：这条批注粘住；同一处有多条重叠引文时，再点依次切换到外层。
      const ids = rowEl ? notesAt(target) : [];
      if (ids.length) {
        const at = ids.indexOf(RAIL.sticky);
        const id = at >= 0 ? ids[(at + 1) % ids.length] : ids[0];
        if (focusFromMark(id, rowEl)) return;
      }
      if (!target.closest('.notes')) setRailSticky(null);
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
      if (isMobile() && rowEl && !target.closest('a, button, [role="button"], input, textarea, select, .notes, .fold-bar, mark.qmark, .ev-mark, .ev-badge')) {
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
      if (quoteIds.length) setRailHover(quoteIds[0]);
    });
    doc.addEventListener('mouseleave', () => setRailHover(null));
    doc.addEventListener('focusin', (ev) => {
      const t = elOf(ev.target);
      if (t && t.closest('#doc > .row > .notes > .note-editor')) setRailSticky('editor');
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
    window.addEventListener('scroll', () => { spy(); hideTip(); autohideOnScroll(); scheduleRail(); keepSelection(); scheduleAnchor(); }, { passive: true });
    window.matchMedia(TOUCH_Q).addEventListener('change', () => { closeSettings(); setTocSheet(false); selectPara(null); placeChrome(); applyUi(); });
    // 平板转屏：横 / 竖版式切换（目录常驻或抽屉、双栏并排或堆叠），英文版心重新校准；阅读位置由 restoreAnchor 放回。
    window.matchMedia(WIDE_Q).addEventListener('change', () => { setTocSheet(false); calibrateMeasure(); applyUi(); restoreAnchor(); });
    window.matchMedia(TABLET_Q).addEventListener('change', () => { calibrateMeasure(); applyLayout(); });
    window.addEventListener('hashchange', () => scrollToHash(location.hash));
  }

  // 给后合入的组件（如证据抽屉）用的界面工具：手机底部抽屉的下滑关闭。
  window.PRUI = Object.freeze({ attachSheetDrag, isMobile });

  document.addEventListener('DOMContentLoaded', init);
})();
