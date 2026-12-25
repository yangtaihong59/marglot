// 文档扩展 block-edit（后端插件 block-edit）：按块编辑 LaTeX 源码，每个阅读窗口一份。
// 段头“源码”按钮与 s 键（当前焦点或窗口顶部那一块）在该块原位展开编辑器（CodeMirror 6，首次打开时才载入
// static/vendor/codemirror/）：中文 / 英文源码各一页，块里引用的共享文件（表体等）另各一页；文档最上方是可折叠的“导言”，
// 导言区与它 \input 的本地文件按块编辑。正文块输入后约 300 ms 把预览画在段落原来的位置（服务端用同一渲染器渲染这一块；
// 见 livePreview），编辑器只在下面展开源码；
// 导言与共享文件没有单独的渲染，保存后重新渲染全文并报告未识别宏、未解析引用的变化。
// Ctrl/Cmd+S 保存，Esc 取消。保存带打开时的源码：磁盘上这一块已被改过时服务端拒绝（409），这里列出“打开时 → 磁盘现在”
// 与“打开时 → 你的修改”，可基于磁盘版本重做，或二次确认后覆盖。保存成功后重新载入文档（改动徽标、待同步提示照常出现）。
// 文档因别的原因重新载入（稿件已更新提示条、改了对比基准……）时，打开着的编辑器连同草稿挂回同一块，并核对磁盘：
// 这一块已被改过就直接进入冲突对比；离开页面时有未保存的草稿先提示。
// 设置“保存源码后自动重编 PDF”（默认开）：保存时请服务端防抖编译（与文档管理“编译并解析”同一路径），编完提示结果与页数。
'use strict';
(function () {
  window.WmKeys.registerApp('KeyS', '编辑源码（当前段：最近跳到或点击的段，否则窗口顶部那一块）', { plugin: 'block-edit' });
  const LANG_NAME = new Proxy({}, { get: (_, l) => (window.DocRender && window.DocRender.labelOf ? window.DocRender.labelOf(winData(), String(l)) : String(l)) });
  let curWin = null;
  function winData() { return curWin && curWin.data ? curWin.data : null; }
  const EDIT_BTN = '<button class="btn ghost act-source" type="button" title="编辑这一块的 LaTeX 源码（s）">源码</button>';
  const DEBOUNCE_MS = 300;
  const POLL_MS = 1000;
  const env = window.Tiling.env;
  const LIVE = new Set();     // 打开着的编辑器（离开页面前检查草稿）
  const told = new Set();     // 已提示过的“不能自动编译”的原因（每页只提示一次）
  const watching = new Set(); // 正在等编译结果的文档
  const docQuery = (at) => (at.doc !== 'main' ? '?doc=' + encodeURIComponent(at.doc) : '');
  window.addEventListener('beforeunload', (ev) => {
    if ([...LIVE].some((h) => h.dirty())) { ev.preventDefault(); ev.returnValue = ''; }
  });

  // 保存后的自动编译：轮询状态，编译中提示一次，每出一次新结果提示一次（成功时带页数），直到不再排队；
  // 同时向打开着的 PDF 窗口发 'compile' 事件（state：building / done / failed），它显示轻量状态；成功后 reloadDoc 让 PDF 窗口换上新版。
  async function watchCompile(at) {
    const key = `${at.pid}|${at.doc}`;
    if (watching.has(key)) return;
    watching.add(key);
    const status = () => env.api(`papers/${at.pid}/blocks/compile${docQuery(at)}`);
    const say = (state, langs = []) => env.emit('compile', { pid: at.pid, doc: at.doc, state, langs });
    try {
      let seen = ((await status()).last || {}).finished_at;
      let building = false;
      say('building');
      for (;;) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        const s = await status();
        const last = s.last || {};
        if (s.state === 'running' && !building) {
          building = true;
          env.toast(`PDF 编译中（${(s.langs || []).map((l) => LANG_NAME[l] || l).join('、')}）…`);
        }
        if (s.state !== 'running') building = false;
        if (last.finished_at && last.finished_at !== seen) { seen = last.finished_at; await reportCompile(at, last, say); }
        else if (last.error && s.state === 'idle') { env.toast(`自动编译失败：${last.error}`, true); say('failed'); break; }
        if (s.state === 'idle') break;
      }
    } catch (err) {
      env.toast(`查不到编译状态：${err.message}`, true);
      say('failed');
    } finally { watching.delete(key); }
  }
  async function reportCompile(at, r, say) {
    if (r.skipped) { env.toast(`没有自动编译：${r.reason}`); say('failed'); return; }
    if (!r.ok) {
      const bad = Object.entries(r.langs || {}).filter(([, v]) => !v.ok);
      const lines = bad.map(([, v]) => v.tail || '').join('\n').split('\n').map((l) => l.trim()).filter(Boolean);
      const why = lines.find((l) => l.startsWith('!')) || lines[lines.length - 1] || '';
      env.toast(`PDF 编译失败（${bad.map(([l]) => LANG_NAME[l] || l).join('、')}）${why ? '：' + why.slice(0, 120) : ''}；日志：${(bad[0] || [, {}])[1].log || '状态目录 builds/'}`, true);
      say('failed');
      return;
    }
    env.reloadDoc(at.pid, at.doc);
    const d = await env.loadDocument(at.pid, at.doc).catch(() => null);
    const cur = d && d.pages && d.pages.current ? d.pages.current : {};
    const pages = Object.entries(cur).filter(([, v]) => v && v.main).map(([l, v]) => `${LANG_NAME[l] || l} ${v.main} 页`).join('、');
    env.toast(`PDF 已更新（${r.seconds} s）${pages ? '：' + pages : ''}`);
    say('done');
  }

  let cmLoading = null;
  function loadCM() {
    if (window.CodeMirror6) return Promise.resolve(window.CodeMirror6);
    if (!cmLoading) {
      cmLoading = new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = 'static/vendor/codemirror/codemirror.min.js';
        s.onload = () => resolve(window.CodeMirror6);
        s.onerror = () => { cmLoading = null; reject(new Error('编辑器脚本载入失败')); };
        document.head.appendChild(s);
      });
    }
    return cmLoading;
  }

  // 按行对比（最长公共子序列），给冲突说明用。
  function lineDiff(a, b, esc) {
    const x = a.split('\n');
    const y = b.split('\n');
    const n = x.length;
    const m = y.length;
    const L = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
    for (let i = n - 1; i >= 0; i -= 1) for (let j = m - 1; j >= 0; j -= 1) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = [];
    let i = 0;
    let j = 0;
    while (i < n || j < m) {
      if (i < n && j < m && x[i] === y[j]) { out.push(['same', x[i]]); i += 1; j += 1; } else if (i < n && (j >= m || L[i + 1][j] >= L[i][j + 1])) { out.push(['del', x[i]]); i += 1; } else { out.push(['add', y[j]]); j += 1; }
    }
    // 删一行紧接着加一行：合成一行，只标出中间不同的部分（段落常是一整行长文字）。
    const html = [];
    for (let k = 0; k < out.length; k += 1) {
      const [kind, t] = out[k];
      if (kind === 'del' && out[k + 1] && out[k + 1][0] === 'add' && (!out[k + 2] || out[k + 2][0] !== 'add')) {
        html.push(`<div class="bd-mod">~ ${inline(t, out[k + 1][1], esc)}</div>`);
        k += 1;
      } else html.push(`<div class="bd-${kind}">${kind === 'add' ? '+' : (kind === 'del' ? '−' : ' ')} ${esc(t)}</div>`);
    }
    return html.join('');
  }
  function inline(a, b, esc) {
    let p = 0;
    while (p < a.length && p < b.length && a[p] === b[p]) p += 1;
    let q = 0;
    while (q < a.length - p && q < b.length - p && a[a.length - 1 - q] === b[b.length - 1 - q]) q += 1;
    const mid = (s) => s.slice(p, s.length - q);
    return esc(a.slice(0, p)) + (mid(a) ? `<del>${esc(mid(a))}</del>` : '') + (mid(b) ? `<ins>${esc(mid(b))}</ins>` : '') + esc(a.slice(a.length - q));
  }

  const NO_PREVIEW = '导言与共享文件没有单独的渲染：保存后重新渲染全文，并报告未识别宏、未解析引用的变化。';
  const itemHtml = (it, esc) => (it.type === 'heading'
    ? `<div class="inline-heading ${esc(it.level)}">${it.number ? `<span class="hnum">${esc(it.number)} </span>` : ''}${it.html}</div>` : it.html);
  const node = (html) => { const t = document.createElement('template'); t.innerHTML = html; return t.content.firstElementChild; };
  const hasContent = (html) => /<img|data-(src|tex|img)=/.test(html) || !!html.replace(/<[^>]*>/g, '').trim();

  window.Tiling.docExt('block-edit', { attach: (win) => editPart(win) });

  function editPart(win) {
    const esc = env.esc;
    const where = (u) => `${u.file}:${u.start}–${Math.max(u.start, u.end - 1)}`;
    let preambleOpen = false;  // 重新载入后导言保持展开
    let preamble = null;       // 导言框（里面有编辑器时重新载入后沿用同一个）
    const rows = new Map();    // 打开着编辑器的正文块：段落编号 → { box, handle }

    async function put(at, body) {
      const res = await fetch(`api/papers/${at.pid}/blocks${docQuery(at)}`, {
        method: 'PUT', headers: { 'X-Paper-Review': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      return { status: res.status, data: await res.json().catch(() => null) };
    }

    // ---------------------------------------------------------------- 原位预览
    // 已保存的单元格不改动，只藏起来（.has-live），旁边放一份同样外壳的 .live 显示编辑中的内容；取消时删掉 .live 即恢复，
    // 批注与证据始终挂在已保存的原文上；“对比”开着时预览自己带修订标记（见 diffBase）。源码块可能对应页面上的几行（标题跟在上一段的源码后面、整份没有编号的文件），
    // 所以按“首尾相同、只换中间”把渲染出的条目分回各行，没变的行不进入预览。

    // 与 pid 同在一个源码块（同一文件、两个编号行之间）的各行，按源码顺序。
    function unitRows(pid, lang) {
      const host = win.rowElOf(pid);
      const at = host && (win.rowOf(host).cells || {})[lang];
      if (!at) return [];
      const list = win.data.rows.map((row, i) => ({ row, i, c: row.cells && row.cells[lang] }))
        .filter(({ row, c }) => c && !row.deleted && c.file === at.file)
        .sort((a, b) => (a.row.source_order ?? a.i) - (b.row.source_order ?? b.i));
      const marks = list.filter(({ row }) => row.id && !row.unmarked).map(({ c }) => c.line);
      const from = Math.max(0, ...marks.filter((n) => n <= at.line));
      const to = Math.min(Infinity, ...marks.filter((n) => n > at.line));
      return list.filter(({ c }) => c.line >= from && c.line < to)
        .map(({ row, i, c }) => ({ row, c, el: win.root.querySelector(`:scope > .row[data-index="${i}"]`) }));
    }
    // 这一块现在该不该带修订标记：与“对比”当前的开合、基准一致（见 diff-view 的 editDiff）；不带时为 null。
    function diffBase(pid, lang) {
      const els = unitRows(pid, lang).map(({ el }) => el).filter(Boolean);
      return win.part('editDiff')?.baseFor(els.sort((a, b) => (b.dataset.pid === pid) - (a.dataset.pid === pid))) || null;
    }
    // 一次渲染结果按现在的“对比”取要画的条目：关着时只要正文（删空的不算），开着时换成带标记的。
    function dressed(s, want) {
      if (!s.items) return null;
      const on = want && s.base0;
      return s.items.filter((it) => on || !it.gone).map((it) => (on && it.diff ? { ...it, mark: it.diff } : it));
    }
    // 各行该显示的条目；null 为与页面上已有的相同。多出的条目并入相邻的行，少了的行给空数组。
    function assign(list, items) {
      if (!items) return list.map(() => null);
      const same = ({ row, c }, it) => (row.type === 'heading'
        ? it.type === 'heading' && it.level === row.level && (it.number || '') === (c.number || '') && it.html === c.html
        : itemHtml(it, esc) === c.html);
      let p = 0;
      while (p < list.length && p < items.length && same(list[p], items[p])) p += 1;
      let q = 0;
      while (q < list.length - p && q < items.length - p && same(list[list.length - 1 - q], items[items.length - 1 - q])) q += 1;
      const out = list.map(() => null);
      const n = list.length - p - q;
      const mid = items.slice(p, items.length - q);
      for (let k = 0; k < n; k += 1) out[p + k] = k === n - 1 ? mid.slice(k) : mid.slice(k, k + 1);
      if (!n && mid.length) { if (p) out[p - 1] = [items[p - 1], ...mid]; else if (list.length) out[0] = [...mid, items[mid.length]]; }
      return out;
    }
    const painted = new WeakMap();  // .live → 画它用的 HTML（没变就不重画）
    // 画一行里的一种语言；items 为 null 时恢复已保存的内容。show：单语视图里正编辑另一种语言，这一行暂时换成显示它。
    function paintRow({ row, el }, lang, items, show, legend = '') {
      const holder = el.querySelector(':scope > .cells, :scope > .heading-cells');
      const of = (cls) => holder.querySelector(`:scope > [data-lang="${lang}"]${cls}`);
      let src = of(':not(.live)');
      if (!src && show) {  // 多语稿只画当前视图的语言：补上这一格
        src = node(window.DocRender.langCellHtml(row, lang, win));
        src.classList.add('bedit-extra');
        holder.append(src);
        win.renderMath(holder);
      }
      if (src && !show && src.classList.contains('bedit-extra')) { src.remove(); src = null; }
      const old = of('.live');
      let live = null;
      if (src && items) {
        const one = items.length === 1 && items[0];
        const cell = row.type === 'heading' && one && one.type === 'heading' ? { ...row, level: one.level, cells: { [lang]: { html: one.mark || one.html, number: one.number } } }
          : { type: 'block', cells: { [lang]: { html: (legend && items.some((it) => it.mark) ? `<div class="diff-legend">${legend}</div>` : '') + items.map((it) => itemHtml(it.mark ? { ...it, html: it.mark } : it, esc)).join('') || '<div class="muted">（这一块渲染后没有可见内容）</div>' } } };
        const html = window.DocRender.langCellHtml(cell, lang, win);
        if (old && painted.get(old) === html) live = old;
        else {
          live = node(html);
          painted.set(live, html);
          live.classList.add('live');
          live.title = '预览，尚未保存';
          live.querySelectorAll('[id]').forEach((x) => x.removeAttribute('id'));
          const figs = [...live.querySelectorAll('[data-fig]')].map((x) => x.dataset.fig);
          live.classList.toggle('own-media', !!row.media_shared && figs.join() !== row.media.map((m) => m.id).join());
          // 画好的 PDF 图接着用，免得每次输入都塌下去再重画
          live.querySelectorAll('.fig-pdf[data-src]').forEach((fig) => {
            const sel = `.fig-pdf.fig-ready[data-src="${CSS.escape(fig.dataset.src)}"]`;
            const ready = old && old.querySelector(sel);
            if (ready) fig.replaceWith(ready);
            else fig.style.cssText = src.querySelector(sel)?.style.cssText || '';
          });
          if (old) old.replaceWith(live); else src.after(live);
          win.renderMath(live);
          env.exts.find((x) => x.figuresIn)?.figuresIn(win.scroller, live);
        }
      } else if (old) old.remove();
      for (const x of [src, live]) if (x) x.classList.toggle('bedit-on', !!show);
      if (src) src.classList.toggle('has-live', !!live);
      el.classList.toggle('bedit-swap', !!holder.querySelector(':scope > .bedit-on'));
      if (live !== old) win.part('notes')?.previewChanged(el);
      return live;
    }
    // 没写完的公式（KaTeX 报错）的条数与第一条原因。
    function mathErrors(items, lang) {
      const probe = node(`<div data-lang="${lang}">${items.map((it) => it.html).join('')}</div>`);
      win.renderMath(probe);
      const bad = probe.querySelectorAll('.katex-error');
      return { n: bad.length, why: bad.length ? bad[0].title : '' };
    }

    const sameBlock = (a, b) => a.kind === 'body' && b.kind === 'body' && a.file === b.file && a.lang === b.lang && a.id === b.id;

    // 一个编辑器的预览。pid 为它所在的段；states[i].items 是第 i 页最近一次可用的渲染结果。
    function livePreview({ pid, at, box, line, tabs, states, current }) {
      const here = () => at.pid === win.pid && at.doc === win.doc && win.data;
      const each = () => (here() ? tabs.map((t, i) => ({ t, s: states[i], i })).filter(({ t }) => t.preview)
        .map((x) => ({ ...x, list: unitRows(pid, x.t.unit.lang) })) : []);
      let lives = [];
      let first = null;  // 这一块最上面那行：编辑器离它的距离变了，就是上方的预览变高或变矮了
      let gap = 0;
      let width = 0;
      let top = 0;
      // 同一块分成的几段都会渲染整块：正在编辑的那段优先，其次是有预览的，再次是排在前面的。
      const rank = (k) => (k === current() ? 2 : 0) + (states[k].items ? 1 : 0);
      const front = (a, b) => rank(a) > rank(b) || (rank(a) === rank(b) && a < b);
      const measure = () => {
        top = line.getBoundingClientRect().top;
        gap = first ? top - first.getBoundingClientRect().top : 0;
        width = box.clientWidth;
      };
      // 上方高度变了多少就滚多少，正在输入的那一行留在原处（编辑器还在视口下方时不动，免得推走正在看的正文）。
      // from：变化之前的滚动量（正文变短时浏览器会先截断它，不能用变化之后的）。
      function settle(from) {
        const [was, w, y] = [gap, width, top];
        measure();
        const d = gap - was;
        if (d && w === width && y < win.scroller.getBoundingClientRect().bottom) win.scroller.scrollTop = from + d;
      }
      const ro = new ResizeObserver(() => { top = line.getBoundingClientRect().top; settle(win.scroller.scrollTop); });  // 图片、字体晚一步才撑开
      function paint() {
        const all = each();
        first = all.flatMap(({ list }) => list).map(({ el }) => el).filter((el) => el.getClientRects().length)
          .sort((a, b) => a.dataset.index - b.dataset.index)[0] || null;
        measure();
        const from = win.scroller.scrollTop;
        lives = [];
        for (const { t, s, i, list } of all) {
          const lang = t.unit.lang;
          const show = i === current() && !win.viewState.langs.includes(lang);
          if (tabs.some((x, k) => k !== i && sameBlock(x.unit, t.unit) && front(k, i))) continue;  // 同一块的几段：只画一份
          const want = diffBase(pid, lang);
          const parts = assign(list, dressed(s, want));
          list.forEach((r, k) => { const live = paintRow(r, lang, parts[k], show, want ? want.head : ''); if (live) lives.push(live); });
        }
        ro.disconnect();
        lives.forEach((x) => ro.observe(x));
        return () => settle(from);
      }
      return {
        paint,
        active: () => lives.length > 0,
        // 点中的地方（见 pointOf）对应第 i 页当前文本里的位置；不是这一块、或正文已经变了时为 null。
        find(i, point, src) {
          const list = unitRows(pid, tabs[i].unit.lang);
          const which = list.findIndex(({ row }) => String(window.DocRender.pidOf(row)) === point.pid);
          if (!here() || which < 0) return null;
          const flats = list.map(({ el }) => { const r = rootOf(el, point.lang); return r ? window.Sentence.flatten(r) : { text: '', parts: [] }; });
          return flats[which].text === point.text ? window.SourceMap.locate(flats, which, point.index, point.after, src) : null;
        },
        clear() { for (const { t, list } of each()) list.forEach((r) => paintRow(r, t.unit.lang, null, false)); this.stop(); },
        // 已保存：预览原样留到文档重新载入，免得闪回旧内容。
        keep() { lives.forEach((x) => { x.classList.add('saved'); x.removeAttribute('title'); }); this.stop(); },
        stop() { ro.disconnect(); },
      };
    }

    // ---------------------------------------------------------------- 编辑器（一组页：每页一个单元）
    // tabs：[{ label, unit, preview }]；box 为放编辑器的元素；pid 为正文块所在的段（导言没有）；onDone(saved) 在关闭时调用；
    // point 为打开后要定位到的地方。
    // 返回的 recheck 在文档重新载入、编辑器挂回后核对磁盘（这一块变了就进入冲突对比）。
    async function openEditor(box, tabs, active, onDone, pid = null, point = null) {
      const CM = await loadCM();
      const at = { pid: win.pid, doc: win.doc };  // 编辑器属于打开它时的论文与文档
      box.innerHTML = '<div class="bedit-bar">' +
        `<div class="seg bedit-tabs" role="tablist">${tabs.map((t, i) => `<button type="button" data-tab="${i}">${esc(t.label)}</button>`).join('')}</div>` +
        '<span class="bedit-where"></span><span class="bedit-gap"></span>' +
        '<button class="btn primary small bedit-save" type="button" title="保存（Ctrl/⌘+S）">保存</button>' +
        '<button class="btn small bedit-cancel" type="button" title="取消（Esc）">取消</button></div>' +
        '<div class="bedit-note"></div><div class="bedit-cm"></div><div class="bedit-conflict" hidden></div>' +
        '<div class="bedit-status" role="status"></div>';
      const $ = (s) => box.querySelector(s);
      const states = tabs.map((t) => ({ base: t.unit.text, state: null }));
      let cur = -1;
      let timer = 0;
      let busy = false;
      let closed = false;
      let failed = false;  // 状态行里正显示预览失败
      const keys = CM.keymap.of([
        { key: 'Mod-s', preventDefault: true, run: () => { save(false); return true; } },
        { key: 'Escape', run: () => { cancel(); return true; } },
      ]);
      const changed = CM.EditorView.updateListener.of((u) => { if (u.docChanged) { arm(); unflash(); } else if (lit && u.geometryChanged) requestAnimationFrame(drawFlash); });
      const makeState = (u) => CM.EditorState.create({ doc: u.text, extensions: [keys, changed, ...CM.extensions({ firstLine: u.start })] });
      const view = new CM.EditorView({ parent: $('.bedit-cm'), state: makeState(tabs[active].unit) });
      states[active].state = view.state;
      const text = () => view.state.doc.toString();
      const textOf = (i) => (i === cur ? text() : (states[i].state ? states[i].state.doc.toString() : states[i].base));
      const dirty = () => tabs.some((t, i) => textOf(i) !== states[i].base);
      const live = livePreview({ pid, at, box, line: $('.bedit-cm'), tabs, states, current: () => cur });
      const status = (msg, warn = false) => { $('.bedit-status').innerHTML = msg ? `<span class="${warn ? 'warn' : 'muted'}">${msg}</span>` : ''; };

      // 停手 300 ms 后刷新预览；输入法组字期间不刷新，等它结束。
      function arm() {
        clearTimeout(timer);
        timer = setTimeout(() => { timer = 0; if (view.composing) arm(); else preview(); }, DEBOUNCE_MS);
      }
      function paint() {
        const settle = live.paint();
        const t = tabs[cur];
        $('.bedit-note').textContent = (live.active() ? '上方是未保存的预览。' : '') + '保存会直接写回原 .tex 文件。' +
          (t.unit.shared ? '此文件由多种语言的稿件共用，改动同时影响各语言。' : '') + (t.preview ? '' : NO_PREVIEW);
        settle();
      }

      function show(i, focus = true) {
        if (timer) { clearTimeout(timer); timer = 0; preview(); }  // 离开的那一页还有没刷新的输入
        if (cur >= 0) states[cur].state = view.state;
        cur = i;
        unflash();
        if (!states[i].state) states[i].state = makeState(tabs[i].unit);
        view.setState(states[i].state);
        const t = tabs[i];
        box.querySelectorAll('.bedit-tabs button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.tab === i)));
        $('.bedit-where').textContent = where(t.unit);
        $('.bedit-conflict').hidden = true;
        status('');
        paint();
        preview();
        if (focus) view.focus();
      }

      // 移到正文里点中的那一处：换到那种语言的页、放光标、亮一下所在的句子。只改选区，不进撤销记录。组字期间不动。
      // quiet：点的是链接、引用、批注等另有动作的地方，不抢焦点、不滚动页面。
      function locate(point, quiet = false) {
        if (view.composing) return false;
        let i = -1;
        let hit = null;
        // 一块分成几段时拿整块源码去对，落在哪一段就到哪一页；落在段之间的结构里就不算。
        for (const k of tabs.map((t, n) => n).filter((n) => tabs[n].preview && tabs[n].unit.lang === point.lang)) {
          const [head, tail] = tabs[k].unit.around || ['', ''];
          const src = textOf(k);
          const h = live.find(k, point, head + src + tail);
          if (!h || h.pos < head.length || h.pos > head.length + src.length) continue;
          const cut = (n) => Math.min(Math.max(n - head.length, 0), src.length);
          i = k;
          hit = { pos: cut(h.pos), from: cut(h.from), to: cut(h.to) };
          break;
        }
        if (!hit) return false;
        if (i !== cur) show(i, !quiet);
        view.dispatch({ selection: { anchor: hit.pos } });
        bring(hit.pos, quiet);
        flash(hit);
        if (!quiet) view.focus();
        return true;
      }
      // 让 pos 所在的那一行可见：先滚编辑器自己，尽量放进它露在窗口里的那一截；还不够才滚页面，只滚刚好够的距离，
      // 上面点中的那一句就尽量留在屏幕上。
      // 编辑器在窗口外时行高只是估计，滚进来才量准：滚一次、重量一次，到位置不变为止；页面的滚动量总从起点算，不会越滚越多。
      function bring(pos, quiet) {
        const margin = 12;
        const inner = view.scrollDOM;
        const start = win.scroller.scrollTop;
        const over = (top, bottom, lo, hi) => (bottom > hi ? bottom - hi : (top < lo ? top - lo : 0));
        for (let turn = 0; turn < 5; turn += 1) {
          view.requestMeasure();  // 下一句 coordsAtPos 会先量
          if (!view.coordsAtPos(pos)) view.dispatch({ effects: CM.EditorView.scrollIntoView(pos, { y: 'center' }) });
          let at = view.coordsAtPos(pos);
          if (!at) return;
          const was = [inner.scrollTop, win.scroller.scrollTop];
          const page = win.scroller.getBoundingClientRect();
          const box = inner.getBoundingClientRect();
          const row = at.bottom - at.top;
          const [lo, hi] = [Math.max(box.top, page.top), Math.min(box.bottom, page.bottom)];
          // 编辑器大半还在窗口外、页面免不了要滚：把这一行放到编辑器靠上处（上面留两行），页面就滚得最少。
          if (hi - lo > 4 * row) inner.scrollTop += over(at.top, at.bottom, lo + margin, hi - margin);
          else inner.scrollTop += at.top - box.top - 2 * row;
          at = view.coordsAtPos(pos) || at;
          const moved = win.scroller.scrollTop - start;
          if (!quiet) win.scroller.scrollTop = start + over(at.top + moved, at.bottom + moved, page.top + margin, page.bottom - margin);
          if (Math.abs(inner.scrollTop - was[0]) < 1 && Math.abs(win.scroller.scrollTop - was[1]) < 1) return;
        }
      }
      // 亮一下源码里的这一句：与正文的句子高亮同一套（.sent-hit），画在编辑器的滚动层里，跟着滚；改动或换页就撤掉，
      // 窗口变宽变窄、重新换行时按原来的进度重画。
      let lit = null;
      function unflash() { if (lit) clearTimeout(lit.timer); lit = null; view.scrollDOM.querySelectorAll('.sent-hit').forEach((n) => n.remove()); }
      function flash({ from, to }) {
        unflash();
        lit = { from, to, start: performance.now(), timer: setTimeout(unflash, window.Sentence.FLASH_MS) };
        drawFlash();
      }
      function drawFlash() {
        view.scrollDOM.querySelectorAll('.sent-hit').forEach((n) => n.remove());
        if (!lit || closed) return;
        const [a, b] = [Math.max(lit.from, view.viewport.from), Math.min(lit.to, view.viewport.to)];  // 很长的源码只排版了一部分
        if (a >= b) return;
        const range = document.createRange();
        const [s, e] = [view.domAtPos(a), view.domAtPos(b)];
        range.setStart(s.node, s.offset);
        range.setEnd(e.node, e.offset);
        const host = view.scrollDOM;
        const base = host.getBoundingClientRect();
        for (const r of window.Sentence.lineRects(range)) {
          const d = document.createElement('div');
          d.className = 'sent-hit';
          d.style.cssText = `left:${r.left - base.left + host.scrollLeft}px;top:${r.top - base.top + host.scrollTop}px;width:${r.width}px;height:${r.height}px;animation-delay:${lit.start - performance.now()}ms`;
          host.appendChild(d);
        }
      }

      // “对比”开着时请服务端带上修订标记。redo：只是对比开合或换了基准，编辑中的源码又正好渲染不出来时，
      // 用上一次可用的源码重算标记。
      async function preview(i = cur, redo = '') {
        const [t, s] = [tabs[i], states[i]];
        if (!t.preview) return;
        const mine = (s.seq = (s.seq || 0) + 1);
        const src = redo || textOf(i);
        const want = diffBase(pid, t.unit.lang)?.base || '';
        const say = (why) => {
          if (why && want && want !== s.base0 && s.src && s.src !== src) preview(i, s.src);
          if (redo) return; if (i === cur) { failed = !!why; status(why && `预览失败：${esc(why)}。上方保留上一次可用的内容。`, true); } };
        try {
          const { items } = await env.api(`papers/${at.pid}/blocks/preview${docQuery(at)}`, {
            method: 'POST', body: { ...t.unit, text: src, ...(want ? { base: want, keys: unitRows(pid, t.unit.lang).map(({ row }) => row.key) } : {}) } });
          if (closed || mine !== s.seq) return;
          if (view.composing) { arm(); return; }
          if (src !== s.base) {
            if (src.replace(/(^|[^\\])%.*/g, '$1').trim() && !items.some((it) => !it.gone && hasContent(it.html))) { say('这段源码暂时渲染不出内容'); return; }
            // 只查换掉的条目：比原来多出公式错误，就是公式还没写完
            const key = (it) => itemHtml(it, esc);
            const [was, now] = [new Set((s.items || []).map(key)), new Set(items.map(key))];
            const err = mathErrors(items.filter((it) => !was.has(key(it))), t.unit.lang);
            if (err.n > mathErrors((s.items || []).filter((it) => !now.has(key(it))), t.unit.lang).n) { say(`公式不完整或有误（${err.why}）`); return; }
          }
          s.items = items;
          s.base0 = want;  // 标记相对的基准（没带标记为空）
          s.src = src;
          paint();
          if (failed) say('');
        } catch (err) {
          if (!closed && mine === s.seq) say(err.message);
        }
      }

      function report(d) {
        const name = { unknown_macros: '未识别宏', unresolved_refs: '未解析引用', unresolved_cites: '未解析文献' };
        const parts = [];
        for (const lang of Object.keys(d.after || {})) {
          for (const [k, label] of Object.entries(name)) {
            const a = (d.before[lang] || {})[k];
            const b = d.after[lang][k];
            if (a !== b) parts.push(`${LANG_NAME[lang] || lang}${label} ${a} → ${b}`);
          }
        }
        return parts.length ? parts.join('；') : '渲染统计无变化';
      }

      function conflict(d, mine) {
        const t = tabs[cur];
        const box2 = $('.bedit-conflict');
        box2.hidden = false;
        failed = false;
        if (!d.current) {
          box2.innerHTML = `<div class="warn">${esc(d.detail || '保存被拒绝')}：编号可能被改或删掉了。请复制你的修改后取消，重新打开。</div>`;
          return;
        }
        box2.innerHTML = `<div class="warn">${esc(d.detail)}，没有保存。</div>` +
          `<div class="bd-head">打开时 → 磁盘现在（${esc(where(d.current))}）</div><pre class="bd">${lineDiff(states[cur].base, d.current.text, esc)}</pre>` +
          `<div class="bd-head">打开时 → 你的修改</div><pre class="bd">${lineDiff(states[cur].base, mine, esc)}</pre>` +
          '<div class="bd-actions"><button class="btn small bd-redo" type="button">基于磁盘版本重做</button>' +
          '<button class="btn small danger bd-force" type="button">用我的修改覆盖</button></div>';
        box2.querySelector('.bd-redo').addEventListener('click', () => {
          t.unit = d.current;
          states[cur].base = d.current.text;
          view.setState(states[cur].state = makeState(d.current));
          box2.querySelector('.bd-actions').innerHTML = '<span class="muted">编辑器已换成磁盘现在的版本；上面保留了你的修改，可照着重做。</span>';
          $('.bedit-where').textContent = where(t.unit);
          preview();
          view.focus();
        });
        box2.querySelector('.bd-force').addEventListener('click', () => {
          if (window.confirm('用你的修改覆盖磁盘上的这一块？磁盘上在你打开之后的改动会丢失。')) save(true);
        });
      }

      async function save(force) {
        if (busy) return;
        const t = tabs[cur];
        const mine = text();
        if (mine === states[cur].base && !force) { status('没有改动'); return; }
        const others = tabs.some((_, i) => i !== cur && states[i].state && states[i].state.doc.toString() !== states[i].base);
        if (others && !window.confirm('别的页还有未保存的修改，保存这一页后编辑器会关闭、那些修改会丢失。继续？')) return;
        busy = true;
        status('正在保存并重新渲染…');
        try {
          const auto = env.prefs.get('autoCompile', true);
          const { status: code, data } = await put(at, { unit: t.unit, base: states[cur].base, text: mine, force: !!force, compile: auto });
          if (code === 409) { status(''); conflict(data, mine); return; }
          if (code !== 200) throw new Error((data && data.detail) || `HTTP ${code}`);
          env.toast(`已保存 ${t.unit.file}。${report(data)}`);
          close(true, t.unit.kind !== 'body' || data.shared);
          if (data.compile === 'waiting' || data.compile === 'queued') watchCompile(at);
          else if (data.compile && !told.has(data.compile)) { told.add(data.compile); setTimeout(() => env.toast(data.compile, true), 2800); }
        } catch (err) {
          status(`保存失败：${esc(err.message)}`, true);
        } finally { busy = false; }
      }

      function cancel() {
        if (dirty() && !window.confirm('放弃未保存的修改？')) return;
        close(false, false);
      }
      function close(saved, wide) {
        closed = true;
        clearTimeout(timer);
        unflash();
        // 拆掉编辑器会改变段高（导言还会改变整篇正文的位置），先记下当前视口。
        if (box.isConnected) win.keepPosition(box.closest('.doc-root > .row'));
        if (saved) live.keep(); else live.clear();
        view.destroy();
        const host = box.parentElement;
        host?.classList.remove('has-bedit');
        box.remove();
        if (host?.matches('.row')) win.part('editDiff')?.editing(host, false);
        win.restorePosition();
        LIVE.delete(handle);
        onDone(saved, wide);
      }

      async function recheck() {
        view.requestMeasure();
        for (let i = 0; i < tabs.length; i += 1) {
          if (!states[i].state && i !== cur) continue;
          const { status: code, data } = await put(at, { unit: tabs[i].unit, base: states[i].base, text: '', check: true });
          if (closed) return;
          if (code === 200 && data && data.unit) {  // 没变，但行号可能移了、编号可能重排：刷新预览
            tabs[i].unit = data.unit;
            if (i === cur) $('.bedit-where').textContent = where(data.unit);
            preview(i);
          }
          if (code !== 409) continue;
          const mine = textOf(i);
          if (i !== cur) show(i);
          conflict(data, mine);
          return;
        }
      }
      // 文档重画后：没改过的页以新页面为准，改过的把最近一次预览画回去。
      function repaint(fresh) {
        if (fresh) states.forEach((s, i) => { if (textOf(i) === s.base) s.items = null; });
        paint();
      }
      // 重画前后保住输入焦点（光标与撤销记录在编辑器状态里，不受影响）。
      async function settled() {
        while (view.composing && !closed) await new Promise((r) => setTimeout(r, 50));
        return !closed && view.hasFocus;
      }
      // “对比”开合或换了基准：关掉时马上去掉标记，打开时先请服务端比完再换上。只重画预览，不碰编辑器。
      let marks = '';
      function diffChanged() {
        if (closed || at.pid !== win.pid || at.doc !== win.doc || !win.data) return;
        const now = [...new Set(tabs.filter((t) => t.preview).map((t) => t.unit.lang))].map((l) => diffBase(pid, l)?.base || '').join('|');
        if (now === marks) return;
        marks = now;
        paint();
        tabs.forEach((t, i) => { if (t.preview && (i === cur || states[i].items)) preview(i); });
      }
      const edits = (u) => tabs.some((t) => t.preview && t.unit.file === u.file && t.unit.lang === u.lang && t.unit.id === u.id);
      const covers = (el, lang) => tabs.some((t) => t.preview && t.unit.lang === lang) && unitRows(pid, lang).some((r) => r.el === el);
      const handle = { dirty, recheck, repaint, settled, edits, covers, locate, diffChanged, focus: () => view.focus(), win, at };
      LIVE.add(handle);

      $('.bedit-tabs').addEventListener('click', (ev) => { const b = ev.target.closest('button[data-tab]'); if (b) show(+b.dataset.tab); });
      $('.bedit-save').addEventListener('click', () => save(false));
      $('.bedit-cancel').addEventListener('click', cancel);
      show(active);
      if (point) locate(point);
      return handle;
    }

    // 编辑器里的点击不当作段落上的点击（选段、批注选区、引用跳转）。
    const stop = (box) => ['click', 'mouseup', 'touchend'].forEach((n) => box.addEventListener(n, (ev) => ev.stopPropagation()));

    const afterSave = (at, saved, wide) => { if (saved) env.reloadDoc(at.pid, wide ? '' : at.doc); };

    // ---------------------------------------------------------------- 从正文点击处定位到源码
    // 一格里现在显示的那份文字：预览优先；开着对比时是对比。
    function rootOf(el, lang) {
      const holder = el.querySelector(':scope > .cells, :scope > .heading-cells');
      const cell = holder && (holder.querySelector(`:scope > [data-lang="${lang}"].live`) || holder.querySelector(`:scope > [data-lang="${lang}"]`));
      return cell && ([...cell.querySelectorAll(':scope > .diff, :scope > .content')].find((x) => x.getClientRects().length) || cell);
    }
    // 最近一次点过或选过的地方：{ pid, lang, text（那一格的文字，变了就作废）, index, after, at, used }。
    let picked = null;
    const CELL = '.doc-root > .row > .cells > [data-lang], .doc-root > .row > .heading-cells > [data-lang]';
    // 另有动作的地方：照常做原来的事，源码里只悄悄跟着定位。
    const ACTIVE = 'a[href], .citegroup, .cite, .xref, mark.qmark, .qmark-math, .ev-mark, .ev-math, .unk-mark, img, .fig-pdf';
    function pick(node, find) {
      const cell = (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement)?.closest(CELL);
      if (!cell || !win.root.contains(cell)) return null;
      const el = cell.closest('.row');
      const root = rootOf(el, cell.dataset.lang);
      const p = root && find(root);
      return p && { pid: el.dataset.pid, lang: cell.dataset.lang, text: p.flat.text, index: p.index, after: p.after, at: `${win.pid}|${win.doc}`, used: false };
    }
    function use(handle, quiet) { picked.used = true; return handle.locate(picked, quiet); }
    win.root.addEventListener('click', (ev) => {
      const t = ev.target;
      if (!(t instanceof Element) || t.closest('.bedit, .preamble-box') || !window.getSelection().isCollapsed) return;
      const el = t.closest('.doc-root > .row');
      if (!el || t.closest('button, input, select, textarea, summary, label')) return;
      const inCell = t.closest(CELL);
      if (!inCell) { if (picked && picked.pid !== el.dataset.pid) picked = null; return; }
      picked = pick(t, (root) => window.Sentence.pointAt(root, ev.clientX, ev.clientY) || firstIn(root, t));
      if (!picked) return;
      const open = [...rows.values()].find(({ handle }) => handle.covers(el, picked.lang));
      if (open) use(open.handle, !!t.closest(ACTIVE) || (env.mode() !== 'desk' && !!t.closest('.table-wrap')));
    });
    // 点到的是图这类没有文字的东西：取它里面或后面的第一处文字。
    function firstIn(root, t) {
      const flat = window.Sentence.flatten(root);
      const part = flat.parts.find((p) => { const n = p.math || p.node; return t.contains(n) || (t.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING); });
      return part ? { flat, index: part.start, after: false } : null;
    }
    // 选过的文字也记下（取开头），等按“源码”时用；不移动光标、不动选区。
    function onSelect() {
      const sel = window.getSelection();
      if (sel.isCollapsed || !sel.rangeCount) return;
      const r = sel.getRangeAt(0);
      if (!win.root.contains(r.startContainer)) return;
      const p = pick(r.startContainer, (root) => {
        const flat = window.Sentence.flatten(root);
        const part = flat.parts.find((x) => (x.math ? x.math.contains(r.startContainer) || r.comparePoint(x.math, 0) >= 0
          : x.node === r.startContainer ? r.startOffset < x.node.data.length : r.comparePoint(x.node, 0) >= 0));
        return part ? { flat, index: part.start + (part.node === r.startContainer ? r.startOffset : 0), after: false } : null;
      });
      if (p) picked = p;
    }
    document.addEventListener('selectionchange', onSelect);

    // ---------------------------------------------------------------- 正文块
    async function editRow(el) {
      const point = el && picked && picked.pid === el.dataset.pid && picked.at === `${win.pid}|${win.doc}` ? picked : null;
      if (!el || el.querySelector(':scope > .bedit')) {
        const open = el && rows.get(el.dataset.pid);
        if (el && !(open && point && !point.used && use(open.handle))) el.querySelector('.bedit .cm-content')?.focus();
        return;
      }
      const row = win.rowOf(el);
      if (row.deleted) return;
      curWin = win;
      const langs = Object.keys(row.cells || {}).filter((l) => row.cells[l]);  // 缺的语言是 null
      if (!langs.length) return;
      const box = document.createElement('div');
      box.className = 'bedit';
      box.innerHTML = '<div class="muted">正在载入源码…</div>';
      stop(box);
      place(el, box);
      const at = { pid: win.pid, doc: win.doc };
      const pid = el.dataset.pid;
      try {
        const got = await Promise.all(langs.map((l) => env.api(`papers/${win.pid}/blocks?` + new URLSearchParams({
          lang: l, file: row.cells[l].file, line: row.cells[l].line, ...(win.doc !== 'main' ? { doc: win.doc } : {}) }))));
        // 页面比磁盘旧、行号已错位时会取到别的块：不能把它画到这一段的位置上。
        if (row.id && !row.unmarked && got.some((g) => g.unit.id !== row.id)) throw new Error('稿件在磁盘上已改动，请先重新载入文档');
        const other = [...rows.values()].find(({ handle }) => got.some((g) => handle.edits(g.unit)));
        if (other) {  // 标题与它前面那段常在同一块源码里
          el.classList.remove('has-bedit');
          box.remove();
          if (!(point && use(other.handle))) {
            win.goTo(other.box, win.scroller.clientHeight / 3);
            other.handle.focus();
          }
          env.toast('这一处与已打开的源码是同一块');
          return;
        }
        const tabs = got.flatMap((g, i) => g.units.map((u, k) => ({
          label: `${LANG_NAME[langs[i]]}源码${g.units.length > 1 ? `（${k + 1}/${g.units.length}）` : ''}`, unit: u, preview: true })));
        const seen = new Set();
        for (const g of got) {
          for (const u of g.related) {
            if (seen.has(u.file)) continue;
            seen.add(u.file);
            tabs.push({ label: u.file.split('/').pop() + (u.shared ? '（共用）' : ''), unit: u, preview: false });
          }
        }
        const want = point && langs.includes(point.lang) ? point.lang
          : ((win.viewState && win.viewState.langs) || []).find((l) => langs.includes(l)) || langs[0];
        if (point) point.used = true;
        const mine = got[Math.max(0, langs.indexOf(want))].unit;
        const first = tabs.findIndex((t) => t.unit.lang === mine.lang && t.unit.start === mine.start && t.unit.file === mine.file);
        const handle = await openEditor(box, tabs, first, (saved, wide) => {
          rows.delete(pid);
          afterSave(at, saved, wide);
        }, pid, point);
        rows.set(pid, { box, handle });
        const now = win.rowElOf(pid);
        if (now) win.part('editDiff')?.editing(now, true);
        noteDiff(rows.get(pid), pid);
      } catch (err) {
        box.innerHTML = `<div class="warn">打不开源码：${esc(err.message)}</div>`;
        setTimeout(() => { if (box.parentElement) box.parentElement.classList.remove('has-bedit'); box.remove(); }, 4000);
      }
    }
    function place(el, box) {
      const notes = el.querySelector(':scope > .notes');
      if (notes) el.insertBefore(box, notes); else el.appendChild(box);
      el.classList.add('has-bedit');
    }

    // 记下手动打开的对比，重画后接着开（重画时旧的行可能已经先清掉了，所以开合时就记）。
    function noteDiff(open, pid) {
      const el = win.rowElOf(pid);
      if (el && el.contains(open.box)) open.diff = win.part('editDiff')?.keep(el) || '';
    }
    // 文档重新渲染后：打开着的编辑器（连同草稿）挂回同一块并核对磁盘；那一块不在了（或换了文档）就放在最上方。
    function reattach() {
      for (const [pid, open] of rows) {
        const { box, handle } = open;
        const same = handle.at.pid === win.pid && handle.at.doc === win.doc;
        const el = same && win.rowElOf(pid);
        if (el) {
          place(el, box);
          win.part('editDiff')?.editing(el, true);
          if (open.diff) win.part('editDiff')?.reopen(el, open.diff);
        } else {
          win.root.prepend(box);
          box.dataset.orphan = `${handle.at.doc} · ${pid}`;
        }
        handle.repaint(true);
        handle.recheck().catch(() => {});
      }
      if (refocus && LIVE.has(refocus)) refocus.focus();
      refocus = null;
    }
    let refocus = null;  // 重画前正在输入的编辑器

    // ---------------------------------------------------------------- 导言（文档最上方，默认折叠；不是段落，不计已读与统计）
    function preambleBox() {
      const box = document.createElement('details');
      box.className = 'preamble-box';
      box.dataset.at = `${win.pid}|${win.doc}`;
      box.innerHTML = '<summary>导言 <span class="muted">（\\documentclass 到 \\begin{document}，及其中 \\input 的本地文件；点开按块编辑）</span></summary><div class="pre-body"></div>';
      stop(box);
      box.addEventListener('toggle', () => { preambleOpen = box.open; if (box.open && !box.dataset.loaded) loadPreamble(box); });
      return box;
    }
    async function loadPreamble(box) {
      const body = box.querySelector('.pre-body');
      body.innerHTML = '<div class="muted">载入中…</div>';
      try {
        const d = await env.api(`papers/${win.pid}/blocks/preamble${docQuery(win)}`);
        box.dataset.loaded = '1';
        const langs = Object.keys(d.langs);
        curWin = win;
        let lang = ((win.viewState && win.viewState.langs) || []).find((l) => d.langs[l]) || langs[0];
        const draw = () => {
          const units = d.langs[lang];
          body.innerHTML = (langs.length > 1 ? `<div class="seg pre-langs">${langs.map((l) => `<button type="button" data-lang="${l}" aria-pressed="${l === lang}">${LANG_NAME[l]}稿</button>`).join('')}</div>` : '') +
            units.map((u, i) => `<div class="pre-unit" data-i="${i}"><div class="pre-head"><code>${esc(where(u))}</code>` +
              `${u.shared ? '<span class="badge plain">多语言共用</span>' : ''}<button class="btn ghost small pre-edit" type="button">编辑</button></div>` +
              `<pre class="pre-src">${esc(u.text)}</pre></div>`).join('');
        };
        draw();
        body.addEventListener('click', (ev) => {
          const lb = ev.target.closest('.pre-langs button');
          if (lb) { lang = lb.dataset.lang; draw(); return; }
          const eb = ev.target.closest('.pre-edit');
          if (!eb) return;
          const wrap = eb.closest('.pre-unit');
          if (wrap.querySelector('.bedit')) return;
          const u = d.langs[lang][+wrap.dataset.i];
          const ed = document.createElement('div');
          ed.className = 'bedit';
          wrap.appendChild(ed);
          wrap.classList.add('editing');
          const at = { pid: win.pid, doc: win.doc };
          openEditor(ed, [{ label: u.file.split('/').pop(), unit: u, preview: false }], 0, (saved, wide) => {
            wrap.classList.remove('editing');
            afterSave(at, saved, wide);
          }).then((handle) => { ed.handle = handle; }).catch((err) => { ed.innerHTML = `<div class="warn">${esc(err.message)}</div>`; });
        });
      } catch (err) {
        body.innerHTML = `<div class="warn">载入导言失败：${esc(err.message)}</div>`;
      }
    }


    return {
      provides: { livePreview: { diffChanged() { rows.forEach(noteDiff); for (const { handle } of rows.values()) handle.diffChanged(); } }, editingRow: () => win.root.querySelector(':scope > .row.has-bedit:focus-within') || win.root.querySelector(':scope > .row.has-bedit') },
      // 正文块与导言里打开着的编辑器有未保存的修改
      dirty: () => [...rows.values(), ...(preamble ? [...preamble.querySelectorAll('.bedit')].map((ed) => ({ handle: ed.handle })) : [])]
        .some(({ handle }) => handle && handle.dirty()),
      rowActions: (row) => (row.deleted ? '' : EDIT_BTN),
      headingActions: () => EDIT_BTN,
      clicks: { '.act-source': (el) => editRow(el) },
      keys: { KeyS: () => editRow(win.currentRow()) },
      async beforeRender() {
        for (const h of LIVE) {
          if (h.win !== win || !await h.settled()) continue;
          refocus = h;
          win.keepPosition(win.root.querySelector(':scope > .row.has-bedit:focus-within'));
        }
      },
      viewChanged() { for (const { handle } of rows.values()) handle.repaint(false); },
      destroy() { document.removeEventListener('selectionchange', onSelect); },
      rendered() {
        // 导言里有编辑器（同一文档）时沿用原来的导言框，草稿与展开状态都在；否则新建（内容按需重新载入）。
        const keep = preamble && preamble.dataset.at === `${win.pid}|${win.doc}` && [...preamble.querySelectorAll('.bedit')];
        if (keep && keep.length) {
          win.root.prepend(preamble);
          keep.forEach((ed) => ed.handle && ed.handle.recheck().catch(() => {}));
        } else {
          preamble = preambleBox();
          win.root.prepend(preamble);
          if (preambleOpen) preamble.open = true;
        }
        reattach();
      },
    };
  }
})();
