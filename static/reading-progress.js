// 内置插件 reading-progress（前端）：逐段已读（按段落指纹，读后有改动按未读计）、顶栏阅读进度环、
// 未读跳转（u / p 与按钮）、“标为已读”（段头插槽 para-head 与手机操作条插槽 pbar）、读完自动跳下一段、
// 筛选“未读”。已读数据存在批注库（/reads 接口，核心）。对其他插件提供 reading 服务（countable、isRead）。
// 插件关闭时进度环、未读跳转、相关设置与“标为已读”按钮都不存在。
(function () {
  'use strict';
  const READ_MARK = '<span class="badge read read-mark" hidden>已读</span>';
  const READ_BTN = '<button class="btn ghost act-read" type="button">标为已读</button>';
  const PBAR_READ = '<button id="pbar-read" type="button"><svg viewBox="0 0 20 20" width="19" height="19" aria-hidden="true"><circle cx="10" cy="10" r="7.25" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M6.75 10.25l2.25 2.25 4.25-4.75" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg><span class="pbar-label">已读</span></button>';

  window.Marglot.plugin('reading-progress', (ctx) => {
    const { $, S, UI, api, applyFilters, docQuery, headerOffset, pidOf, prefs, pulse, quietScroll, selectPara, syncPbar, toast } = ctx;
    let reads = {};
    UI.autoNext = prefs.get('autoNextUnread', false) === true;
    UI.hlUnread = prefs.get('hlUnread', true) !== false;

    function readState(row) {
      const mark = reads[pidOf(row)];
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
        reads = data.reads;
        updateReadState(el);
        updateProgress();
        ctx.countsChanged();
        if (S.filters.unread) applyFilters();
        if (read && UI.autoNext) {
          const next = jumpUnread(1, +el.dataset.index);
          // 手机：选中跟着跳到下一段，操作条留在拇指下，“读完一段点一下已读”可以连续进行。
          if (S.selRow === el) selectPara(next || null);
        }
      } catch (err) { toast(err.message, true); }
    }

    function setOpt(key, value, pref) { UI[key] = value; prefs.set(pref, value); ctx.applyUi(); }

    return {
      hotkeys: { u: () => jumpUnread(1), p: () => jumpUnread(-1) },
      keyHelp: [{ order: 70, keys: '<kbd>u</kbd> / <kbd>p</kbd>', text: '跳到下一段 / 上一段未读（跳过当前视图下读不到的缺失段，到头循环）' }],
      provides: { reading: { countable, isRead } },
      api: { readState, isRead, countable, updateReadState, updateProgress, jumpUnread, toggleRead },
      load: async ({ pid }) => { reads = (await api(`papers/${pid}/reads?${docQuery()}`)).reads; },
      rowBadges: () => READ_MARK,
      rowActions: () => READ_BTN,
      rowClicks: { '.act-read': (el) => toggleRead(el) },
      slots: { pbar: { html: PBAR_READ, order: 20 } },
      pbar(el, row) {
        const block = row && row.type === 'block' && !row.deleted;
        const btn = $('#pbar-read');
        btn.hidden = !block || !countable(row);
        const done = block && isRead(row);
        btn.classList.toggle('on', !!done);
        btn.querySelector('.pbar-label').textContent = done ? '取消已读' : '已读';
        btn.setAttribute('aria-label', done ? '取消已读' : '标为已读');
      },
      decorateRow: (el) => updateReadState(el),
      rendered: updateProgress,
      viewChanged() { if (S.doc) { S.jumpIndex = null; updateProgress(); } },
      applyUi() { document.body.classList.toggle('hl-unread', UI.hlUnread !== false); },
      filters: [{
        key: 'unread', order: 30,
        test: (row) => countable(row) && !isRead(row),
        chip: () => '未读',
        reset() { S.filters.unread = ''; $('#f-unread').checked = false; },
      }],
      mount() {
        $('#s-autonext').checked = UI.autoNext;
        $('#s-hlunread').checked = UI.hlUnread;
        $('#s-autonext').addEventListener('change', (ev) => setOpt('autoNext', ev.target.checked, 'autoNextUnread'));
        $('#s-hlunread').addEventListener('change', (ev) => setOpt('hlUnread', ev.target.checked, 'hlUnread'));
        $('#f-unread').addEventListener('change', (ev) => ctx.setFilter('unread', ev.target.checked || ''));
        for (const [id, dir] of [['#unread-prev', -1], ['#unread-next', 1], ['#act-unread-prev', -1], ['#act-unread-next', 1]]) {
          $(id).addEventListener('click', () => jumpUnread(dir));
        }
        $('#pbar-read').addEventListener('click', () => { if (S.selRow) toggleRead(S.selRow); });
      },
    };
  });
})();
