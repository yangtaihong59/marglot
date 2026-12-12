// 文档扩展 diff-view（依赖后端插件 diff-rounds）：改动对比，每个文档窗口一份。
// 段头“本轮新增 / 修改 / 删除”徽标与“对比”按钮；段内对比（在段落原位显示“某版本 → 现在”，key 为 base 本轮对比或
// read 读后对比，一段同时只显示一种）；服务 paraDiff（给已读扩展的“读后有改动”用）；筛选面板里的对比基准、
// “改动段落显示对比”与筛选“只看本轮改过的段落”；批注卡片的“改前 / 改后”。对比基准是窗口状态（base），各窗口独立。
'use strict';
(function () {
  const LANG_NAME = { zh: '中文', en: '英文' };
  const DIFF_BTN = '<button class="btn ghost act-diff" type="button" aria-pressed="false" title="显示相对对比基准的改动">对比</button>';
  const READ_DIFF_BTN = '<button class="btn ghost act-diff" type="button" data-readdiff="1" aria-pressed="false" title="显示标为已读时 → 现在的改动">对比</button>';
  const isChanged = (row) => window.DocRender.isChanged(row);

  function badge(row, view) {
    const esc = window.Tiling.env.esc;
    if (row.deleted) return '<span class="badge del" title="对比基准中有、当前稿件已删除">本轮删除</span>';
    const ch = row.changed || {};
    const langs = ['zh', 'en'].filter((l) => ch[l]);
    if (!langs.length) return '';
    const added = langs.every((l) => ch[l] === 'added');
    const removed = langs.every((l) => ch[l] === 'deleted');
    const which = langs.length === 2 ? '中英' : (langs[0] === 'zh' ? '中' : '英');
    const label = added ? '本轮新增' : (removed ? '本轮删除' : '本轮修改');
    return `<span class="badge chg" title="相对对比基准 ${esc(view.data.header.base.ref)}">${label} · ${which}</span>`;
  }

  window.WmKeys.registerApp('KeyD', '当前段的对比：打开 / 关闭', { plugin: 'diff-view' });
  window.WmKeys.registerApp('Shift+KeyD', '关闭本窗口全部对比', { plugin: 'diff-view' });
  window.Tiling.docExt('diff-view', { attach: (win) => diffPart(win) });

  function diffPart(win) {
    const { env } = win;
    const esc = env.esc;
    let showDiff = false;  // “改动段落显示对比”（显示选项，不是筛选；清除筛选时保留）
    const baseRef = () => win.data.header.base.ref;
    const reading = () => win.part('reading');
    const isStale = (row) => !!(reading() && reading().isStale(row));
    const isOpen = (el, key) => el.dataset.diff === key;
    const docQuery = () => (win.doc !== 'main' ? '&doc=' + encodeURIComponent(win.doc) : '');
    const paraDiff = (pid, base) => env.api(`papers/${win.pid}/para-diff?para=${encodeURIComponent(pid)}&base=${encodeURIComponent(base)}${docQuery()}`);

    // ---------------------------------------------------------------- 段内对比
    // 在各语言栏内放一份 .diff[data-key]（载入过的保留）。legend 只放读者需要的话（载入中、出错、基准不准的提醒），
    // 没有话也没有按钮时不出说明行；diff 为空时下面照常显示正文。
    // actions（按钮 HTML）只放一份：在看得见的那一栏（英文视图或缺中文时放英文栏，否则中文栏）的说明行末。
    function fillDiff(el, key, legend, diff, actions = '') {
      const row = win.rowOf(el);
      const home = win.view === 'en' || !row.zh ? 'en' : 'zh';
      for (const cell of el.querySelectorAll('.cells > .cell')) {
        const lang = cell.dataset.lang;
        if (!row[lang]) continue;
        let div = cell.querySelector(`:scope > .diff[data-key="${key}"]`);
        if (!div) {
          div = document.createElement('div');
          div.className = 'diff';
          div.dataset.key = key;
          div.hidden = !isOpen(el, key);
          cell.appendChild(div);
        }
        const d = diff && diff[lang];
        const tail = lang === home ? actions : '';
        const note = d ? legend : (legend || (diff ? '无改动' : ''));
        div.innerHTML = (note || tail ? `<div class="diff-legend">${note}${tail}</div>` : '') + (d || row[lang].html);
      }
      win.renderMath(el);
      const figs = env.exts.find((x) => x.figuresIn);
      if (figs) figs.figuresIn(win.scroller, el);
    }
    const hasDiff = (el, key) => !!el.querySelector(`.cells > .cell > .diff[data-key="${key}"]`);
    function openDiff(el, key) {
      el.dataset.diff = key;
      el.classList.toggle('view-diff', !!key);
      for (const div of el.querySelectorAll('.cells > .cell > .diff[data-key]')) div.hidden = div.dataset.key !== key;
      const btn = el.querySelector('.act-diff');
      if (btn) btn.setAttribute('aria-pressed', String(key === (isChanged(win.rowOf(el)) ? 'base' : 'read')));
      const mark = el.querySelector('.act-readdiff');
      if (mark) mark.setAttribute('aria-expanded', String(key === 'read'));
    }
    function setDiff(el, on) {
      if (on) {
        if (!hasDiff(el, 'base')) fillDiff(el, 'base', '', win.rowOf(el).diff || {});
        openDiff(el, 'base');
      } else if (isOpen(el, 'base')) openDiff(el, '');
    }
    // 本轮改过的段显示本轮对比；只是读后有改动的段显示读后对比。两者同一位置、同一渲染。
    function toggleRow(el) {
      const row = win.rowOf(el);
      if (!isChanged(row)) {
        if (isStale(row)) reading().toggleReadDiff(el);
        return;
      }
      const on = !isOpen(el, 'base');
      el.dataset.manualDiff = on ? '1' : '';
      setDiff(el, on);
    }

    // 窗口键 d：当前段开着对比就关，否则打开（本轮改过的段看本轮对比，只是读后有改动的段看读后对比）；Shift+D 全部关掉。
    function closeRow(el) {
      el.dataset.manualDiff = '';
      el.dataset.manualReadDiff = '';
      openDiff(el, '');
    }
    function toggleKey() {
      const el = win.currentRow();
      if (!el) return;
      if (el.dataset.diff) { closeRow(el); return; }
      const row = win.rowOf(el);
      if (row.type !== 'block' || row.deleted || (!isChanged(row) && !isStale(row))) { env.toast('这一段没有可对比的改动'); return; }
      toggleRow(el);
    }
    function closeAll() {
      const open = win.rowEls().filter((el) => el.dataset.diff);
      open.forEach(closeRow);
      env.toast(open.length ? `已关闭 ${open.length} 处对比` : '没有打开的对比');
    }

    // 服务 paraDiff：在段落原位开合“某版本 → 现在”的对比。load() 返回 { base, head, actions }（head 为说明，actions 为说明行末的按钮，HTML）。
    async function setParaDiff(el, key, on, load) {
      if (!on) { if (isOpen(el, key)) openDiff(el, ''); return false; }
      if (hasDiff(el, key)) { openDiff(el, key); return true; }
      fillDiff(el, key, '载入中…（首次需要按当时的版本解析稿件，约数秒）', null);
      openDiff(el, key);
      try {
        const { base, head, actions } = await load();
        const d = await paraDiff(el.dataset.pid, base);
        fillDiff(el, key, head, d.diff || {}, actions);
      } catch (err) {
        fillDiff(el, key, `<span class="warn">${esc(err.message)}</span>`, null);
      }
      return true;
    }

    // ---------------------------------------------------------------- 批注“改前 / 改后”：批注那一轮提交时（快照）与现在的差异
    function noteBase(note) {
      const r = env.review(win.pid).roundOf(note.round);
      return r && r.submitted_at ? (r.snapshot_sha || r.commit_sha || r.sync_tag) : '';
    }
    async function toggleNoteDiff(art, note) {
      let box = art.querySelector('.note-diff');
      if (box) { box.hidden = !box.hidden; return; }
      box = document.createElement('div');
      box.className = 'note-diff';
      box.textContent = '载入中…（首次需要按当时的提交解析稿件，约数秒）';
      art.appendChild(box);
      const base = noteBase(note);
      try {
        const d = await paraDiff(note.para_id, base);
        const parts = ['zh', 'en'].filter((l) => d.diff && d.diff[l]).map((l) =>
          `<div class="nd-lang">${LANG_NAME[l]}</div><div class="diff">${d.diff[l]}</div>`);
        box.innerHTML = parts.join('') || '<div class="muted">该段自那一轮提交以来没有改动。</div>';
      } catch (err) {
        box.innerHTML = `<span class="warn">${esc(err.message)}</span>`;
      }
    }

    // ---------------------------------------------------------------- 面板：对比基准、改动段落显示对比
    function baseOptions(refs) {
      const base = win.data.header.base;
      const groups = new Map();
      for (const o of refs) {
        if (!groups.has(o.group)) groups.set(o.group, []);
        groups.get(o.group).push(o);
      }
      let html = refs.some((o) => o.ref === base.ref) ? '' : `<option value="${esc(base.ref)}">${esc(base.ref)}</option>`;
      for (const [group, options] of groups) {
        html += `<optgroup label="${esc(group)}">` + options.map((o) =>
          `<option value="${esc(o.ref)}"${o.available ? '' : ' disabled'}>${esc(o.label)}</option>`).join('') + '</optgroup>';
      }
      return html + '<option value="__custom">其他 ref…</option>';
    }
    function panel() {
      const base = win.data.header.base;
      return {
        order: 20,
        html: '<h4>对比</h4>' +
          `<div class="set-row"><span class="set-label">对比基准</span><select class="base-select" aria-label="对比基准" title="“本轮修改”相对 ${esc(base.ref)}（${esc(base.short || '')}）">` +
          `<option value="${esc(base.ref)}">${esc(base.ref)}</option></select></div>` +
          `<label class="check set-row"><span>改动段落显示对比</span><input type="checkbox" class="f-diff"${showDiff ? ' checked' : ''}></label>`,
        async bind(box) {
          const sel = box.querySelector('.base-select');
          box.querySelector('.f-diff').addEventListener('change', (ev) => { showDiff = ev.target.checked; win.applyFilters(); });
          sel.addEventListener('change', () => {
            let value = sel.value;
            if (value === '__custom') value = (window.prompt('对比基准：输入 Git tag、分支或提交号', baseRef()) || '').trim();
            if (value && value !== baseRef()) win.setBase(value);
            else sel.value = baseRef();
          });
          const refs = await env.api(`papers/${win.pid}/refs`).then((d) => d.options).catch(() => []);
          sel.innerHTML = baseOptions(refs);
          sel.value = baseRef();
        },
      };
    }

    // 筛选之后：勾了“改动段落显示对比”的展开全部改动段（含只是读后有改动的段）的对比，否则收起（手动点开的除外）。
    function afterFilter() {
      for (const el of win.rowEls()) {
        const row = win.rowOf(el);
        if (row.type !== 'block' || row.deleted) continue;
        if (isChanged(row)) {
          if (showDiff) setDiff(el, true);
          else if (el.dataset.manualDiff !== '1') setDiff(el, false);
        } else if (isStale(row)) {
          if (showDiff) { if (!el.hidden) reading().setReadDiff(el, true); } else if (el.dataset.manualReadDiff !== '1') reading().setReadDiff(el, false);
        }
      }
    }

    // 段落重新标为已读后，只因“读后有改动”而显示的对比按钮跟着隐藏（各窗口同步）。
    const off = env.on('review', (e) => {
      if (e.pid !== win.pid || e.kind !== 'reads' || e.doc !== win.doc || !win.data) return;
      for (const btn of win.root.querySelectorAll('.act-diff[data-readdiff]')) btn.hidden = !isStale(win.rowOf(btn.closest('.row')));
    });

    return {
      provides: { paraDiff: { set: setParaDiff, isOpen } },
      rowBadges: badge,
      rowActions: (row) => (isChanged(row) ? DIFF_BTN : (isStale(row) ? READ_DIFF_BTN : '')),
      clicks: { '.act-diff': (el) => toggleRow(el) },
      keys: { KeyD: toggleKey, 'Shift+KeyD': closeAll },
      noteActions(note) {
        const base = noteBase(note);
        return `<button class="link act-ndiff" type="button"${base ? '' : ' disabled'} title="${base ? `该段在第 ${note.round} 轮提交时（${esc(String(base).slice(0, 8))}）与现在的差异` : '本轮尚未提交，没有可对比的快照'}">改前 / 改后</button>`;
      },
      noteClicks: { '.act-ndiff': toggleNoteDiff },
      filters: [{
        key: 'changed', order: 10,
        control: { type: 'select', label: '只看本轮改过的段落', options: [['', '不筛选'], ['any', '中英任一侧'], ['zh', '仅中文改动'], ['en', '仅英文改动']] },
        test: (row, v) => (v === 'zh' || v === 'en' ? !!(row.changed && row.changed[v]) : isChanged(row)),
        chip: (v) => '只看本轮改过的段落' + (v === 'zh' || v === 'en' ? `（仅${LANG_NAME[v]}）` : ''),
      }],
      panel,
      afterFilter,
      destroy: off,
    };
  }
})();
