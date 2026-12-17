// 文档扩展 reading-progress（已读数据在批注库的 /reads 接口）：逐段已读（按段落指纹，读后有改动按未读计）、
// “标为已读”、未读标记、“读后有改动”徽标（有改动对比扩展时可点，原位显示标为已读时 → 现在的差异）、
// 窗口键 u / ↓ 与 p / ↑ 跳到下一段 / 上一段未读、读完自动跳下一段（设置项）、筛选“未读”，并把阅读进度（含读后有改动段数）交给顶栏；
// 窗口键 r / → 切换当前段已读 / 未读（读后有改动的段按未读，即重新标为已读）；标为已读时开着的本轮对比一并收起。
// 窗口键 i 逐段过“读后有改动”的段：跳过去并原位展开读时 → 现在的差异，看完点段落右上角的“重新标为已读”或按 r / →。
// 每个阅读窗口一份；已读记录由同一论文的窗口共用（review.js），一个窗口标了已读，同一文档的其他窗口一起更新。
// 进度与跳转的纯函数在 static/readscope.js。
'use strict';
(function () {
  window.WmKeys.registerApp('KeyU', '下一段未读', { plugin: 'reading-progress', keys: ['KeyU', 'ArrowDown'] });
  window.WmKeys.registerApp('KeyP', '上一段未读', { plugin: 'reading-progress', keys: ['KeyP', 'ArrowUp'] });
  window.WmKeys.registerApp('KeyR', '当前段已读 / 未读切换（标为已读时开着的对比一并收起）', { plugin: 'reading-progress', keys: ['KeyR', 'ArrowRight'] });
  window.WmKeys.registerApp('KeyI', '下一段读后有改动（展开标为已读时 → 现在的差异）', { plugin: 'reading-progress' });
  window.WmKeys.registerApp('Shift+KeyI', '上一段读后有改动（展开标为已读时 → 现在的差异）', { plugin: 'reading-progress' });
  const READ_MARK = '<span class="badge read read-mark" hidden>已读</span>';
  const READ_MARK_BTN = '<button type="button" class="badge read read-mark act-readdiff" aria-expanded="false" hidden>已读</button>';
  const READ_BTN = '<button class="btn ghost act-read" type="button">标为已读</button>';
  const pidOf = (row) => row.id || row.key;
  const prefs = () => window.Tiling.env.prefs;

  window.Tiling.docExt('reading-progress', { attach: (win) => readingPart(win) });

  function readingPart(win) {
    const { env, scroller } = win;
    const store = () => env.review(win.pid);

    function readState(row) {
      const mark = store().readsOf(win.doc)[pidOf(row)];
      if (!mark) return 'unread';
      const okZh = !row.zh || mark.zh_sha === row.zh.sha || !row.zh.sha;
      const okEn = !row.en || mark.en_sha === row.en.sha || !row.en.sha;
      return okZh && okEn ? 'read' : 'stale';
    }
    const isRead = (row) => readState(row) === 'read';
    const isStale = (row) => readState(row) === 'stale';
    // 计入进度 / 未读的段：当前视图下可阅读的正文段。
    const countable = (row) => window.ReadScope.readable(row, win.view);
    let filteredOut = false;
    const progress = () => ({ filteredOut, ...window.ReadScope.progress(win.data.rows, win.view, isRead),
      stale: window.ReadScope.count(win.data.rows, win.view, isStale) });
    const paraDiff = () => win.part('paraDiff');

    // 每窗口只预取仍在视口里的段，至多一个后台请求。点击复用已返回或正在进行的核验。
    const bases = new WeakMap();
    const visible = new Set();
    let busy = false;
    function readBase(el) {
      const pid = el.dataset.pid;
      const mark = store().readsOf(win.doc)[pid];
      const stamp = JSON.stringify(mark);
      let entry = bases.get(el);
      if (entry && entry.stamp === stamp) return entry;
      const docQ = win.doc !== 'main' ? '&doc=' + encodeURIComponent(win.doc) : '';
      entry = { stamp, hint: mark && mark.commit_sha };
      entry.promise = env.api(`papers/${win.pid}/read-base?para=${encodeURIComponent(pid)}${docQ}`)
        .then((d) => { entry.hint = d.base; return d; })
        .catch((err) => { if (bases.get(el) === entry) bases.delete(el); throw err; });
      bases.set(el, entry);
      return entry;
    }
    function prefetch() {
      if (busy || !visible.size) return;
      const el = visible.values().next().value;
      visible.delete(el);
      busy = true;
      readBase(el).promise.catch(() => {}).finally(() => { busy = false; prefetch(); });
    }
    const observer = window.IntersectionObserver && new IntersectionObserver((entries) => {
      for (const { target, isIntersecting } of entries) {
        if (isIntersecting && target.isConnected && isStale(win.rowOf(target))) visible.add(target);
        else visible.delete(target);
      }
      prefetch();
    }, { root: scroller });

    function updateReadState(el) {
      const row = win.rowOf(el);
      if (row.type !== 'block' || row.deleted) return;
      const state = readState(row);
      el.classList.toggle('is-read', state === 'read');
      el.classList.toggle('is-unread', state !== 'read' && countable(row));
      el.classList.toggle('is-stale', state === 'stale');
      // 已读不单独挂徽标（没有未读点就是读过了）；只有“读后有改动”值得提示。
      const badge = el.querySelector('.read-mark');
      badge.hidden = state !== 'stale';
      const clickable = badge.tagName === 'BUTTON';
      if (observer && clickable) {
        if (state === 'stale') observer.observe(el);
        else { observer.unobserve(el); visible.delete(el); bases.delete(el); }
      }
      if (state === 'stale') {
        const changed = window.DocRender.isChanged(row);
        badge.textContent = clickable ? (changed ? '读后有改动 · 本轮' : '读后有改动 · 之前轮次') : '读后有改动';
        badge.title = clickable
          ? `标记已读之后此段在${changed ? '本轮' : '之前轮次'}已修改，按未读计；点击查看标为已读时 → 现在的差异`
          : '标记已读之后此段已修改，按未读计';
        if (clickable) badge.setAttribute('aria-label', badge.title);
      } else {
        if (paraDiff()?.isOpen(el, 'read')) setReadDiff(el, false, { manual: true });
        badge.textContent = '已读';
        badge.title = '';
        badge.removeAttribute('aria-label');
      }
      el.querySelector('.act-read').textContent = { read: '取消已读', stale: '重新标为已读', unread: '标为已读' }[state];
    }
    function updateAll() {
      for (const el of win.rowEls()) if (el.classList.contains('block')) updateReadState(el);
    }

    // ---------------------------------------------------------------- 跳到未读
    // 出发点：有焦点段就以它为准，否则以窗口顶部第一段为准（向后找时算在内，向前找时不算）。
    function currentRowIndex(dir) {
      const els = win.rowEls();
      const top = scroller.getBoundingClientRect().top;
      const selected = win.selectedRow();
      if (selected?.getClientRects().length) return els.indexOf(selected);
      const i = els.findIndex((el) => !el.hidden && el.getClientRects().length && el.getBoundingClientRect().bottom > top + 4);
      if (i < 0) return -1;
      return dir > 0 ? i - 1 : i;
    }
    // 跳到沿 dir 下一个 want 为真的段：跳过读不到的缺失段与被筛选隐藏的段，到头循环；没有时返回 null。
    function jumpWhere(want, dir, fromIndex) {
      if (!env.isVisible(win.id)) return null;
      const els = win.rowEls();
      const from = fromIndex != null ? fromIndex : currentRowIndex(dir);
      const i = window.ReadScope.nextWhere(win.data.rows, win.view, want, from, dir, (row, k) => els[k].hidden);
      if (i < 0) return null;
      const el = win.reveal(els[i]);
      const box = scroller.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      // 上三分之一附近已能完整阅读时不挪动。长段尽可能多留正文空间。
      const target = Math.max(12, Math.min(box.height / 3, box.height - r.height - 12));
      const y = r.top - box.top;
      const near = y >= 8 && y <= target + 48 && r.bottom <= box.bottom - 8;
      win.scrollTo(el, near ? y : target);
      win.flash(el);
      return el;
    }
    function jumpUnread(dir, fromIndex) {
      if (!win.data) return null;
      const el = jumpWhere((row) => !isRead(row), dir, fromIndex);
      if (!el) env.toast(filteredOut ? '筛选内无未读' : '本视图下的段落已全部读完');
      return el;
    }
    // 逐段过读后有改动的段：跳到下一段，原位展开“标为已读时 → 现在”的差异。
    function jumpStale(dir = 1) {
      if (!win.data) return null;
      const el = jumpWhere(isStale, dir);
      const n = progress().stale;
      if (!el) { env.toast(n ? '没有可跳转的读后有改动段落（可能被筛选隐藏）' : '没有读后有改动的段落'); return null; }
      if (paraDiff()) setReadDiff(el, true, { manual: true });
      const hint = env.mode() === 'desk' ? '点段落右上角的“重新标为已读”或按 r / →' : '轻点段落，在操作条点“已读”';
      env.toast(`读后有改动 ${n} 段。看完差异后，${hint}`);
      return el;
    }

    async function toggleRead(el, read = !isRead(win.rowOf(el))) {
      const row = win.rowOf(el);
      const wasStale = isStale(row);
      try {
        await store().setRead(win.doc, row, read);
        if (wasStale) {
          const n = progress().stale;
          env.toast(n ? `还有 ${n} 段读后有改动` : '读后有改动的段落都已重新标为已读');
        }
        if (read && prefs().get('autoNextUnread', false) === true) jumpUnread(1, +el.dataset.index);
      } catch (err) { env.toast(err.message, true); }
    }

    async function markAll() {
      const { doc, data } = win;
      const review = store();
      if (review.marking.has(doc) || data.document.id !== doc) return;
      const rows = data.rows.filter((row) => countable(row) && !isRead(row));
      if (!rows.length) { env.toast('已全部读完'); return; }
      const stale = rows.filter(isStale).length;
      const detail = stale ? `，其中 ${stale} 段读后有改动` : '';
      if (!window.confirm(`将 ${rows.length} 段标为已读${detail}。范围为「${data.document.name}」当前语言视图的全文，不受筛选影响。确定继续？`)) return;
      review.marking.add(doc);
      try {
        const undo = await review.markAll(doc, rows);
        async function restore() {
          try {
            await undo();
            env.toast('已恢复原阅读进度');
          } catch (err) { env.toast(err.message, true, { label: '重试撤销', run: restore }); }
        }
        env.toast(`已将 ${rows.length} 段标为已读`, false, { label: '撤销', run: restore });
      } catch (err) { env.toast(err.message, true); }
      finally { review.marking.delete(doc); }
    }

    function toggleReadKey() {
      const el = win.currentRow();
      const row = el && win.rowOf(el);
      if (!row || !countable(row)) { env.toast('这一块不计已读'); return; }
      if (isRead(row)) { toggleRead(el, false); return; }
      if (paraDiff() && el.dataset.manualDiff === '1') { el.dataset.manualDiff = ''; paraDiff().set(el, 'base', false); }
      toggleRead(el, true);
    }

    // 读后对比：找标为已读时的版本，在段落原位显示读时 → 现在的差异；找不到时在说明处给出原因。
    function setReadDiff(el, on, { manual = false } = {}) {
      const svc = paraDiff();
      const want = on == null ? !svc.isOpen(el, 'read') : !!on;
      if (manual) el.dataset.manualReadDiff = want ? '1' : '';
      const entry = bases.get(el);
      const mark = store().readsOf(win.doc)[el.dataset.pid];
      const hint = entry && entry.stamp === JSON.stringify(mark) ? entry.hint : mark && mark.commit_sha;
      return svc.set(el, 'read', want, async () => {
        const d = await readBase(el).promise;
        const t = (v) => env.esc(env.fmtTime(v));
        const head = d.exact
          ? ''
          : `找不到标为已读时（${t(d.read_at)}）的那一版（当时有未提交改动、未记下版本），改为相对读之前最近一次提交` +
            `（${env.esc(String(d.base).slice(0, 7))}，${t(d.base_time)}）→ 现在，改动可能多于读后的改动`;
        return { base: d.base, head };
      }, hint);
    }
    const toggleReadDiff = (el) => setReadDiff(el, null, { manual: true });

    // 已读记录变了（任一窗口）：同一文档的窗口都更新标记与进度；有“未读”筛选时重新筛选。
    const off = env.on('review', (e) => {
      if (e.pid !== win.pid || e.kind !== 'reads' || e.doc !== win.doc || !win.data) return;
      // “未读”筛选可能清空列表。同步记录收缩后的 scrollTop，撤销时仍用清空前的段落定位。
      if (e.batch && win.root.querySelector('.row:not([hidden])')) win.keepPosition();
      updateAll();
      win.applyFilters();
      if (e.batch) win.restorePosition();
    });

    function disconnect() {
      if (observer) observer.disconnect();
      visible.clear();
    }

    return {
      provides: { reading: { countable, isRead, isStale, readState, toggleReadDiff, setReadDiff, progress } },
      load: () => store().loadReads(win.doc),
      afterFilter(visible, active) {
        const rows = win.data.rows;
        filteredOut = active && rows.some((r) => countable(r) && !isRead(r)) &&
          window.ReadScope.nextUnread(rows, win.view, isRead, -1, 1, (_, i) => !visible[i]) < 0;
        if (filteredOut) scroller.querySelector('.f-summary').append(' · 筛选内无未读');
      },
      menuItems() {
        if (win.data?.document.id !== win.doc) return [];
        const { read, total, stale } = progress();
        const items = [{ label: '全部标为已读', disabled: store().marking.has(win.doc) || read === total, run: markAll }];
        if (stale && env.mode() === 'tablet' && getComputedStyle(document.getElementById('stale-next')).display === 'none') {
          items.push({ label: `读后改 ${stale} · 下一段读后有改动`, run: () => jumpStale() });
        }
        return items;
      },
      rowBadges: () => (paraDiff() ? READ_MARK_BTN : READ_MARK),
      rowActions: () => READ_BTN,
      clicks: { '.act-read': (el) => toggleRead(el), '.act-readdiff': (el) => toggleReadDiff(el) },
      keys: { KeyU: () => jumpUnread(1), KeyP: () => jumpUnread(-1), KeyI: () => jumpStale(), 'Shift+KeyI': () => jumpStale(-1), KeyR: toggleReadKey },
      filters: [{
        key: 'unread', order: 10, control: { type: 'check', label: '未读' },
        test: (row) => countable(row) && !isRead(row), chip: () => '未读',
      }],
      rendered() { disconnect(); updateAll(); },
      viewChanged() { updateAll(); },
      destroy() { disconnect(); off(); },
    };
  }
})();
