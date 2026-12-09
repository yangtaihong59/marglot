// 文档扩展 reading-progress（已读数据在批注库的 /reads 接口）：逐段已读（按段落指纹，读后有改动按未读计）、
// “标为已读”、未读标记、“读后有改动”徽标（有改动对比扩展时可点，原位显示标为已读时 → 现在的差异）、
// 窗口键 u / p 跳到下一段 / 上一段未读、读完自动跳下一段（设置项）、筛选“未读”，并把阅读进度交给顶栏。
// 每个文档窗口一份；已读记录由同一论文的窗口共用（review.js），一个窗口标了已读，同一文档的其他窗口一起更新。
// 进度与跳转的纯函数在 static/readscope.js。
'use strict';
(function () {
  const READ_MARK = '<span class="badge read read-mark" hidden>已读</span>';
  const READ_MARK_BTN = '<button type="button" class="badge read read-mark act-readdiff" aria-expanded="false" hidden>已读</button>';
  const READ_BTN = '<button class="btn ghost act-read" type="button">标为已读</button>';
  const pidOf = (row) => row.id || row.key;
  const prefs = () => window.Tiling.env.prefs;

  window.Tiling.docExt('reading-progress', { attach: (win) => readingPart(win) });

  function readingPart(win) {
    const { env, scroller } = win;
    const store = () => env.review(win.pid);
    let jumpPid = null;   // 上次跳到的段（按段落编号记，正文重绘后下标会变）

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
    const progress = () => window.ReadScope.progress(win.data.rows, win.view, isRead);
    const paraDiff = () => win.part('paraDiff');

    function updateReadState(el) {
      const row = win.rowOf(el);
      if (row.type !== 'block' || row.deleted) return;
      const state = readState(row);
      el.classList.toggle('is-read', state === 'read');
      el.classList.toggle('is-unread', state !== 'read' && countable(row));
      // 已读不单独挂徽标（没有未读点就是读过了）；只有“读后有改动”值得提示。
      const badge = el.querySelector('.read-mark');
      badge.hidden = state !== 'stale';
      const clickable = badge.tagName === 'BUTTON';
      if (state === 'stale') {
        const changed = window.DocRender.isChanged(row);
        badge.textContent = clickable ? (changed ? '读后有改动 · 本轮' : '读后有改动 · 之前轮次') : '读后有改动';
        badge.title = clickable
          ? `标记已读之后此段在${changed ? '本轮' : '之前轮次'}已修改，按未读计；点击查看标为已读时 → 现在的差异`
          : '标记已读之后此段已修改，按未读计';
        if (clickable) badge.setAttribute('aria-label', badge.title);
      } else {
        badge.textContent = '已读';
        badge.title = '';
        badge.removeAttribute('aria-label');
      }
      el.querySelector('.act-read').textContent = state === 'read' ? '取消已读' : '标为已读';
    }
    function updateAll() {
      for (const el of win.rowEls()) if (el.classList.contains('block')) updateReadState(el);
      env.emit('progress', win.id);
    }

    // ---------------------------------------------------------------- 跳到未读
    // 出发点：上次跳到的段还在窗口里就以它为准，否则以窗口顶部第一段为准（向后找时算在内，向前找时不算）。
    function currentRowIndex(dir) {
      const els = win.rowEls();
      const top = scroller.getBoundingClientRect().top;
      const bottom = scroller.getBoundingClientRect().bottom;
      if (jumpPid != null) {
        const el = els.find((x) => x.dataset.pid === jumpPid);
        if (el && el.getClientRects().length) { const r = el.getBoundingClientRect(); if (r.top < bottom && r.bottom > top) return els.indexOf(el); }
      }
      const i = els.findIndex((el) => !el.hidden && el.getClientRects().length && el.getBoundingClientRect().bottom > top + 4);
      if (i < 0) return -1;
      return dir > 0 ? i - 1 : i;
    }
    // 跳过读不到的缺失段与被筛选隐藏的段，到头循环；全部读完时提示。
    function jumpUnread(dir, fromIndex) {
      if (!win.data) return null;
      const els = win.rowEls();
      const from = fromIndex != null ? fromIndex : currentRowIndex(dir);
      const i = window.ReadScope.nextUnread(win.data.rows, win.view, isRead, from, dir, (row, k) => els[k].hidden);
      if (i < 0) {
        const p = progress();
        env.toast(p.read >= p.total ? '本视图下的段落已全部读完' : '没有可跳转的未读段落（可能被筛选隐藏）');
        return null;
      }
      const el = win.reveal(els[i]);
      jumpPid = el.dataset.pid;
      win.scrollTo(el, 12);
      win.flash(el);
      const p = progress();
      env.toast(`未读 ${p.total - p.read} 段 · 已读 ${p.read}/${p.total}`);
      return el;
    }

    async function toggleRead(el) {
      const row = win.rowOf(el);
      const read = !isRead(row);
      try {
        await store().setRead(win.doc, row, read);
        if (read && prefs().get('autoNextUnread', false) === true) jumpUnread(1, +el.dataset.index);
      } catch (err) { env.toast(err.message, true); }
    }

    // 读后对比：找标为已读时的版本，在段落原位显示读时 → 现在的差异；找不到时在说明处给出原因。
    function setReadDiff(el, on, { manual = false } = {}) {
      const svc = paraDiff();
      const want = on == null ? !svc.isOpen(el, 'read') : !!on;
      if (manual) el.dataset.manualReadDiff = want ? '1' : '';
      return svc.set(el, 'read', want, async () => {
        const docQ = win.doc !== 'main' ? '&doc=' + encodeURIComponent(win.doc) : '';
        const d = await env.api(`papers/${win.pid}/read-base?para=${encodeURIComponent(el.dataset.pid)}${docQ}`);
        const t = (v) => env.esc(env.fmtTime(v));
        const head = d.exact
          ? `标为已读时（${t(d.read_at)}）→ 现在`
          : `找不到标为已读时（${t(d.read_at)}）的那一版（当时有未提交改动、未记下版本），改为相对读之前最近一次提交` +
            `（${env.esc(String(d.base).slice(0, 7))}，${t(d.base_time)}）→ 现在，改动可能多于读后的改动`;
        return { base: d.base, head };
      });
    }
    const toggleReadDiff = (el) => setReadDiff(el, null, { manual: true });

    // 已读记录变了（任一窗口）：同一文档的窗口都更新标记与进度；有“未读”筛选时重新筛选。
    const off = env.on('review', (e) => {
      if (e.pid !== win.pid || e.kind !== 'reads' || e.doc !== win.doc || !win.data) return;
      updateAll();
      win.applyFilters();
    });

    return {
      provides: { reading: { countable, isRead, isStale, readState, toggleReadDiff, setReadDiff, progress } },
      load: () => store().loadReads(win.doc),
      rowBadges: () => (paraDiff() ? READ_MARK_BTN : READ_MARK),
      rowActions: () => READ_BTN,
      clicks: { '.act-read': (el) => toggleRead(el), '.act-readdiff': (el) => toggleReadDiff(el) },
      keys: { KeyU: () => jumpUnread(1), KeyP: () => jumpUnread(-1) },
      filters: [{
        key: 'unread', order: 30, control: { type: 'check', label: '未读' },
        test: (row) => countable(row) && !isRead(row), chip: () => '未读',
      }],
      rendered() { jumpPid = null; updateAll(); },
      viewChanged() { jumpPid = null; updateAll(); },
      destroy: off,
    };
  }
})();
