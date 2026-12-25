// 证据与双重核实（插件 evidence-ui，后端插件 evidence 提供 /api/papers/{pid}/evidence…）。
//   - 文档扩展 evidence-ui：正文里的主张标记（引文句内标记 + 徽标；引用编号与交叉引用编号按后端的忽略规则不算引文内容，
//     编号漂移后仍能标出；找不到引文的主张徽标放在段头）、段落筛选“证据”、窗口键 e / Shift+E 跳到下一条 / 上一条待作者确认
//     或有分歧的主张、顶栏“证据 n”（跟随焦点阅读窗口）；点标记打开应用“证据”。
//   - 应用“证据”：总览（按节或按状态分组、按状态筛选）与单条主张（原文 / 译文 / 原图 / 被引文献 / AI 与机械签名 / 作者确认）。
//     每个工作区一个窗口，跟随焦点阅读窗口的文档；点总览里的一行在阅读窗口里跳到该主张并显示它。
'use strict';
(function () {
  window.WmKeys.registerApp('KeyE', '下一条待确认或有分歧的证据', { plugin: 'evidence-ui' });
  window.WmKeys.registerApp('Shift+KeyE', '上一条待确认或有分歧的证据', { plugin: 'evidence-ui' });
  const STATUS_ORDER = ['author-rejected', 'disputed', 'awaiting-author', 'unverified', 'stale', 'verified'];
  const ATTENTION = ['awaiting-author', 'disputed', 'author-rejected'];
  const VERDICT = {
    support: ['支持', 'ok'], partial: ['部分支持', 'warn'], refute: ['不支持', 'bad'], unknown: ['无法判断', 'muted'],
    pass: ['通过', 'ok'], fail: ['未通过', 'bad'], confirm: ['作者确认', 'ok'], reject: ['作者存疑', 'bad'], revoke: ['撤销', 'muted'],
  };
  const GLYPH = { verified: '✓', 'awaiting-author': '◐', disputed: '!', 'author-rejected': '!', unverified: '○', stale: '⌀' };
  const KIND_NAME = { excerpt: '原文摘录', image: '原图', data: '数据来源', 'figure-data': '图表数据', note: '说明', xref: '内部引用' };
  // 筛选值：一个状态，或 problem（失效或失锚）。
  const FILTERS = [
    ['', '全部'], ['any', '有证据'], ['unverified', '未核实'], ['disputed', '有分歧'],
    ['awaiting-author', '待作者确认'], ['problem', '失效或失锚'], ['verified', '已核实'], ['author-rejected', '作者存疑'],
  ];
  const env = window.Tiling.env;
  const esc = (s) => env.esc(s);
  const firstText = (m) => { for (const v of Object.values(m || {})) if (v) return v; return ''; };

  // ---------------------------------------------------------------- 数据（每次现取：作者确认后、重新载入后都要新的）
  async function fetchEvidence(pid, doc) {
    const E = { claims: [], byPara: new Map(), byId: new Map(), statuses: {}, counts: {}, ignore: null };
    try {
      const data = await env.api(`papers/${encodeURIComponent(pid)}/evidence?doc=${encodeURIComponent(doc)}`);
      if (!Array.isArray(data.claims)) throw new Error('未返回主张列表');
      Object.assign(E, { claims: data.claims, hasStore: data.has_store, statuses: data.statuses || {}, counts: data.counts || {}, ignore: data.layout_rules || null });
      if (data.errors?.length) E.error = `${data.errors.length} 个文件读不了，${data.errors[0]}`;
    } catch (err) { E.error = err.message || String(err); }
    for (const c of E.claims) {
      E.byId.set(c.id, c);
      if (!E.byPara.has(c.anchor.para)) E.byPara.set(c.anchor.para, []);
      E.byPara.get(c.anchor.para).push(c);
    }
    return E;
  }
  const failure = (error) => `<div class="doc-error ev-error" role="alert">证据载入失败，${esc(error)} <button type="button" class="btn ev-retry">重试</button></div>`;
  const statusOf = (c) => c.check.status;
  const isProblem = (c) => c.check.status === 'stale' || c.check.unanchored;
  function matches(c, filter) {
    if (!filter || filter === 'any') return true;
    if (filter === 'problem') return isProblem(c);
    return statusOf(c) === filter;
  }
  const stClass = (c) => (c.check.unanchored && c.check.status !== 'verified' ? 'st-unanchored' : `st-${statusOf(c)}`);
  function statusBadge(c) {
    const name = c.check.status_name + (c.check.unanchored ? ' · 失锚' : '') + (c.check.en_hint ? ` · ${c.check.en_hint}` : '');
    return `<span class="badge ev-st ${stClass(c)}">${GLYPH[statusOf(c)] || ''} ${esc(name)}</span>`;
  }

  // ================================================================ 文档扩展：正文标记、筛选、e / Shift+E、顶栏胶囊
  window.Tiling.docExt('evidence-ui', { attach: (win) => evidencePart(win) });

  function evidencePart(win) {
    let E = { claims: [], byPara: new Map(), byId: new Map(), counts: {}, ignore: null };

    const warning = document.createElement('div');
    win.root.before(warning);
    warning.onclick = (ev) => {
      if (ev.target.closest('.ev-retry')) env.emit('reload', { pid: win.pid, doc: win.doc });
    };
    // 用 <span class="ev-mark"> 包住找到的引文；公式整体加类名。
    function wrap(found, claim) {
      const nodes = [];
      for (const part of found.flat.parts) {
        const s0 = Math.max(found.start, part.start);
        const e0 = Math.min(found.end, part.end);
        if (s0 >= e0) continue;
        if (part.math) {
          part.math.classList.add('ev-math');
          part.math.dataset.claim = claim.id;
          nodes.push(part.math);
          continue;
        }
        let node = part.node;
        if (e0 - part.start < node.data.length) node.splitText(e0 - part.start);
        if (s0 - part.start > 0) node = node.splitText(s0 - part.start);
        const span = document.createElement('span');
        span.className = `ev-mark ${stClass(claim)}`;
        span.dataset.claim = claim.id;
        node.parentNode.insertBefore(span, node);
        span.appendChild(node);
        nodes.push(span);
      }
      return nodes;
    }
    // 徽标的图形由 CSS 伪元素绘制：按钮内没有文字，不影响批注引文的匹配。
    function badge(claim) {
      const b = document.createElement('span');
      b.setAttribute('role', 'button');
      b.tabIndex = 0;
      b.className = `badge ev-badge ${stClass(claim)}` + (claim.check.unanchored ? ' unanchored' : '');
      b.dataset.label = GLYPH[statusOf(claim)] || '○';
      b.dataset.claim = claim.id;
      const label = `证据 ${claim.id}：${claim.check.status_name}${claim.check.unanchored ? '，引文不在段中' : ''}`;
      b.setAttribute('aria-label', label);
      b.title = label;
      return b;
    }
    function decorate(rowEl) {
      const row = win.rowOf(rowEl);
      const list = row.type === 'block' && !row.deleted ? E.byPara.get(row.id) : null;
      if (!list) return;
      rowEl.classList.add('has-evidence');
      const head = rowEl.querySelector('.row-head .badges');
      for (const claim of list) {
        let placed = false;
        for (const lang of Object.keys(claim.anchor.quote || {})) {
          const quote = (claim.anchor.quote || {})[lang];
          const root = rowEl.querySelector(`.cells > .cell[data-lang="${lang}"] > .content`);
          if (!quote || !root || root.querySelector(`[data-claim="${claim.id}"]`)) continue;
          const marks = claim.check.data?.marks?.filter((m) => m.lang === lang);
          if (claim.check.data && !marks?.length) continue;
          const first = marks?.[0];
          const scope = first?.cell != null ? root.querySelectorAll('td,th')[first.cell] : root;
          if (!scope) continue;
          const hit = window.Quote.find(scope, first?.quote || quote, first ? {} : { ignore: E.ignore });
          if (hit && first && marks.length === 1) {
            hit.start += first.offset;
            hit.end = hit.start + first.display.length;
            if (hit.flat.text.slice(hit.start, hit.end) !== first.display) continue;
          }
          if (!hit) continue;
          const nodes = wrap(hit, claim);
          // 独立的证据按钮放在完整引用之后，避免嵌套链接或截断编号。
          const last = nodes[nodes.length - 1];
          (win.referenceAt(last) || last.closest('a') || last).after(badge(claim));
          placed = true;
        }
        if (!placed) head.appendChild(badge(claim));
      }
    }

    // 顶栏“证据 n”：本窗口是焦点阅读窗口时由它来写（数字是待作者确认与有分歧的条数，没有时为总条数）。
    function updateChip() {
      const f = env.focusedDoc();
      if (!f || f.id !== win.id) return;
      const chip = document.getElementById('ev-chip');
      const waiting = E.counts['awaiting-author'] || 0;
      const disputed = (E.counts.disputed || 0) + (E.counts['author-rejected'] || 0);
      chip.hidden = !E.error && !E.claims.length;
      if (E.error) {
        chip.classList.add('attn');
        chip.textContent = '证据载入失败';
        chip.title = E.error;
        return;
      }
      chip.classList.toggle('attn', waiting + disputed > 0);
      chip.textContent = `证据 ${waiting + disputed || E.claims.length}`;
      chip.title = `证据 ${E.claims.length} 条：待作者确认 ${waiting}，有分歧或存疑 ${disputed}` +
        (E.counts.unverified ? `，未核实 ${E.counts.unverified}` : '') + (E.counts.unanchored ? `，失锚 ${E.counts.unanchored}` : '') + '。点开总览';
    }

    // 打开应用“证据”显示一条主张（同一工作区只有一个证据窗口）；正文里对应标记标为当前。
    function openClaim(id) {
      win.root.querySelectorAll('.ev-mark.active, .ev-badge.active').forEach((m) => m.classList.remove('active'));
      win.root.querySelectorAll(`[data-claim="${CSS.escape(id)}"]`).forEach((m) => m.classList.add('active'));
      const detail = () => env.showApp('evidence', {}, { doc: win.doc, claim: id }, win.id);
      const claim = E.byId.get(id);
      const open = win.part('openReference');
      if (!open || claim?.type !== 'literature') { detail(); return; }
      const refs = [...new Set((claim.evidence || []).map((item) => item.source?.bib).filter(Boolean))];
      if (!refs.length) refs.push(...new Set(claim.anchor.cite || []));
      if (!refs.length) { detail(); return; }
      const row = win.rowElOf(claim.anchor.para);
      const choose = (bib) => open(bib, row, { claim: id, unavailable: detail });
      if (refs.length === 1) { choose(refs[0]); return; }
      const anchor = row?.querySelector(`.ev-badge[data-claim="${CSS.escape(id)}"]`);
      if (!anchor) { detail(); return; }
      env.tooltip.show(anchor, refs.map((bib, i) =>
        `<div class="tt-item"><button type="button" class="link" data-ref="${i}">${esc(bib)}</button></div>`).join('') +
        '<button type="button" class="link" data-detail>核实整条主张</button>', (ev) => {
        if (ev.target.hasAttribute('data-ref')) choose(refs[+ev.target.dataset.ref]);
        if (ev.target.hasAttribute('data-detail')) { env.tooltip.hide(); detail(); }
      });
    }
    // 跳到一条主张：标记滚到窗口中部（找不到标记时滚到所在段），并打开它。
    function reveal(id) {
      const claim = E.byId.get(id);
      if (!claim) return;
      const mark = win.root.querySelector(`.ev-mark[data-claim="${CSS.escape(id)}"], .ev-badge[data-claim="${CSS.escape(id)}"]`);
      const row = mark ? mark.closest('.row') : win.rowElOf(claim.anchor.para);
      if (row) win.reveal(row);
      const el = mark?.getClientRects().length ? mark : row;  // 标记所在原文可能正被源码预览替下
      if (el) win.scroller.scrollTop += el.getBoundingClientRect().top - win.scroller.getBoundingClientRect().top - win.scroller.clientHeight / 2;
      openClaim(id);
    }
    // e / Shift+E：按正文顺序跳到下一条 / 上一条待作者确认（或有分歧）的主张；只算看得见的标记。
    function jump(dir) {
      const marks = [...win.root.querySelectorAll('.ev-badge')].filter((b) => {
        const c = E.byId.get(b.dataset.claim);
        return c && ATTENTION.includes(statusOf(c)) && !b.closest('.row[hidden]') && b.getClientRects().length;
      });
      if (!marks.length) { env.toast(E.error ? `证据载入失败，${E.error}` : '没有待作者确认的证据', !!E.error); return; }
      const box = win.scroller.getBoundingClientRect();
      const mid = box.top + box.height * 0.35;
      const pos = marks.map((m) => m.getBoundingClientRect().top - mid);
      let k = dir > 0 ? pos.findIndex((p) => p > 4) : pos.map((p, i) => [p, i]).filter(([p]) => p < -4).map(([, i]) => i).pop();
      if (k === undefined || k < 0) k = dir > 0 ? 0 : marks.length - 1;
      reveal(marks[k].dataset.claim);
    }

    // 点标记（含键盘 Enter / 空格）打开证据。
    win.root.addEventListener('keydown', (ev) => {
      const hit = (ev.key === 'Enter' || ev.key === ' ') && ev.target.closest('.ev-badge[data-claim]');
      if (hit) { ev.preventDefault(); openClaim(hit.dataset.claim); }
    });
    const off = env.on('wm', updateChip);

    return {
      async load() { E = await fetchEvidence(win.pid, win.doc); },
      rendered() {
        warning.innerHTML = E.error ? failure(E.error) : '';
        win.rowEls().forEach(decorate);
        updateChip();
      },
      // 返回 false：同处的批注高亮照常响应（点一下既打开证据也聚焦批注）。
      onClick(ev, t) {
        const hit = t.closest('.ev-badge[data-claim], .ev-mark[data-claim], .ev-math[data-claim]');
        if (hit) {
          openClaim(hit.dataset.claim);
          // 触屏表格默认全屏查看。点数据时只打开证据面板。
          if (E.byId.get(hit.dataset.claim)?.check.data) return true;
        }
        return false;
      },
      filters: [{
        key: 'evidence', order: 40, control: { type: 'select', label: '证据', options: FILTERS },
        test: (row, value) => !!E.error || (E.byPara.get(row.id) || []).some((c) => matches(c, value)),
        chip: (value) => E.error ? '证据筛选暂停' : `证据 ${(FILTERS.find(([v]) => v === value) || [0, value])[1]}`,
      }],
      keys: { KeyE: () => jump(1), 'Shift+KeyE': () => jump(-1) },
      provides: { evidence: { reveal }, showClaim: (id) => env.showApp('evidence', {}, { doc: win.doc, claim: id }, win.id) },
      destroy: off,
    };
  }

  // 顶栏胶囊：打开证据总览（跟随写它的那个阅读窗口）。
  document.addEventListener('DOMContentLoaded', () => {
    const chip = document.getElementById('ev-chip');
    env.on('wm', () => { if (!env.focusedDoc()) chip.hidden = true; });
    chip.addEventListener('click', () => {
      const f = env.focusedDoc();
      if (f) env.showApp('evidence', {}, { doc: f.inst.info().doc, claim: null }, f.id);
    });
  });

  // ================================================================ 应用“证据”
  if (window.Tiling.env.plugins.has('evidence-ui')) {
    window.Tiling.registerLink('evidence', ({ env, link, from }) =>
      env.showApp('evidence', { doc: link.doc }, { doc: link.doc, claim: link.claim }, from));
  }
  window.Tiling.app('evidence', {
    label: '证据',
    plugin: 'evidence-ui',
    launchItems: () => [{ hint: '主张、证据与核实总览', state: {}, single: true }],
    create: (host) => evidenceWindow(host),
  });

  function evidenceWindow(host) {
    const ov = Object.assign({ group: 'section', filter: '' }, env.prefs.get('ev-overview', {}));
    const st = { pid: null, doc: host.state.doc || 'main', claim: host.state.claim || null };
    let E = null;
    let data = null;     // 文档载入结果（按节分组用）

    // 跟随：传入目标时用目标的文档，否则用焦点阅读窗口的文档。
    let request = 0;
    async function load() {
      const seq = ++request;
      E = null;
      host.tools.replaceChildren();
      host.setObject('');
      host.setSub('');
      st.pid = env.paper();
      if (!st.pid) { host.body.innerHTML = '<div class="app-pane muted">先在这个工作区打开一篇论文。</div>'; return; }
      const doc = st.doc;
      host.body.innerHTML = '<div class="app-pane muted">正在载入证据…</div>';
      try {
        const got = await Promise.all([fetchEvidence(st.pid, doc), env.loadDocument(st.pid, doc)]);
        if (seq !== request) return;
        [E, data] = got;
        draw();
      } catch (err) {
        if (seq === request) host.body.innerHTML = failure(err.message);
      }
    }
    function draw() {
      const warning = E.error ? failure(E.error) : '';
      if (E.error && !E.claims.length) { host.body.innerHTML = warning; return; }
      host.body.innerHTML = warning + (st.claim && E.byId.has(st.claim) ? claimHtml(E.byId.get(st.claim)) : overviewHtml());
      const form = host.body.querySelector('.ev-reject');
      if (form) window.Tiling.env.ui.composer(form, {
        label: '问题说明', placeholder: '哪里有问题（可选）', action: '提交', required: false, cancel: () => rejectForm(false),
      });
      host.body.querySelectorAll('.ev-data-node').forEach((el) => loadNode(el));
      host.save();
    }

    // ---------------------------------------------------------------- 总览
    // 段落 → 所在节与正文顺序（按文档的行与目录）。
    function placeOf() {
      const out = new Map();
      const heads = new Map((data.toc || []).map((t) => [t.index, t]));
      const label = (t) => (t ? [t.number, firstText(t.texts)].filter(Boolean).join(' ') : '');
      let sec = null;
      let sub = null;
      data.rows.forEach((row, i) => {
        const t = heads.get(i);
        if (t && (t.level === 'section' || t.level === 'part')) { sec = t; sub = null; } else if (t && t.level === 'subsection') sub = t;
        if (row.type === 'block' && row.id && !out.has(row.id)) out.set(row.id, { order: i, sec: label(sec) || '（节前）', secKey: sec ? sec.index : -1, sub: label(sub) });
      });
      return out;
    }
    function overviewHtml() {
      const place = placeOf();
      const where = (c) => place.get(c.anchor.para) || { order: 1e9, sec: '（未找到段落）', secKey: 1e9, sub: '' };
      const list = E.claims.filter((c) => matches(c, ov.filter));
      const byStatus = ov.group === 'status';
      const groups = new Map();
      list.slice().sort((a, b) => (byStatus ? STATUS_ORDER.indexOf(statusOf(a)) - STATUS_ORDER.indexOf(statusOf(b)) : 0) ||
        where(a).order - where(b).order || a.id.localeCompare(b.id)).forEach((c) => {
        const key = byStatus ? statusOf(c) : where(c).secKey;
        if (!groups.has(key)) groups.set(key, { name: byStatus ? (E.statuses[statusOf(c)] || statusOf(c)) : where(c).sec, items: [] });
        groups.get(key).items.push(c);
      });
      const rowHtml = (c) => {
        const w = where(c);
        const cites = c.anchor.cite || [];
        const citeText = cites.length > 2 ? `${cites.slice(0, 2).join(', ')} 等 ${cites.length} 篇` : cites.join(', ');
        const xrefs = Object.values(c.check.xref?.targets || {}).map((x) => (x.ok ? `→ ${x.display}` : '→ 目标缺失'));
        const colTitle = cites.length ? cites.join(', ') : xrefs.join('，');
        const colText = citeText || xrefs.join('，') || c.type_name;
        const srcs = c.sources || [];
        const local = srcs.filter((x) => x.pdf_status === 'local').length;
        return `<tr data-claim="${esc(c.id)}" tabindex="0"><td class="ev-col-st">${statusBadge(c)}</td><td class="ev-col-id">${esc(c.id)}</td>` +
          `<td class="ev-col-para" title="${esc(w.sub || w.sec)}">${esc(c.anchor.para)}</td>` +
          `<td class="ev-col-cite" title="${esc(colTitle)}">${esc(colText)}</td>` +
          `<td class="num ev-col-pdf${local < srcs.length ? ' missing' : ''}" title="被引文献中有本地 PDF 的篇数">${srcs.length ? `${local}/${srcs.length}` : ''}</td>` +
          `<td class="ev-q">${esc(firstText(c.anchor.quote))}</td><td class="num ev-col-ai">${Object.keys(c.check.ai_latest || {}).length}</td></tr>`;
      };
      let body = '';
      for (const g of groups.values()) {
        const counts = {};
        g.items.forEach((c) => { counts[statusOf(c)] = (counts[statusOf(c)] || 0) + 1; });
        const detail = byStatus ? '' : STATUS_ORDER.filter((k) => counts[k]).map((k) => `${E.statuses[k] || k} ${counts[k]}`).join(' · ');
        body += `<tbody class="ev-group"><tr class="ev-group-head"><th colspan="7"><span class="ev-group-name">${esc(g.name)}</span>` +
          `<span class="ev-meta">${g.items.length} 条${detail ? ' · ' + esc(detail) : ''}</span></th></tr>${g.items.map(rowHtml).join('')}</tbody>`;
      }
      const opts = FILTERS.filter(([v]) => v !== 'any').map(([v, name]) => `<option value="${v}"${v === ov.filter ? ' selected' : ''}>${esc(name)}</option>`).join('');
      host.setObject(data.document?.name || '');
      host.setSub(`${E.error ? '已载入 ' : ''}${E.claims.length} 条`);
      host.tools.innerHTML = '<span class="seg ev-groups" role="group" aria-label="分组">' +
        ['section', 'status'].map((g) => `<button type="button" data-group="${g}" aria-pressed="${g === ov.group}">${g === 'section' ? '按节' : '按状态'}</button>`).join('') +
        `</span><select class="ev-filter" aria-label="按状态筛选">${opts}</select>` +
        (ov.filter ? `<span class="ev-shown">显示 ${list.length} 条</span>` : '');
      return '<div class="ev-overview ev-pane"><div class="ev-scroll">' + (list.length
        ? '<table class="ev-table"><thead><tr><th class="ev-col-st">状态</th><th class="ev-col-id">编号</th><th class="ev-col-para">段落</th>' +
          '<th class="ev-col-cite">引用</th><th class="num ev-col-pdf">PDF</th><th>引文</th><th class="num ev-col-ai">AI 签名</th></tr></thead>' + body + '</table>'
        : `<p class="ev-meta ev-empty">${E.claims.length ? '没有符合筛选的主张' : E.hasStore ? '本文档暂无主张' : '尚未建立证据库'}</p>`) + '</div></div>';
    }

    // ---------------------------------------------------------------- 单条主张
    function verdictTag(v) {
      const [name, cls] = VERDICT[v] || [v, 'muted'];
      return `<span class="badge ev-v v-${cls}">${esc(name)}</span>`;
    }
    const fmtTime = (iso) => (iso ? env.fmtTime(iso) : '');
    const fileUrl = (claim, kind, n) => `api/papers/${encodeURIComponent(st.pid)}/evidence/${claim.id}/${kind}/${n}`;
    // 每次只取一个节点和紧邻来源，展开下一层时才读取其内容。
    function nodeHtml(key, rev = '') {
      return `<div class="ev-data-node" data-key="${esc(key)}" data-rev="${esc(rev)}">正在核对来源…</div>`;
    }

    async function loadNode(el, offset = 0) {
      const key = el.dataset.key;
      try {
        const path = `papers/${encodeURIComponent(st.pid)}/evidence/data/${encodeURIComponent(key)}`;
        const { node, check, sources, total } = await env.api(path + '?offset=' + offset);
        if (!el.isConnected) return;
        const changed = el.dataset.rev && el.dataset.rev !== check.rev;
        const reason = check.reason || (changed ? '来源版本已变，请重新核对' : '');
        if (reason) {
          const confirm = host.tools.querySelector('[data-act=confirm]');
          if (confirm) confirm.disabled = true;
        }
        const value = node.kind === 'value';
        const title = value ? node.metric : node.kind === 'file' ? node.root + '/' + node.rel : node.dir;
        const run = check.sameCheckout ? '版本一致 · 未复跑' : '固定版本一致 · 工作树不同 · 未复跑';
        const state = reason || (check.preview ? '预览值' : value ? '汇总复算一致' : node.kind === 'file' ? '文件一致' : run);
        const count = check.counts || [];
        const lines = sources.map((src, index) => {
          const label = src.rel ? src.root + '/' + src.rel : src.metric || src.ref;
          const n = count[index + offset];
          const amount = n == null ? (src.rows ? src.rows + ' 行' : src.value || '') : n + (src.rows ? ' / ' + src.rows : '');
          return `<details class="ev-source" data-ref="${esc(src.ref)}"><summary><span>${esc(label)}</span>` +
            `<strong>${esc(String(amount))}</strong></summary></details>`;
        }).join('');
        const fields = [['数据项', key], ['单位', node.unit], ['操作', node.op], ['口径', node.scope],
          ['选择器', sources.some((s) => s.column || s.pointer != null || s.where) ?
            sources.map(({ref, column, where, pointer, rows}) => ({ref, column, where, pointer, rows})) : null],
          ['参数', node.params], ['差值', check.delta], ['绝对容差', node.atol], ['相对容差', node.rtol], ['步骤', node.steps], ['清单', node.manifest], ['SHA-256', node.sha256], ['版本', check.rev]];
        const details = fields.filter(([, v]) => v != null).map(([k, v]) =>
          `<dt>${k}</dt><dd>${esc(typeof v === 'string' ? v : JSON.stringify(v))}</dd>`).join('');
        el.innerHTML = `<div class="ev-data-name"><strong>${esc(title)}</strong>` +
          `<span class="badge ${reason || check.preview ? 'v-warn' : 'v-ok'}">${esc(state)}</span></div>` +
          (value ? `<div class="ev-values">登记 <b>${esc(String(node.value))}</b>　复算 <b>${esc(check.actual ?? '—')}</b> ${esc(node.unit)}</div>` : '') +
          lines + (offset ? `<button class="link" data-page="${offset - 50}">上一页</button>` : '') +
          (offset + 50 < total ? `<button class="link" data-page="${offset + 50}">下一页</button>` : '') +
          `<details class="ev-params"><summary>${value ? '查看口径与版本' : '查看来源与版本'}</summary><dl>${details}</dl></details>`;
        el.querySelectorAll('.ev-source').forEach((d) => {
          d.ontoggle = () => {
            if (!d.open || d.children.length > 1) return;
            d.insertAdjacentHTML('beforeend', nodeHtml(d.dataset.ref));
            loadNode(d.lastElementChild);
          };
        });
        el.querySelectorAll('[data-page]').forEach((b) => { b.onclick = () => loadNode(el, Number(b.dataset.page)); });
      } catch (err) {
        if (!el.isConnected) return;
        el.innerHTML = `<div role="alert">${esc(err.message)} <button type="button" class="btn">重试</button></div>`;
        el.querySelector('button').onclick = () => loadNode(el, offset);
      }
    }

    function itemHtml(claim, item, n) {
      if (item.kind === 'data' && item.ref) {
        const use = item.uses[0];
        return `<section class="ev-item ev-data"><div class="ev-meta">稿件 ${esc(use.display)}` +
          (use.column ? ` · ${esc(use.column)} · 第 ${use.part} 项` : '') + `</div>${nodeHtml(item.ref, item.rev)}</section>`;
      }
      const src = item.source || {};
      const where = item.kind === 'xref'
        ? esc([item.doc, item.label || item.para].filter(Boolean).join('#'))
        : [src.bib, src.doi && `DOI ${src.doi}`, src.arxiv && `arXiv ${src.arxiv}`, src.page && `第 ${src.page} 页`, src.locator]
          .filter(Boolean).map(esc).join(' · ');
      const pdf = src.pdf || (item.crop && item.crop.pdf);
      const pdfLink = pdf ? `<a class="link" target="_blank" rel="noopener" href="${fileUrl(claim, 'pdf', n)}${src.page ? '#page=' + src.page : ''}">打开 PDF${src.page ? ' 第 ' + src.page + ' 页' : ''}</a>` : '';
      let body = '';
      if (item.kind === 'excerpt') {
        body = `<div class="ev-quote" lang="${item.lang || 'en'}"><span class="ev-k">原文</span>${esc(item.original || '')}</div>` +
          (item.translation ? `<div class="ev-trans" lang="zh-CN"><span class="ev-k">译文</span>${esc(item.translation)}</div>` : '');
      } else if (item.kind === 'image') {
        body = `<figure class="ev-fig"><img src="${fileUrl(claim, 'media', n)}" alt="${esc(item.caption || '原图')}" loading="lazy">` +
          (item.caption ? `<figcaption>${esc(item.caption)}</figcaption>` : '') + '</figure>';
      } else if (item.kind === 'data' || item.kind === 'figure-data') {
        const led = item.ledger ? `<div><span class="ev-k">台账</span>${esc([item.ledger.file, item.ledger.section, item.ledger.row].filter(Boolean).join(' · '))}</div>` : '';
        body = '<div class="ev-meta">旧记录 · 未核数据</div>' + (item.value ? `<div><span class="ev-k">数值</span>${esc(item.value)}</div>` : '') + led +
          ((item.path || item.file) ? `<div><span class="ev-k">来源</span><code>${esc(item.path || item.file)}</code>${item.locator ? ' ' + esc(item.locator) : ''}</div>` : '') +
          (item.script ? `<div><span class="ev-k">脚本</span><code>${esc(item.script)}</code></div>` : '') +
          (item.extract ? `<div class="ev-quote"><span class="ev-k">摘录</span>${esc(item.extract)}</div>` : '');
      } else if (item.kind === 'xref') {
        const xr = claim.check.xref?.targets?.[String(n)];
        const fallback = [item.doc, item.label || item.para].filter(Boolean).join('#');
        const link = xr?.ok
          ? `<button type="button" class="link ev-xref-link" data-xref-doc="${esc(xr.doc)}" data-xref-target="${esc(xr.anchor || xr.para)}">→ ${esc(xr.display)}</button>`
          : `<span class="ev-xref-broken">→ ${esc(fallback)}</span><span class="ev-flag">${esc(xr?.reason || '引用目标不存在')}</span>`;
        body = `<div class="ev-xref">${link}</div>${item.note ? `<div class="ev-note">${esc(item.note)}</div>` : ''}`;
      } else {
        body = `<div>${esc(item.text || item.notes || '')}</div>`;
      }
      return `<section class="ev-item"><div class="ev-item-head"><strong>证据 ${n} · ${esc(KIND_NAME[item.kind] || item.kind)}</strong>` +
        `<span class="ev-where">${where}</span>${pdfLink}</div>${body}${item.notes ? `<div class="ev-note">${esc(item.notes)}</div>` : ''}</section>`;
    }
    // 被引文献：bib 元数据与本地 PDF（只作核实入口）。
    function sourcesHtml(claim) {
      const list = claim.sources || [];
      if (!list.length) return '';
      const items = list.map((x, i) => {
        const meta = [(x.authors || []).slice(0, 3).join(', ') + ((x.authors || []).length > 3 ? ' 等' : ''), x.venue, x.year].filter(Boolean).map(esc).join(' · ');
        const ids = [x.doi && `<a class="link" target="_blank" rel="noopener" href="https://doi.org/${encodeURI(x.doi)}">DOI ${esc(x.doi)}</a>`,
          x.arxiv && `<a class="link" target="_blank" rel="noopener" href="https://arxiv.org/abs/${encodeURIComponent(x.arxiv)}">arXiv ${esc(x.arxiv)}</a>`,
          x.pdf_status === 'local' ? `<a class="link" target="_blank" rel="noopener" href="${fileUrl(claim, 'source-pdf', i + 1)}">打开本地 PDF</a>`
            : '<span class="ev-flag">没有本地 PDF</span>'].filter(Boolean).join(' · ');
        return `<li><div><strong>${esc(x.title || x.bib)}</strong> <span class="ev-meta">${esc(x.bib)}</span></div>` +
          (meta ? `<div class="ev-meta">${meta}</div>` : '') + `<div class="ev-meta">${ids}</div></li>`;
      }).join('');
      return `<section><h5>被引文献（${list.length}）</h5><ul class="ev-sources">${items}</ul></section>`;
    }
    function signaturesHtml(ck) {
      const sig = (r, cls, model, extra) => `<li class="ev-sig${cls}">${verdictTag(r.verdict)}<span class="ev-model">${esc(model)}</span>` +
        `<span class="ev-meta">${esc(fmtTime(r.at))}</span>${extra}</li>`;
      const reason = (r) => `<div class="ev-reason">${esc(r.reason || '')}</div>`;
      const ai = ck.ai.map((r) => sig(r, '', r.model, (r.agent ? `<span class="ev-meta">${esc(r.agent)}</span>` : '') + reason(r))).join('');
      const tool = ck.tool.map((r) => sig(r, ' tool', '机械检查', reason(r))).join('');
      const stale = ck.stale.map((r) => sig(r, ' stale', r.model, '<span class="ev-flag">旧版本，已失效</span>')).join('');
      return `<section><h5>核实（${ck.ai.length} 条 AI 签名）</h5><ul class="ev-sigs">${ai || '<li class="ev-meta">还没有 AI 签名</li>'}${tool}${stale}</ul></section>`;
    }
    function claimHtml(claim) {
      const shortOf = (l) => (data.profiles?.[l]?.short) || ({ zh: '中', en: '英' }[l]) || l;
      const ck = claim.check;
      const q = claim.anchor.quote || {};
      const anchors = ck.anchors || {};
      const quoteLine = (lang, name) => (q[lang]
        ? `<div class="ev-line"><span class="ev-k">${name}</span>${esc(q[lang])}${anchors[lang] === false ? ' <span class="ev-flag">引文不在段中</span>' : ''}` +
          (lang === 'en' && ck.en_changed ? ' <span class="ev-flag ev-en-hint" title="签名之后英文引文改过；英文不进哈希，签名仍有效">英文引文已变（只作提示）</span>' : '') + '</div>' : '');
      const author = ck.author
        ? `<div class="ev-author-state">${verdictTag(ck.author.verdict)}<span class="ev-meta">${esc(fmtTime(ck.author.at))}</span>${ck.author.note ? `<div class="ev-reason">${esc(ck.author.note)}</div>` : ''}</div>`
        : '<div class="ev-author-state ev-meta">尚未确认当前版本</div>';
      host.setObject('');
      host.setSub('');
      host.tools.innerHTML = `<strong class="ev-id win-current">${esc(claim.id)}</strong>` +
        '<button type="button" class="link" data-act="overview" aria-label="返回证据总览">← 总览</button>' +
        `<span class="ev-decisions"><button type="button" class="btn small primary" data-act="confirm"${(ck.data && (!ck.data.ok || ck.unanchored)) || (ck.xref && !ck.xref.ok) ? ' disabled' : ''}>确认</button>` +
        '<button type="button" class="btn small" data-act="reject">有问题…</button></span>';
      return `<div class="ev-claim-pane ev-pane"><div class="ev-head"><div class="ev-title"><span>${esc(claim.type_name)}</span>` +
        `<span class="ev-meta">${esc(claim.anchor.para)}</span><span class="ev-meta ev-hash" title="内容哈希 ${esc(ck.hash)}">${esc(ck.hash.slice(0, 12))}</span></div>` +
        `${statusBadge(claim)}</div><div class="ev-body">` +
        '<form class="ev-reject" hidden></form>' +
        `<section class="ev-claim">${claim.statement ? `<div class="ev-statement">${esc(claim.statement)}</div>` : ''}` +
        (ck.data?.ok && env.mode() !== 'phone' ? '<button class="link" data-act="locate">定位原文</button>' : '') +
        (ck.data?.reason ? `<div class="ev-note" role="alert">${esc(ck.data.reason)}</div>` : '') +
        (ck.xref?.reason ? `<div class="ev-note" role="alert">${esc(ck.xref.reason)}</div>` : '') +
        Object.keys(q).map((l) => quoteLine(l, shortOf(l))).join('') +
        ((claim.anchor.cite || []).length ? `<div class="ev-line"><span class="ev-k">引用</span>${claim.anchor.cite.map(esc).join('，')}</div>` : '') +
        (claim.notes ? `<div class="ev-note">${esc(claim.notes)}</div>` : '') + '</section>' +
        sourcesHtml(claim) + (claim.evidence || []).map((item, i) => itemHtml(claim, item, i + 1)).join('') + signaturesHtml(ck) +
        `<section class="ev-author"><h5>作者</h5>${author}` +
        (ck.author ? '<button type="button" class="btn ghost" data-act="revoke">撤销</button>' : '') +
        '</section></div></div>';
    }

    // 作者确认 / 存疑 / 撤销：写入后重取证据，阅读窗口重画标记（'reload' 不丢文档缓存，只重跑各部分的载入）。
    function rejectForm(show) {
      const form = host.body.querySelector('.ev-reject');
      form.hidden = !show;
      host.tools.querySelector('.ev-decisions').hidden = show;
      const revoke = host.body.querySelector('[data-act="revoke"]');
      if (revoke) revoke.hidden = show;
      if (show) {
        host.body.scrollTop = 0;
        form.querySelector('textarea').focus();
      } else host.tools.querySelector('[data-act="reject"]').focus();
    }
    async function sendAuthor(claim, verdict, note = '') {
      const { pid, doc } = st;
      const input = host.body.querySelector('.ev-reject textarea');
      if (input.disabled) return;
      const controls = [input, ...host.tools.querySelectorAll('button'), ...host.body.querySelectorAll('.ev-pane button')].filter((el) => !el.disabled);
      controls.forEach((el) => { el.disabled = true; });
      try {
        await env.api(`papers/${encodeURIComponent(st.pid)}/evidence/${claim.id}/author`, { method: 'POST', body: { verdict, hash: claim.check.hash, note } });
        env.toast(verdict === 'confirm' ? '已确认' : verdict === 'reject' ? '已标记有问题' : '已撤销');
      } catch (err) {
        controls.forEach((el) => { el.disabled = false; });
        if (verdict === 'reject') input.focus();
        env.toast(String(err.message || err), true);
        return;
      }
      if (E?.byId.get(st.claim) === claim) await load();
      env.emit('reload', { pid, doc });
    }

    // 总览里点一行：本窗口显示这条主张，阅读窗口跳到它的标记。
    function pick(id) {
      env.showDoc(st.pid, st.doc, null);
      env.whenDoc(st.pid, st.doc, (inst) => inst.win.part('evidence')?.reveal(id));
    }

    function onClick(ev) {
      const t = ev.target;
      if (t.closest('.ev-retry')) {
        load();
        env.emit('reload', { pid: st.pid, doc: st.doc });
        return;
      }
      if (!E) return;
      const act = t.closest('[data-act]');
      const claim = st.claim && E.byId.get(st.claim);
      if (act) {
        const a = act.dataset.act;
        if (a === 'overview') { st.claim = null; draw(); } else if (a === 'confirm') sendAuthor(claim, 'confirm');
        else if (a === 'locate') pick(claim.id);
        else if (a === 'revoke') sendAuthor(claim, 'revoke');
        else if (a === 'reject') rejectForm(true);
        return;
      }
      const xref = t.closest('.ev-xref-link');
      if (xref) {
        env.showDoc(st.pid, xref.dataset.xrefDoc, xref.dataset.xrefTarget);
        return;
      }
      const g = t.closest('[data-group]');
      if (g) { ov.group = g.dataset.group; env.prefs.set('ev-overview', ov); draw(); return; }
      const row = t.closest('tr[data-claim]');
      if (row) pick(row.dataset.claim);
    }
    host.tools.addEventListener('click', onClick);
    host.body.addEventListener('click', onClick);
    host.tools.addEventListener('change', (ev) => {
      if (ev.target.matches('.ev-filter')) { ov.filter = ev.target.value; env.prefs.set('ev-overview', ov); draw(); }
    });
    host.body.addEventListener('submit', (ev) => {
      ev.preventDefault();
      sendAuthor(E.byId.get(st.claim), 'reject', ev.target.querySelector('textarea').value);
    });
    host.body.addEventListener('keydown', (ev) => {
      const row = (ev.key === 'Enter' || ev.key === ' ') && ev.target.closest('tr[data-claim]');
      if (row) { ev.preventDefault(); pick(row.dataset.claim); }
    });

    const off = env.on('focus', () => { if (env.paper() !== st.pid) { st.doc = 'main'; st.claim = null; load(); } });
    load();
    return {
      dirty: () => !!host.body.querySelector('.ev-reject:not([hidden]) textarea')?.value,
      serialize: () => ({ doc: st.doc, claim: st.claim }),
      menuItems: () => st.claim ? env.linkMenu({ kind: 'evidence', paper: st.pid, doc: st.doc, claim: st.claim }, '证据主张') : [],
      // 目标 { doc, claim }：claim 为空时显示总览。
      open(target) {
        if (host.body.querySelector('.ev-reject:not([hidden]) textarea')?.value) {
          env.toast('请先提交或取消核查意见', true);
          return false;
        }
        const sameDoc = target.doc === st.doc && E && !E.error;
        st.doc = target.doc;
        st.claim = target.claim;
        if (sameDoc && !E.byId.get(st.claim)?.check.data && !E.byId.get(st.claim)?.check.xref) draw(); else load();
      },
      destroy: off,
    };
  }
})();
