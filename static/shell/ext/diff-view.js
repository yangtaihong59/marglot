// 文档扩展 diff-view（依赖后端插件 diff-rounds）：改动对比，每个阅读窗口一份。
// 段头“本轮新增 / 修改 / 删除”徽标与“对比”按钮；段内对比（在段落原位显示“某版本 → 现在”，key 为 base 本轮对比或
// read 读后对比，一段同时只显示一种）；服务 paraDiff（给已读扩展的“读后有改动”用）；阅读 ⋯ 里的对比基准、
// “展开改动对比”与筛选“本轮修改”；批注卡片的“改前 / 改后”。对比基准是窗口状态（base），各窗口独立。
'use strict';
(function () {
  const labelOf = (data, l) => window.DocRender.labelOf(data, l);
  const shortOf = (data, l) => ((data.profiles || {})[l] || {}).short || (l === 'zh' ? '中' : l === 'en' ? '英' : l);
  const DIFF_BTN = '<button class="btn ghost act-diff" type="button" aria-pressed="false" title="显示相对对比基准的改动">对比</button>';
  const READ_DIFF_BTN = '<button class="btn ghost act-diff" type="button" data-readdiff="1" aria-pressed="false" title="显示标为已读时 → 现在的改动">对比</button>';
  const isChanged = (row) => window.DocRender.isChanged(row);

  function badge(row, view) {
    const esc = window.Tiling.env.esc;
    if (row.deleted) return '<span class="badge del" title="对比基准中有、当前稿件已删除">本轮删除</span>';
    const ch = row.changed || {};
    const langs = Object.keys(ch).filter((l) => ch[l]);
    if (!langs.length) return '';
    const added = langs.every((l) => ch[l] === 'added');
    const removed = langs.every((l) => ch[l] === 'deleted');
    const which = langs.map((l) => shortOf(view.data, l)).join('');
    const label = added ? '本轮新增' : (removed ? '本轮删除' : '本轮修改');
    return `<span class="badge chg" title="相对对比基准 ${esc(view.data.header.base.ref)}">${label} · ${which}</span>`;
  }

  window.WmKeys.registerApp('KeyD', '当前段的对比：打开 / 关闭', { plugin: 'diff-view', keys: ['KeyD', 'ArrowLeft'] });
  window.WmKeys.registerApp('Shift+KeyD', '关闭本窗口全部对比', { plugin: 'diff-view' });
  window.Tiling.docExt('diff-view', { attach: (win) => diffPart(win) });

  function diffPart(win) {
    const { env } = win;
    const esc = env.esc;
    let showDiff = false;  // “展开改动对比”（显示选项，不是筛选；清除筛选时保留）
    const baseRef = () => win.base || win.data.header.base.ref;
    const reading = () => win.part('reading');
    const isStale = (row) => !!(reading() && reading().isStale(row));
    const isOpen = (el, key) => el.dataset.diff === key;
    const docQuery = () => (win.doc !== 'main' ? '&doc=' + encodeURIComponent(win.doc) : '');
    const paraDiff = (pid, base) => env.api(`papers/${win.pid}/para-diff?para=${encodeURIComponent(pid)}&base=${encodeURIComponent(base)}${docQuery()}`);

    // ---------------------------------------------------------------- 段内对比
    // 在各语言栏内放一份 .diff[data-key]（载入过的保留）。legend 只放读者需要的话（载入中、出错、基准不准的提醒），
    // 没有提示时省去说明行。diff 为空时下面照常显示正文。
    function fillDiff(el, key, legend, diff) {
      const row = win.rowOf(el);
      for (const cell of el.querySelectorAll('.cells > .cell:not(.live)')) {
        const lang = cell.dataset.lang;
        const rcell = row.cells && row.cells[lang];
        if (!rcell) continue;
        let div = cell.querySelector(`:scope > .diff[data-key="${key}"]`);
        if (!div) {
          div = document.createElement('div');
          div.className = 'diff';
          div.dataset.key = key;
          div.hidden = !isOpen(el, key);
          cell.appendChild(div);
        }
        const d = diff && diff[lang];
        const note = d ? legend : (legend || (diff ? '无改动' : ''));
        div.innerHTML = (note ? `<div class="diff-legend">${note}</div>` : '') + (d || rcell.html);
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
      if (btn) btn.setAttribute('aria-pressed', String(key === keyOf(el)));
      const mark = el.querySelector('.act-readdiff');
      if (mark) mark.setAttribute('aria-expanded', String(key === 'read'));
      tell();
    }
    const tell = () => win.part('livePreview')?.diffChanged();
    const keyOf = (el) => (!isChanged(win.rowOf(el)) && isStale(win.rowOf(el)) ? 'read' : 'base');  // “对比”按钮开合的是哪一种
    function setDiff(el, on) {
      if (on) {
        if (!hasDiff(el, 'base')) fillDiff(el, 'base', '', win.rowOf(el).diff || {});
        openDiff(el, 'base');
      } else if (isOpen(el, 'base')) openDiff(el, '');
    }
    // 本轮改过的段显示本轮对比；只是读后有改动的段显示读后对比。两者同一位置、同一渲染。
    function toggleRow(el) {
      const row = win.rowOf(el);
      if (keyOf(el) === 'read') { reading().toggleReadDiff(el); return; }
      if (!isChanged(row) && !el.classList.contains('has-bedit')) return;
      const on = !isOpen(el, 'base');
      el.dataset.manualDiff = on ? '1' : '';
      setDiff(el, on);
    }

    // 窗口键 d / ←：当前段开着对比就关，否则打开（本轮改过的段看本轮对比，只是读后有改动的段看读后对比）；Shift+D 全部关掉。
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
      if (!el.classList.contains('has-bedit') && (row.type !== 'block' || row.deleted || (!isChanged(row) && !isStale(row)))) { env.toast('这一段没有可对比的改动'); return; }
      toggleRow(el);
    }
    function closeAll() {
      const open = win.rowEls().filter((el) => el.dataset.diff);
      open.forEach(closeRow);
      env.toast(open.length ? `已关闭 ${open.length} 处对比` : '没有打开的对比');
    }

    // 服务 paraDiff：在段落原位开合“某版本 → 现在”的对比。load() 返回基准 base 和提示 head。
    async function setParaDiff(el, key, on, load, hint) {
      if (!on) { if (isOpen(el, key)) openDiff(el, ''); return false; }
      if (hasDiff(el, key)) { openDiff(el, key); return true; }
      fillDiff(el, key, '载入中…', null);
      openDiff(el, key);
      try {
        // 已读记录里的提交可提前请求，但只有指纹核验通过、基准一致才使用。
        const pid = el.dataset.pid;
        const pending = hint && paraDiff(pid, hint).catch(() => null);
        const { base, head } = await load();
        if (!el.isConnected) return false;
        const d = (hint === base && await pending) || await paraDiff(pid, base);
        if (!el.isConnected) return false;
        fillDiff(el, key, head, d.diff || {});
        readBases.set(el, { base, head });
        tell();
      } catch (err) {
        fillDiff(el, key, `<span class="warn">${esc(err.message)}</span>`, null);
      }
      return true;
    }

    // 服务 editDiff（给按块编辑的原位预览用）：预览要不要带修订标记、相对哪个基准，与这几行当前打开的对比完全一致。
    const readBases = new WeakMap();  // 行 → 读后对比用的 { base, head }
    const editDiff = {
      // 同一块源码的几行（标题没有自己的对比，跟着同块的段走）。没开对比、或读时版本还没找到时为 null。
      baseFor(els) {
        const el = els.find((x) => x.dataset.diff);
        if (el && el.dataset.diff === 'read') return readBases.get(el) || null;
        const b = win.data.header.base;
        return (el || showDiff) && !b.disabled && b.commit ? { base: b.commit, head: '' } : null;
      },
      // 没改过的段平时没有“对比”按钮；编辑时补上，编辑器关掉就撤走。
      editing(el, on) {
        const at = el.querySelector(':scope > .row-head .row-actions');
        const own = at?.querySelector('.act-diff');
        if (on && at && !own) {
          const btn = document.createElement('template');
          btn.innerHTML = DIFF_BTN;
          btn.content.firstChild.dataset.edit = '1';
          at.insertBefore(btn.content, at.querySelector('.act-source'));
        } else if (!on && own?.dataset.edit) { own.remove(); closeRow(el); }
      },
      // 文档重画前后：手动打开的对比接着开（换了基准就按新基准）。
      keep: (el) => (el.dataset.manualDiff === '1' ? 'base' : el.dataset.manualReadDiff === '1' ? 'read' : ''),
      reopen(el, key) {
        if (key === 'read' && isStale(win.rowOf(el))) reading().setReadDiff(el, true, { manual: true });
        else if (key) { el.dataset.manualDiff = '1'; setDiff(el, true); }
      },
    };

    // ---------------------------------------------------------------- 批注“改前 / 改后”：批注那一轮提交时（快照）与现在的差异
    function noteBase(note) {
      const r = env.review(win.pid).roundOf(note.round);
      return r && r.submitted_at ? (r.snapshot_sha || r.commit_sha || r.sync_tag) : '';
    }
    async function toggleNoteDiff(art, note) {
      let box = art.querySelector('.note-diff');
      const body = art.querySelector('.note-body');
      if (box) {
        box.hidden = !box.hidden;
        body.scrollTop = box.hidden ? 0 : body.scrollHeight;
        win.part('rail')?.syncFrame(art);
        return;
      }
      box = document.createElement('div');
      box.className = 'note-diff';
      box.textContent = '载入中…';
      body.appendChild(box);
      win.part('rail')?.syncFrame(art);
      body.scrollTop = body.scrollHeight;
      const base = noteBase(note);
      try {
        const d = await paraDiff(note.para_id, base);
        const parts = Object.keys(d.diff || {}).filter((l) => d.diff[l]).map((l) =>
          `<div class="nd-lang">${esc(labelOf(win.data, l))}</div><div class="diff">${d.diff[l]}</div>`);
        box.innerHTML = parts.join('') || '<div class="muted">该段自那一轮提交以来没有改动。</div>';
      } catch (err) {
        box.innerHTML = `<span class="warn">${esc(err.message)}</span>`;
      }
    }

    // ---------------------------------------------------------------- 显示组：对比基准、展开改动对比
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
    function displayOptions() {
      const base = win.data.header.base;
      return {
        order: 20,
        html: `<div class="set-row"><span class="set-label">对比基准</span><select class="base-select" aria-label="对比基准" title="“本轮修改”相对 ${esc(base.ref)}（${esc(base.short || '')}）">` +
          `<option value="${esc(base.ref)}">${esc(base.ref)}</option></select></div>` +
          `<label class="check set-row"><span>展开改动对比</span><input type="checkbox" class="f-diff"${showDiff ? ' checked' : ''}></label>`,
        async bind(box) {
          const sel = box.querySelector('.base-select');
          box.querySelector('.f-diff').addEventListener('change', (ev) => { showDiff = ev.target.checked; win.applyFilters(); });
          sel.addEventListener('change', () => {
            let value = sel.value;
            if (value === '__custom') value = (window.prompt('对比基准：输入 Git tag、分支或提交号', baseRef()) || '').trim();
            if (value && value !== baseRef()) {
              if (![...sel.options].some((o) => o.value === value)) sel.add(new Option(value, value), sel.lastElementChild);
              sel.value = value;
              sel.title = `“本轮修改”相对 ${value}`;
              win.setBase(value);
            } else sel.value = baseRef();
          });
          const refs = await env.api(`papers/${win.pid}/refs`).then((d) => d.options).catch(() => []);
          sel.innerHTML = baseOptions(refs);
          sel.value = baseRef();
        },
      };
    }

    // 筛选之后：勾了“展开改动对比”的展开全部改动段（含只是读后有改动的段）的对比，否则收起（手动点开的除外）。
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
      tell();
    }

    // 段落重新标为已读后，只因“读后有改动”而显示的对比按钮跟着隐藏（各窗口同步）。
    const off = env.on('review', (e) => {
      if (e.pid !== win.pid || e.kind !== 'reads' || e.doc !== win.doc || !win.data) return;
      for (const btn of win.root.querySelectorAll('.act-diff[data-readdiff]')) btn.hidden = !isStale(win.rowOf(btn.closest('.row')));
    });

    let warmTimer;
    function rendered() {
      clearTimeout(warmTimer);
      const data = win.data;
      const warm = () => {
        if (data === win.data && win.root.isConnected) {
          env.api(`papers/${win.pid}/diff-warm?doc=${encodeURIComponent(win.doc)}`).catch(() => {});
        }
      };
      warmTimer = setTimeout(() => {
        if (window.requestIdleCallback) window.requestIdleCallback(warm, { timeout: 1500 });
        else warm();
      }, 250);
    }

    return {
      rendered,
      provides: { paraDiff: { set: setParaDiff, isOpen }, editDiff },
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
        key: 'changed', order: 20,
        control: { type: 'select', label: '本轮修改', options: () => [['', '全部段落'], ['any', window.DocRender.isLegacy(win.data) ? '中英任一侧' : '任一语言'],
          ...window.DocRender.docLangs(win.data).map((l) => [l, `${labelOf(win.data, l)}有改动`])] },
        test: (row, v) => (v && v !== 'any' ? !!(row.changed && row.changed[v]) : isChanged(row)),
        chip: (v) => '本轮修改' + (v && v !== 'any' ? `（${labelOf(win.data, v)}）` : ''),
      }],
      displayOptions,
      afterFilter,
      destroy() { clearTimeout(warmTimer); off(); },
    };
  }
})();
