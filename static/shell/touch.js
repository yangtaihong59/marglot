// 触屏（手机、平板；设计见 static/DESIGN.md 第 7 节）：
//   - 底部栏 #mbar：窗口与工作区面板、目录、阅读进度与未读上下（顶栏的 #unread-group 搬过来）、启动器；
//   - 窗口与工作区面板 #m-sheet：轻点切换窗口，左滑或 × 关窗；工作区 1–9；
//   - 段落操作条 #pbar：轻点段落浮出，按钮是该段段头操作（批注、标为已读、对比、源码）的代理，另加“看英文 / 中文”与“PDF 定位”；
//   - 底部面板（手机上 .win.sheet、#m-sheet、批注编辑框）按住顶部或内容在顶端时下拉关闭；
//   - 键盘跟随（--kb、--vvh）、正文左右滑切换中 / 双 / 英、手机上向下读时收起顶栏与底栏。
'use strict';
(function () {
  const T = window.Tiling;
  const env = T.env;
  const C = window.WmCore;
  const $ = (sel, root = document) => root.querySelector(sel);
  const body = document.body;
  const isTouch = () => T.mode !== 'desk';
  const isPhone = () => T.mode === 'phone';
  const ICON = {
    note: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><path d="M4 4.5h12a1.25 1.25 0 0 1 1.25 1.25v7.5A1.25 1.25 0 0 1 16 14.5H9.5L6 17.25V14.5H4a1.25 1.25 0 0 1-1.25-1.25v-7.5A1.25 1.25 0 0 1 4 4.5Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M10 7.25v4.5M7.75 9.5h4.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    read: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><circle cx="10" cy="10" r="7.25" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M6.75 10.25l2.25 2.25 4.25-4.75" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    diff: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><path d="M7 3.75v5.5M4.25 6.5h5.5M4.25 14.5h5.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M12.5 4.5 16 16" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    peek: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><path d="M3.5 5.25h7M7 3.5v1.75M9 5.25c-.5 3.25-2.5 5.75-5.25 7M5.5 8.25c1 1.75 2.5 3 4.25 3.75" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="m10.5 16.5 3-7.25 3 7.25M11.5 14.25h4" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    pdf: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><path d="M5.5 2.75h6l3.5 3.5v11h-9.5Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><circle cx="10" cy="11.5" r="2.25" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M10 7.5v1.75M10 13.75v1.75" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
    source: '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><path d="M7.5 5.5 3.75 10l3.75 4.5M12.5 5.5l3.75 4.5-3.75 4.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    close: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
  };

  // 程序触发的滚动（切视图、跳未读、目录跳转）之后一小段时间内不收起顶栏，否则刚点的按钮会滑走。
  let quietUntil = 0;
  const quiet = (ms = 700) => { quietUntil = Date.now() + ms; };
  const winOf = (el) => el.closest('.win');
  const instOf = (el) => env.instance(winOf(el).dataset.id);

  // ---------------------------------------------------------------- 底部栏
  const unread = $('#unread-group');
  const unreadHome = { parent: unread.parentElement, next: unread.nextElementSibling };
  // 阅读进度与未读上下：触屏在底部栏（拇指区），桌面放回顶栏原处。
  function placeChrome() {
    if (T.mode === 'tablet') $('#mbar').append(unread);
    else if (isTouch()) $('#mbar').insertBefore(unread, $('#mbar .mb-slot'));
    else unreadHome.parent.insertBefore(unread, unreadHome.next);
    $('#m-toc').hidden = !T.apps().some((a) => a.name === 'toc');
    setAway(false);
    if (listOpen()) closeList();
    select(null);
  }
  function syncBar() {
    $('#mbar .mb-ws').textContent = String(T.state.active);
    $('#sheet-scrim').hidden = !(listOpen() || T.sheet);
  }
  function bindBar() {
    $('#m-wins').addEventListener('click', () => (listOpen() ? closeList() : openList()));
    $('#m-toc').addEventListener('click', () => { quiet(); env.showApp('toc', {}, undefined, (env.focusedDoc() || {}).id); });
    $('#m-launch').addEventListener('click', () => T.run('launcher'));
    $('#mbar').addEventListener('click', () => quiet(), true);
    $('#sheet-scrim').addEventListener('click', () => (listOpen() ? closeList() : T.run('sheet-close')));
    // 面板里的目录：点了条目（阅读窗口已跳过去）就收起。
    document.addEventListener('click', (ev) => {
      if (isPhone() && ev.target instanceof Element && ev.target.closest('.win.sheet .toc-app a[data-k]')) setTimeout(() => T.run('sheet-close'), 0);
    });
  }

  // ---------------------------------------------------------------- 窗口与工作区面板
  const list = $('#m-sheet');
  const listOpen = () => !list.hidden;
  function openList() { renderList(); list.hidden = false; body.classList.add('m-sheet-open'); syncBar(); }
  function closeList() { list.hidden = true; body.classList.remove('m-sheet-open'); syncBar(); }

  // 窗口的名字：应用名加当前对象；副标题为打开的目标。
  function windowLabel(id) {
    const el = $(`.win[data-id="${id}"]`);
    if (!el) return { title: id, sub: '' };
    return { title: T.windowTitle(el), sub: $('.win-sub', el).textContent };
  }

  function renderList() {
    const s = T.state;
    const ws = s.workspaces[s.active] || C.emptyWorkspace();
    const here = T.workspaces().find((w) => w.current);
    const wins = C.allIds(ws).map((id) => {
      const { title, sub } = windowLabel(id);
      const cur = id === ws.focus ? ' current' : '';
      return `<li class="m-win${cur}" data-id="${id}"><button type="button" class="m-win-open"><span class="m-win-title">${env.esc(title)}</span>` +
        `<span class="m-win-sub">${env.esc(sub)}</span></button><button type="button" class="ib m-win-close" aria-label="关闭窗口">${ICON.close}</button></li>`;
    }).join('');
    const spaces = T.workspaces().map((w) => `<button type="button" class="m-ws${w.current ? ' current' : ''}" data-ws="${w.n}" aria-pressed="${w.current}">` +
      `<b>${w.n}</b><span class="m-ws-paper">${env.esc(w.short || '空')}</span>${w.count ? `<span class="m-ws-count">${w.count} 个窗口</span>` : ''}` +
      `${w.count || w.pid ? `<span class="m-ws-close" role="button" data-close-ws="${w.n}" aria-label="关闭工作区 ${w.n}" title="关闭工作区 ${w.n}">×</span>` : ''}</button>`).join('');
    list.innerHTML = `<div class="m-sheet-head sheet-grab"><strong>窗口</strong><span class="muted">工作区 ${s.active}` +
      `${here.name ? ' · ' + env.esc(here.name) : ''}</span><button type="button" class="ib" data-sheet-close aria-label="关闭">${ICON.close}</button></div>` +
      `<ul class="m-wins">${wins || '<li class="muted m-empty">这个工作区还没有窗口</li>'}</ul>` +
      `<h4>工作区</h4><div class="m-ws-grid">${spaces}</div>`;
  }

  function bindList() {
    list.addEventListener('click', (ev) => {
      const t = ev.target;
      if (t.closest('[data-sheet-close]')) { closeList(); return; }
      const li = t.closest('.m-win[data-id]');
      if (li && t.closest('.m-win-close')) { T.run('close', null, li.dataset.id); return; }
      if (li) { closeList(); T.run('select', li.dataset.id); return; }
      const x = t.closest('[data-close-ws]');
      if (x) { T.closeWorkspace(+x.dataset.closeWs); return; }
      const w = t.closest('[data-ws]');
      if (w) { closeList(); T.run('workspace', +w.dataset.ws); }
    });
    bindSwipeClose();
  }

  // 窗口条目左滑关闭：跟手平移，超过 96 px 松手即关。
  function bindSwipeClose() {
    let s = null;
    list.addEventListener('touchstart', (ev) => {
      const li = ev.target.closest('.m-win[data-id]');
      s = li && ev.touches.length === 1 ? { li, x: ev.touches[0].clientX, y: ev.touches[0].clientY, dx: 0 } : null;
    }, { passive: true });
    list.addEventListener('touchmove', (ev) => {
      if (!s) return;
      const t = ev.touches[0];
      s.dx = Math.min(0, t.clientX - s.x);
      if (Math.abs(t.clientY - s.y) > Math.abs(s.dx)) { s.li.style.transform = ''; s = null; return; }
      s.li.style.transform = `translateX(${s.dx}px)`;
    }, { passive: true });
    list.addEventListener('touchend', () => {
      if (!s) return;
      if (s.dx < -96) T.run('close', null, s.li.dataset.id);
      s.li.style.transform = '';
      s = null;
    });
  }

  // ---------------------------------------------------------------- 段落操作条
  // 轻点不触发选段的地方：链接、按钮、批注区、折叠条、引文高亮、文献编号、公式、表格、图（各有自己的轻点操作）。
  const TAP_IGNORE = 'a, button, [role="button"], input, textarea, select, label, .notes, .fold-bar, mark, .cite, .table-wrap, img, .fig-pdf, .ev-mark, #win-menu';
  const bar = $('#pbar');
  let sel = null;   // 选中的段落元素

  function onTap(ev) {
    if (!isTouch()) return;
    const t = ev.target instanceof Element ? ev.target : null;
    const row = t && t.closest('.doc-root > .row');
    if (!row) { select(null); return; }
    // 平板上段号不跳转（doc.js 只复制编号），轻点它与轻点段落头一样选中这一段
    const pidTap = T.mode === 'tablet' && t.closest('.row-head a.pid');
    if ((!pidTap && t.closest(TAP_IGNORE)) || !window.getSelection().isCollapsed) return;
    // 源码开着：轻点预览是定位到源码，操作条会挡住编辑器；点段头仍可选段
    if (row.classList.contains('has-bedit') && t.closest('.cells, .heading-cells')) { select(null); return; }
    if (t.closest('.cells, .heading-cells, .row-head, .media')) select(sel === row ? null : row);
  }

  function select(row) {
    if (sel) {
      sel.classList.remove('p-selected');
      sel.parentElement?.style.removeProperty('--pbar-space');
    }
    sel = row;
    body.classList.toggle('p-active', !!row);
    bar.hidden = !row;
    if (!row) return;
    row.classList.add('p-selected');
    setAway(false);
    fillBar();
    if (T.mode === 'tablet') requestAnimationFrame(() => avoidBar(row));
  }

  function avoidBar(row) {
    if (row !== sel || !row.isConnected || !bar.offsetHeight) return;
    const r = row.getBoundingClientRect();
    const top = bar.offsetTop; // 忽略入场动画的 transform
    const left = (innerWidth - bar.offsetWidth) / 2;
    if (r.right <= left || r.left >= left + bar.offsetWidth || r.top >= top + bar.offsetHeight || r.bottom <= top) return;
    const { scroller, root } = instOf(row).win;
    const dy = Math.ceil(r.bottom - top);
    const missing = dy - (scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight);
    if (missing > 0) root.style.setProperty('--pbar-space', Math.ceil(missing) + 'px');
    scroller.scrollTop += dy;
  }

  // 操作条的按钮：段头操作的代理（点了就点原按钮，行为与桌面完全相同）+ 对照另一语言 + PDF 定位。
  const PROXIES = [['.act-note', ICON.note, () => '批注'], ['.act-read', ICON.read, (b) => (b.textContent.includes('取消') ? '取消已读' : '已读')],
    ['.act-diff', ICON.diff, () => '对比'], ['.act-source', ICON.source, () => '源码']];
  function fillBar() {
    const inst = instOf(sel);
    const view = inst.win.view;
    // 对照另一语言：只用于中英稿件（其余稿件只画当前视图的语言，换语言走标题栏）。
    const lg = (inst.win.viewState && inst.win.viewState.langs) || [];
    const legacy = !inst.win.scoped;
    const other = legacy && lg.length === 1 ? (lg[0] === 'zh' ? 'en' : 'zh') : null;
    const row = inst.win.rowOf(sel);
    const btn = (act, icon, label, extra = '') => `<button type="button" data-act="${act}"${extra}>${icon}<span class="pbar-label">${label}</span></button>`;
    let html = '';
    for (const [selector, icon, label] of PROXIES) {
      const orig = $(`:scope > .row-head .row-actions ${selector}`, sel);
      if (orig) html += btn(selector, icon, label(orig), orig.hasAttribute('aria-pressed') ? ` aria-pressed="${orig.getAttribute('aria-pressed')}"` : '');
    }
    if (other && row.type === 'block' && row.cells && row.cells[other]) {
      html += btn('peek', ICON.peek, '看' + DocRender.labelOf(inst.win.data || {}, other), ` aria-pressed="${sel.classList.contains('peek')}"`);
    }
    if (env.plugins.has('pdf-view') && row.type === 'block' && !row.deleted) html += btn('pdf', ICON.pdf, 'PDF 定位');
    bar.innerHTML = html;
  }

  function bindPbar() {
    $('#desk').addEventListener('click', onTap);
    bar.addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-act]');
      if (!b || !sel) return;
      quiet();
      const act = b.dataset.act;
      const inst = instOf(sel);
      if (act === 'peek') {
        sel.classList.toggle('peek');
        if (sel.classList.contains('peek')) inst.win.renderMath(sel);
      } else if (act === 'pdf') {
        const lang = ((inst.win.viewState && inst.win.viewState.langs) || ['zh'])[0];
        env.showApp('pdf', {}, { para: sel.dataset.pid, doc: inst.win.doc, lang, text: '' }, winOf(sel).dataset.id);
      } else {
        if (act === '.act-note') inst.win.scrollTo(sel, 8);  // 编辑框从底部滑出前，把这一段放到窗口顶部
        $(`:scope > .row-head .row-actions ${act}`, sel).click();
        if (act === '.act-source') { select(null); return; }  // 源码编辑器在段内展开，收起操作条免得挡住预览下沿
      }
      setTimeout(() => { if (sel) fillBar(); }, 0);
    });
    // 已读、批注变了：按钮文字跟着变；窗口切走、关掉：取消选中。
    // （等阅读窗口先按同一事件更新段头按钮，再照着刷新）
    env.on('review', () => setTimeout(() => { if (sel) fillBar(); }, 0));
    env.on('wm', () => { if (sel && (!sel.isConnected || !env.isVisible(winOf(sel).dataset.id))) select(null); });
  }

  // ---------------------------------------------------------------- 底部面板：下拉关闭
  // 按住面板顶部（或面板内容已在顶端时）往下拖，超过 1/4 或快速下滑即关闭，否则弹回。关闭时点面板里的关闭按钮（各自的关闭逻辑）；
  // 有未保存的批注时先确认。
  const SHEETS = '.win.sheet, #m-sheet, .note-editor';
  const GRABS = '.win-head, .m-sheet-head, .ed-head';
  function bindSheetDrag() {
    let d = null;
    // 触点到面板之间有已向下滚动的容器时，手势交给滚动。
    const scrolled = (t, sheet) => { for (let e = t; e && e !== sheet.parentElement; e = e.parentElement) if (e.scrollTop > 0) return true; return false; };
    document.addEventListener('touchstart', (ev) => {
      d = null;
      const t = ev.target instanceof Element ? ev.target : null;
      const sheet = isTouch() && ev.touches.length === 1 && t && t.closest(SHEETS);
      if (!sheet) return;
      const onGrab = t.closest(GRABS) && !t.closest('button, select, input, textarea');
      const atTop = !scrolled(t, sheet) && !t.closest('textarea, input, select, .seg, .ed-tags, .pdf-app');
      if (onGrab || atTop) d = { sheet, y0: ev.touches[0].clientY, t0: Date.now(), dy: 0, moving: false };
    }, { passive: true });
    document.addEventListener('touchmove', (ev) => {
      if (!d) return;
      d.dy = ev.touches[0].clientY - d.y0;
      if (!d.moving && d.dy > 8) d.moving = true;
      if (!d.moving) { if (d.dy < -4) d = null; return; }
      ev.preventDefault();
      d.sheet.style.transition = 'none';
      d.sheet.style.transform = `translateY(${Math.max(0, d.dy)}px)`;
    }, { passive: false });
    const end = () => {
      if (!d || !d.moving) { d = null; return; }
      const { sheet, dy, t0 } = d;
      d = null;
      sheet.style.transition = '';
      const fast = dy > 30 && dy / Math.max(1, Date.now() - t0) > 0.6;
      const draft = sheet.matches('.note-editor') && sheet.querySelector('textarea').value.trim();
      if (!(dy > sheet.offsetHeight * 0.25 || fast) || (draft && !window.confirm('放弃这条未保存的批注？'))) { sheet.style.transform = ''; return; }
      sheet.style.transform = 'translateY(100%)';
      setTimeout(() => {
        $('[data-sheet-close], .composer-cancel', sheet).click();
        sheet.style.transform = '';
      }, 160);
    };
    document.addEventListener('touchend', end);
    document.addEventListener('touchcancel', end);
  }

  // ---------------------------------------------------------------- 键盘跟随
  // iOS 弹出键盘时布局视口不变、可视视口变矮：被挡住的高度写进 --kb（编辑框、面板贴在键盘上沿），可视高度写进 --vvh。
  function trackKeyboard() {
    const vv = window.visualViewport;
    if (!vv) return;
    const sync = () => {
      const kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      document.documentElement.style.setProperty('--kb', `${Math.round(kb)}px`);
      document.documentElement.style.setProperty('--vvh', `${Math.round(vv.height)}px`);
      body.classList.toggle('kb-open', kb > 80);
    };
    vv.addEventListener('resize', sync);
    vv.addEventListener('scroll', sync);
    sync();
  }

  // ---------------------------------------------------------------- 左右滑切换中 / 双 / 英（设置里可关）
  // 屏幕两侧 24 px 内起手的滑动留给系统返回 / 前进手势；横向可滚动的表格、公式、编辑框里不触发；有文字选区时不触发。
  function bindSwipe() {
    let s = null;
    const desk = $('#desk');
    desk.addEventListener('touchstart', (ev) => {
      s = null;
      const t = ev.touches[0];
      const target = ev.target instanceof Element ? ev.target : null;
      if (!isTouch() || ev.touches.length !== 1 || env.prefs.get('swipe', true) === false) return;
      if (!target || !target.closest('.doc-root') || target.closest('.table-wrap, .math, .math-wrap, pre, .note-editor, textarea, .media img')) return;
      if (t.clientX < 24 || t.clientX > window.innerWidth - 24) return;
      s = { x: t.clientX, y: t.clientY, t: Date.now(), win: winOf(target) };
    }, { passive: true });
    desk.addEventListener('touchend', (ev) => {
      if (!s) return;
      const t = ev.changedTouches[0];
      const dx = t.clientX - s.x;
      const dy = t.clientY - s.y;
      const { win } = s;
      const quick = Date.now() - s.t < 600;
      s = null;
      if (!quick || Math.abs(dx) < 70 || Math.abs(dx) < 2.2 * Math.abs(dy) || !window.getSelection().isCollapsed) return;
      const btns = [...win.querySelectorAll('.win-tools .seg [data-view]')];
      const cur = btns.findIndex((b) => b.getAttribute('aria-pressed') === 'true');
      const next = cur < 0 ? null : btns[cur + (dx < 0 ? 1 : -1)];
      if (!next || next.disabled) return;
      quiet();
      next.click();
      env.toast(next.title || next.textContent);
    }, { passive: true });
  }

  // ---------------------------------------------------------------- 手机：向下读时收起顶栏与底栏
  // 向上滚、读到窗口底部、轻点段落时回来。只看占满屏的那个窗口（底部面板里的滚动不算）。
  function setAway(on) { body.classList.toggle('header-away', on && isPhone()); }
  function bindAutohide() {
    const lastTop = new WeakMap();
    document.addEventListener('scroll', (ev) => {
      const el = ev.target;
      if (!(el instanceof Element) || !el.matches('.win-body')) return;
      const y = el.scrollTop;
      const dy = y - (lastTop.get(el) ?? y);
      lastTop.set(el, y);
      if (sel && el.contains(sel)) keepSelection(el);
      const win = el.parentElement;
      if (!isPhone() || win.classList.contains('sheet') || win.classList.contains('behind') || Date.now() < quietUntil) return;
      if (el.querySelector('.note-editor')) return;  // 写批注时（编辑框打开、聚焦时的滚动）顶栏不动
      if (y + el.clientHeight >= el.scrollHeight - 4 || dy < -6) setAway(false);
      else if (dy > 6 && y > 60) setAway(true);
    }, true);
    env.on('doc', (e) => { if (e.kind === 'view' || e.kind === 'render') quiet(); });
    env.on('focus', () => setAway(false));
  }
  // 选中的段落滚出窗口时取消选中（操作条不再对应屏幕上的内容）。
  function keepSelection(scroller) {
    const r = sel.getBoundingClientRect();
    const box = scroller.getBoundingClientRect();
    if (r.bottom < box.top + 8 || r.top > box.bottom - 40) select(null);
  }

  // ---------------------------------------------------------------- 启动
  document.addEventListener('DOMContentLoaded', () => {
    bindBar();
    bindList();
    bindPbar();
    bindSheetDrag();
    trackKeyboard();
    bindSwipe();
    bindAutohide();
    env.on('wm', () => { syncBar(); if (listOpen()) renderList(); });
    env.on('mode', placeChrome);
    placeChrome();
  });
})();
