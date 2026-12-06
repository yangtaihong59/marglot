// 证据与双重核实：正文中的主张标记、证据抽屉（原文/翻译/原图/签名/作者确认）、筛选与总览。
// 内置插件 evidence-ui（后端插件 evidence 提供 /api/papers/{pid}/evidence…）：以 Marglot.plugin 注册，
// 由插件核心（static/plugins.js）用 ctx 创建；ctx 提供 api、esc、findQuote、toast、closeSettings、reload 与当前状态 S。
(function () {
  'use strict';

  const STATUS_ORDER = ['author-rejected', 'disputed', 'awaiting-author', 'unverified', 'stale', 'verified'];
  const VERDICT = {
    support: ['支持', 'ok'], partial: ['部分支持', 'warn'], refute: ['不支持', 'bad'], unknown: ['无法判断', 'muted'],
    pass: ['通过', 'ok'], fail: ['未通过', 'bad'], confirm: ['作者确认', 'ok'], reject: ['作者存疑', 'bad'], revoke: ['撤销', 'muted'],
  };
  const GLYPH = { verified: '✓', 'awaiting-author': '◐', disputed: '!', 'author-rejected': '!', unverified: '○', stale: '⌀' };
  const CLOSE_SVG = '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';
  const KIND_NAME = { excerpt: '原文摘录', image: '原图', data: '数据来源', 'figure-data': '图表数据', note: '说明' };
  // 筛选值：一个状态，或 problem（失效或失锚）。
  const FILTERS = [
    ['', '全部'], ['any', '有证据'], ['unverified', '未核实'], ['disputed', '有分歧'],
    ['awaiting-author', '待作者确认'], ['problem', '失效或失锚'], ['verified', '已核实'], ['author-rejected', '作者存疑'],
  ];

  function create(ctx) {
    const { api, esc, findQuote, toast } = ctx;
    const E = { claims: [], byPara: new Map(), byId: new Map(), statuses: {}, counts: {}, open: null, ignore: null };

    function fmtTime(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      return isNaN(d) ? iso : d.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
    }

    async function load(pid, docId) {
      try {
        const data = await api(`papers/${encodeURIComponent(pid)}/evidence?doc=${encodeURIComponent(docId || 'main')}`);
        E.claims = data.claims || [];
        E.statuses = data.statuses || {};
        E.counts = data.counts || {};
        E.ignore = data.layout_rules || null;  // 引用编号与交叉引用编号不算引文内容（与后端锚点判定同一份规则）
        if (data.errors && data.errors.length) toast(`证据库有 ${data.errors.length} 个文件读不了：${data.errors[0]}`, true);
      } catch (err) {
        E.claims = [];
        E.counts = {};
      }
      E.byPara = new Map();
      E.byId = new Map();
      for (const c of E.claims) {
        E.byId.set(c.id, c);
        const list = E.byPara.get(c.anchor.para) || [];
        list.push(c);
        E.byPara.set(c.anchor.para, list);
      }
      renderChip();
    }

    const statusOf = (c) => c.check.status;
    const isProblem = (c) => c.check.status === 'stale' || c.check.unanchored;

    function matches(c, filter) {
      if (!filter || filter === 'any') return true;
      if (filter === 'problem') return isProblem(c);
      return statusOf(c) === filter;
    }

    // 段落是否含某类证据（供 app.js 的段落筛选）。
    function rowHas(row, filter) {
      const list = E.byPara.get(row.id) || [];
      return list.some((c) => matches(c, filter));
    }

    // ---------------------------------------------------------------- 正文标记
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
        const a = s0 - part.start;
        const b = e0 - part.start;
        if (b < node.data.length) node.splitText(b);
        if (a > 0) node = node.splitText(a);
        const span = document.createElement('span');
        span.className = `ev-mark ${stClass(claim)}`;
        span.dataset.claim = claim.id;
        node.parentNode.insertBefore(span, node);
        span.appendChild(node);
        nodes.push(span);
      }
      return nodes;
    }

    const stClass = (c) => (c.check.unanchored && c.check.status !== 'verified' ? 'st-unanchored' : `st-${statusOf(c)}`);
    function statusBadge(c) {
      const name = c.check.status_name + (c.check.unanchored ? ' · 失锚' : '') + (c.check.en_hint ? ` · ${c.check.en_hint}` : '');
      return `<span class="badge ev-st ${stClass(c)}">${GLYPH[statusOf(c)] || ''} ${esc(name)}</span>`;
    }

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
      return b;  // 图形由 CSS 伪元素绘制：按钮内没有文字，不影响批注引文的匹配。
    }

    function decorate(rowEl, row) {
      if (!row || row.type !== 'block' || row.deleted) return;
      const list = E.byPara.get(row.id);
      if (!list || !list.length) return;
      rowEl.classList.add('has-evidence');
      const head = rowEl.querySelector('.row-head .badges');
      for (const claim of list) {
        let placed = false;
        for (const lang of ['zh', 'en']) {
          const quote = (claim.anchor.quote || {})[lang];
          const root = rowEl.querySelector(`.cells > .cell[data-lang="${lang}"] > .content`);
          if (!quote || !root || root.querySelector(`[data-claim="${claim.id}"]`)) continue;
          const hit = findQuote(root, quote, { ignore: E.ignore });
          if (!hit) continue;
          const nodes = wrap(hit, claim);
          const last = nodes[nodes.length - 1];
          if (last) last.after(badge(claim));
          placed = true;
        }
        if (!placed && head) head.appendChild(badge(claim));
      }
    }

    // ---------------------------------------------------------------- 抽屉
    function drawer() {
      let el = document.getElementById('ev-drawer');
      if (el) return el;
      el = document.createElement('aside');
      el.id = 'ev-drawer';
      el.className = 'ev-drawer';
      el.hidden = true;
      el.setAttribute('aria-label', '证据');
      ctx.mountDrawer(el);  // 插槽 drawer：抽屉的挂载点
      el.addEventListener('click', onDrawerClick);
      ctx.attachSheetDrag(el, '.sheet-grab');
      return el;
    }

    function verdictTag(v) {
      const [name, cls] = VERDICT[v] || [v, 'muted'];
      return `<span class="badge ev-v v-${cls}">${esc(name)}</span>`;
    }

    function evidenceItemHtml(claim, item, n) {
      const src = item.source || {};
      const where = [src.bib, src.doi && `DOI ${src.doi}`, src.arxiv && `arXiv ${src.arxiv}`, src.page && `第 ${src.page} 页`, src.locator]
        .filter(Boolean).map(esc).join(' · ');
      const pdf = src.pdf || (item.crop && item.crop.pdf);
      const pdfLink = pdf ? `<a class="link" target="_blank" rel="noopener" href="api/papers/${encodeURIComponent(ctx.S.pid)}/evidence/${claim.id}/pdf/${n}${src.page ? '#page=' + src.page : ''}">打开 PDF${src.page ? ' 第 ' + src.page + ' 页' : ''}</a>` : '';
      let body = '';
      if (item.kind === 'excerpt') {
        body = `<div class="ev-quote" lang="${item.lang || 'en'}"><span class="ev-k">原文</span>${esc(item.original || '')}</div>` +
          (item.translation ? `<div class="ev-trans" lang="zh-CN"><span class="ev-k">译文</span>${esc(item.translation)}</div>` : '');
      } else if (item.kind === 'image') {
        body = `<figure class="ev-fig"><img src="api/papers/${encodeURIComponent(ctx.S.pid)}/evidence/${claim.id}/media/${n}" alt="${esc(item.caption || '原图')}" loading="lazy" data-zoom="1">` +
          (item.caption ? `<figcaption>${esc(item.caption)}</figcaption>` : '') + '</figure>';
      } else if (item.kind === 'data' || item.kind === 'figure-data') {
        const led = item.ledger ? `<div><span class="ev-k">台账</span>${esc([item.ledger.file, item.ledger.section, item.ledger.row].filter(Boolean).join(' · '))}</div>` : '';
        body = (item.value ? `<div><span class="ev-k">数值</span>${esc(item.value)}</div>` : '') + led +
          ((item.path || item.file) ? `<div><span class="ev-k">来源</span><code>${esc(item.path || item.file)}</code>${item.locator ? ' ' + esc(item.locator) : ''}</div>` : '') +
          (item.script ? `<div><span class="ev-k">脚本</span><code>${esc(item.script)}</code></div>` : '') +
          (item.extract ? `<div class="ev-quote"><span class="ev-k">摘录</span>${esc(item.extract)}</div>` : '');
      } else {
        body = `<div>${esc(item.text || item.notes || '')}</div>`;
      }
      return `<section class="ev-item"><div class="ev-item-head"><strong>证据 ${n} · ${esc(KIND_NAME[item.kind] || item.kind)}</strong>` +
        `<span class="ev-where">${where}</span>${pdfLink}</div>${body}` +
        (item.notes ? `<div class="ev-note">${esc(item.notes)}</div>` : '') + '</section>';
    }

    // 被引文献：bib 元数据与本地 PDF（sources 不进哈希，只作核实入口）。
    function sourcesHtml(claim) {
      const list = claim.sources || [];
      if (!list.length) return '';
      const items = list.map((x, i) => {
        const meta = [(x.authors || []).slice(0, 3).join(', ') + ((x.authors || []).length > 3 ? ' 等' : ''), x.venue, x.year]
          .filter(Boolean).map(esc).join(' · ');
        const ids = [x.doi && `<a class="link" target="_blank" rel="noopener" href="https://doi.org/${encodeURI(x.doi)}">DOI ${esc(x.doi)}</a>`,
          x.arxiv && `<a class="link" target="_blank" rel="noopener" href="https://arxiv.org/abs/${encodeURIComponent(x.arxiv)}">arXiv ${esc(x.arxiv)}</a>`,
          x.pdf_status === 'local'
            ? `<a class="link" target="_blank" rel="noopener" href="api/papers/${encodeURIComponent(ctx.S.pid)}/evidence/${claim.id}/source-pdf/${i + 1}">打开本地 PDF</a>`
            : '<span class="ev-flag">没有本地 PDF</span>'].filter(Boolean).join(' · ');
        return `<li><div><strong>${esc(x.title || x.bib)}</strong> <span class="ev-meta">${esc(x.bib)}</span></div>` +
          (meta ? `<div class="ev-meta">${meta}</div>` : '') + `<div class="ev-meta">${ids}</div></li>`;
      }).join('');
      return `<section><h5>被引文献（${list.length}）</h5><ul class="ev-sources">${items}</ul></section>`;
    }

    function render(claim) {
      const ck = claim.check;
      const q = claim.anchor.quote || {};
      const anchors = ck.anchors || {};
      const quoteLine = (lang, name) => q[lang]
        ? `<div class="ev-line"><span class="ev-k">${name}</span>${esc(q[lang])}${anchors[lang] === false ? ' <span class="ev-flag">引文不在段中</span>' : ''}` +
          (lang === 'en' && ck.en_changed ? ' <span class="ev-flag ev-en-hint" title="签名之后英文引文改过；英文不进哈希，签名仍有效">英文引文已变（只作提示）</span>' : '') + '</div>' : '';
      const ai = ck.ai.map((r) => `<li class="ev-sig">${verdictTag(r.verdict)}<span class="ev-model">${esc(r.model)}</span>` +
        `<span class="ev-meta">${esc(fmtTime(r.at))}</span>${r.agent ? `<span class="ev-meta">${esc(r.agent)}</span>` : ''}` +
        `<div class="ev-reason">${esc(r.reason || '')}</div></li>`).join('');
      const tool = ck.tool.map((r) => `<li class="ev-sig tool">${verdictTag(r.verdict)}<span class="ev-model">机械检查</span>` +
        `<span class="ev-meta">${esc(fmtTime(r.at))}</span><div class="ev-reason">${esc(r.reason || '')}</div></li>`).join('');
      const stale = ck.stale.map((r) => `<li class="ev-sig stale">${verdictTag(r.verdict)}<span class="ev-model">${esc(r.model)}</span>` +
        `<span class="ev-meta">${esc(fmtTime(r.at))}</span><span class="ev-flag">旧版本，已失效</span></li>`).join('');
      const author = ck.author
        ? `<div class="ev-author-state">${verdictTag(ck.author.verdict)}<span class="ev-meta">${esc(fmtTime(ck.author.at))}</span>${ck.author.note ? `<div class="ev-reason">${esc(ck.author.note)}</div>` : ''}</div>`
        : '<div class="ev-author-state ev-meta">尚未确认当前版本</div>';
      return '<div class="sheet-grab" aria-hidden="true"></div>' + `<header class="ev-head"><div class="ev-title"><strong class="ev-id">${esc(claim.id)}</strong><span>${esc(claim.type_name)}</span>` +
        `<span class="ev-meta">${esc(claim.anchor.para)}</span><span class="ev-meta ev-hash" title="内容哈希 ${esc(ck.hash)}">${esc(ck.hash.slice(0, 12))}</span></div>` +
        statusBadge(claim) +
        `<button type="button" class="ib" data-act="close" data-sheet-close title="关闭（Esc）" aria-label="关闭证据">${CLOSE_SVG}</button></header>` +
        '<div class="ev-body">' +
        `<section class="ev-claim">${claim.statement ? `<div class="ev-statement">${esc(claim.statement)}</div>` : ''}` +
        quoteLine('zh', '中') + quoteLine('en', '英') +
        ((claim.anchor.cite || []).length ? `<div class="ev-line"><span class="ev-k">引用</span>${claim.anchor.cite.map(esc).join('，')}</div>` : '') +
        (claim.notes ? `<div class="ev-note">${esc(claim.notes)}</div>` : '') + '</section>' +
        sourcesHtml(claim) +
        (claim.evidence || []).map((item, i) => evidenceItemHtml(claim, item, i + 1)).join('') +
        `<section><h5>核实（${ck.ai.length} 条 AI 签名）</h5><ul class="ev-sigs">${ai || '<li class="ev-meta">还没有 AI 签名</li>'}${tool}${stale}</ul></section>` +
        `<section class="ev-author"><h5>作者</h5>${author}` +
        '<div class="ev-actions"><button type="button" class="btn primary" data-act="confirm">确认</button>' +
        '<button type="button" class="btn" data-act="reject">有问题…</button>' +
        (ck.author ? '<button type="button" class="btn ghost" data-act="revoke">撤销</button>' : '') + '</div>' +
        '<form class="ev-reject" hidden><textarea rows="3" placeholder="哪里有问题（可选）" aria-label="问题说明"></textarea><div class="ev-actions">' +
        '<button type="submit" class="btn primary">提交</button><button type="button" class="btn ghost" data-act="cancel">取消</button></div></form>' +
        '</section></div>';
    }

    function openClaim(id) {
      const claim = E.byId.get(id);
      if (!claim) return;
      E.open = id;
      const el = drawer();
      el.innerHTML = render(claim);
      el.hidden = false;
      document.body.classList.add('ev-open');
      document.querySelectorAll('.ev-mark.active, .ev-badge.active').forEach((m) => m.classList.remove('active'));
      document.querySelectorAll(`[data-claim="${id}"]`).forEach((m) => m.classList.add('active'));
      const form = el.querySelector('.ev-reject');
      form.addEventListener('submit', (ev) => { ev.preventDefault(); sendAuthor(claim, 'reject', form.querySelector('textarea').value); });
    }

    function close() {
      const el = document.getElementById('ev-drawer');
      if (el) el.hidden = true;
      E.open = null;
      document.body.classList.remove('ev-open');
      document.querySelectorAll('.ev-mark.active, .ev-badge.active').forEach((m) => m.classList.remove('active'));
    }

    async function sendAuthor(claim, verdict, note = '') {
      try {
        await api(`papers/${encodeURIComponent(ctx.S.pid)}/evidence/${claim.id}/author`,
          { method: 'POST', body: { verdict, hash: claim.check.hash, note } });
        toast(verdict === 'confirm' ? '已确认' : verdict === 'reject' ? '已标记有问题' : '已撤销');
      } catch (err) {
        toast(String(err.message || err), true);
      }
      const id = claim.id;
      await ctx.reload();
      if (E.byId.has(id)) openClaim(id);
    }

    function onDrawerClick(ev) {
      const b = ev.target instanceof Element ? ev.target.closest('[data-act]') : null;
      if (!b) return;
      const claim = E.byId.get(E.open);
      const act = b.dataset.act;
      if (act === 'close') close();
      else if (!claim) return;
      else if (act === 'confirm') sendAuthor(claim, 'confirm');
      else if (act === 'revoke') sendAuthor(claim, 'revoke');
      else if (act === 'reject') { const f = drawer().querySelector('.ev-reject'); f.hidden = false; f.querySelector('textarea').focus(); }
      else if (act === 'cancel') drawer().querySelector('.ev-reject').hidden = true;
    }

    // ---------------------------------------------------------------- 顶栏胶囊、总览、跳转
    function renderChip() {
      let chip = document.getElementById('ev-chip');
      const waiting = E.counts['awaiting-author'] || 0;
      const disputed = (E.counts.disputed || 0) + (E.counts['author-rejected'] || 0);
      const attention = waiting + disputed;
      if (!E.claims.length) { if (chip) chip.hidden = true; return; }
      if (!chip) {
        chip = document.createElement('button');
        chip.type = 'button';
        chip.id = 'ev-chip';
        chip.className = 'bar-chip ev-chip';
        chip.addEventListener('click', overview);
        const bar = document.getElementById('bar-status');
        if (bar) bar.prepend(chip); else document.body.appendChild(chip);
      }
      chip.hidden = false;
      chip.classList.toggle('attn', attention > 0);
      chip.textContent = `证据 ${attention || E.claims.length}`;
      const detail = `证据 ${E.claims.length} 条：待作者确认 ${waiting}，有分歧或存疑 ${disputed}` +
        (E.counts.unverified ? `，未核实 ${E.counts.unverified}` : '') + (E.counts.unanchored ? `，失锚 ${E.counts.unanchored}` : '') + '。点开总览';
      chip.title = detail;
      chip.setAttribute('aria-label', detail);
    }

    // 段落 → 所在节与正文顺序（按当前文档的行与目录）。
    function placeOf() {
      const doc = ctx.S.doc;
      const out = new Map();
      if (!doc || !doc.rows) return out;
      const heads = new Map((doc.toc || []).map((t) => [t.index, t]));
      let sec = null;
      let sub = null;
      const label = (t) => t ? [t.number, t.zh || t.en].filter(Boolean).join(' ') : '';
      doc.rows.forEach((row, i) => {
        const t = heads.get(i);
        if (t && (t.level === 'section' || t.level === 'part')) { sec = t; sub = null; }
        else if (t && t.level === 'subsection') sub = t;
        if (row.type === 'block' && row.id && !out.has(row.id)) {
          out.set(row.id, { order: i, sec: label(sec) || '（节前）', secKey: sec ? sec.index : -1, sub: label(sub) });
        }
      });
      return out;
    }

    const OV_KEY = 'paper-review:ev-overview';
    function ovPrefs() {
      try { return JSON.parse(localStorage.getItem(OV_KEY) || '{}') || {}; } catch (e) { return {}; }
    }
    function saveOvPrefs(p) {
      try { localStorage.setItem(OV_KEY, JSON.stringify(p)); } catch (e) { /* 无痕模式等：只在本次有效 */ }
    }

    function overview() {
      const place = placeOf();
      const where = (c) => place.get(c.anchor.para) || { order: 1e9, sec: '（未找到段落）', secKey: 1e9, sub: '' };
      const st = Object.assign({ group: 'section', filter: '' }, ovPrefs());
      const dlg = document.createElement('dialog');
      dlg.className = 'ev-overview sheet';
      const opts = FILTERS.filter(([v]) => v !== 'any')
        .map(([v, name]) => `<option value="${v}">${esc(name)}</option>`).join('');
      dlg.innerHTML = '<div class="dlg-grab sheet-grab" aria-hidden="true"></div>' +
        `<header class="ev-head"><div class="ev-title">证据总览（${E.claims.length} 条）</div>` +
        `<button type="button" class="ib ev-close" data-sheet-close title="关闭（Esc）" aria-label="关闭总览">${CLOSE_SVG}</button></header>` +
        '<div class="ev-tools"><div class="seg" role="group" aria-label="分组">' +
        '<button type="button" data-group="section">按节</button><button type="button" data-group="status">按状态</button></div>' +
        `<select class="ev-filter" aria-label="按状态筛选">${opts}</select><span class="ev-meta ev-shown"></span></div>` +
        '<div class="ev-scroll"></div>';
      const scroll = dlg.querySelector('.ev-scroll');
      const select = dlg.querySelector('.ev-filter');
      select.value = st.filter;

      function rowHtml(c) {
        const w = where(c);
        const cites = (c.anchor.cite || []);
        const citeText = cites.length > 2 ? `${cites.slice(0, 2).join(', ')} 等 ${cites.length} 篇` : cites.join(', ');
        const srcs = c.sources || [];
        const local = srcs.filter((x) => x.pdf_status === 'local').length;
        return `<tr data-claim="${esc(c.id)}" tabindex="0"><td class="ev-col-st">${statusBadge(c)}</td><td class="ev-col-id">${esc(c.id)}</td>` +
          `<td class="ev-col-para" title="${esc(w.sub || w.sec)}">${esc(c.anchor.para)}</td>` +
          `<td class="ev-col-cite" title="${esc(cites.join(', '))}">${esc(citeText || c.type_name)}</td>` +
          `<td class="num ev-col-pdf${local < srcs.length ? ' missing' : ''}" title="被引文献中有本地 PDF 的篇数">${srcs.length ? `${local}/${srcs.length}` : ''}</td>` +
          `<td class="ev-q">${esc(c.anchor.quote.zh || c.anchor.quote.en || '')}</td>` +
          `<td class="num ev-col-ai">${Object.keys(c.check.ai_latest || {}).length}</td></tr>`;
      }

      function draw() {
        dlg.querySelectorAll('[data-group]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.group === st.group)));
        const list = E.claims.filter((c) => matches(c, st.filter));
        dlg.querySelector('.ev-shown').textContent = st.filter ? `显示 ${list.length} 条` : '';
        const groups = new Map();
        const byStatus = st.group === 'status';
        list.slice().sort((a, b) => (byStatus ? STATUS_ORDER.indexOf(statusOf(a)) - STATUS_ORDER.indexOf(statusOf(b)) : 0) ||
          where(a).order - where(b).order || a.id.localeCompare(b.id))
          .forEach((c) => {
            const key = byStatus ? statusOf(c) : where(c).secKey;
            if (!groups.has(key)) groups.set(key, { name: byStatus ? (E.statuses[statusOf(c)] || statusOf(c)) : where(c).sec, items: [] });
            groups.get(key).items.push(c);
          });
        let body = '';
        for (const g of groups.values()) {
          const counts = {};
          g.items.forEach((c) => { counts[statusOf(c)] = (counts[statusOf(c)] || 0) + 1; });
          const detail = byStatus ? '' : STATUS_ORDER.filter((k) => counts[k]).map((k) => `${E.statuses[k] || k} ${counts[k]}`).join(' · ');
          body += `<tbody class="ev-group"><tr class="ev-group-head"><th colspan="7"><span class="ev-group-name">${esc(g.name)}</span>` +
            `<span class="ev-meta">${g.items.length} 条${detail ? ' · ' + esc(detail) : ''}</span></th></tr>` +
            g.items.map(rowHtml).join('') + '</tbody>';
        }
        scroll.innerHTML = list.length
          ? '<table class="ev-table"><thead><tr><th class="ev-col-st">状态</th><th class="ev-col-id">编号</th><th class="ev-col-para">段落</th>' +
            '<th class="ev-col-cite">引用</th><th class="num ev-col-pdf">PDF</th><th>引文</th><th class="num ev-col-ai">AI 签名</th></tr></thead>' + body + '</table>'
          : '<p class="ev-meta ev-empty">没有符合筛选的主张</p>';
      }

      draw();
      document.body.appendChild(dlg);
      dlg.addEventListener('close', () => dlg.remove());
      select.addEventListener('change', () => { st.filter = select.value; saveOvPrefs(st); draw(); });
      dlg.addEventListener('click', (ev) => {
        const t = ev.target instanceof Element ? ev.target : null;
        if (!t) return;
        if (t.closest('.ev-close') || t === dlg) { dlg.close(); return; }
        const g = t.closest('[data-group]');
        if (g) { st.group = g.dataset.group; saveOvPrefs(st); draw(); return; }
        const row = t.closest('tr[data-claim]');
        if (row) { dlg.close(); jumpTo(row.dataset.claim); }
      });
      dlg.showModal();
      if (ctx.isMobile()) ctx.attachSheetDrag(dlg, '.sheet-grab');
    }

    function jumpTo(id) {
      const claim = E.byId.get(id);
      if (!claim) return;
      const mark = document.querySelector(`.ev-mark[data-claim="${id}"], .ev-badge[data-claim="${id}"]`);
      if (mark) {
        const row = mark.closest('.row');
        if (row && row.hidden) row.hidden = false;
        mark.scrollIntoView({ block: 'center', behavior: 'smooth' });
      } else if (ctx.scrollToPara) ctx.scrollToPara(claim.anchor.para);
      openClaim(id);
    }

    // e / E：按正文顺序跳到下一条 / 上一条待作者确认（或有分歧）的主张。
    function jump(dir) {
      const marks = Array.from(document.querySelectorAll('.ev-badge')).filter((b) => {
        const c = E.byId.get(b.dataset.claim);
        // 只按页面上实际显示的标记排顺序（另一语言被隐藏的格子、折叠条里的段不占位置）
        return c && ['awaiting-author', 'disputed', 'author-rejected'].includes(statusOf(c)) && !b.closest('.row[hidden]') && b.getClientRects().length;
      });
      if (!marks.length) { toast('没有待作者确认的证据'); return; }
      const mid = window.innerHeight * 0.35;
      const pos = marks.map((m) => m.getBoundingClientRect().top - mid);
      let k = dir > 0 ? pos.findIndex((p) => p > 4) : pos.map((p, i) => [p, i]).filter(([p]) => p < -4).map(([, i]) => i).pop();
      if (k === undefined || k < 0) k = dir > 0 ? 0 : marks.length - 1;
      jumpTo(marks[k].dataset.claim);
    }

    document.addEventListener('click', (ev) => {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t) return;
      const hit = t.closest('.ev-badge, .ev-mark, .ev-math');
      if (hit && hit.dataset.claim && !t.closest('#ev-drawer')) { ev.preventDefault(); openClaim(hit.dataset.claim); }
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && E.open) { close(); return; }
      const t = ev.target instanceof Element ? ev.target : null;
      if (t && (ev.key === 'Enter' || ev.key === ' ')) {
        const hit = t.closest('.ev-badge[data-claim]');
        const row = t.closest('.ev-overview tr[data-claim]');
        if (hit) { ev.preventDefault(); openClaim(hit.dataset.claim); }
        else if (row) { ev.preventDefault(); t.closest('dialog').close(); jumpTo(row.dataset.claim); }
      }
    });

    return { load, decorate, rowHas, openClaim, close, overview, jump, FILTERS, state: E };
  }

  // 插件钩子：设置里的筛选、跳转按钮由本插件插进 index.html 的插槽，快捷键说明经 keyHelp 声明；插件关闭时这些界面一并消失。
  const BTN = (id, title, text) => `<button type="button" class="btn touch-only" id="${id}" title="${title}">${text}</button>`;
  window.Marglot.plugin('evidence-ui', (ctx) => {
    const ev = create(ctx);
    return {
      api: ev,
      load: ({ pid, docId }) => ev.load(pid, docId),
      decorateRow: (el, row) => ev.decorate(el, row),
      filters: [{
        key: 'evidence', label: '证据', aria: '证据核实状态', options: FILTERS,
        test: (row, value) => ev.rowHas(row, value),
        chip: (value) => `证据 ${(FILTERS.find(([v]) => v === value) || [0, value])[1]}`,
      }],
      hotkeys: { e: () => ev.jump(1), E: () => ev.jump(-1) },
      keyHelp: [{ order: 65, keys: '<kbd>e</kbd> / <kbd>E</kbd>', text: '跳到下一条 / 上一条待作者确认或有分歧的证据，并打开证据抽屉' }],
      tapIgnore: '.ev-mark, .ev-badge',  // 手机上轻点主张标记打开抽屉，不算选中段落
      slots: {
        'jump-actions': BTN('act-ev-prev', '上一条待作者确认的证据（E）', '证据 ↑') + BTN('act-ev-next', '下一条待作者确认的证据（e）', '证据 ↓'),
        'filters-foot': '<button id="ev-overview-btn" class="link" type="button">证据总览</button>',
      },
      mount() {
        document.getElementById('ev-overview-btn').addEventListener('click', () => { ctx.closeSettings(); ev.overview(); });
        document.getElementById('act-ev-prev').addEventListener('click', () => { ctx.closeSettings(); ev.jump(-1); });
        document.getElementById('act-ev-next').addEventListener('click', () => { ctx.closeSettings(); ev.jump(1); });
      },
    };
  });
})();
