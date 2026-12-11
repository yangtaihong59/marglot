// 文档窗口的筛选：标题栏的“筛选”按钮打开本窗口的面板（各部分的显示选项 + 段落筛选），有筛选时窗口顶部出现
// 可去掉的小标签与“显示 x/y 段”。筛选条件由各部分声明（filters：{ key, order, control, chip, test }），
// 面板里的其他选项（批注显示、对比基准、改动段落显示对比……）由各部分的 panel() 给出。
'use strict';
(function () {
  const LEVEL = { part: 0, chapter: 1, section: 2, subsection: 3, subsubsection: 4 };
  const FUNNEL = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M2.5 3.5h11l-4.2 5v4l-2.6 1.2V8.5z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>';

  // 每个标题管到下一个同级或更高级标题之前。
  const scopeCache = new WeakMap();
  function scopesOf(rows) {
    if (scopeCache.has(rows)) return scopeCache.get(rows);
    const scopes = rows.map((row, i) => {
      if (row.type !== 'heading') return null;
      const level = LEVEL[row.level] ?? 9;
      let end = rows.length;
      for (let j = i + 1; j < rows.length; j += 1) {
        if (rows[j].type === 'heading' && (LEVEL[rows[j].level] ?? 9) <= level) { end = j; break; }
      }
      return [i + 1, end];
    });
    scopeCache.set(rows, scopes);
    return scopes;
  }

  window.DocFilter = function DocFilter(win, parts) {
    const { env, host } = win;
    const esc = env.esc;
    const defs = parts.flatMap((p) => p.filters || []).sort((a, b) => a.order - b.order);
    const values = Object.fromEntries(defs.map((f) => [f.key, '']));
    const chipsBox = win.scroller.querySelector('.doc-chips');
    host.tools.insertAdjacentHTML('beforeend', `<button type="button" class="ib f-btn" aria-pressed="false" aria-expanded="false" title="显示与筛选" aria-label="显示与筛选">${FUNNEL}</button>`);
    const btn = host.tools.querySelector('.f-btn');
    let panelEl = null;

    // ---------------------------------------------------------------- 应用筛选
    const isActive = () => defs.some((f) => !!values[f.key]);
    const matches = (row) => defs.every((f) => !values[f.key] || f.test(row, values[f.key]));

    function apply() {
      const rows = win.data.rows;
      const active = isActive();
      const scopes = scopesOf(rows);
      const visible = rows.map((row) => row.type === 'block' && (!active || matches(row)));
      rows.forEach((row, i) => {
        if (row.type !== 'heading') return;
        if (!active) { visible[i] = true; return; }
        const [start, end] = scopes[i];
        let any = matches(row) && !!(row.id || window.DocRender.isChanged(row));
        for (let j = start; j < end && !any; j += 1) if (rows[j].type === 'block' && visible[j]) any = true;
        visible[i] = any;
      });
      win.rowEls().forEach((el) => { el.hidden = !visible[+el.dataset.index]; });
      const blocks = rows.filter((r) => r.type === 'block').length;
      const shown = rows.filter((r, i) => r.type === 'block' && visible[i]).length;
      renderChips(active ? `显示 ${shown}/${blocks} 段` : '');
      btn.setAttribute('aria-pressed', String(active));
      if (panelEl) panelEl.querySelector('.f-count').textContent = active ? `显示 ${shown}/${blocks} 段` : '';
      for (const p of parts) if (p.afterFilter) p.afterFilter(visible, active);
    }

    function set(key, value) {
      values[key] = value || '';
      apply();
    }

    // ---------------------------------------------------------------- 小标签
    function renderChips(summary) {
      const on = defs.filter((f) => values[f.key]);
      chipsBox.hidden = !on.length;
      chipsBox.innerHTML = on.map((f) => `<span class="chip-f" data-filter="${esc(f.key)}">${esc(f.chip(values[f.key]))}` +
        `<button type="button" aria-label="取消筛选：${esc(f.chip(values[f.key]))}">×</button></span>`).join('') +
        `<span class="f-summary">${esc(summary)}</span>`;
    }
    chipsBox.addEventListener('click', (ev) => {
      const chip = ev.target.closest('.chip-f');
      if (chip && ev.target.closest('button')) { set(chip.dataset.filter, ''); syncPanel(); }
    });

    // ---------------------------------------------------------------- 面板
    function controlHtml(f) {
      const c = f.control;
      if (c.type === 'check') return `<label class="check set-row"><span>${esc(c.label)}</span><input type="checkbox" data-f="${esc(f.key)}"></label>`;
      const opts = c.options.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('');
      return `<div class="set-row"><span class="set-label">${esc(c.label)}</span><select data-f="${esc(f.key)}" aria-label="${esc(c.label)}">${opts}</select></div>`;
    }
    // 控件反映当前值（小标签去掉条件后同步）。
    function syncPanel() {
      if (!panelEl) return;
      panelEl.querySelectorAll('[data-f]').forEach((el) => {
        if (el.type === 'checkbox') el.checked = !!values[el.dataset.f];
        else el.value = values[el.dataset.f];
      });
    }
    function openPanel() {
      const sections = parts.filter((p) => p.panel).map((p) => p.panel()).sort((a, b) => a.order - b.order);
      panelEl = document.createElement('div');
      panelEl.className = 'doc-panel';
      panelEl.setAttribute('role', 'dialog');
      panelEl.setAttribute('aria-label', '显示与筛选');
      panelEl.innerHTML = sections.map((s) => `<section>${s.html}</section>`).join('') +
        `<section><h4>筛选</h4>${defs.filter((f) => f.control).map(controlHtml).join('')}</section>` +
        '<div class="set-foot"><span class="f-count muted"></span><button class="link f-clear" type="button">清除筛选</button></div>';
      host.body.parentElement.appendChild(panelEl);
      sections.forEach((s, i) => s.bind(panelEl.children[i]));
      panelEl.querySelectorAll('[data-f]').forEach((el) => el.addEventListener('change', () => {
        set(el.dataset.f, el.type === 'checkbox' ? el.checked : el.value);
      }));
      panelEl.querySelector('.f-clear').addEventListener('click', () => {
        for (const f of defs) values[f.key] = '';
        syncPanel();
        apply();
      });
      syncPanel();
      apply();
      btn.setAttribute('aria-expanded', 'true');
    }
    function closePanel() {
      if (!panelEl) return;
      panelEl.remove();
      panelEl = null;
      btn.setAttribute('aria-expanded', 'false');
    }
    btn.addEventListener('click', () => { if (panelEl) closePanel(); else openPanel(); });
    document.addEventListener('pointerdown', (ev) => {
      if (panelEl && !panelEl.contains(ev.target) && !btn.contains(ev.target)) closePanel();
    }, true);
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closePanel(); });

    return { apply, set, close: closePanel };
  };
})();
