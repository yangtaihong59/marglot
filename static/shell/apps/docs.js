// 应用“文档管理”：当前工作区论文的文档清单与构建。
// 每个文档一项：种类与语言、构建状态与 PDF / 解析 / 编译时间（builds）、本轮与待处理批注数、
// “重新解析”“编译并解析”（builds）；窗头“重新解析全部文档”与菜单“生成 / 查看 paper-review.toml”（init-docs，在窗口里显示清单文本）。
// 上方“信息”是焦点阅读窗口那篇文档的提交号、同步点、对比基准、页数、渲染与 PDF 时间。
// 顶栏页数胶囊（pages）也在这里：跟随焦点阅读窗口。
'use strict';
(function () {
  const labelOf = (data, l) => (window.DocRender && window.DocRender.labelOf ? window.DocRender.labelOf(data, l) : l);
  const BUILD_STATE = { ok: ['已构建', 'ok'], stale: ['PDF 比源文件旧', 'warn'], missing: ['无 PDF', 'warn'],
    failed: ['编译失败', 'bad'], building: ['编译中', 'warn'], 'parse-error': ['解析失败', 'bad'] };
  const env = window.Tiling.env;
  const esc = (s) => env.esc(s);
  const has = (plugin) => env.plugins.has(plugin);

  // 焦点阅读窗口的文档：{ doc, data }；没有阅读窗口时为 null。
  function focusedData() {
    const f = env.focusedDoc();
    const i = f && f.inst && f.inst.info();
    return i && i.data ? i : null;
  }

  // ---------------------------------------------------------------- 页数（插件 pages：/document 带 pages 字段）
  function pagesLine(data, docId) {
    const pg = data.pages;
    const lang = pg && (pg.lang || Object.keys(pg.current)[0]);
    const cur = pg && pg.current[lang];
    if (pg && docId !== 'main') {
      const n = cur && cur.main;
      return n == null ? '页数 –' : `页数 ${n}` + (pg.limit ? `/${pg.limit}` : '');
    }
    if (!pg || !cur || cur.main == null) return '页数 –';
    const d = pg.delta && pg.delta[lang + '.main'];
    return `页数 正文 ${cur.main}/${pg.limit}（余量 ${pg.margin}）` + (d === undefined ? '' : ` · 较上轮 ${d > 0 ? '+' : ''}${d}`) +
      (cur.supp != null ? ` · 补充 ${cur.supp}` : '');
  }
  // 顶栏胶囊：正文为“主语言正文页数 / 上限”，悬停写补充材料与其他语言稿；其他文档为该文档自己的页数。
  function renderPagesChip() {
    const chip = document.getElementById('pages-chip');
    const i = focusedData();
    const pg = i && i.data.pages;
    const fmt = (n) => (n == null ? '–' : n);
    const delta = (key) => {
      const d = pg.delta && pg.delta[key];
      return d === undefined ? '' : (d === 0 ? '（与上轮持平）' : `（较上轮 ${d > 0 ? '+' : ''}${d}）`);
    };
    const lang = pg && (pg.lang || Object.keys(pg.current)[0]);
    const n = pg && pg.current[lang] && pg.current[lang].main;
    chip.hidden = n == null;
    if (n == null) return;
    chip.textContent = pg.limit ? `${n}/${pg.limit} 页` : `${n} 页`;
    chip.classList.toggle('over', pg.margin != null && pg.margin < 0);
    chip.classList.toggle('tight', pg.margin != null && pg.margin >= 0 && pg.margin <= 0.5);
    const others = Object.keys(pg.current).filter((l) => l !== lang);
    if (i.doc !== 'main') {
      chip.title = `${labelOf(i.data, lang)}稿 ${n} 页` + (pg.limit ? `，上限 ${pg.limit} 页` : '') + delta(lang + '.main') +
        others.map((l) => (pg.current[l].main != null ? `\n${labelOf(i.data, l)}稿 ${pg.current[l].main} 页` : '')).join('');
      return;
    }
    const cur = pg.current[lang];
    chip.title = `${labelOf(i.data, lang)}稿正文 ${cur.main} 页，上限 ${pg.limit} 页，` + (pg.margin >= 0 ? `余量 ${pg.margin} 页` : `超出 ${-pg.margin} 页`) + `${delta(lang + '.main')}\n` +
      `${labelOf(i.data, lang)}补充材料 ${fmt(cur.supp)} 页${delta(lang + '.supp')}\n` +
      others.map((l) => `${labelOf(i.data, l)}稿正文 ${fmt(pg.current[l].main)} 页${delta(l + '.main')}，补充 ${fmt(pg.current[l].supp)} 页${delta(l + '.supp')}\n`).join('') +
      (pg.previous ? '“上轮”为上一轮提交时的 PDF 页数' : '尚无上一轮的页数记录（提交下一轮时开始记录）');
  }
  if (has('pages')) {
    env.on('focus', renderPagesChip);
    env.on('doc', (e) => { if (e.kind === 'render') renderPagesChip(); });
  }

  // ---------------------------------------------------------------- 信息（焦点阅读窗口的文档）
  function infoHtml(i) {
    const h = i.data.header;
    const dirty = Object.values(h.dirty || {}).flat();
    const lines = [`提交 <code title="${esc(h.commit.subject)}">${esc(h.commit.short)}</code>` +
      (dirty.length ? ` <span class="warn" title="未提交的改动：\n${esc(dirty.join('\n'))}">+${dirty.length} 未提交</span>` : '')];
    const s = h.sync;
    if (has('sync-badges') && s) {
      let line = s.tag ? `同步点 <code title="${esc(s.utc || '')}">${esc(s.tag)}</code>` : '尚未同步';
      if (s.tag && s.exists === false) line += ' <span class="warn">本地无此 tag</span>';
      if (s.check_ok === false) line += ` <span class="warn" title="${esc(s.check_error || '')}">同步检查不可用</span>`;
      else if (s.warnings) line += ` <span class="warn" title="marglot sync check 的告警数">告警 ${s.warnings}</span>`;
      lines.push(line);
    }
    if (has('diff-view') && !h.base.disabled) lines.push(`对比基准 <code>${esc(h.base.ref)}</code>${h.base.short ? `（${esc(h.base.short)}）` : ''}`);
    if (has('pages')) lines.push(esc(pagesLine(i.data, i.doc)));
    lines.push(`渲染 ${env.fmtTime(h.build.rendered_at)}，耗时 ${h.build.seconds}s`,
      `PDF ${Object.entries(h.build.pdf).map(([l, t]) => `${(window.DocRender && window.DocRender.profOf ? (window.DocRender.profOf(i.data, l).short || l) : l)} ${env.fmtTime(t)}`).join(' · ')}（编号取自 .aux）`);
    const name = (i.data.document && i.data.document.name) || i.doc;
    return `<h4>信息 · ${esc(name)}</h4><div class="meta">${lines.map((l) => `<div>${l}</div>`).join('')}</div>`;
  }

  // ---------------------------------------------------------------- 文档清单
  function countText(d) {
    const c = d.counts || {};
    return [c.current ? `本轮 ${c.current}` : '', c.pending ? `待处理 ${c.pending}` : ''].filter(Boolean).join(' · ');
  }
  function buildInfo(d) {
    if (!has('builds')) return { badge: '', parts: [], extra: '', button: '' };
    const st = d.status || {};
    const [label, cls] = BUILD_STATE[st.state] || [st.state || '–', ''];
    const parsed = st.parsed && st.parsed.parsed_at ? `解析 ${env.fmtTime(st.parsed.parsed_at)}` : '';
    const compiled = st.compile && st.compile.finished_at ? `编译 ${env.fmtTime(st.compile.finished_at)}${st.compile.ok ? '' : '（失败）'}` : '';
    return {
      badge: `<span class="bstate ${cls}" title="${esc(Object.entries(st.pdf || {}).map(([l, p]) => `${l}: ${p.pdf || ''}`).join('\n'))}">${esc(label)}</span>`,
      parts: [`PDF ${env.fmtTime(st.last_built) || '–'}`, parsed, compiled],
      extra: st.parsed && st.parsed.ok === false ? `<div class="warn small">${esc(st.parsed.error)}</div>` : '',
      button: st.can_compile ? '<button class="link" type="button" data-act="compile">编译并解析</button>' : '',
    };
  }
  function docItemHtml(d, current) {
    const b = buildInfo(d);
    const parts = [...b.parts, countText(d)].filter(Boolean);
    return `<div class="doc-item${d.id === current ? ' current' : ''}" data-doc="${esc(d.id)}">` +
      `<div class="doc-line"><button class="link doc-open" type="button" data-act="open">${esc(d.name)}</button>` +
      `<span class="muted small">${esc(d.kind_name)} · ${esc(d.langs.map((l) => labelOf(d, l)).join(' / '))}${has('sync-badges') && d.sync ? ' · 同步检查' : ''}</span>${b.badge}</div>` +
      (parts.length ? `<div class="doc-line muted small">${parts.map(esc).join(' · ')}</div>` : '') + b.extra +
      `<div class="doc-line"><button class="link" type="button" data-act="rebuild">重新解析</button>${b.button}</div></div>`;
  }
  function docsHtml(info, current) {
    const orphans = Object.entries(info.orphans || {});
    return '<h4>文档与构建</h4><div class="docs-panel">' + info.docs.map((d) => docItemHtml(d, current)).join('') +
      (orphans.length ? `<div class="warn small">批注库中还有不在清单里的文档：${orphans.map(([k, v]) => `${esc(k)}（${v.total} 条）`).join('、')}</div>` : '') +
      (info.errors || []).map((e) => `<div class="warn small">${esc(e)}</div>`).join('') +
      (info.declared ? `<div class="muted small">清单取自 <code>${esc(info.declaration)}</code></div>`
        : `<div class="muted small">没有 <code>${esc(info.declaration)}</code>，以上文档为自动识别。</div>`) +
      '</div><div class="toml-box" hidden></div>';
  }

  window.Tiling.app('docs', {
    label: '文档管理',
    launchItems: () => [{ hint: '文档清单、构建、页数、重新解析', state: {}, single: true }],
    create: (host) => docsWindow(host),
  });

  function docsWindow(host) {
    host.body.innerHTML = '<div class="app-pane docs-pane"><div class="docs-info"></div><div class="docs-list"></div></div>';
    const $ = (sel) => host.body.querySelector(sel);

    function renderInfo() {
      const i = focusedData();
      $('.docs-info').innerHTML = i && i.pid === env.paper() ? infoHtml(i) : '';
    }
    const list = $('.docs-list');
    let request = 0;
    let declaration = '';
    async function render() {
      const pid = env.paper();
      const seq = ++request;
      declaration = '';
      renderInfo();
      host.setObject(pid ? env.paperName(pid) : '');
      if (!pid) { host.tools.replaceChildren(); list.innerHTML = '<p class="muted">先在这个工作区打开一篇论文。</p>'; return; }
      host.tools.innerHTML = '<button class="btn small" type="button" data-act="rebuild-all">重新解析全部文档</button>';
      list.innerHTML = '<p role="status" class="muted">正在载入文档清单…</p>';
      try {
        const info = await env.api(`papers/${pid}/docs`);
        if (seq !== request) return;
        list.innerHTML = docsHtml(info, focusedData()?.doc);
        declaration = info.declared ? '查看' : '生成';
      } catch (err) {
        if (seq === request) list.innerHTML = `<p role="alert" class="doc-error">文档清单载入失败，${esc(err.message)} <button class="btn" data-act="retry">重试</button></p>`;
      }
    }
    function menuItems() {
      const items = [];
      const all = host.tools.querySelector('[data-act="rebuild-all"]');
      if (all && !all.offsetWidth) items.push({ label: all.textContent, disabled: all.disabled, run: () => all.click() });
      if (declaration && has('init-docs')) {
        items.push({ label: `${declaration} paper-review.toml`, run: () => showDeclaration(env.paper()).catch((err) => env.toast(err.message, true)) });
      }
      return items;
    }

    // 重新解析（compile 时先编译）：完成后打开着该文档的窗口保持位置重载。
    async function rebuild(pid, did, compile) {
      const q = new URLSearchParams();
      if (did !== 'main') q.set('doc', did);
      if (compile) q.set('compile', '1');
      env.toast(compile ? '正在编译，完成后自动刷新…' : '正在重新解析…');
      const res = await env.api(`papers/${pid}/rebuild?${q}`, { method: 'POST' });
      if (compile && res.compile && !res.compile.skipped && !res.compile.ok) env.toast('编译失败，日志见 paper-session/review/builds/', true);
      else env.toast(compile ? '已编译并重新解析' : '已重新解析');
    }
    async function rebuildAll(pid) {
      const res = await env.api(`papers/${pid}/rebuild?doc=all`, { method: 'POST' });
      const bad = res.results.filter((r) => !r.ok);
      env.toast(bad.length ? `有 ${bad.length} 个文档解析失败：${bad.map((r) => r.doc).join('、')}` : `已重新解析全部 ${res.results.length} 个文档`, bad.length > 0);
    }
    // paper-review.toml：网页不写稿件目录，只显示文本与命令。
    async function showDeclaration(pid) {
      const d = await env.api(`papers/${pid}/docs/declaration`);
      const box = $('.toml-box');
      box.hidden = false;
      box.innerHTML = `<h4>文档清单 <code>${esc(d.path)}</code></h4><p class="muted small">把下面的内容保存为论文目录下的 paper-review.toml，` +
        `或在 Marglot 源码仓库根目录运行：<br><code>${esc(d.command)}</code><br>此处仅预览清单，保存后刷新页面即生效，无需重启服务。` +
        'id 是批注库的文档维度，定下后不要改。</p><textarea class="toml-text" rows="18" readonly spellcheck="false"></textarea>';
      box.querySelector('textarea').value = d.toml;
      box.scrollIntoView({ block: 'nearest' });
    }

    async function onAction(ev) {
      const b = ev.target.closest('button[data-act]');
      if (!b) return;
      const pid = env.paper();
      const act = b.dataset.act;
      const item = b.closest('.doc-item');
      const did = item ? item.dataset.doc : '';
      if (act === 'open') { env.showDoc(pid, did, null); return; }
      b.disabled = true;
      try {
        if (act === 'retry') return render();
        if (act === 'rebuild-all') await rebuildAll(pid);
        else await rebuild(pid, did, act === 'compile');
        env.reloadDoc(pid, act === 'rebuild-all' ? '' : did);
        await render();
      } catch (err) { env.toast(err.message, true); } finally { b.disabled = false; }
    }
    host.tools.addEventListener('click', onAction);
    host.body.addEventListener('click', onAction);

    let shownPid = null;
    const offs = [
      env.on('focus', () => { if (env.paper() !== shownPid) { shownPid = env.paper(); render(); } else { renderInfo(); } }),
      env.on('doc', (e) => { if (e.kind === 'render') renderInfo(); }),
      env.on('review', (e) => { if (e.pid === env.paper() && e.kind === 'notes') render(); }),   // 本轮 / 待处理计数
    ];
    shownPid = env.paper();
    render();
    return { menuItems, serialize: () => ({}), destroy: () => offs.forEach((off) => off()) };
  }
})();
