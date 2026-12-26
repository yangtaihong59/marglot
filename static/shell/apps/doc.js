// 应用“阅读”：在窗口里读一篇登记文档（正文、补充材料、扩展结果……），中 / 双 / 英视图各窗口独立。
// 点交叉引用在旁边新开窗口显示目标（Shift 点击开浮动窗）；文献引用悬停出提示。设计见 static/DESIGN.md 第 4 节。
// 窗口状态：{ pid, doc, view, base, anchor: { id, offset } }（base 为对比基准，空为默认；anchor 为窗口顶部那一段与滚过它的像素）。
//
// 一个阅读窗口由几部分组成：文档扩展（katex、figures……；带 attach 的扩展每个窗口一份，如已读、改动对比）、
// 批注（DocNotes）、旁注（DocRail）与筛选（DocFilter）。各部分通过窗口上下文 win 读写本窗口，钩子：
//   rowBadges / rowActions / headingActions / rowPrefix / foldMarks（渲染段头）、clicks（选择器 → 处理函数）、
//   onClick（复杂点击，处理了返回 true）、keys（单键）、filters / displayOptions（⋯ 中的筛选与显示）、afterFilter、load、beforeRender（重新载入后、重画前，可异步）、rendered、viewChanged、
//   resized（窗口尺寸变了，拖分隔条松手后）、menuItems（收纳项）、dirty（关窗前确认）、destroy、provides；批注部件另发 notesChanged / noteFocus。
// 段落 DOM id 在同一文档的多个窗口里会重复，所以一律在本窗口的 root 内查找，不用 document.getElementById。
'use strict';
(function () {
  const VIEWS = [['zh', '中'], ['dual', '双'], ['en', '英']];   // 只含中英的稿件用这三个按钮（与以前一致）；其余稿件按语言列表生成
  const R = window.DocRender;
  const VS = window.ViewState;

  window.Tiling.app('doc', {
    label: '阅读',
    paper: true,                    // 窗口属于论文：启动器按论文列条目（§2.3）
    async launchItems(env, pid) {
      const docs = await env.docsOf(pid);
      return docs.map((d) => ({
        object: d.name, hint: `${env.paperName(pid)} · ${d.kind_name}`, state: { pid, doc: d.id },
        icon: env.hasLaunchIcon?.(d.icon) ? d.icon :
          ['supplement', 'cover-letter', 'response', 'attachment'].includes(d.kind) ? d.kind : 'doc',
      }));
    },
    create: (host) => docWindow(host),
  });

  function docWindow(host) {
    const { env } = host;
    const scroller = host.body;
    const st = {
      pid: host.state.pid,
      doc: host.state.doc || 'main',
      // 视图以短写法保存：语言代码 / dual（文档前两种语言并排）/ a|b；旧值 zh、en、dual、both 在这里一次性转换，不认识的退回默认。
      view: viewToken(host.state.view) || viewToken(env.prefs.get('view', null)) || (env.mode() === 'phone' ? 'zh' : 'dual'),  // 手机默认中文单语（双栏在手机上是上下堆叠）
      base: host.state.base || '',
      anchor: host.state.anchor || null,
    };
    let data = null;
    let target = null;     // 载入完成后要跳到的锚点
    let mathIo = null;

    scroller.innerHTML = '<div class="doc-banner" role="status" hidden></div><div class="doc-issues" role="status" hidden></div><div class="doc-chips" hidden></div><div class="doc-root"><div class="loading">正在载入…</div></div>';
    const root = scroller.querySelector('.doc-root');
    const banner = scroller.querySelector('.doc-banner');
    const issuesBar = scroller.querySelector('.doc-issues');
    host.tools.innerHTML = '<span class="picker doc-picker"><span class="picker-label win-current"></span><select class="picker-native" aria-label="切换文档"></select></span>' +
      `<div class="seg" role="group" aria-label="语言视图">${VIEWS.map(([v, t]) => `<button type="button" data-view="${v}">${t}</button>`).join('')}</div>`;
    const docLangs = () => (data && data.langs && data.langs.length ? data.langs : ['zh', 'en']);
    const viewState = () => VS.normalize(st.view, docLangs()) || VS.normalize('dual', docLangs());
    const viewCtx = () => ({ pid: st.pid, doc: st.doc, data, view: st.view, vs: viewState(), root, scroller });

    // ---------------------------------------------------------------- 窗口上下文（给各部分用）
    const win = {
      id: host.id, env, host, root, scroller,
      // 高亮会拆分并包裹文本。命中整个编号组（含括号、压缩横杠）或交叉引用。
      referenceAt: (t) => t.closest('.citegroup') || t.closest('.cite[data-cite], .xref'),
      get pid() { return st.pid; },
      get doc() { return st.doc; },
      get view() { return st.view; },
      get viewState() { return viewState(); },
      get scoped() { return !legacyDoc(); },
      get data() { return data; },
      get base() { return st.base; },
      rowEls: () => [...root.querySelectorAll(':scope > .row')],
      rowOf: (el) => data.rows[+el.dataset.index],
      rowElOf: (pid) => root.querySelector(`:scope > .row[data-pid="${CSS.escape(pid)}"]`),
      reveal: (el) => revealRow(el),
      flash: (el, cls = 'flash') => { if (el.parentNode === root) selectRow(el); el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); },
      currentRow, selectedRow,
      scrollTo: (el, gap = 16) => goTo(el, gap),
      goTo: (el, at, smooth) => goTo(el, at, smooth),
      offsetIn: (el) => offsetIn(el),
      keepPosition, restorePosition,
      renderMath: (el) => renderMath(el),
      applyFilters: () => filter.apply(),
      setFilter: (key, value) => filter.set(key, value),
      setBase: (ref) => { st.base = ref; st.anchor = topAnchor(); host.save(); load(); },
      part: (name) => provided[name] || null,
      parts: () => parts,
    };
    // 跳到 el，让它的顶边落在窗口内 at 像素处。公式与图在进入视野时才渲染、会变高，滚动终点因此会偏：
    // 落地后约 1.5 s 内跟着版面变化把 el 留在原位，用户一滚动、点击或按键就停。远距离直接跳，近处可平滑滚动。
    let pinStop = null;
    function goTo(el, at, smooth = false) {
      browseUntil = 0;
      releasePosition();
      if (pinStop) pinStop();
      const offset = () => el.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      const delta = offset() - at;
      const far = Math.abs(delta) > 2 * scroller.clientHeight;
      let stopped = false;
      let timer = 0;
      const inputs = ['wheel', 'touchstart', 'keydown', 'mousedown'];
      const stop = () => { stopped = true; clearTimeout(timer); inputs.forEach((t) => scroller.removeEventListener(t, stop)); if (pinStop === stop) pinStop = null; };
      pinStop = stop;
      const pin = (until) => {
        if (stopped || !el.isConnected || performance.now() > until) { stop(); return; }
        const d = offset() - at;
        if (Math.abs(d) > 1) scroller.scrollTop += d;
        requestAnimationFrame(() => pin(until));
      };
      let landed = false;
      const land = () => { if (!stopped && !landed) { landed = true; pin(performance.now() + 1500); } };
      if (smooth && !far) {
        scroller.scrollTo({ top: Math.max(0, scroller.scrollTop + delta), behavior: 'smooth' });
        scroller.addEventListener('scrollend', land, { once: true });
        timer = setTimeout(land, 800);  // 没有 scrollend 事件的浏览器
      } else {
        scroller.scrollTop = Math.max(0, scroller.scrollTop + delta);
        land();
      }
      // 监听放在滚动开始之后：程序滚动本身不触发这些事件
      setTimeout(() => { if (!stopped) inputs.forEach((t) => scroller.addEventListener(t, stop, { passive: true })); });
    }
    // 阅读焦点属于本窗口。只保存段号，重画正文后重新绑定，悬停不参与选段。
    let focusPid = null;
    let shareLabel = null;
    function selectedRow() {
      return focusPid == null ? null : win.rowElOf(focusPid);
    }
    function selectRow(el) {
      const prev = root.querySelector(':scope > .row.read-focus');
      if (prev !== el) prev?.classList.remove('read-focus', 'flash');
      if (focusPid !== el?.dataset.pid) shareLabel = null;
      focusPid = el?.dataset.pid ?? null;
      el?.classList.add('read-focus');
      return el;
    }
    function visibleRow() {
      const box = scroller.getBoundingClientRect();
      const rows = win.rowEls();
      const visible = el => el.offsetParent && el.getBoundingClientRect().bottom > box.top + 24 &&
        el.getBoundingClientRect().top < box.bottom;
      return rows.find(el => el.classList.contains('block') && visible(el)) || rows.find(visible) || null;
    }
    function currentRow() {
      const row = selectedRow();
      if (!row?.offsetParent) return selectRow(visibleRow());
      const r = row.getBoundingClientRect(), box = scroller.getBoundingClientRect();
      if (r.bottom <= box.top || r.top >= box.bottom) goTo(row, box.height / 3);
      return row;
    }
    root.addEventListener('click', (ev) => {
      const row = ev.target.closest?.('.doc-root > .row');
      if (row) { browseUntil = 0; selectRow(row); shareLabel = null; }
    }, true);

    // 区分用户滚动与公式加载、切换对比等引起的布局滚动。鼠标停住也会触发 mouseover。
    let browseUntil = 0;
    // 到边界的滚轮事件可能没有 scrollend，不把随后的重排当成手动滚动。
    const browse = () => { browseUntil = performance.now() + 350; };
    scroller.addEventListener('wheel', browse, { passive: true });
    scroller.addEventListener('touchmove', browse, { passive: true });
    scroller.addEventListener('pointerdown', ev => { if (ev.target === scroller) browse(); });
    scroller.addEventListener('keydown', ev => {
      if (['PageUp', 'PageDown', 'Space', 'Home', 'End'].includes(ev.code)) browse();
    });
    scroller.addEventListener('scrollend', () => { browseUntil = 0; });
    function trackReading() {
      const row = selectedRow();
      if (performance.now() >= browseUntil || !row) return;
      browse();
      const r = row.getBoundingClientRect(), box = scroller.getBoundingClientRect();
      if (r.bottom <= box.top || r.top >= box.bottom) selectRow(visibleRow());
    }
    const offsetIn = (el) => el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;

    const isBrief = st.pid === '_briefs';
    const notes = window.DocNotes(win);
    // 最后一个部件只负责告诉配套应用（目录等）筛选结果变了。
    const notify = { afterFilter() {
      const row = selectedRow();
      if (focusPid != null) selectRow(row && !row.hidden ? row : null);
      env.emit('progress', host.id);
      env.emit('doc', { id: host.id, kind: 'filter' });
    } };
    // 简报窗口只挂载批注、旁注与筛选，不挂载 LaTeX 论文专用扩展（源码编辑、同步徽标、PDF 定位等）。
    const exts = isBrief ? [] : env.exts;
    const parts = [...exts.map((x) => (x.attach ? x.attach(win) : x)), notes, window.DocRail(win), notify];
    const filter = window.DocFilter(win, parts);
    const provided = env.capabilities(parts);
    const each = (hook, ...args) => { for (const p of parts) if (p[hook]) p[hook](...args); };
    if (isBrief) host.tools.querySelector('.seg')?.remove();

    // ---------------------------------------------------------------- 载入与渲染
    // 在菜单内连续切换对比基准时，只显示最后一次选择的结果。
    let loadId = 0;
    let loading = false;
    let skippedPublication = null;
    let deferredPublication = null;
    // 正在打开、输入或提交的编辑器也要留在原处，包括输入法尚未确认的文字。
    const hasInput = () => root.querySelector('.bedit, .note-editor, .followup-form') || dirty();

    function deferRefresh(publication) {
      const text = publication ? '有一批新稿待同步。请先保存或关闭当前编辑，草稿已保留。'
        : '请先保存或关闭当前编辑，再重新载入。草稿已保留。';
      if (!publication || deferredPublication !== publication) {
        showBanner(text);
        env.toast(text);
      }
      deferredPublication = publication;
    }

    function syncPublished(version, previous) {
      const publication = version.publication;
      if (data !== previous || !publication || publication === data.publication || publication === skippedPublication) return;
      if (version.signature === data.signature) {
        skippedPublication = publication;
        if (deferredPublication) showBanner(data.header.base.note || '');
        deferredPublication = null;
        return;
      }
      return load(publication);
    }

    async function load(publication) {
      const refreshing = publication !== undefined;  // 空串表示手动重新载入
      if (refreshing) {
        if (loading || !scroller.isConnected) return;
        if (hasInput()) { deferRefresh(publication); return; }
      }
      if (root.contains(env.tooltip.anchor)) env.tooltip.hide();
      const request = ++loadId;
      loading = true;
      // 原文档重载时保留旧正文。换成短占位会让浏览器滚到 0，异步 scroll 还会清掉阅读位置。
      if (!held && !refreshing) root.innerHTML = '<div class="loading">正在载入…</div>';
      try {
        const document = refreshing ? env.refreshDocument(st.pid, st.doc, st.base, publication)
          : env.loadDocument(st.pid, st.doc, st.base);
        const [docs, payload] = await Promise.all([env.docsOf(st.pid), document,
          ...parts.map((p) => p.load && p.load())]);
        if (request !== loadId || (refreshing && !scroller.isConnected)) return;
        // 正在输入的编辑器先收尾（等输入法组字结束），重画才不会打断它。
        for (const p of parts) if (p.beforeRender) await p.beforeRender();
        if (request !== loadId || (refreshing && !scroller.isConnected)) return;
        if (refreshing) {
          if (hasInput()) { deferRefresh(publication); return; }
          keepPosition();
        }
        data = ordered(payload);
        fillPicker(docs);
        const lower = host.menu?.querySelector('.menu-app');
        if (lower && !lower.querySelector('.doc-display')) filter.menuSettings(lower);
        skippedPublication = deferredPublication = null;
        showBanner(data.header.base.note || '');
        showIssues();
        render();
      } catch (err) {
        if (request !== loadId) return;
        if (refreshing) {
          if (publication && err.status === 409) {
            skippedPublication = publication;
            if (deferredPublication) showBanner(data.header.base.note || '');
            deferredPublication = null;
          } else {
            showBanner(`载入失败：${err.message}`);
            if (!publication) env.toast(err.message, true);
          }
          return;
        }
        releasePosition();
        root.innerHTML = `<div class="doc-error">载入失败：${env.esc(err.message)}</div>`;
      } finally {
        if (request === loadId) loading = false;
      }
    }

    // 行顺序：服务端给的是段落逻辑顺序；设置“浮动体按源码顺序”时图表按 LaTeX 源码位置排（行带 source_order）。
    // 载入结果是多个窗口共用的，所以排出一份新的行数组，不改原数据。
    function ordered(payload) {
      const source = env.prefs.get('floats', 'logical') === 'source' && payload.rows.some((r) => r.relocated);
      return source ? { ...payload, rows: payload.rows.slice().sort((a, b) => (a.source_order ?? 0) - (b.source_order ?? 0)) } : payload;
    }

    // 窗口顶部的提示条（对比基准、待同步、载入失败）。
    function showBanner(text) {
      banner.hidden = !text;
      banner.textContent = text;
    }

    // 解析问题：渲染器没认出的环境 / 宏、降级为源码的表格（两种语言合计）。有就常驻一条提示，“定位”依次跳到文中的淡色标记处。
    function parseIssues() {
      const render = (data.stats && data.stats.render) || {};
      const count = new Map();
      const bump = (k, n) => count.set(k, (count.get(k) || 0) + n);
      for (const s of Object.values(render)) {
        for (const [name, n] of Object.entries(s.unknown_envs || {})) bump(`\\begin{${name}}`, n);
        for (const [name, n] of Object.entries(s.unknown_macro_names || {})) bump(name, n);
        if (s.table_fallbacks) bump('降级为源码的表格', s.table_fallbacks);
      }
      return [...count].sort((a, b) => b[1] - a[1]);
    }
    let issueAt = -1;
    function showIssues() {
      const list = parseIssues();
      issuesBar.hidden = !list.length;
      if (!list.length) { issuesBar.innerHTML = ''; return; }
      const names = list.slice(0, 6).map(([k, n]) => `<code>${env.esc(k)}</code> ×${n}`).join('、') + (list.length > 6 ? ` 等 ${list.length} 种` : '');
      issuesBar.innerHTML = `<span>有 LaTeX 没认出（只显示了文字，点文中的淡色标记可指定处理方式）：${names}</span>` +
        '<button class="btn small issue-next" type="button" title="依次跳到文中的未识别标记">定位</button>';
      issuesBar.title = list.map(([k, n]) => `${k} ×${n}`).join('\n');
    }
    issuesBar.addEventListener('click', (ev) => {
      if (!ev.target.closest('.issue-next')) return;
      const spots = [...root.querySelectorAll('.cell .unk-mark, .cell code.unk-name, .table-source')];
      if (!spots.length) { env.toast('当前视图里没有（可能在另一种语言或被筛选隐藏的段落里）'); return; }
      issueAt = (issueAt + 1) % spots.length;
      const el = spots[issueAt];
      const row = el.closest('.row');
      if (row) win.reveal(row);
      el.scrollIntoView({ block: 'center', behavior: 'smooth' });
      win.flash(el, 'pulse');
      env.toast(`第 ${issueAt + 1} / ${spots.length} 处`);
    });

    // 未识别标记的处理方式菜单：选好后写入这篇论文 paper-review.toml 的 [render]，服务端重新解析，这篇论文的阅读窗口重载。
    const RULES = [['wrap', '透明包装（只显示内容）'], ['heading', '当作标题'], ['drop', '忽略'], ['text', '只保留文字'], ['box', '带标签的框']];
    let unkMenu = null;
    const awayFromMenu = (ev) => { if (unkMenu && !unkMenu.contains(ev.target)) closeUnkMenu(); };
    function closeUnkMenu() {
      if (unkMenu) unkMenu.remove();
      unkMenu = null;
      document.removeEventListener('pointerdown', awayFromMenu, true);
    }
    function openUnkMenu(mark) {
      closeUnkMenu();
      const name = mark.dataset.unk;
      const what = mark.dataset.unkKind === 'env' ? `环境 ${name}` : `宏 \\${name}`;
      unkMenu = document.createElement('div');
      unkMenu.className = 'unk-menu';
      unkMenu.setAttribute('role', 'menu');
      unkMenu.innerHTML = `<div class="unk-menu-head">${env.esc(what)}：怎样显示（写入 paper-review.toml）</div>` +
        RULES.map(([kind, text]) => `<button type="button" role="menuitem" data-rule="${kind}">${text}</button>`).join('');
      document.body.appendChild(unkMenu);
      const r = mark.getBoundingClientRect();
      unkMenu.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - unkMenu.offsetWidth - 8))}px`;
      unkMenu.style.top = `${r.bottom + 4 + unkMenu.offsetHeight > window.innerHeight ? Math.max(8, r.top - unkMenu.offsetHeight - 4) : r.bottom + 4}px`;
      document.addEventListener('pointerdown', awayFromMenu, true);
      unkMenu.addEventListener('click', async (ev) => {
        const b = ev.target.closest('button[data-rule]');
        if (!b) return;
        closeUnkMenu();
        try {
          await env.api(`papers/${encodeURIComponent(st.pid)}/render-rules`, { method: 'POST', body: { name, kind: b.dataset.rule } });
          env.toast(`已写入 paper-review.toml：${name} → ${b.textContent}`);
          env.reloadDoc(st.pid);
        } catch (err) {
          env.toast(`写入失败：${err.message}`, true);
        }
      });
    }

    function render() {
      const mono = data.document && data.document.monolingual;
      if (mono) st.view = mono;
      else { const t = VS.token(st.view, docLangs()); if (t !== st.view) st.view = t; }   // 文档没有的语言退回默认
      buildViewBar();
      applyView();
      root.innerHTML = R.documentHtml(viewCtx(), parts);
      for (const x of parts) if (x.decorate) x.decorate(viewCtx());
      watchMath();
      each('rendered');
      filter.apply();
      if (target) { jump(target); target = null; }
      else if (held) restorePosition();
      else restoreAnchor();
      env.emit('doc', { id: host.id, kind: 'render' });
    }

    function fillPicker(docs) {
      const sel = host.tools.querySelector('select');
      sel.innerHTML = docs.map((d) => `<option value="${env.esc(d.id)}">${env.esc(d.name)}</option>`).join('');
      sel.value = st.doc;
      const cur = docs.find((d) => d.id === st.doc);
      host.tools.querySelector('.picker-label').textContent = cur ? cur.name : st.doc;
    }

    function applyView() {
      const vs = viewState();
      // 中英稿件沿用 view-zh / view-en / view-dual（由样式切换两栏）；其余稿件只画当前视图的语言，加 scoped 与 sv-<语言>。
      const cls = legacyDoc() ? `view-${st.view}` : `scoped view-${vs.mode === 'pair' ? 'dual' : 'single'} ${vs.langs.map((l) => 'sv-' + l).join(' ')}`;
      root.className = `doc-root ${cls}${isBrief ? ' is-brief' : ''}`;
      const mono = data && data.document && data.document.monolingual;
      host.tools.querySelectorAll('button[data-view]').forEach((b) => {
        const on = b.dataset.view === st.view || (!legacyDoc() && b.dataset.view === 'dual' && vs.mode === 'pair');
        b.setAttribute('aria-pressed', String(on));
        b.disabled = !!mono && b.dataset.view !== mono;
      });
      host.tools.querySelectorAll('select[data-pair]').forEach((sel, i) => { sel.value = vs.langs[i] || vs.langs[0]; });
      host.tools.querySelector('.view-pair')?.toggleAttribute('hidden', vs.mode !== 'pair');
      const fold = vs.mode === 'pair' && docLangs().length > 2 && !legacyDoc();
      host.tools.querySelectorAll('button.v-lang').forEach((b) => { b.hidden = fold; });
      const back = host.tools.querySelector('button.v-single');
      if (back) { back.hidden = !fold; back.dataset.view = vs.langs[0]; back.setAttribute('aria-pressed', 'false'); }
    }

    function viewToken(raw) {
      if (raw == null || raw === '') return null;
      const v = VS.normalize(raw, null);
      return v ? VS.token(v, null) : null;
    }
    const legacyDoc = () => docLangs().every((l) => l === 'zh' || l === 'en');
    // 标题栏的语言选择：中英稿件是 中/双/英；其余稿件按文档语言生成按钮（语言名取自 profile），多于两种语言时并排视图可分别选左右。
    function buildViewBar() {
      const seg = host.tools.querySelector('.seg');
      const pair = host.tools.querySelector('.view-pair');
      const key = legacyDoc() ? 'legacy' : docLangs().join(',');
      if (!seg || seg.dataset.built === key) return;
      seg.dataset.built = key;
      if (pair) pair.remove();
      if (key === 'legacy') { seg.innerHTML = VIEWS.map(([v, t]) => `<button type="button" data-view="${v}">${t}</button>`).join(''); return; }
      const langs = docLangs();
      const short = (l) => (data.profiles && data.profiles[l] && (data.profiles[l].short || data.profiles[l].native)) || l;
      const full = (l) => R.labelOf(data, l);
      const btn = (v, t, title) => `<button type="button" data-view="${env.esc(v)}" title="${env.esc(title)}" aria-label="${env.esc(title)}">${env.esc(t)}</button>`;
      // 语言多于两种时：单栏只用分段按钮选语言；选“双”后分段按钮收成“单 | 双”，左右语言改由两个下拉框选（同一件事只有一个控件）。
      seg.innerHTML = langs.map((l) => btn(l, short(l), full(l)).replace('<button ', '<button class="v-lang" ')).join('') +
        (langs.length > 2 ? btn(langs[0], '单', '回到单栏').replace('<button ', '<button class="v-single" hidden ') : '') +
        (langs.length > 1 ? btn('dual', '双', '并排') : '');
      if (langs.length > 2) {
        const opts = langs.map((l) => `<option value="${env.esc(l)}">${env.esc(full(l))}</option>`).join('');
        seg.insertAdjacentHTML('afterend', `<span class="view-pair" hidden><select data-pair="0" aria-label="左栏语言">${opts}</select><select data-pair="1" aria-label="右栏语言">${opts}</select></span>`);
        host.tools.querySelector('.view-pair').addEventListener('change', (ev) => {
          const a = host.tools.querySelector('select[data-pair="0"]');
          const b = host.tools.querySelector('select[data-pair="1"]');
          const changed = ev.target === a ? 0 : 1;
          const pick = [a.value, b.value];
          if (pick[0] === pick[1]) pick[1 - changed] = langs.find((l) => l !== pick[changed]);   // 左右不能同语言：另一侧换成别的
          setView({ mode: 'pair', langs: pick });
        });
      }
    }

    // 公式：行进入滚动区附近时才排（长稿件也能快速打开）；排版引擎未就绪时稍后再试。
    function watchMath() {
      if (mathIo) mathIo.disconnect();
      mathIo = new IntersectionObserver((entries) => {
        for (const e of entries) if (e.isIntersecting) { renderMath(e.target); mathIo.unobserve(e.target); }
      }, { root: scroller, rootMargin: '900px 0px' });
      win.rowEls().forEach((el) => mathIo.observe(el));
    }
    function renderMath(rowEl) {
      const eng = (env.exts.find((x) => x.math) || {}).math;
      if (eng && !eng.ready()) { setTimeout(() => renderMath(rowEl), 150); return; }
      rowEl.querySelectorAll('.math:not([data-done])').forEach((m) => {
        const holder = m.closest('[data-lang]');
        const display = m.classList.contains('display');
        if (eng) eng.render(m, m.dataset.tex, { display, lang: holder ? holder.dataset.lang : (docLangs()[1] || docLangs()[0]), view: viewCtx() });
        else { m.textContent = display ? m.dataset.tex : `$${m.dataset.tex}$`; m.classList.add('math-source'); }
        m.dataset.done = '1';
      });
    }

    // ---------------------------------------------------------------- 阅读位置
    // 保存与编译可能接连重载。单独保留首次的视口坐标，不受日常 scroll 写回 st.anchor 的影响。
    let held = null;
    const layout = new ResizeObserver(restorePosition);
    function releasePosition() {
      if (!held) return;
      layout.disconnect();
      held.events.abort();
      held = null;
    }
    function keepPosition(editing) {
      releasePosition();
      if (!scroller.clientHeight) return;
      if (pinStop) pinStop();
      const box = scroller.getBoundingClientRect();
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.bottom > box.top + 1 && r.top < box.bottom && r.height > 0;
      };
      const first = win.rowEls().find(visible);
      const anchors = [];
      if (editing && editing !== first && visible(editing)) anchors.push(editing);
      if (first) anchors.push(first);
      const events = new AbortController();
      held = {
        anchors: anchors.map((el) => ({ id: el.id, y: el.getBoundingClientRect().top - box.top })),
        top: scroller.scrollTop, events,
      };
      // 字体、公式、图片和展开的导言可能稍后才撑高正文。用户接手后停止校正。
      layout.observe(root);
      layout.observe(banner);
      layout.observe(issuesBar);
      for (const type of ['wheel', 'touchstart', 'keydown', 'pointerdown']) {
        scroller.addEventListener(type, releasePosition, { passive: true, capture: true, signal: events.signal });
      }
    }
    function restorePosition() {
      if (!held || !scroller.clientHeight) return;
      let top = held.top;
      for (const { id, y } of held.anchors) {
        const el = root.querySelector(`:scope > .row[id="${CSS.escape(id)}"]`);
        if (!el || !revealRow(el).offsetParent) continue;
        // 编辑器收起后整段可能短于原先滚过的距离，此时从段首显示。
        top = offsetIn(el) - (y + el.offsetHeight > 0 ? y : 0);
        break;
      }
      scroller.scrollTop = top;
      held.top = scroller.scrollTop;
    }
    function topRow() {
      const y = scroller.scrollTop;
      let best = null;
      for (const el of win.rowEls()) {
        if (el.offsetParent === null) continue;  // 折叠着的单侧段、被筛掉的段
        if (el.offsetTop > y + 1) break;
        best = el;
      }
      return best;
    }
    function topAnchor() {
      const el = topRow();
      return el ? { id: el.id, offset: scroller.scrollTop - el.offsetTop } : null;
    }
    function saveAnchor() {
      st.anchor = topAnchor();
      host.save();
    }
    function restoreAnchor() {
      const el = st.anchor && root.querySelector(`[id="${CSS.escape(st.anchor.id)}"]`);
      scroller.scrollTop = el ? el.offsetTop + st.anchor.offset : 0;
    }
    let scrollQueued = false;
    scroller.addEventListener('scroll', () => {
      trackReading();
      env.tooltip.onScroll(scroller);
      if (scrollQueued) return;
      scrollQueued = true;
      requestAnimationFrame(() => {
        scrollQueued = false;
        if (held && scroller.scrollTop !== held.top) releasePosition();
        saveAnchor();
        env.emit('doc', { id: host.id, kind: 'scroll', restoring: !!held });
      });
    }, { passive: true });

    // 跳到锚点（L-zh-… / L-en-… / 段落 id）：锚点语言跟随本窗口视图；目标在折叠的单侧段里时先展开。
    function jump(id) {
      let want = id;
      const vl = viewState();
      if (vl.mode === 'single') want = want.replace(/^L-[a-z]{2,3}(?:-[A-Za-z0-9]+)?-(?=[^-])/, `L-${vl.langs[0]}-`);
      const el = root.querySelector(`[id="${CSS.escape(want)}"]`) || root.querySelector(`[id="${CSS.escape(id)}"]`) || win.rowElOf(id) ||
        (id.startsWith('p-') && win.rowElOf(id.slice(2)));
      if (!el) { env.toast(`没有找到 ${id}`, true); return; }
      const row = el.closest('.row');
      selectRow(row);
      shareLabel = /^L-([a-z]{2,3})-(.+)$/.exec(id);
      if (row) revealRow(row);
      // 目标所在段放得下时从段首显示（图表的锚点在图注末尾），否则对准锚点本身。
      const fits = row && row.offsetHeight < scroller.clientHeight - 32;
      win.scrollTo(row && (fits || !el.getClientRects().length) ? row : el);  // 锚点在被预览替下的原文里时没有位置
      if (row) win.flash(row);
      saveAnchor();
    }

    // ---------------------------------------------------------------- 单侧段落的折叠条
    function toggleRun(run, open) {
      const bar = root.querySelector(`.fold-bar[data-run="${run}"]`);
      const btn = bar && bar.querySelector('.fold-toggle');
      if (btn) {
        btn.setAttribute('aria-expanded', String(open));
        btn.querySelector('.fold-caret').textContent = open ? '▾' : '▸';
        const label = btn.querySelector('.fold-label');
        label.textContent = label.textContent.replace(open ? '点击展开' : '点击收起', open ? '点击收起' : '点击展开');
      }
      root.querySelectorAll(`:scope > .row[data-run="${run}"]`).forEach((r) => r.classList.toggle('run-open', open));
    }
    // 段落收在折叠条里（不占位置）时先展开，跳转、定位才能落到它上面。
    function revealRow(el) {
      if (el && el.dataset.run && !el.getClientRects().length) toggleRun(el.dataset.run, true);
      return el;
    }

    // ---------------------------------------------------------------- 点击：各部分、折叠条、引用、图表
    // 交叉引用 → 打开目标的请求：本文档内（#L-…）或另一登记文档（?paper=…&doc=…#L-…）。
    function refRequest(a) {
      const href = a.getAttribute('href');
      const url = new URL(href, location.href);
      const q = url.searchParams;
      const goal = decodeURIComponent(url.hash.slice(1));
      const pid = href.startsWith('#') ? st.pid : (q.get('paper') || st.pid);
      const doc = href.startsWith('#') ? st.doc : (env.urlDoc(q) || 'main');
      return { app: 'doc', state: { pid, doc, view: st.view }, target: goal };
    }

    root.addEventListener('click', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t) return;
      const rowEl = t.closest('.doc-root > .row');
      const briefLink = t.closest('a.brief-link');
      if (briefLink) { env.clickLink(ev, briefLink); return; }
      // 显式引用先于扩展的通用高亮。选区结束时也不能落回批注或证据点击。
      const ref = win.referenceAt(t);
      if (ref) {
        ev.preventDefault();
        if (!window.getSelection().isCollapsed) return;
        if (ref.matches('a.xref')) host.openBeside(refRequest(ref), { float: ev.shiftKey });
        else if (ref.matches('.xref')) env.toast(ref.title || '未解析的交叉引用', true);
        else {
          const cite = citationAt(t, ref);
          if (!cite) return;
          const open = win.part('openReference');
          if (open && !cite.dataset.cites && canHover() && ev.pointerType !== 'touch') {
            env.tooltip.hide();
            open(cite.dataset.cite, rowEl);
          } else showCite(cite, open);
        }
        return;
      }
      const fold = t.closest('.fold-toggle');
      if (fold) { toggleRun(fold.closest('.fold-bar').dataset.run, fold.getAttribute('aria-expanded') !== 'true'); return; }
      const mark = t.closest('.unk-mark');
      if (mark) { openUnkMenu(mark); return; }
      for (const p of parts) {
        for (const [sel, fn] of Object.entries(p.clicks || {})) if (rowEl && t.closest(sel)) { fn(rowEl, t, ev); return; }
      }
      for (const p of parts) if (p.onClick && p.onClick(ev, t, rowEl)) return;
      const self = t.closest('a.pid');
      if (self) {
        ev.preventDefault();
        // 点段号：只复制纯编号（如 res-17），不跳转；拖选文字时不复制。未编号段没有可复制的编号，点了什么也不做
        // （渲染成无 href 的普通文字）。平板上轻点段头同时选中本段，由 touch.js 处理。
        const sel = window.getSelection();
        if (self.dataset.copy && (!sel || sel.isCollapsed)) copyPid(self.dataset.copy);
        return;
      }
      const img = t.closest('img[data-zoom], img.fig-img');
      if (img) { zoom(img.getAttribute('src')); return; }
      const fig = t.closest('.fig-pdf.fig-ready');
      const figExt = env.exts.find((x) => x.zoomFigure);
      if (fig && figExt) { figExt.zoomFigure(fig).then(zoom); return; }
      // 触屏：轻点表格全屏查看（可双指缩放）；有文字选区时不算。
      const table = env.mode() !== 'desk' && t.closest('.table-wrap');
      if (table && window.getSelection().isCollapsed) window.Zoom.table(table, true);
    });

    // 文献引用：悬停出提示（补充材料的段落用补充材料的文献表）。
    // 触屏上没有悬停：轻点引用编号弹出（轻点产生的模拟 mouseover 不处理，否则提示一出就被 mouseout 收掉）。
    const canHover = () => matchMedia('(hover: hover)').matches;
    function citationAt(t, ref) {
      return t.closest('.cite[data-cite]') || ref?.querySelector('.cite[data-cite]');
    }
    root.addEventListener('mouseover', (ev) => {
      const c = ev.target instanceof Element ? citationAt(ev.target, win.referenceAt(ev.target)) : null;
      if (c && canHover()) showCite(c);
    });
    root.addEventListener('mouseout', (ev) => {
      const ref = ev.target instanceof Element && win.referenceAt(ev.target);
      if (ref && !ref.contains(ev.relatedTarget)) env.tooltip.hide(true);
    });
    function showCite(el, open = null) {
      const holder = el.closest('[data-lang]');
      const lang = holder ? holder.dataset.lang : (docLangs()[1] || docLangs()[0]);
      const rowEl = el.closest('.row');
      const row = rowEl ? data.rows[+rowEl.dataset.index] : null;
      const keys = el.dataset.cites ? el.dataset.cites.split(',') : [el.dataset.cite];
      const table = (row && row.part === 'supp' && data.bib[lang + '-supp']) || data.bib[lang] || {};
      env.tooltip.show(el, keys.map((key, index) => {
        const info = table[key];
        return '<div class="tt-item">' +
          `<div class="tt-key">[${env.esc(info && info.n ? info.n : '?')}] ${env.esc(key)}</div>` +
          (info && info.title && info.title !== info.text ? `<div class="tt-title">${env.esc(info.title)}</div>` : '') +
          `<div class="tt-text">${env.esc(info && info.text ? info.text : '（.bbl 中没有这条文献）')}</div>` +
          (open ? `<button type="button" class="tt-pdf" data-index="${index}">打开 PDF</button>` : '') + '</div>';
      }).join(''), open && ((ev) => {
        const button = ev.target.closest('.tt-pdf');
        if (button) open(keys[+button.dataset.index], rowEl);
      }));
    }

    // 图全屏：桌面点任意处关闭；触屏可双指缩放（zoom.js）。
    const copyPid = (id) => env.copyText(id).then((ok) => (ok ? env.toast(`已复制 ${id}`) : env.toast(`复制失败，请手动选择：${id}`, true)));
    const zoom = (src) => window.Zoom.open({ src, touch: env.mode() !== 'desk' });

    // ---------------------------------------------------------------- 标题栏：文档切换、视图
    const dirty = () => parts.some((p) => p.dirty?.());
    function switchDoc(nextDoc) {
      if (nextDoc === st.doc) return true;
      if (dirty() && !confirm('切换文档将丢失未保存的修改，仍要切换？')) {
        host.tools.querySelector('select').value = st.doc;
        return false;
      }
      selectRow(null);
      st.doc = nextDoc;
      skippedPublication = deferredPublication = null;
      const sel = host.tools.querySelector('select');
      if (sel.querySelector(`option[value="${CSS.escape(nextDoc)}"]`)) {
        sel.value = nextDoc;
        host.tools.querySelector('.picker-label').textContent = sel.selectedOptions[0].textContent;
      }
      releasePosition();
      st.anchor = null;
      env.emit('doc-select');
      host.save();
      load();
      return true;
    }
    host.tools.querySelector('select').addEventListener('change', (ev) => { switchDoc(ev.target.value); });
    host.tools.querySelector('.seg')?.addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-view]');
      if (b) setView(b.dataset.view);
    });
    // 换视图（标题栏按钮、遥控 ui view）：保持阅读位置；单语文档不换。
    function setView(raw) {
      const mono = data && data.document && data.document.monolingual;
      const v = VS.normalize(raw, docLangs());
      if (!v) return;
      let view = VS.token(v, docLangs());
      // 并排按钮：沿用当前的左右语言（单语时取前两种或当前语言加另一种）。
      if (raw === 'dual' && !legacyDoc()) {
        const cur = viewState();
        const lg = cur.mode === 'pair' ? cur.langs : [cur.langs[0], docLangs().find((l) => l !== cur.langs[0])];
        view = VS.token({ mode: 'pair', langs: lg }, docLangs());
      }
      if (view === st.view || (mono && view !== mono)) return;
      releasePosition();
      saveAnchor();
      st.view = view;
      env.prefs.set('view', st.view);  // 新开的窗口沿用最近一次选的视图
      if (data && !legacyDoc()) { render(); host.save(); env.emit('doc', { id: host.id, kind: 'view' }); return; }   // 只画当前语言：整体重画
      applyView();
      each('viewChanged');
      if (data) filter.apply();
      restoreAnchor();
      host.save();
      env.emit('doc', { id: host.id, kind: 'view' });
    }

    // 重新载入（例如重新解析之后）与改了行顺序的设置：保持阅读位置重画。
    const offs = [
      env.on('reload', (e) => {
        if (e.pid !== st.pid || (e.doc && e.doc !== st.doc)) return;
        if (held) restorePosition();  // 编辑器刚收起，先校正旧正文
        else if (data) keepPosition(win.part('editingRow')?.());
        load();
      }),
      env.on('floats', () => { if (!data) return; st.anchor = topAnchor(); env.loadDocument(st.pid, st.doc, st.base).then((p) => { data = ordered(p); render(); }); }),
    ];

    load();
    return {
      serialize: () => ({ pid: st.pid, doc: st.doc, view: st.view, base: st.base, anchor: st.anchor }),
      open(id) {
        host.setSub('→ ' + id.replace(/^L-[a-z]{2,3}-/, ''));
        if (data) jump(id); else target = id;
      },
      resized: () => { each('resized'); restoreAnchor(); },
      dirty,
      menuItems: () => {
        const commands = [{ label: '重新载入', run: () => load('') }, ...parts.flatMap((p) => p.menuItems?.() || [])];
        const row = selectedRow() || visibleRow();
        if (!isBrief && row && shareLabel) {
          const [, lang, label] = shareLabel;
          return [...commands, ...env.linkMenu({ kind: 'label', paper: st.pid, doc: st.doc, lang, label }, label)];
        }
        const para = row?.dataset.pid?.startsWith('~') ? undefined : row?.dataset.pid;
        const link = isBrief ? { kind: 'brief', brief: st.doc, para } : { kind: 'paper', paper: st.pid, doc: st.doc, para };
        return [...commands, ...env.linkMenu(link, para || st.doc)];
      },
      menuSettings: filter.menuSettings,
      setView,
      switchDoc,
      win,
      syncPublished,
      keys: Object.assign({}, ...parts.map((p) => p.keys || {})),
      // 顶栏与底栏用：本窗口的论文、文档、行、阅读进度与字数统计（对应扩展关闭或未载入时为 null）。
      info: () => ({ pid: st.pid, doc: st.doc, name: host.tools.querySelector('.picker-label').textContent, base: st.base, data, rows: data ? data.rows : [],
        progress: provided.reading && data ? provided.reading.progress() : null,
        counts: provided.counts && data ? provided.counts.summary() : null }),
      destroy() {
        loadId++;
        if (root.contains(env.tooltip.anchor)) env.tooltip.hide();
        releasePosition();
        closeUnkMenu();
        if (mathIo) mathIo.disconnect();
        offs.forEach((off) => off());
        each('destroy');
      },
    };
  }
})();
