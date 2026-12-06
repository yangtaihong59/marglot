// 内置插件 diff-view（前端，依赖后端插件 diff-rounds）：改动对比的界面。
// 段头的“本轮新增 / 修改 / 删除”徽标与“对比”按钮（插槽 para-head）、手机段落操作条的“对比”（插槽 pbar）、
// 设置里的对比基准下拉与“改动段落显示对比”“只看本轮改过的段落”（筛选 changed）、信息栏的对比基准一行、
// 服务 paraDiff（段落下方显示“某版本 → 现在”的对比框，供“读后有改动”等使用）、
// 批注卡片的“改前 / 改后”。行数据里的 changed / diff / deleted 由核心按 diff-rounds 给的基准算好。
(function () {
  'use strict';
  const DIFF_BTN = '<button class="btn ghost act-diff" type="button" aria-pressed="false" title="显示相对对比基准的改动">对比</button>';
  const READ_DIFF_BTN = '<button class="btn ghost act-diff" type="button" data-readdiff="1" aria-pressed="false" title="显示标为已读时 → 现在的改动">对比</button>';
  const PBAR_DIFF = '<button id="pbar-diff" type="button" aria-pressed="false"><svg viewBox="0 0 20 20" width="19" height="19" aria-hidden="true"><path d="M7 3.75v5.5M4.25 6.5h5.5M4.25 14.5h5.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M12.5 4.5 16 16" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg><span>对比</span></button>';

  window.Marglot.plugin('diff-view', (ctx) => {
    const { $, S, api, esc, isChanged, LANG_NAME, docQuery, roundOf, relayout, renderMath, syncPbar } = ctx;
    let showDiff = false;  // “改动段落显示对比”（显示选项，不是筛选；清除筛选时保留）
    let refOptions = [];
    const baseRef = () => S.doc.header.base.ref;
    const reading = () => ctx.service('reading');
    const isStale = (row) => !!(reading() && reading().isStale(row));
    const isParaDiffOpen = (el, key) => {
      const box = el.querySelector(`:scope > .para-diff[data-key="${key}"]`);
      return !!(box && !box.hidden);
    };
    // B 类段（仅相对读时有改动）的“对比”按钮与手机底栏按钮跟着读后差异框同步按下态。
    function syncReadDiffBtn(el) {
      const row = S.doc && S.doc.rows[+el.dataset.index];
      if (!row || isChanged(row)) return;
      const btn = el.querySelector('.act-diff');
      if (btn) btn.setAttribute('aria-pressed', String(isParaDiffOpen(el, 'read')));
      if (el === S.selRow) syncPbar();
    }

    function badge(row) {
      if (row.deleted) return '<span class="badge del" title="对比基准中有、当前稿件已删除">本轮删除</span>';
      const ch = row.changed || {};
      const langs = ['zh', 'en'].filter((l) => ch[l]);
      if (!langs.length) return '';
      const added = langs.every((l) => ch[l] === 'added');
      const removed = langs.every((l) => ch[l] === 'deleted');
      const which = langs.length === 2 ? '中英' : (langs[0] === 'zh' ? '中' : '英');
      const label = added ? '本轮新增' : (removed ? '本轮删除' : '本轮修改');
      return `<span class="badge chg" title="相对对比基准 ${esc(baseRef())}">${label} · ${which}</span>`;
    }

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
          ? `<div class="diff-legend">相对 ${esc(baseRef())}：<del class="d">删去</del> <ins class="d">新增</ins></div>${d}`
          : `<div class="diff-legend">相对 ${esc(baseRef())} 无改动</div>${row[lang].html}`;
        cell.appendChild(div);
      }
      renderMath(el);
    }
    function setDiff(el, on) {
      if (on) ensureDiff(el);
      el.classList.toggle('view-diff', on);
      const btn = el.querySelector('.act-diff');
      if (btn) btn.setAttribute('aria-pressed', String(on));
      relayout();
    }
    function toggleRow(el) {
      const row = S.doc.rows[+el.dataset.index];
      // B 类段复用读后差异框，A 类段保持行内本轮对比。
      if (!isChanged(row)) {
        const r = reading();
        if (r && r.isStale(row)) r.toggleReadDiff(el);
        return;
      }
      const on = !el.classList.contains('view-diff');
      el.dataset.manualDiff = on ? '1' : '';
      setDiff(el, on);
    }

    // ---- 对比基准
    async function loadRefs() {
      try { refOptions = (await api(`papers/${S.pid}/refs`)).options; } catch { refOptions = []; }
      fillBaseSelect();
    }
    function fillBaseSelect() {
      const sel = $('#base-select');
      const base = S.doc.header.base;
      const groups = new Map();
      let found = false;
      for (const o of refOptions) {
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

    // ---- 批注“改前 / 改后”：该段在批注那一轮提交时（快照）与现在的差异
    function noteBase(note) {
      const r = roundOf(note.round);
      return r && r.submitted_at ? (r.snapshot_sha || r.commit_sha || r.sync_tag) : '';
    }
    async function toggleNoteDiff(noteEl, note) {
      let box = noteEl.querySelector('.note-diff');
      if (box) { box.hidden = !box.hidden; relayout(); return; }
      box = document.createElement('div');
      box.className = 'note-diff';
      box.textContent = '载入中…（首次需要按当时的提交解析稿件，约数秒）';
      noteEl.appendChild(box);
      relayout();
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
      relayout();
    }

    // 服务 paraDiff：在段落正文下方开合一个对比框（与批注“改前 / 改后”同一组件）。
    // load() 返回 { base, head }：base 为对比的版本，head 为框顶的说明（HTML）；抛错时框里显示错误。
    async function setParaDiff(el, key, on, load) {
      let box = el.querySelector(`:scope > .para-diff[data-key="${key}"]`);
      if (box) {
        if (box.hidden !== !on) {
          box.hidden = !on;
          if (key === 'read') syncReadDiffBtn(el);
          relayout();
        }
        return !box.hidden;
      }
      if (!on) return false;
      box = document.createElement('div');
      box.className = 'note-diff para-diff';
      box.dataset.key = key;
      box.textContent = '载入中…（首次需要按当时的版本解析稿件，约数秒）';
      const anchor = el.querySelector(':scope > .notes');
      el.insertBefore(box, anchor);
      if (key === 'read') syncReadDiffBtn(el);
      relayout();
      const pid = el.dataset.pid;
      try {
        const { base, head } = await load();
        const d = await api(`papers/${S.pid}/para-diff?para=${encodeURIComponent(pid)}&base=${encodeURIComponent(base)}&${docQuery()}`);
        const parts = ['zh', 'en'].filter((l) => d.diff && d.diff[l]).map((l) =>
          `<div class="nd-lang">${LANG_NAME[l]}</div><div class="diff">${d.diff[l]}</div>`);
        box.innerHTML = `<div class="nd-head">${head}：<del class="d">删去</del> <ins class="d">新增</ins></div>` +
          (parts.join('') || '<div class="muted">该段与那一版相比没有改动。</div>');
        renderMath(box);
      } catch (err) {
        box.innerHTML = `<span class="warn">${esc(err.message)}</span>`;
      }
      if (key === 'read') syncReadDiffBtn(el);
      relayout();
      return !box.hidden;
    }
    const toggleParaDiff = (el, key, load) => setParaDiff(el, key, !isParaDiffOpen(el, key), load);

    // 筛选“只看本轮改过的段落”：值为 'any'（中英任一侧）、'zh' 或 'en'；空为关闭。
    const changedValue = () => ($('#f-changed').checked ? ($('#f-changed-side').value || 'any') : '');

    return {
      provides: { paraDiff: { toggle: toggleParaDiff, set: setParaDiff } },
      rowBadges: badge,
      rowActions: (row) => (row.deleted ? '' : (isChanged(row) ? DIFF_BTN : (isStale(row) ? READ_DIFF_BTN : ''))),
      rowClicks: { '.act-diff': (el) => toggleRow(el) },
      slots: { pbar: { html: PBAR_DIFF, order: 30 } },
      pbar(el, row) {
        const btn = $('#pbar-diff');
        const block = row && row.type === 'block' && !row.deleted;
        const changed = block && isChanged(row);
        const staleOnly = block && !changed && isStale(row);
        btn.hidden = !(changed || staleOnly);
        btn.setAttribute('aria-pressed', String(changed ? el.classList.contains('view-diff') : (staleOnly && isParaDiffOpen(el, 'read'))));
      },
      // B 类段被重新标为已读后，隐藏只因“读后有改动”而显示的对比按钮。
      countsChanged() {
        const r = reading();
        if (!r || !S.doc) return;
        for (const btn of document.querySelectorAll('#doc .act-diff[data-readdiff]')) {
          const el = btn.closest('.row');
          const row = el && S.doc.rows[+el.dataset.index];
          btn.hidden = !(row && r.isStale(row));
        }
      },
      noteActions(note) {
        const base = noteBase(note);
        return `<button class="link act-ndiff" type="button"${base ? '' : ' disabled'} title="${base ? `该段在第 ${note.round} 轮提交时（${esc(String(base).slice(0, 8))}）与现在的差异` : '本轮尚未提交，没有可对比的快照'}">改前 / 改后</button>`;
      },
      noteClicks: { '.act-ndiff': toggleNoteDiff },
      metaLines: (doc) => (doc.header.base.disabled ? []
        : [{ order: 30, html: `对比基准 <code>${esc(doc.header.base.ref)}</code>${doc.header.base.short ? `（${esc(doc.header.base.short)}）` : ''}` }]),
      docLoaded: () => { loadRefs(); },
      filters: [{
        key: 'changed', order: 10,
        test: (row, v) => (v === 'zh' || v === 'en' ? !!(row.changed && row.changed[v]) : isChanged(row)),
        chip: (v) => '只看本轮改过的段落' + (v === 'zh' || v === 'en' ? `（仅${v === 'zh' ? '中文' : '英文'}）` : ''),
        reset(all) {
          $('#f-changed').checked = false;
          if (all) $('#f-changed-side').value = '';
          S.filters.changed = '';
        },
      }],
      // 筛选之后：勾了“改动段落显示对比”的展开全部改动段（含仅相对读时有改动的 B 类段）的对比，否则收起（手动点开的除外）。
      filtered() {
        const r = reading();
        S.rowEls.forEach((el) => {
          const row = S.doc.rows[+el.dataset.index];
          if (row.type !== 'block' || row.deleted) return;
          if (isChanged(row)) {
            if (showDiff) setDiff(el, true);
            else if (el.dataset.manualDiff !== '1') setDiff(el, false);
          } else if (r && r.isStale(row)) {
            if (showDiff) { if (!el.hidden) r.setReadDiff(el, true); }
            else if (el.dataset.manualReadDiff !== '1') r.setReadDiff(el, false);
          }
        });
      },
      mount() {
        $('#f-diff').addEventListener('change', (ev) => { showDiff = ev.target.checked; if (S.doc) ctx.applyFilters(); });
        $('#f-changed').addEventListener('change', () => ctx.setFilter('changed', changedValue()));
        $('#f-changed-side').addEventListener('change', () => ctx.setFilter('changed', changedValue()));
        $('#pbar-diff').addEventListener('click', () => {
          const el = S.selRow;
          if (!el) return;
          toggleRow(el);
          syncPbar();
        });
        $('#base-select').addEventListener('change', (ev) => {
          let value = ev.target.value;
          if (value === '__custom') {
            value = (window.prompt('对比基准：输入 Git tag、分支或提交号', baseRef()) || '').trim();
            if (!value) { fillBaseSelect(); return; }
          }
          ctx.setBase(value);
        });
      },
    };
  });
})();
