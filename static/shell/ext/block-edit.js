// 文档扩展 block-edit（后端插件 block-edit）：按块编辑 LaTeX 源码，每个阅读窗口一份。
// 段头“源码”按钮与 s 键（当前焦点或窗口顶部那一块）在该块原位展开编辑器（CodeMirror 6，首次打开时才载入
// static/vendor/codemirror/）：中文 / 英文源码各一页，块里引用的共享文件（表体等）另各一页；文档最上方是可折叠的“导言”，
// 导言区与它 \input 的本地文件按块编辑。正文块输入后约 300 ms 刷新预览（服务端用同一渲染器渲染这一块）；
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

    // ---------------------------------------------------------------- 编辑器（一组页：每页一个单元）
    // tabs：[{ label, unit, preview }]；box 为放编辑器的元素；onDone(saved) 在关闭时调用。
    // 返回 { dirty, recheck }：recheck 在文档重新载入、编辑器挂回后核对磁盘（这一块变了就进入冲突对比）。
    async function openEditor(box, tabs, active, onDone) {
      const CM = await loadCM();
      const at = { pid: win.pid, doc: win.doc };  // 编辑器属于打开它时的论文与文档
      box.innerHTML = '<div class="bedit-bar">' +
        `<div class="seg bedit-tabs" role="tablist">${tabs.map((t, i) => `<button type="button" data-tab="${i}">${esc(t.label)}</button>`).join('')}</div>` +
        '<span class="bedit-where"></span><span class="bedit-gap"></span>' +
        '<button class="btn primary small bedit-save" type="button" title="保存（Ctrl/⌘+S）">保存</button>' +
        '<button class="btn small bedit-cancel" type="button" title="取消（Esc）">取消</button></div>' +
        '<div class="bedit-note"></div><div class="bedit-cm"></div><div class="bedit-conflict" hidden></div>' +
        '<div class="bedit-preview"></div><div class="bedit-status" role="status"></div>';
      const $ = (s) => box.querySelector(s);
      const states = tabs.map((t) => ({ base: t.unit.text, state: null }));
      let cur = -1;
      let timer = 0;
      let seq = 0;
      let busy = false;
      const keys = CM.keymap.of([
        { key: 'Mod-s', preventDefault: true, run: () => { save(false); return true; } },
        { key: 'Escape', run: () => { cancel(); return true; } },
      ]);
      const changed = CM.EditorView.updateListener.of((u) => { if (u.docChanged) { clearTimeout(timer); timer = setTimeout(preview, DEBOUNCE_MS); } });
      const makeState = (u) => CM.EditorState.create({ doc: u.text, extensions: [keys, changed, ...CM.extensions({ firstLine: u.start })] });
      const view = new CM.EditorView({ parent: $('.bedit-cm'), state: makeState(tabs[active].unit) });
      states[active].state = view.state;
      const text = () => view.state.doc.toString();
      const dirty = () => tabs.some((t, i) => (i === cur ? text() : (states[i].state ? states[i].state.doc.toString() : states[i].base)) !== states[i].base);
      const status = (msg, warn = false) => { $('.bedit-status').innerHTML = msg ? `<span class="${warn ? 'warn' : 'muted'}">${msg}</span>` : ''; };

      function show(i) {
        if (cur >= 0) states[cur].state = view.state;
        cur = i;
        if (!states[i].state) states[i].state = makeState(tabs[i].unit);
        view.setState(states[i].state);
        const t = tabs[i];
        box.querySelectorAll('.bedit-tabs button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.tab === i)));
        $('.bedit-where').textContent = where(t.unit);
        $('.bedit-note').textContent = '保存会直接写回原 .tex 文件。' +
          (t.unit.shared ? '此文件由多种语言的稿件共用，改动同时影响各语言。' : '');
        $('.bedit-conflict').hidden = true;
        status('');
        preview();
        view.focus();
      }

      async function preview() {
        const t = tabs[cur];
        const pv = $('.bedit-preview');
        if (!t.preview) {
          pv.innerHTML = '<div class="muted">导言与共享文件没有单独的渲染：保存后重新渲染全文，并报告未识别宏、未解析引用的变化。</div>';
          return;
        }
        const mine = (seq += 1);
        try {
          const d = await env.api(`papers/${at.pid}/blocks/preview${docQuery(at)}`, { method: 'POST', body: { lang: t.unit.lang, file: t.unit.file, start: t.unit.start, end: t.unit.end, text: text() } });
          if (mine !== seq) return;
          const L = window.DocRender && window.DocRender.htmlLang ? window.DocRender.htmlLang(win.data, t.unit.lang) : (t.unit.lang === 'zh' ? 'zh-CN' : t.unit.lang);
          pv.innerHTML = `<div class="bedit-plabel">预览</div><div class="cell ${t.unit.lang}" data-lang="${t.unit.lang}" lang="${L}">` + (d.items.map((it) => (it.type === 'heading'
            ? `<div class="inline-heading ${esc(it.level)}">${it.number ? `<span class="hnum">${esc(it.number)} </span>` : ''}${it.html}</div>`
            : `<div class="content">${it.html}</div>`)).join('') || '<div class="muted">（这一块渲染后没有可见内容）</div>') + '</div>';
          win.renderMath(pv);
        } catch (err) {
          if (mine === seq) pv.innerHTML = `<div class="warn">预览失败：${esc(err.message)}</div>`;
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
        clearTimeout(timer);
        // 拆掉编辑器会改变段高（导言还会改变整篇正文的位置），先记下当前视口。
        if (saved && box.isConnected) win.keepPosition(box.closest('.doc-root > .row'));
        view.destroy();
        box.parentElement?.classList.remove('has-bedit');
        box.remove();
        LIVE.delete(handle);
        onDone(saved, wide);
      }

      async function recheck() {
        view.requestMeasure();
        for (let i = 0; i < tabs.length; i += 1) {
          if (!states[i].state && i !== cur) continue;
          const { status: code, data } = await put(at, { unit: tabs[i].unit, base: states[i].base, text: '', check: true });
          if (code !== 409) continue;
          const mine = i === cur ? text() : states[i].state.doc.toString();
          if (i !== cur) show(i);
          conflict(data, mine);
          return;
        }
      }
      const handle = { dirty, recheck, at };
      LIVE.add(handle);

      $('.bedit-tabs').addEventListener('click', (ev) => { const b = ev.target.closest('button[data-tab]'); if (b) show(+b.dataset.tab); });
      $('.bedit-save').addEventListener('click', () => save(false));
      $('.bedit-cancel').addEventListener('click', cancel);
      show(active);
      return handle;
    }

    // 编辑器里的点击不当作段落上的点击（选段、批注选区、引用跳转）。
    const stop = (box) => ['click', 'mouseup', 'touchend'].forEach((n) => box.addEventListener(n, (ev) => ev.stopPropagation()));

    const afterSave = (at, saved, wide) => { if (saved) env.reloadDoc(at.pid, wide ? '' : at.doc); };

    // ---------------------------------------------------------------- 正文块
    async function editRow(el) {
      if (!el || el.querySelector(':scope > .bedit')) { if (el) el.querySelector('.bedit .cm-content')?.focus(); return; }
      const row = win.rowOf(el);
      if (row.deleted) return;
      curWin = win;
      const langs = Object.keys(row.cells || {});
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
        const tabs = got.map((g, i) => ({ label: `${LANG_NAME[langs[i]]}源码`, unit: g.unit, preview: true }));
        const seen = new Set();
        for (const g of got) {
          for (const u of g.related) {
            if (seen.has(u.file)) continue;
            seen.add(u.file);
            tabs.push({ label: u.file.split('/').pop() + (u.shared ? '（共用）' : ''), unit: u, preview: false });
          }
        }
        const want = ((win.viewState && win.viewState.langs) || []).find((l) => langs.includes(l)) || langs[0];
        const handle = await openEditor(box, tabs, Math.max(0, langs.indexOf(want)), (saved, wide) => {
          rows.delete(pid);
          afterSave(at, saved, wide);
        });
        rows.set(pid, { box, handle });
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

    // 文档重新渲染后：打开着的编辑器（连同草稿）挂回同一块并核对磁盘；那一块不在了（或换了文档）就放在最上方。
    function reattach() {
      for (const [pid, { box, handle }] of rows) {
        const same = handle.at.pid === win.pid && handle.at.doc === win.doc;
        const el = same && win.rowElOf(pid);
        if (el) place(el, box);
        else {
          win.root.prepend(box);
          box.dataset.orphan = `${handle.at.doc} · ${pid}`;
        }
        handle.recheck().catch(() => {});
      }
    }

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
      provides: { editingRow: () => win.root.querySelector(':scope > .row.has-bedit:focus-within') || win.root.querySelector(':scope > .row.has-bedit') },
      // 正文块与导言里打开着的编辑器有未保存的修改
      dirty: () => [...rows.values(), ...(preamble ? [...preamble.querySelectorAll('.bedit')].map((ed) => ({ handle: ed.handle })) : [])]
        .some(({ handle }) => handle && handle.dirty()),
      rowActions: (row) => (row.deleted ? '' : EDIT_BTN),
      headingActions: () => EDIT_BTN,
      clicks: { '.act-source': (el) => editRow(el) },
      keys: { KeyS: () => editRow(win.currentRow()) },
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
