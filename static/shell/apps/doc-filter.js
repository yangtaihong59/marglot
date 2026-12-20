// 阅读 ⋯ 下节。displayOptions 提供显示控件，只有 filters 参与段落匹配与清除。
'use strict';
(function () {
  const LEVEL = { part: 0, chapter: 1, section: 2, subsection: 3, subsubsection: 4 };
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
    let summary = '';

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
      summary = active ? `显示 ${shown}/${blocks} 段` : '';
      renderChips(summary);
      host.setMenuActive(active);
      syncMenu(host.menu);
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
      if (chip && ev.target.closest('button')) set(chip.dataset.filter, '');
    });

    // ---------------------------------------------------------------- 菜单
    function controlHtml(f) {
      const c = f.control;
      if (c.type === 'check') return `<label class="check set-row"><span>${esc(c.label)}</span><input type="checkbox" data-f="${esc(f.key)}"></label>`;
      const opts = (typeof c.options === 'function' ? c.options() : c.options).map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('');
      return `<div class="set-row"><span class="set-label">${esc(c.label)}</span><select data-f="${esc(f.key)}" aria-label="${esc(c.label)}">${opts}</select></div>`;
    }
    function syncMenu(box) {
      if (!box?.querySelector('.doc-filters')) return;
      box.querySelector('.f-count').textContent = summary;
      box.querySelector('.f-clear').disabled = !isActive();
      box.querySelectorAll('[data-f]').forEach((el) => {
        if (el.type === 'checkbox') el.checked = !!values[el.dataset.f];
        else el.value = values[el.dataset.f];
      });
    }

    function menuSettings(box) {
      if (!win.data) return;
      const options = parts.filter((p) => p.displayOptions).map((p) => p.displayOptions()).sort((a, b) => a.order - b.order);
      box.insertAdjacentHTML('beforeend',
        '<section class="doc-display"><h4>显示</h4>' + options.map((s) => `<div>${s.html}</div>`).join('') + '</section>' +
        '<section class="doc-filters"><header><h4>筛选</h4><span class="f-count muted" role="status"></span>' +
        '<button class="link f-clear" type="button">清除筛选</button></header>' +
        defs.map(controlHtml).join('') + '</section>');
      box.querySelectorAll('.doc-display > div').forEach((el, i) => options[i].bind(el));
      const filters = box.querySelector('.doc-filters');
      filters.addEventListener('change', ({ target }) => {
        set(target.dataset.f, target.type === 'checkbox' ? target.checked : target.value);
      });
      filters.querySelector('.f-clear').addEventListener('click', () => {
        for (const f of defs) values[f.key] = '';
        apply();
        filters.querySelector('[data-f]').focus({ preventScroll: true });
      });
      syncMenu(box);
    }

    return { apply, set, menuSettings };
  };
})();
