// 搜索只展示当前可见对象，只有显式“更新索引”才写入派生索引。
'use strict';
(function ({ env, app }) {
  if (!env.plugins.has('search')) return;
  const { ui } = env;
  const labels = { source: '全部来源', type: '全部类型', status: '全部状态', assignee: '全部负责人' };
  // 仅合并同一篇论文在此页中尚未完成的构建，关闭搜索不会触发第二次写请求。
  const builds = new Map();
  function show() {
    const pid = env.paper();
    if (!pid) return env.toast('请先选择论文', true);
    const path = 'papers/' + encodeURIComponent(pid) + '/search';
    const q = ui.input({ type: 'search', label: '搜索关键词', placeholder: '搜索当前论文 · ↑ ↓ 选择，Enter 打开', maxLength: 512 });
    const filters = ui.filterBar(), status = ui.row(), list = ui.stack(), preview = ui.stack();
    list.id = 'search-results';
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', '搜索结果');
    q.setAttribute('role', 'combobox');
    q.setAttribute('aria-controls', list.id);
    q.setAttribute('aria-expanded', 'true');
    status.setAttribute('aria-live', 'polite');
    const values = {};
    let seq = 0, ticket = 0, timer, index = -1, results = [];
    let lookup, detailRequest, progressTimer, lastQuery = 0, browsing = false;
    const pane = ui.row({ children: [list, preview] });
    pane.classList.add('search-results');
    const off = env.on('wm', () => { if (pid !== env.paper()) modal.close(); });
    const modal = ui.dialog({ title: '全局搜索', initialFocus: q,
      children: [ui.stack({ children: [q, filters, status, pane] })],
      onClose() { off(); clearInterval(progressTimer); cancelReads(); } });
    modal.classList.add('search-dialog');

    function open(item) {
      if (!item || !modal.open) return;
      modal.close();
      return env.objects.open(item.ref);
    }
    async function choose(n) {
      if (!results.length) return;
      const id = ++ticket;
      detailRequest?.abort();
      detailRequest = new AbortController();
      index = (n + results.length) % results.length;
      const item = results[index];
      const selected = list.children[index];
      for (const el of list.children) el.setAttribute('aria-selected', String(el === selected));
      q.setAttribute('aria-activedescendant', selected.id);
      selected.scrollIntoView({ block: 'nearest' });
      const detail = ui.stack({ children: [ui.loading()] });
      preview.replaceChildren(ui.card({ title: item.title, children: [
        ui.row({ children: [ui.tag({ label: ui.sourceName(item.type) }), [item.status, item.assignee].filter(Boolean).join(' · ')] }), item.snippet, detail,
        ui.actionBar({ children: [
          ui.button({ label: '复制链接', onClick: (e, el) => env.objects.copyMenu(el, item.ref, item.title) }),
          ui.button({ label: '打开', kind: 'primary', onClick: () => open(item) }),
        ] }),
      ] }));
      try {
        const obj = await env.objects.resolve(item.ref, { signal: detailRequest.signal });
        if (id !== ticket) return;
        detail.hidden = obj.ok && (!obj.preview || obj.preview.trim() === item.snippet?.trim());
        detail.replaceChildren(obj.ok ? obj.preview || '' : ui.error({ message: obj.reason }));
      } catch (e) { if (id === ticket) detail.replaceChildren(ui.error({ message: e.message })); }
    }
    function cancelReads() {
      seq++;
      ticket++;
      clearTimeout(timer);
      lookup?.abort();
      detailRequest?.abort();
    }

    const rebuild = ui.button({ label: '更新索引', onClick: startBuild });
    async function monitor(build, current) {
      build.state = current || await env.api(path + '/rebuild?background=true', { method: 'POST' });
      let interval = 100;
      while (build.state.status === 'building') {
        await new Promise(r => setTimeout(r, interval));
        interval = Math.min(500, interval * 2);
        build.state = await env.api(path + '/status');
      }
      if (build.state.status !== 'ready') throw new Error(build.state.reason || '未能建立索引');
    }
    function startBuild(current) {
      if (!builds.has(pid)) {
        const build = { started: Date.now() };
        builds.set(pid, build);
        build.done = monitor(build, current?.status === 'building' ? current : null).finally(() => builds.delete(pid));
      }
      return followBuild(builds.get(pid));
    }
    async function followBuild(build) {
      cancelReads();
      const elapsed = ui.tag({ label: '' });
      const meter = ui.progress({ label: '正在建立索引' });
      const tick = () => {
        const { completed, total, source } = build.state || {};
        if (total) { meter.max = total; meter.value = completed || 0; }
        elapsed.textContent = [ui.sourceName(source), total ? (completed || 0) + '/' + total : '',
          Math.floor((Date.now() - build.started) / 1000) + ' 秒'].filter(Boolean).join(' · ');
      };
      tick();
      progressTimer = setInterval(tick, 500);
      status.replaceChildren(meter, '正在建立索引，可关闭窗口继续阅读。', elapsed);
      results = [];
      list.replaceChildren();
      preview.replaceChildren();
      q.removeAttribute('aria-activedescendant');
      q.focus();
      try {
        await build.done;
        if (modal.open) query();
      } catch (e) {
        if (modal.open) status.replaceChildren(ui.error({ message: e.message, retry: startBuild }));
      } finally { clearInterval(progressTimer); }
    }
    function query(delay = 0, metadata = false) {
      if (builds.has(pid)) return;
      cancelReads();
      const request = seq;
      browsing = false;
      // 延迟合并相邻输入，长串输入的请求至少间隔 150 ms。首屏元信息不占用此间隔。
      if (delay && lastQuery) delay = Math.max(delay, lastQuery + 150 - performance.now());
      results = [];
      list.replaceChildren();
      preview.replaceChildren();
      q.removeAttribute('aria-activedescendant');
      status.replaceChildren(ui.loading());
      timer = setTimeout(async () => {
        try {
          lookup = new AbortController();
          if (!metadata) lastQuery = performance.now();
          const params = metadata ? { metadata: true } : { q: q.value.trim(), ...values };
          if (env.prefs.get('showCrossrefs', false) !== true) params.exclude_source = 'crossrefs';
          const data = await env.api(path + '?' + new URLSearchParams(params), { signal: lookup.signal });
          if (request !== seq) return;
          if (data.index.status === 'building') return startBuild(data.index);
          results = data.items;
          filters.replaceChildren(...Object.entries(labels).map(([key, label]) => {
            const options = new Set(data.filters[key]);
            if (values[key]) options.add(values[key]);
            return ui.select({ label, value: values[key], options: [{ label, value: '' }, ...Array.from(options, value => ({
                value, label: ['source', 'type'].includes(key) ? ui.sourceName(value) : value,
              }))],
              onChange(value) { values[key] = value; query(); } });
          }));
          const unavailable = data.index.unavailable || [];
          rebuild.textContent = data.index.status === 'missing' ? '建立本地索引' : '更新索引';
          browsing = metadata && data.index.status !== 'missing' && !results.length;
          status.replaceChildren(browsing ? '' : ui.badge({ label: '共 ' + data.total + ' 条' }),
            data.has_more ? '显示前 ' + results.length + ' 条，请缩小范围' : '',
            data.index.notice || '', unavailable.length ? '暂不可用 · ' + unavailable.join('、') : '', rebuild);
          results.forEach((item, i) => {
            // 预览有独立的过期响应保护。保持行可点击，避免异步按钮吞掉第二次点击。
            const el = ui.button({ label: item.title, onClick: () => { if (index !== i) void choose(i); } });
            el.id = 'search-result-' + i;
            el.setAttribute('role', 'option');
            el.tabIndex = -1;
            el.ondblclick = () => open(item);
            list.append(el);
          });
          if (results.length) choose(0);
          else if (data.index.status === 'missing') {
            list.append(ui.empty({ message: '建立索引后即可搜索。只扫描当前论文的可见内容。' }));
          } else if (browsing) {
            list.append(ui.empty({ message: '输入关键词或选择筛选条件，按 Enter 浏览全部。' }));
          } else {
            list.append(ui.empty({ message: '无匹配结果' }));
            if (Object.values(values).some(Boolean)) {
              list.append(ui.button({ label: '清除筛选', onClick() {
                for (const k of Object.keys(values)) delete values[k];
                query();
                q.focus();
              } }));
            } else list.append('请尝试更短的关键词，或更新索引后重试。');
          }
        } catch (e) {
          if (request === seq) status.replaceChildren(ui.error({ message: e.message, retry: () => query() }));
        }
      }, delay);
    }
    function typed() { query(55, !q.value.trim() && !Object.values(values).some(Boolean)); }
    q.oncompositionstart = cancelReads;
    q.oninput = e => { if (!e.isComposing) typed(); };
    q.oncompositionend = typed;
    modal.addEventListener('keydown', e => {
      if (e.isComposing || e.keyCode === 229 || (e.target !== q && !list.contains(e.target))) return;
      if (e.key === 'Escape') { e.preventDefault(); modal.close(); return; }
      if (e.key === 'Enter') { e.preventDefault(); if (browsing) query(); else open(results[index]); }
      if (['ArrowDown', 'ArrowUp'].includes(e.key)) { e.preventDefault(); choose(index + (e.key === 'ArrowDown' ? 1 : -1)); }
    });
    if (builds.has(pid)) followBuild(builds.get(pid));
    else query(0, true);
  }
  env.search = show;
  app('search', { label: '全局搜索', launchItems: () => [{ hint: 'Ctrl / ⌘ + K', run: show }] });
})(window.Tiling);
