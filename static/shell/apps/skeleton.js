// 插件 skeleton 的前端：应用“骨架”（页签：读稿 = 骨架拼成的短文；结构 = 节 → 段 → 句逐级展开；论证地图 = 节按问题分列；
// 问题 = 全部检查结果按 全文 → 节 → 段 → 句；按问题；主张索引；盲读。跟随焦点文档窗口，点条目跳到正文）
// 与文档扩展（段头的段作用徽标；段首一行淡色的骨架主张 = 页边对照，可在漏斗面板关闭，点它跳到骨架该段）。
// 数据：GET /api/papers/{pid}/skeleton?doc=…（只读）。
'use strict';
(function () {
  const env = window.Tiling.env;
  const esc = (s) => env.esc(s == null ? '' : String(s));
  const LEVEL_NAME = { error: '错误', warn: '警告', info: '提示' };
  const NO_CLAIM = ['图表', '元信息'];  // 不要求 claim 的段 role

  // ---------------------------------------------------------------- 数据（每篇论文每个文档一份，重新载入时丢弃）
  const cache = new Map();
  function fetchSkeleton(pid, doc) {
    const key = `${pid}|${doc}`;
    if (!cache.has(key)) {
      const q = `papers/${encodeURIComponent(pid)}/skeleton?doc=${encodeURIComponent(doc)}`;
      cache.set(key, env.api(q).catch((err) => ({ skeleton: null, paras: {}, issues: [], error: err.message })));
    }
    return cache.get(key);
  }
  function fetchBlind(pid, doc) {  // 不缓存：对照由命令行生成，切到页签时取最新
    const q = `papers/${encodeURIComponent(pid)}/skeleton/blind?doc=${encodeURIComponent(doc)}`;
    return env.api(q).catch(() => ({ report: null }));
  }
  env.on('reload', (e) => {
    for (const key of [...cache.keys()]) if (key.startsWith(e.pid + '|') && (!e.doc || key === `${e.pid}|${e.doc}`)) cache.delete(key);
  });

  // 骨架里的段：id → { para, section }
  function paraIndex(skel) {
    const map = new Map();
    for (const sec of (skel && skel.sections) || []) for (const p of sec.paras || []) map.set(String(p.id), { para: p, section: sec });
    return map;
  }
  const statusCls = (st) => (st === 'error' ? 'bad' : st === 'warn' ? 'warn' : '');

  // ---------------------------------------------------------------- 文档扩展：段头徽标与页边对照
  const MARGIN_PREF = 'plugin:skeleton:margin';
  const setMargin = (on) => document.documentElement.classList.toggle('skel-margin-off', !on);
  setMargin(env.prefs.get(MARGIN_PREF, true));
  window.Tiling.docExt('skeleton', {
    attach(win) {
      let data = null;
      let index = new Map();
      return {
        async load() {
          data = await fetchSkeleton(win.pid, win.doc);
          index = paraIndex(data.skeleton);
        },
        rowBadges(row) {
          const hit = row.id && index.get(String(row.id));
          if (!hit) return '';
          const st = (data.paras[row.id] || {}).status;
          const issues = ((data.paras[row.id] || {}).issues || []).map((i) => `[${LEVEL_NAME[i.level]}] ${i.message}`);
          const tip = [hit.para.claim || (NO_CLAIM.includes(hit.para.role) ? hit.para.role : '（缺 claim）'), ...issues].join('\n');
          return `<span class="badge skel-role ${statusCls(st)}" title="${esc(tip)}">${esc(hit.para.role || '?')}</span>`;
        },
        rowPrefix(row) {
          const hit = row.id && index.get(String(row.id));
          if (!hit || !hit.para.claim || NO_CLAIM.includes(hit.para.role)) return '';
          return `<div class="skel-margin" data-skel-para="${esc(row.id)}" title="骨架主张；点击到骨架里的这一段">${esc(hit.para.claim)}</div>`;
        },
        clicks: { '.skel-margin': (rowEl, t) => env.showApp('skeleton', {}, { para: t.closest('.skel-margin').dataset.skelPara }, win.id) },
        panel: () => ({
          order: 70,
          html: `<h4>骨架</h4><label class="set-row"><input type="checkbox" class="skel-margin-on"${env.prefs.get(MARGIN_PREF, true) ? ' checked' : ''}>` +
            ' 段首显示骨架主张</label>',
          bind: (box) => box.querySelector('.skel-margin-on').addEventListener('change', (ev) => {
            env.prefs.set(MARGIN_PREF, ev.target.checked);
            setMargin(ev.target.checked);
          }),
        }),
      };
    },
  });

  // ---------------------------------------------------------------- 应用“骨架”
  window.Tiling.app('skeleton', {
    label: '骨架',
    plugin: 'skeleton',
    launchItems: () => [{ label: '骨架', hint: '论证骨架，跟随焦点文档窗口', state: {}, single: true }],
    create: (host) => skeletonWindow(host),
  });

  const LEVEL_DEPTH = { section: 0, subsection: 1, subsubsection: 2 };
  const TABS = [['read', '读稿'], ['tree', '结构'], ['map', '论证地图'], ['issues', '问题'], ['question', '按问题'], ['claims', '主张索引'], ['blind', '盲读']];
  const SCOPES = ['全文', '节', '段', '句'];
  const homesOf = (h) => (Array.isArray(h) ? h : h != null && h !== '' ? [h] : []);  // 选填字段：一个值或列表（段的 home、supports 等）
  const worst = (list) => ['error', 'warn', 'info'].find((lv) => list.some((i) => i.level === lv));

  // 平铺的节 → 按 level 嵌套：[{ sec, children }]（父节是前面最近的更高层节）
  function sectionTree(sections) {
    const root = { children: [] };
    const stack = [{ node: root, depth: -1 }];
    for (const sec of sections || []) {
      const depth = LEVEL_DEPTH[sec.level] || 0;
      while (stack[stack.length - 1].depth >= depth) stack.pop();
      const node = { sec, children: [] };
      stack[stack.length - 1].node.children.push(node);
      stack.push({ node, depth });
    }
    return root.children;
  }

  function skeletonWindow(host) {
    let src = null;       // { win, pid, doc }
    let data = null;
    let blindData = null;  // 最近一次盲读对照（切到“盲读”页签时取）
    let claimsByKey = new Map();
    let pending = null;    // open(target) 在数据到之前先记下
    let openSet = new Set();  // 结构页签里展开的节（s:ref）与段（p:id），每篇论文每个文档一份
    let openFor = null;
    let onlyIssues = !!env.prefs.get('plugin:skeleton:onlyIssues', false);
    let showAnn = !!env.prefs.get('plugin:skeleton:annotations', false);
    let tab = env.prefs.get('plugin:skeleton:view', 'read');
    host.body.innerHTML = '<div class="skel-app"><div class="skel-head"></div><div class="skel-tree"></div></div>';
    const app = host.body.querySelector('.skel-app');
    const head = host.body.querySelector('.skel-head');
    const tree = host.body.querySelector('.skel-tree');
    const openKey = () => `plugin:skeleton:open:${src.pid}|${src.doc}`;

    async function follow() {
      const f = env.focusedDoc();
      const info = f && f.inst && f.inst.info();
      if (info) src = { win: f.inst.win, pid: info.pid, doc: info.doc };
      else if (env.paper()) src = { win: null, pid: env.paper(), doc: 'main' };
      else src = null;
      if (!src) { head.innerHTML = ''; tree.innerHTML = '<p class="muted">先在这个工作区打开一篇论文。</p>'; return; }
      if (openKey() !== openFor) { openFor = openKey(); openSet = new Set(env.prefs.get(openFor, [])); }
      data = await fetchSkeleton(src.pid, src.doc);
      blindData = tab === 'blind' ? await fetchBlind(src.pid, src.doc) : null;
      claimsByKey = new Map(((data.views && data.views.claims) || []).map((c) => [c.key, c]));
      render();
      if (pending) { const t = pending; pending = null; reveal(t); }
    }

    function render() {
      host.setTitle(`骨架 · ${src.doc}`);
      if (data.error) { head.innerHTML = ''; tree.innerHTML = `<p class="doc-error">载入失败：${esc(data.error)}</p>`; return; }
      if (!data.skeleton) {
        head.innerHTML = '';
        tree.innerHTML = `<p class="muted skel-empty">这个文档还没有骨架文件（${esc(data.file)}）。用命令生成空骨架：<br>` +
          `<code>python -m marglot skeleton extract --paper ${esc(src.pid)} --doc ${esc(src.doc)} [--sentences] &gt; ${esc(data.file)}</code></p>`;
        return;
      }
      const counts = { error: 0, warn: 0, info: 0 };
      for (const i of data.issues) counts[i.level] += 1;
      const n = data.issues.length;
      head.innerHTML = `<div class="seg skel-tabs" role="group" aria-label="视图">` +
        TABS.map(([k, label]) => `<button type="button" data-tab="${k}" aria-pressed="${k === tab}">${label}` +
          (k === 'issues' && n ? `<span class="skel-tabn ${worst(data.issues)}">${n}</span>` : '') + '</button>').join('') + '</div>' +
        (tab === 'issues' ? Object.entries(counts).map(([lv, c]) => `<span class="badge ${statusCls(lv) || 'plain'}">${LEVEL_NAME[lv]} ${c}</span>`).join('') : '') +
        (tab === 'tree' ? `<label class="skel-opt"><input type="checkbox" data-opt="ann"${showAnn ? ' checked' : ''}> 显示标注</label>` +
          `<label class="skel-opt"><input type="checkbox" data-opt="only"${onlyIssues ? ' checked' : ''}> 只看有问题的</label>` : '');
      app.classList.toggle('ann', showAnn);
      tree.dataset.tab = tab;
      const v = data.views;
      if (tab === 'blind') tree.innerHTML = blindHtml(blindData && blindData.report);
      else if (tab === 'question') tree.innerHTML = v.by_question.map(questionHtml).join('');
      else if (tab === 'claims') tree.innerHTML = v.claims.map(claimHtml).join('');
      else if (tab === 'issues') tree.innerHTML = issuesTabHtml(v.issues);
      else if (tab === 'map') { tree.innerHTML = mapHtml(v.map); requestAnimationFrame(drawLinks); }
      else if (tab === 'read') tree.innerHTML = readHtml(v.reading);
      else tree.innerHTML = introHtml() + sectionTree(data.skeleton.sections).map(nodeHtml).join('');
    }

    // ---- 疑点小圆点：结构 / 读稿里每处只留一个点（颜色按最严重级别），点它到“问题”页签的该条
    const secIssues = (ref) => data.issues.filter((i) => i.section === ref && !i.para);
    const globalIssues = () => data.issues.filter((i) => !i.para && !i.section);
    function dotHtml(list, ikey) {
      const lv = worst(list);
      return lv ? `<button type="button" class="skel-dot ${lv}" data-ikey="${esc(ikey)}" aria-label="${list.length} 个问题"` +
        ` title="${esc(list.map((i) => `[${LEVEL_NAME[i.level]}] ${i.message}`).join('\n'))}"></button>` : '';
    }
    const paraDot = (pid) => dotHtml((data.paras[pid] || { issues: [] }).issues, `p:${pid}`);
    const secDot = (ref) => dotHtml(secIssues(ref), `s:${ref}`);
    const ikeyOf = (i) => (i.para ? `p:${i.para}` : i.section ? `s:${i.section}` : 'g');

    function introHtml() {
      const sk = data.skeleton;
      const qs = Object.entries(sk.questions || {});
      return `<div class="skel-thesis">${esc(sk.thesis || '（未写 thesis）')}${dotHtml(globalIssues(), 'g')}</div>` +
        (homesOf(sk.parts).length ? `<div class="skel-sec-outline">${outlineHtml(sk)}</div>` : '') +
        (qs.length ? `<ul class="skel-qs">${qs.map(([k, q]) => `<li><b>${esc(k)}</b> ${esc(q)}</li>`).join('')}</ul>` : '');
    }

    // ---- 读稿：骨架拼成的短文（后端按段间关系接好），不显示任何标签；点句跳到正文
    function readHtml(r) {
      return `<div class="skel-read"><p class="skel-lead">${esc(r.lead)}${dotHtml(globalIssues(), 'g')}</p>` +
        r.sections.map((s) => `<section class="skel-rsec" style="--d:${s.depth}"><h4>${esc(s.title)}${secDot(s.ref)}</h4>` +
          (s.parts.length ? `<p>${s.parts.map((x) => `<span class="skel-rs"${x.para ? ` data-para="${esc(x.para)}"` : ''}>${esc(x.text)}</span>` +
            (x.para ? paraDot(x.para) : '')).join('')}</p>` : '') + '</section>').join('') + '</div>';
    }

    // ---- 论证地图：共用 / 铺垫 + 每个问题一列，节卡片按文中顺序；节间交接画箭头（宽窗口），窄窗口里写在卡片下
    function mapHtml(m) {
      const takes = new Map();
      m.links.forEach((l) => takes.set(l.target, [...(takes.get(l.target) || []), l.text]));
      const card = (c) => `<div class="skel-card" data-ref="${esc(c.ref)}"${c.para ? ` data-para="${esc(c.para)}"` : ''}>` +
        `<b>${esc(c.title)}</b>${c.branch ? '<small class="skel-card-branch">旁支</small>' : ''}${c.answer ? `<span>${esc(c.answer)}</span>` : ''}` +
        (c.subs.length ? `<small>${c.subs.map(esc).join(' · ')}</small>` : '') +
        (takes.has(c.ref) ? `<small class="skel-card-takes">接：${esc(takes.get(c.ref).join('；'))}</small>` : '') + '</div>';
      return `<div class="skel-map" style="--cols:${m.columns.length}">` +
        m.columns.map((col) => `<div class="skel-mcol"><h4>${col.q === '共用' ? '' : `<span class="skel-q">${esc(col.q)}</span>`}${esc(col.text)}</h4>` +
          col.cards.map(card).join('') + '</div>').join('') + '<svg class="skel-mlinks" aria-hidden="true"></svg></div>';
    }
    function drawLinks() {
      const box = tree.querySelector('.skel-map');
      const svg = box && box.querySelector('.skel-mlinks');
      if (!svg || getComputedStyle(svg).display === 'none') return;
      const at = box.getBoundingClientRect();
      svg.setAttribute('viewBox', `0 0 ${at.width} ${at.height}`);
      const rect = (ref) => { const el = box.querySelector(`.skel-card[data-ref="${CSS.escape(ref)}"]`); return el && el.getBoundingClientRect(); };
      svg.innerHTML = '<defs><marker id="skel-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">' +
        '<path d="M0,0 L8,4 L0,8 z"/></marker></defs>' + data.views.map.links.map((l) => {
        const a = rect(l.source), b = rect(l.target);
        if (!a || !b) return '';
        const x = (v) => v - at.left, y = (v) => v - at.top;
        let d;
        if (Math.abs(a.left - b.left) > 8) {  // 不同列：右缘 → 左缘（或反向）
          const [x1, x2] = a.left < b.left ? [a.right, b.left] : [a.left, b.right];
          const [y1, y2, mx] = [a.top + a.height / 2, b.top + b.height / 2, (x1 + x2) / 2];
          d = `M${x(x1)},${y(y1)} C${x(mx)},${y(y1)} ${x(mx)},${y(y2)} ${x(x2)},${y(y2)}`;
        } else {  // 同列：从右缘绕到列间空白再回到下一张卡片的右缘
          const [y1, y2] = [a.bottom - 14, b.top + 14];
          d = `M${x(a.right)},${y(y1)} C${x(a.right + 18)},${y(y1)} ${x(b.right + 18)},${y(y2)} ${x(b.right)},${y(y2)}`;
        }
        return `<path d="${d}" marker-end="url(#skel-arrow)"><title>${esc(l.text)}</title></path>`;
      }).join('');
    }

    // ---- 问题：全部检查结果按 全文 → 节 → 段 → 句，组内按文中顺序；点条目跳到正文
    function issuesTabHtml(list) {
      if (!list.length) return '<p class="muted skel-empty">没有问题。</p>';
      const firstPara = (ref) => ((data.skeleton.sections.find((s) => s.ref === ref) || {}).paras || [{}])[0].id;
      return SCOPES.map((scope) => {
        const group = list.filter((i) => i.scope === scope);
        if (!group.length) return '';
        return `<section class="skel-group"><h4 class="skel-ghead">${scope}<span class="muted">${group.length}</span></h4>` + group.map((i) => {
          const pid = i.para || (i.section && firstPara(i.section));
          return `<div class="skel-rec skel-iss" data-ikey="${esc(ikeyOf(i))}"${pid ? ` data-para="${esc(pid)}"` : ''}>` +
            `<span class="skel-loc"><b class="skel-lv ${i.level}">${LEVEL_NAME[i.level]}</b>${i.para ? `<span>${esc(i.para)}</span>` : ''}` +
            `${i.sentence ? `<span>句 ${i.sentence}</span>` : ''}</span><span class="skel-pbody"><span>${esc(i.message)}</span>` +
            `<span class="skel-where">${esc(i.where)} · ${esc(i.code)}</span></span></div>`;
        }).join('') + '</section>';
      }).join('');
    }

    // ---- 主场 key 的可读形式：“主场 res-06：claim 前 20 字”，悬停看完整 claim 与所在节
    const keyLabel = (key) => data.views.labels[key] || `${key}（无主场）`;
    function keyTip(key) {
      const h = (claimsByKey.get(key) || { homes: [] }).homes[0];
      return h ? `主场 ${h.para}（${h.path}）\n${h.text}` : `“${key}”没有对应的主场`;
    }
    function citesHtml(cites) {
      if (!cites || !cites.length) return '';
      if (cites.length > 2) {
        return `<span class="skel-cite" title="${esc(cites.map((k) => keyLabel(k)).join('\n'))}">→ 引用 ${cites.length} 个主场</span>`;
      }
      return cites.map((k) => `<span class="skel-cite" title="${esc(keyTip(k))}">→${esc(keyLabel(k))}</span>`).join('');
    }
    const qTags = (qs) => (qs || []).map((q) => `<span class="skel-q">${esc(q)}</span>`).join('');
    const issuesHtml = (list) => list.map((i) => `<p class="skel-issue ${i.level}">${esc(i.message)}</p>`).join('');

    // 选填承接字段：承上（与上一段的关系）、接（接住前文的什么）、支撑（本节 answer 的哪部分）
    function linksHtml(x) {
      const parts = [['from', '承上'], ['link', '接'], ['supports', '支撑']].filter(([f]) => x[f]).map(([f, k]) => `${k}：${esc(homesOf(x[f]).join('、'))}`);
      return parts.length ? `<span class="skel-links">${parts.join('；')}</span>` : '';
    }
    // 选填支撑链与要点：全文 / 节的 parts（答案拆成几部分）、段的 points（本段要点），紧凑小字
    function outlineHtml(x) {
      const parts = [];
      if (homesOf(x.parts).length) parts.push(`分：${homesOf(x.parts).map(esc).join(' · ')}`);
      if (homesOf(x.points).length) parts.push(`要点：${homesOf(x.points).map((v, k) => `<b>${k + 1}</b> ${esc(v)}`).join(' · ')}`);
      return parts.length ? `<span class="skel-outline">${parts.join('；')}</span>` : '';
    }

    // ---- 结构：逐级展开。收起时每节只显示标题与一句答；展开节看问答与段 claim、子节，展开段看逐句骨架。
    // 角色、关系、key、问题徽标等标注（.skel-ann）只在“显示标注”时出现，平时悬停 claim / 句可看
    function nodeHtml(node) {
      const sec = node.sec;
      const inner = node.children.map(nodeHtml).join('');
      const paras = (sec.paras || []).filter((p) => !onlyIssues || data.paras[p.id]);
      if (onlyIssues && !paras.length && !secIssues(sec.ref).length && !inner) return '';
      const title = sec.title || sec.ref;
      const flow = [['takes', '接'], ['gives', '交']].filter(([f]) => sec[f]);
      const qa = sec.question || flow.length
        ? `<div class="skel-qa">${sec.question ? `<div><span class="skel-k">问</span><span>${esc(sec.question)}</span></div>` : ''}` +
          flow.map(([f, k]) => `<div class="skel-flow"><span class="skel-k">${k}</span><span>${esc(sec[f])}</span></div>`).join('') + '</div>' : '';
      const outline = outlineHtml(sec) || sec.supports ? `<div class="skel-sec-outline skel-ann">${outlineHtml(sec)}${linksHtml(sec)}</div>` : '';
      return `<details class="skel-sec d${LEVEL_DEPTH[sec.level] || 0}" data-open="s:${esc(sec.ref)}"${onlyIssues || openSet.has('s:' + sec.ref) ? ' open' : ''}>` +
        `<summary><span class="skel-title">${esc(title)}</span>` +
        `<span class="skel-ann">${qTags(sec.answers)}${sec.summary ? '<span class="skel-sum" title="总结性节（摘要/前置、引言、结论）">总结性</span>' : ''}` +
        `${sec.ref !== title ? `<span class="skel-ref">${esc(sec.ref)}</span>` : ''}</span>${secDot(sec.ref)}` +
        (sec.answer ? `<span class="skel-answer">${esc(sec.answer)}</span>` : '') + '</summary>' +
        qa + outline + paras.map(paraHtml).join('') + inner + '</details>';
    }

    function paraHtml(p) {
      const tip = [p.role, ...(p.answers || []), ...homesOf(p.home).map((h) => `主场 ${h}`)].filter(Boolean).join(' · ');
      const ann = `<span class="skel-ann skel-tags">${qTags(p.answers)}` +
        homesOf(p.home).map((h) => `<span class="skel-home" title="本段是主张 “${esc(h)}” 的主场">⌂ 主场 ${esc(h)}</span>`).join('') +
        `${citesHtml(p.cites)}</span><span class="skel-ann">${linksHtml(p)}${outlineHtml(p)}</span>`;
      const headHtml = `<span class="badge skel-role skel-ann">${esc(p.role || '?')}</span>` +
        `<span class="skel-pbody"><span class="skel-claim" title="${esc(tip)}">${p.planned ? '<span class="skel-planned-tag" title="骨架里先写、尚无正文的段">待写</span>' : ''}` +
        `${esc(p.claim || (NO_CLAIM.includes(p.role) ? '—' : '（缺 claim）'))}</span>${ann}</span>${paraDot(p.id)}`;
      const cls = p.planned ? 'skel-para skel-planned' : 'skel-para';
      const sents = p.sentences || [];
      if (!sents.length) return `<div class="${cls}" data-para="${esc(p.id)}">${headHtml}</div>`;
      return `<details class="${cls}" data-open="p:${esc(p.id)}"${openSet.has('p:' + p.id) ? ' open' : ''}>` +
        `<summary data-para="${esc(p.id)}">${headHtml}</summary><ol class="skel-sents">` +
        sents.map((s, k) => `<li data-para="${esc(p.id)}" data-sent="${k + 1}" title="${esc([s.role, s.rel].filter(Boolean).join(' · '))}">` +
          `<span class="skel-srole skel-ann r-${esc(s.role || 'none')}">${esc(s.role || '?')}</span>` +
          (s.rel ? `<span class="skel-rel skel-ann">${esc(s.rel)}</span>` : '') +
          `<span class="skel-gist">${esc(s.gist || s.hint || '—')}</span>` +
          (s.point != null ? `<span class="skel-outline skel-ann" title="本句服务的要点">→要点 ${esc(s.point)}</span>` : '') +
          ((s.answers || []).length || (s.cites || []).length
            ? `<span class="skel-tags skel-stags skel-ann">${qTags(s.answers)}${citesHtml(s.cites)}</span>` : '') +
          (s.link ? `<span class="skel-links skel-stags skel-ann">接：${esc(s.link)}</span>` : '') + '</li>').join('') +
        '</ol></details>';
    }

    // ---- 按问题 / 主张索引：每条是一个段或句，点击跳到正文
    function recHtml(r, kind) {
      const here = data.issues.filter((i) => i.para === r.para && (i.sentence || null) === (r.sentence || null) &&
        (i.code === 'question_mismatch' || i.code === 'summary_only' || i.code === 'duplicate_home'));
      return `<div class="skel-rec" data-para="${esc(r.para)}"><span class="skel-loc">${kind ? `<b>${kind}</b>` : ''}<span>${esc(r.para)}</span>` +
        `${r.sentence ? `<span>句 ${r.sentence}</span>` : ''}</span><span class="skel-pbody"><span class="skel-claim">${esc(r.text || '—')}</span>` +
        `<span class="skel-tags"><span class="skel-where" title="${esc(r.path)}">${esc(r.title)}</span>${qTags(r.answers)}` +
        (kind ? '' : r.homes.map((h) => `<span class="skel-home">⌂ 主场 ${esc(h)}</span>`).join('') + citesHtml(r.cites)) +
        `</span>${issuesHtml(here)}</span></div>`;
    }
    function questionHtml(g) {
      const list = (recs) => (recs.length ? recs.map((r) => recHtml(r)).join('') : '<p class="muted skel-none">—</p>');
      return `<section class="skel-group"><h4 class="skel-ghead"><span class="skel-q">${esc(g.q)}</span>${esc(g.text)}</h4>` +
        '<div class="skel-glabel">服务它的节</div><div class="skel-chips">' +
        (g.sections.length ? g.sections.map((s) => `<span class="skel-chip"${s.para ? ` data-para="${esc(s.para)}"` : ''}>${esc(s.title)}</span>`).join('') : '—') +
        `</div><div class="skel-glabel">主场（${g.homes.length}）</div>${list(g.homes)}` +
        `<div class="skel-glabel">引用处（${g.refs.length}）</div>${list(g.refs)}</section>`;
    }
    function claimHtml(c) {
      const issues = data.issues.filter((i) => i.home === c.key && !i.para);
      return `<section class="skel-group"><h4 class="skel-ghead"><span class="skel-key">${esc(c.key)}</span></h4>${issuesHtml(issues)}` +
        (c.homes.length ? c.homes.map((h) => recHtml(h, '主场')).join('') : '<p class="skel-issue error">没有主场</p>') +
        c.refs.map((r) => recHtml(r, '引用')).join('') + '</section>';
    }

    // ---- 盲读：最近一次 blind-compare 的结果（全文 → 节间 → 段间 → 段内），两边原文并排，由人判断
    function blindHtml(r) {
      if (!r) {
        return `<p class="muted skel-empty">还没有盲读对照。先导出阅读包交给没看过骨架的读者作答，再对照：<br>` +
          `<code>python -m marglot skeleton blind-pack --paper ${esc(src.pid)} --doc ${esc(src.doc)} &gt; pack.md</code><br>` +
          `<code>python -m marglot skeleton blind-compare --paper ${esc(src.pid)} --doc ${esc(src.doc)} --reader reader.json</code></p>`;
      }
      const pair = (a, b, la = '读者', lb = '骨架') => `<div class="skel-qa skel-pair"><div><span class="skel-k">${la}</span><span>${esc(a || '—')}</span></div>` +
        `<div><span class="skel-k">${lb}</span><span>${esc(b || '—')}</span></div></div>`;
      const group = (title, body) => `<section class="skel-group"><h4 class="skel-ghead">${title}</h4>${body || '<p class="muted skel-none">—</p>'}</section>`;
      const rec = (pid, loc, body) => `<div class="skel-rec" data-para="${esc(pid)}"><span class="skel-loc"><span>${esc(pid)}</span>` +
        `${loc ? `<span>${esc(loc)}</span>` : ''}</span><span class="skel-pbody">${body}</span></div>`;
      return '<p class="muted skel-blind-note">读者没看过骨架。两边原文并排，由人判断是否一致；重叠只作排序参考（越靠前越可能不同）。</p>' +
        group('全文', pair(r.thesis.reader, r.thesis.skeleton, '读者', '主旨')) +
        group('节间', r.sections.map((s) => `<div class="skel-blind-sec"${s.para ? ` data-para="${esc(s.para)}"` : ''}><b>§${esc(s.sec)} ${esc(s.title)}</b>` +
          pair(`接过“${s.reader_takes || '—'}”；交出“${s.reader_gives || '—'}”`,
            s.takes || s.gives ? `接过“${s.takes || '—'}”；交出“${s.gives || '—'}”` : `问：${s.question || '—'}　答：${s.answer || '—'}`) + '</div>').join('')) +
        group('段间：读者要点 / 骨架 claim', r.paras.map((p) => rec(p.id, `重叠 ${p.overlap}`,
          pair(p.reader + (p.reader_from ? `（承上：${p.reader_from}）` : ''), p.claim + (p.from ? `（承上：${p.from}）` : '')))).join('')) +
        group('段内：读不出衔接的相邻句', r.breaks.map((b) => rec(b.id, `句 ${b.sentence - 1}→${b.sentence}`,
          `<span class="skel-claim">${esc(b.why || '—')}</span>` + pair(b.prev, b.cur, '前句', '后句') +
          (b.rel || b.link ? `<span class="skel-links">骨架：${esc([b.rel, b.link && `接：${b.link}`].filter(Boolean).join('；'))}</span>` : ''))).join('')) +
        group('段内：读着散的段', r.loose.map((x) => rec(x.id, '', `<span class="skel-claim">${esc(x.why)}</span>` +
          `<span class="skel-links">骨架 claim：${esc(x.claim || '—')}${x.rels.length ? `；句间：${esc(x.rels.map((v) => v || '?').join('、'))}` : ''}</span>`)).join(''));
    }

    function setTab(t) {
      tab = t;
      env.prefs.set('plugin:skeleton:view', tab);
      host.body.scrollTop = 0;
      return follow();
    }
    function flashIn(el) {
      el.scrollIntoView({ block: 'center' });
      el.classList.remove('skel-flash');
      void el.offsetWidth;
      el.classList.add('skel-flash');
    }
    // 从正文段首的骨架主张点过来：在结构页签里展开该段所在节及其祖先节，滚到该段并闪烁
    function reveal(target) {
      if (!data || !data.skeleton) { pending = target; return; }
      const hit = paraIndex(data.skeleton).get(String(target.para));
      if (!hit) { env.toast(`骨架里没有段落 ${target.para}`); return; }
      const secs = data.skeleton.sections;
      let d = LEVEL_DEPTH[hit.section.level] || 0;
      openSet.add('s:' + hit.section.ref);
      for (let j = secs.indexOf(hit.section) - 1; j >= 0 && d > 0; j -= 1) {
        const dj = LEVEL_DEPTH[secs[j].level] || 0;
        if (dj < d) { openSet.add('s:' + secs[j].ref); d = dj; }
      }
      env.prefs.set(openKey(), [...openSet]);
      const show = () => {
        const sel = CSS.escape(target.para);
        const el = tree.querySelector(`div.skel-para[data-para="${sel}"], .skel-para > summary[data-para="${sel}"]`);
        if (el) flashIn(el);
      };
      if (tab !== 'tree') setTab('tree').then(show); else { render(); show(); }
    }

    // 点段 / 句：跳到焦点文档窗口里的该段并闪烁（没有文档窗口时打开正文）
    function jump(pid) {
      if (!src.win) { env.showDoc(src.pid, src.doc, 'p-' + pid); return; }
      let el = src.win.rowElOf(pid);
      if (!el) { env.toast(`正文当前视图里没有段落 ${pid}`); return; }
      if (el.hidden || !el.offsetParent) el = src.win.reveal(el) || el;
      src.win.scrollTo(el);
      src.win.flash(el);
    }
    host.body.addEventListener('click', (ev) => {
      const b = ev.target.closest('.skel-tabs button');
      if (b) { setTab(b.dataset.tab); return; }
      const dot = ev.target.closest('.skel-dot');
      if (dot) {
        ev.preventDefault();
        setTab('issues').then(() => { const el = tree.querySelector(`.skel-iss[data-ikey="${CSS.escape(dot.dataset.ikey)}"]`); if (el) flashIn(el); });
        return;
      }
      const t = ev.target.closest('[data-para]');
      if (!t) return;
      if (t.tagName === 'SUMMARY') {  // 句子级段落的摘要行：点 claim 跳转（不折叠），点别处只折叠 / 展开
        if (!ev.target.closest('.skel-claim')) return;
        ev.preventDefault();
      }
      jump(t.dataset.para);
    });
    host.body.addEventListener('change', (ev) => {
      const opt = ev.target.dataset && ev.target.dataset.opt;
      if (opt === 'only') { onlyIssues = ev.target.checked; env.prefs.set('plugin:skeleton:onlyIssues', onlyIssues); render(); }
      if (opt === 'ann') { showAnn = ev.target.checked; env.prefs.set('plugin:skeleton:annotations', showAnn); app.classList.toggle('ann', showAnn); }
    });
    host.body.addEventListener('toggle', (ev) => {  // 记住结构页签里展开的节与段（toggle 不冒泡，用捕获）
      const key = ev.target.dataset && ev.target.dataset.open;
      if (!key || onlyIssues) return;
      if (ev.target.open) openSet.add(key); else openSet.delete(key);
      env.prefs.set(openKey(), [...openSet]);
    }, true);

    const offs = [
      env.on('focus', () => follow()),
      env.on('doc', (e) => { if (e.kind !== 'scroll' && e.kind !== 'filter' && e.id === (env.focusedDoc() || {}).id) follow(); }),
      env.on('reload', (e) => { if (src && e.pid === src.pid) follow(); }),
    ];
    follow();
    return {
      serialize: () => ({}),
      open: (target) => { if (target && target.para) reveal(target); },
      resized: () => { if (tab === 'map') drawLinks(); },
      destroy: () => offs.forEach((off) => off()),
    };
  }
})();
