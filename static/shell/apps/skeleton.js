// 插件 skeleton 的前端：应用“骨架”（顺读看段落衔接；主旨 = 作者的 story.md，可新建和编辑；文本 = 全文主张 → 节 → 段 → 句逐级折叠；
// 导图 = 同一棵树画成横向思维导图。文本与导图共用盲读对照与问题筛选。跟随焦点阅读窗口，点段跳到正文）
// 与文档扩展（段头的段作用徽标；段首一行淡色的骨架主张 = 页边对照，可在阅读 ⋯ 的“显示”组关闭，点它跳到骨架该段）。
// 数据：skeleton 提供骨架视图，skeleton/story 提供主旨文件的读取与编辑。
'use strict';
(function () {
  const env = window.Tiling.env;
  const esc = (s) => env.esc(s == null ? '' : String(s));
  const LEVEL_NAME = { error: '错误', warn: '警告', info: '提示' };
  const NO_CLAIM = ['图表', '元信息'];  // 不要求 claim 的段 role
  const storyPath = ({ pid, doc }) => `papers/${encodeURIComponent(pid)}/skeleton/story?doc=${encodeURIComponent(doc)}`;

  function storyMarkdown(text) {
    const blocks = [];
    let tag = 'p';
    let lines = [];
    function flush() {
      if (!lines.length) return;
      const html = tag === 'p' ? lines.join(' ') : lines.map((s) => `<li>${s}</li>`).join('');
      blocks.push(`<${tag}>${html}</${tag}>`);
      lines = [];
    }
    for (const line of text.replace(/<!--[^]*?-->/g, '').split(/\r?\n/).map((s) => s.trim())) {
      const heading = line.match(/^(#{1,6})\s+(.+?)\s*$/);
      if (heading) {
        flush();
        const level = Math.min(heading[1].length + 2, 6);
        blocks.push(`<h${level}>${esc(heading[2].replace(/\s+#+$/, ''))}</h${level}>`);
      } else if (line) {
        const item = line.match(/^([-+*]|\d+[.)])\s+(.+)$/);
        const nextTag = item ? (/^\d/.test(item[1]) ? 'ol' : 'ul') : 'p';
        if (nextTag !== tag) flush();
        tag = nextTag;
        lines.push(esc(item ? item[2] : line));
      } else flush();
    }
    flush();
    return blocks.join('');
  }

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
  const BLIND_PREF = 'plugin:skeleton:blind';
  async function fetchBlind(pid, doc, lang) {
    const q = `papers/${encodeURIComponent(pid)}/skeleton/blind?doc=${encodeURIComponent(doc)}&lang=${lang}`;
    const { report } = await env.api(q).catch(() => ({ report: null }));
    if (!report) return null;
    const paras = new Map(report.paras.map((p) => [String(p.id), { ...p, breaks: [] }]));
    const para = (id) => {
      const key = String(id);
      if (!paras.has(key)) paras.set(key, { breaks: [] });
      return paras.get(key);
    };
    for (const b of report.breaks) if (!b.dismissed) para(b.id).breaks.push(b);
    for (const l of report.loose) if (!l.dismissed) para(l.id).loose = l;
    return { thesis: report.thesis.reader, sections: new Map(report.sections.map((s) => [s.ref, s])), paras };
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

  // ---------------------------------------------------------------- 篇幅与定稿锁
  const lockSvg = (on) => '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">' +
    `<rect x="3" y="7" width="10" height="7" rx="1.5"${on ? ' fill="currentColor"' : ''}/><path d="M5.2 7V4.8a2.8 2.8 0 0 1 5.6 0${on ? 'V7' : ''}"/></svg>`;
  const altered = (l) => !!(l?.changed?.length || l?.added?.length);
  const lockTip = (l) => `已定稿，${l.by}，${new Date(l.at).toLocaleString('zh-CN', { dateStyle: 'short', timeStyle: 'short' })}` + (l.reason ? `\n${l.reason}` : '') + (altered(l) ? '\n锁定后文字有改动' : '');
  const unitOf = (lang) => (lang === 'zh' ? '字' : '词');
  const spanOf = (r) => (r.min != null && r.max != null ? `${r.min}–${r.max}` : r.max != null ? `≤${r.max}` : r.min != null ? `≥${r.min}` : '');
  const LEN_CLS = { 偏短: 'is-under', 偏长: 'is-over', 已定稿: 'is-locked' };
  const pctOf = (r) => `${r.pct > 0 ? '+' : ''}${r.pct}%`;
  // 差额：“多 120 字，约 +15%”。差得很少时算合适，仍写在悬停提示里
  const gapOf = (r, lang) => (r.diff ? `${r.diff > 0 ? '多' : '少'} ${Math.abs(r.diff)} ${unitOf(lang)}，约 ${pctOf(r)}` : '');
  function lengthTip(row, len, name) {
    const lang = len.counted;
    const now = `${name}现有 ${row.now} ${unitOf(lang)}` + (row.words != null ? `，合英文 ${row.words} 词` : '');
    const range = spanOf(row) && row.state !== '已定稿'
      ? [`${row.hard ? '硬上限' : '同类论文常见'} ${spanOf(row)} ${unitOf(lang)}` + (row.target ? `，中位 ${row.target}` : ''), [row.state, gapOf(row, lang)].filter(Boolean).join('，')] : [row.state];
    const ref = row.items_ref;
    return [now, ...range,
      ...(row.items ? [`${row.items.length} 条${ref ? `，常见 ${ref.min}–${ref.max} 条` : ''}。每条 ${row.items.join('、')} ${unitOf(lang)}${row.item_ref ? `，常见 ${spanOf(row.item_ref)}` : ''}`] : []),
      ...(row.typical ? [`同类段常见 ${spanOf(row.typical)} ${unitOf(lang)}`] : []),
      ...(row.share ? [`占 ${Math.round(row.share * 100)}%`] : []),
      ...Object.entries(row.langs || {}).map(([l, o]) => [`${l} 稿现有 ${o.now} ${unitOf(l)}`, spanOf(o) && `参考 ${spanOf(o)}`, gapOf(o, l)].filter(Boolean).join('，')),
    ].filter(Boolean).join('\n');
  }
  // 骨架窗口与阅读窗口共用。compact 用于阅读窗口的节标题旁，不画字数条
  function lengthHtml(row, len, name, compact = false) {
    if (!row || (!row.now && !row.state)) return '';
    const ranged = row.state !== '已定稿' && !!spanOf(row);
    const scale = Math.max(row.now, row.max || row.min || 1) / 100;
    const bar = ranged && !compact ? `<i style="--now:${row.now / scale}%;--lo:${(row.min || 0) / scale}%;--hi:${(row.max || row.now) / scale}%"></i>` : '';
    const off = row.state === '偏长' || row.state === '偏短';
    const verdict = !ranged ? (row.long ? '长段' : '') : off ? `${row.diff > 0 ? '多' : '少'} ${Math.abs(row.diff)} ${unitOf(len.counted)} · ${pctOf(row)}` : row.state;
    return `<span class="skel-len ${LEN_CLS[row.state] || (row.long ? 'is-over' : '')}" title="${esc(lengthTip(row, len, name))}">${bar}` +
      `<span class="skel-now">${row.now} ${unitOf(len.counted)}${ranged ? `<span class="skel-span"> / ${spanOf(row)}</span>` : ''}</span>${verdict ? `<b>${verdict}</b>` : ''}</span>`;
  }

  // ---------------------------------------------------------------- 文档扩展：段头徽标与页边对照
  const MARGIN_PREF = 'plugin:skeleton:margin';
  const LENGTH_PREF = 'plugin:skeleton:lengths';
  window.Tiling.docExt('skeleton', {
    attach(win) {
      let data = null;
      let index = new Map();
      const setMargin = (on) => win.scroller.classList.toggle('skel-margin-off', !on);
      setMargin(env.prefs.get(MARGIN_PREF, true));
      const setLengths = (on) => win.scroller.classList.toggle('skel-lengths-on', on);
      setLengths(env.prefs.get(LENGTH_PREF, false));
      // 节标题按 \label 或标题文字对应骨架的节。摘要没有标题，数字放在它的第一段
      function sectionLength(row) {
        const len = data.length;
        if (!len) return '';
        const cells = Object.values(row.cells || {}).filter(Boolean);
        const sec = row.type === 'heading'
          ? len.sections.find((r) => cells.some((c) => c.anchor === r.ref || c.text === r.title))
          : len.sections.find((r) => r.ref === 'front' && r.paras.find((id) => len.paras[id].now) === String(row.id));
        const own = row.type !== 'heading' && !sec && spanOf(len.paras[row.id] || {}) ? len.paras[row.id] : null;
        return sec || own ? `<span class="skel-rowlen">${lengthHtml(sec || own, len, sec ? sec.title || sec.ref : String(row.id), true)}</span>` : '';
      }
      return {
        async load() {
          // 文档的 render 也要等待骨架。选择器换文档时先通知旁窗。
          env.emit('skeleton-load', win.id);
          data = await fetchSkeleton(win.pid, win.doc);
          index = paraIndex(data.skeleton);
        },
        rowBadges(row) {
          const hit = row.id && index.get(String(row.id));
          const held = data.locks?.paras[row.id];
          const lock = held ? `<span class="badge skel-locked${altered(held) ? ' bad' : ''}" title="${esc(lockTip(held))}">${lockSvg(true)}${altered(held) ? '锁后有改' : '已锁'}</span>` : '';
          const size = sectionLength(row);
          if (!hit) return size + lock;
          const st = (data.paras[row.id] || {}).status;
          const issues = ((data.paras[row.id] || {}).issues || []).map((i) => `[${LEVEL_NAME[i.level]}] ${i.message}`);
          const tip = [hit.para.claim || (NO_CLAIM.includes(hit.para.role) ? hit.para.role : '（缺 claim）'), ...issues].join('\n');
          return `<span class="badge skel-role ${statusCls(st)}" title="${esc(tip)}">${esc(hit.para.role || '?')}</span>${size}${lock}`;
        },
        rowPrefix(row) {
          const hit = row.id && index.get(String(row.id));
          if (!hit || !hit.para.claim || NO_CLAIM.includes(hit.para.role)) return '';
          return `<div class="skel-margin" data-skel-para="${esc(row.id)}" title="骨架主张；点击到骨架里的这一段">${esc(hit.para.claim)}</div>`;
        },
        clicks: { '.skel-margin': (rowEl, t) => env.showApp('skeleton', {}, { para: t.closest('.skel-margin').dataset.skelPara }, win.id) },
        displayOptions: () => ({
          order: 70,
          html: '<label class="check set-row"><span>骨架主张</span>' +
            `<input type="checkbox" class="skel-margin-on"${win.scroller.classList.contains('skel-margin-off') ? '' : ' checked'}></label>` +
            (data?.length ? '<label class="check set-row"><span>各节篇幅对照</span>' +
              `<input type="checkbox" class="skel-lengths-box"${win.scroller.classList.contains('skel-lengths-on') ? ' checked' : ''}></label>` : ''),
          bind: (box) => {
            for (const [cls, pref, set] of [['.skel-margin-on', MARGIN_PREF, setMargin], ['.skel-lengths-box', LENGTH_PREF, setLengths]]) {
              box.querySelector(cls)?.addEventListener('change', (ev) => {
                env.prefs.set(pref, ev.target.checked);
                set(ev.target.checked);
              });
            }
          },
        }),
      };
    },
  });

  // ---------------------------------------------------------------- 应用“骨架”
  if (window.Tiling.env.plugins.has('skeleton')) {
    window.Tiling.registerLink('skeleton', ({ env, link }) => {
      if (env.showDoc(link.paper, link.doc) === false) return false;
      return env.showApp('skeleton', {}, { para: link.para }, env.focusedDoc()?.id);
    });
  }
  window.Tiling.app('skeleton', {
    label: '骨架',
    plugin: 'skeleton',
    launchItems: () => [{ hint: '论证骨架，跟随焦点阅读窗口', state: {}, single: true }],
    create: (host) => skeletonWindow(host),
  });

  const LEVEL_DEPTH = { section: 0, subsection: 1, subsubsection: 2 };
  const TABS = [['story', '主旨'], ['text', '文本'], ['mind', '导图'], ['flow', '顺读']];
  const SECTION_FLOW = [['takes', '接'], ['gives', '交']];
  const homesOf = (h) => (Array.isArray(h) ? h : h != null && h !== '' ? [h] : []);  // 选填字段：一个值或列表（段的 home、supports 等）
  const worst = (list) => ['error', 'warn', 'info'].find((lv) => list.some((i) => i.level === lv));
  const issueLines = (list) => list.map((i) => `[${LEVEL_NAME[i.level]}] ${i.message}`);

  // 盲读：字符二元组重叠低于 0.2 时提示人工复看。英文与中文骨架的词面重叠通常较低。
  const blindLow = (p) => p.overlap < 0.2;
  const blindFlags = (p) => [
    ...(blindLow(p) ? [['low', '可能读偏']] : []),
    ...(p.loose ? [['loose', '读着散']] : []),
    ...(p.breaks.length ? [['break', '有断裂']] : []),
  ];
  const readerHtml = (value, label = '读者') => value
    ? `<span class="skel-reader"><b>${label}：</b>${esc(value)}</span>` : '';
  const blindDetail = (cls, label, content) =>
    `<details class="skel-blind-detail ${cls}"><summary>${label}</summary>${content}</details>`;
  const breakLabel = (b) => b.sentence > 1 ? `句 ${b.sentence - 1} → ${b.sentence} 有断裂` : `第 ${b.sentence} 句有断裂`;
  const breakLines = (b) => [breakLabel(b), b.why, `前句：${b.prev || '—'}`, `后句：${b.cur || '—'}`];
  function breakHtml(b) {
    return blindDetail('skel-blind-break', breakLabel(b),
      breakLines(b).slice(1).map((line) => `<div>${esc(line)}</div>`).join(''));
  }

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

  // 导图的文字宽度估计（12 px 字体：汉字约 12.5，其余约 6.6），用来定节点宽度与截断
  const charW = (c) => (c.charCodeAt(0) > 0x2e7f ? 12.5 : 6.6);
  const textW = (s) => [...s].reduce((w, c) => w + charW(c), 0);
  function clip(text, max) {
    let w = 0;
    let out = '';
    for (const c of text) {
      w += charW(c);
      if (w > max) return out + '…';
      out += c;
    }
    return out;
  }
  const MIND_MAXW = { root: 300, sec: 200, para: 300, sent: 340 };  // 各级节点文字的最大宽度（px）
  const MIND_ROW = 28;      // 叶子行距
  const MIND_NODE_H = 22;
  const MIND_GAP = 46;      // 列间距（连线所在）
  const MIND_TOGGLE_R = 8; // 展开圆钮会占用节点右缘的空间
  const badgeW = (b) => Math.ceil(textW(b) * (11 / 12)) + 12;  // 段作用 / 句作用小标签占的宽度（11 px 字体）

  function skeletonWindow(host) {
    let src = null;       // { win, pid, doc }
    let data = null;
    let story = null;
    let blindReports = {};
    let blindLang;
    // 盲读可选的语言 = 文档的语言（名称取自 profile）；骨架本身用哪种语言写，看骨架文件的 lang。
    const winData = () => (src && src.win && src.win.data) || null;
    const blindLangs = () => (winData() ? DocRender.docLangs(winData()) : ['zh', 'en']);
    const BLIND_LANG = new Proxy({}, { get: (_, l) => DocRender.labelOf(winData() || {}, String(l)) });
    const otherOf = (l) => { const ls = blindLangs(); return ls[(ls.indexOf(l) + 1) % ls.length]; };
    const skelLang = () => (data && data.skeleton && data.skeleton.lang) || 'zh';
    let blindOn = env.prefs.get(BLIND_PREF, false);
    let loadId = 0;
    let claimsByKey = new Map();
    let pending = null;    // open(target) 在数据到之前先记下
    let folds = { text: new Set(), mind: new Set() };  // 各视图里与默认状态相反的节点，每篇论文每个文档一份
    let foldsFor = null;
    let mindView = null;   // 导图的平移缩放 { x, y, k }；null = 下次绘制时适应窗口
    let sheet = null;      // 树里展开的小表单（解锁、套用画像）{ form, key }，重画后放回原位
    let mindBox = { w: 0, h: 0 };  // 导图内容的包围盒（适应窗口用）
    let onlyIssues = !!env.prefs.get('plugin:skeleton:onlyIssues', false);
    let showAnn = !!env.prefs.get('plugin:skeleton:annotations', false);
    let tab = TABS.some(([k]) => k === env.prefs.get('plugin:skeleton:view', 'text')) ? env.prefs.get('plugin:skeleton:view', 'text') : 'text';  // 旧版的 read/tree/map/issues… 一律回到文本
    host.body.innerHTML = '<div class="skel-app"><div class="skel-legend"></div>' +
      '<section class="skel-story" aria-label="主旨" hidden></section><div class="skel-tree"></div></div>';
    const app = host.body.querySelector('.skel-app');
    const card = app.querySelector('.skel-story');
    const legend = app.querySelector('.skel-legend');
    const tree = host.body.querySelector('.skel-tree');
    const docKey = () => `${src.pid}|${src.doc}`;
    const foldKey = (view) => `plugin:skeleton:fold:${view}:${docKey()}`;
    const blindReport = () => blindOn ? blindReports[blindLang] : null;
    const blindPara = (id) => blindReport()?.paras.get(String(id));
    const blindSection = (ref) => blindReport()?.sections.get(ref);

    // ---- 折叠状态：folds 只记与默认相反的节点（文本里节默认展开、段默认折叠；导图里只有根与顶层节默认展开）
    const isOpen = (view, key, dflt) => dflt !== folds[view].has(key);
    function toggleFold(view, key) {
      const set = folds[view];
      if (!set.delete(key)) set.add(key);
      env.prefs.set(foldKey(view), [...set]);
    }

    function dirty() {
      const editor = card.querySelector('textarea');
      return (!!editor && editor.value !== editor.defaultValue) || !!sheet?.form.querySelector('textarea')?.value.trim();
    }
    async function follow(refresh = false) {
      const f = env.focusedDoc();
      const info = f && f.inst && f.inst.info();
      const previous = src;
      if (info) src = { win: f.inst.win, pid: info.pid, doc: info.doc };
      else if (env.paper()) src = { win: null, pid: env.paper(), doc: 'main' };
      else src = null;
      // 工作区切换或其他窗口换文档时，未保存的主旨留在原文档上。
      if (dirty() && (previous.pid !== src?.pid || previous.doc !== src.doc)) { src = previous; return; }
      if (src && !refresh && previous?.pid === src.pid && previous.doc === src.doc) return;
      const id = ++loadId;
      if (!src || !previous || docKey() !== foldsFor) {
        app.querySelector('dialog.skel-step')?.close();
        data = story = sheet = null;
        blindReports = {};
        blindLang = (src?.win?.viewState?.langs || [])[0] || 'zh';
        clearStory();
        legend.replaceChildren();
        host.tools.replaceChildren();
        host.setObject('');
        app.classList.remove('is-mind');
        tree.hidden = false;
        tree.innerHTML = src ? '<p class="muted" role="status">正在载入骨架…</p>' : '<p class="muted">先在这个工作区打开一篇论文。</p>';
        if (!src) return;
        foldsFor = docKey();
        folds = { text: new Set(env.prefs.get(foldKey('text'), [])), mind: new Set(env.prefs.get(foldKey('mind'), [])) };
        mindView = null;
      }
      const { pid, doc } = src;
      // 切换时阅读窗口可能还在加载新文档，按 ID 从共享清单取展示名。
      env.docsOf(pid).catch(() => []).then((docs) => {
        if (id === loadId) host.setObject(docs.find((d) => d.id === doc)?.name || '');
      });
      // 各自到达就更新本次请求的视图。主旨晚到时不重画树，保留折叠和阅读位置。
      const main = fetchSkeleton(pid, doc);
      env.api(storyPath(src)).catch((err) => ({ error: err.message })).then((result) => {
        if (id !== loadId || card.querySelector('form')) return;
        story = result;
        if (data) renderStory();
      });
      for (const lang of blindLangs()) {
        fetchBlind(pid, doc, lang).then((report) => {
          if (id !== loadId) return;
          const before = blindReport();
          blindReports[lang] = report;
          // 首选报告还在请求时是 undefined，确认缺失（null）才改用另一份。
          const other = otherOf(blindLang);
          if (blindReports[blindLang] === null && blindReports[other]) blindLang = other;
          if (data?.skeleton && before !== blindReport() && tab !== 'story' && tab !== 'flow') render();
        });
      }
      const next = await main;
      if (id !== loadId) return;
      data = next;
      claimsByKey = new Map(((data.views && data.views.claims) || []).map((c) => [c.key, c]));
      if (!card.querySelector('form')) renderStory();
      renderTree();
      if (pending) { const t = pending; pending = null; reveal(t); }
    }

    function clearStory() {
      card.replaceChildren();
      card.hidden = true;
    }

    const storyStale = () => !!(story && story.text != null && data && data.skeleton && !story.acked);
    function renderStory() {
      const status = '<p class="doc-error skel-story-status" role="status" hidden></p>';
      const stale = storyStale() ? '<span class="badge warn skel-story-stale">骨架待对齐</span>' : '';
      if (!story) card.innerHTML = '<p class="muted" role="status">正在载入主旨…</p>';
      else if (story.error) card.innerHTML = `<p class="doc-error">主旨载入失败，${esc(story.error)}</p>`;
      else if (story.text === null) card.innerHTML = '<p class="muted">还没有主旨文件</p>' + status;
      else card.innerHTML = stale + '<div class="skel-story-markdown">' + storyMarkdown(story.text) + '</div>' + status;
      renderTools();
    }

    function editStory() {
      card.innerHTML = '<form><textarea rows="24" aria-label="主旨 Markdown"></textarea>' +
        '<p class="doc-error skel-story-status" role="status" hidden></p></form>';
      renderTools();
      const input = card.querySelector('textarea');
      input.defaultValue = story.text;
      input.focus();
    }

    async function writeStory(method, body) {
      const key = docKey();
      const controls = [...host.tools.querySelectorAll('button'), ...card.querySelectorAll('textarea')];
      const status = card.querySelector('.skel-story-status');
      controls.forEach((el) => { el.disabled = true; });
      status.hidden = true;
      let next;
      try {
        next = await env.api(storyPath(src), { method, body });
      } catch (err) {
        status.textContent = err.message;
        status.hidden = false;
        controls.forEach((el) => { el.disabled = false; });
        return;
      }
      cache.delete(key);
      if (!src || docKey() !== key) return;
      story = next;
      if (method === 'POST') editStory();
      else renderStory();
      follow(true);
    }

    host.tools.addEventListener('click', (ev) => {
      const action = ev.target.dataset.story;
      if (action === 'save') card.querySelector('form').requestSubmit();
      if (action === 'new') writeStory('POST');
      if (action === 'edit') editStory();
      if (action === 'cancel') {
        if (dirty() && !confirm('放弃未保存的主旨修改？')) return;
        renderStory();
        host.tools.querySelector('[data-story="edit"]').focus();
        follow();
      }
    });
    card.addEventListener('submit', (ev) => {
      ev.preventDefault();
      writeStory('PUT', { text: card.querySelector('textarea').value });
    });

    function renderTools() {
      const hasTree = !!data.skeleton;
      const viewingStory = !hasTree || tab === 'story';
      const tabs = hasTree ? '<span class="seg skel-tabs" role="group" aria-label="视图">' +
        TABS.map(([k, label]) => `<button type="button" data-tab="${k}" aria-pressed="${k === tab}">${label}` +
          (k === 'story' && storyStale() ? '<span class="skel-tab-stale" title="骨架待对齐">●</span>' : '') + '</button>').join('') + '</span>' : '';
      let actions = '';
      if (!viewingStory && tab !== 'flow') {
        const label = `只看有问题的，共 ${data.issues.length} 个问题`;
        actions = `<button type="button" class="btn small skel-filter" title="${label}" aria-label="${label}" aria-pressed="${onlyIssues}">问题 ${data.issues.length}</button>`;
      } else if (viewingStory && story && !story.error) {
        if (card.querySelector('form')) {
          actions = '<button type="button" class="btn small primary" data-story="save">保存</button>' +
            '<button type="button" class="btn small ghost" data-story="cancel">取消</button>';
        } else actions = story.text === null ? '<button type="button" class="btn small" data-story="new">新建</button>' :
          '<button type="button" class="btn small" data-story="edit">编辑</button>';
      }
      host.tools.innerHTML = viewingStory ? tabs + actions : actions + tabs + (tab === 'mind' ? mindTools() : '');
    }

    function render() {
      renderTools();
      renderTree();
    }
    function renderTree() {
      app.classList.toggle('is-mind', tab === 'mind' && !!data.skeleton);
      const storyView = tab === 'story' && !!data.skeleton;
      card.hidden = !!data.skeleton && !storyView;
      tree.hidden = storyView;
      legend.innerHTML = !card.hidden || tab === 'flow' || !blindReport() ? '' : blindLegend();
      if (data.error) { tree.innerHTML = `<p class="doc-error">骨架载入失败，${esc(data.error)}</p>`; return; }
      if (!data.skeleton) {
        tree.innerHTML = `<p class="muted skel-empty">这个文档还没有骨架文件（${esc(data.file)}）。用命令生成空骨架：<br>` +
          `<code>python -m marglot skeleton extract --paper ${esc(src.pid)} --doc ${esc(src.doc)} [--sentences] &gt; ${esc(data.file)}</code></p>`;
        return;
      }
      if (storyView) return;
      if (tab === 'flow') { renderFlow(); return; }
      app.classList.toggle('ann', showAnn);
      if (tab === 'mind') { tree.innerHTML = mindShell(); drawMind(); }
      else tree.innerHTML = introHtml() + sectionTree(data.skeleton.sections).map(nodeHtml).join('');
      if (sheet) placeSheet();
    }

    // ---- 定稿锁与套用画像：表单在条目下方展开
    const lockTarget = (key) => ({ [key[0] === 's' ? 'section' : 'para']: key.slice(2) });
    const lockOf = (key) => data.locks?.[key[0] === 's' ? 'sections' : 'paras'][key.slice(2)];
    // 节的锁看本节增删和节内各段
    const tampered = (key) => altered(lockOf(key)) || (key[0] === 's' && !!lockOf(key) &&
      Object.values(data.locks.paras).some((l) => l.section === key.slice(2) && altered(l)));
    function lockHtml(key, name) {
      const held = lockOf(key);
      const tip = held ? `${lockTip(held)}\n点击解锁或重新锁定` : `锁定${name}`;
      return `<button type="button" class="skel-lock${held ? ' on' : ''}${tampered(key) ? ' bad' : ''}" data-lock="${esc(key)}"` +
        ` title="${esc(tip)}" aria-label="${held ? '已锁定 ' : '锁定 '}${esc(name)}" aria-pressed="${!!held}">${lockSvg(held)}</button>`;
    }
    const lockButton = (key) => tree.querySelector(`[data-lock="${CSS.escape(key)}"]`);
    function placeSheet() {
      if (sheet.key === 'budget') { tree.prepend(sheet.form); return; }
      const row = lockButton(sheet.key)?.closest('summary, .skel-para');
      if (!row) return;
      const box = row.parentElement;
      if (row.tagName === 'SUMMARY' && box.matches('.skel-sec')) { box.open = true; row.after(sheet.form); }
      else (row.tagName === 'SUMMARY' ? box : row).after(sheet.form);
    }
    function closeSheet() {
      if (!sheet) return;
      const { form, key } = sheet;
      sheet = null;
      form.remove();
      lockButton(key)?.focus({ preventScroll: true });
    }
    function openSheet(key, form) {
      closeSheet();
      form.classList.add('skel-sheet');
      sheet = { key, form };
      placeSheet();
      form.scrollIntoView({ block: 'nearest' });
    }
    // 写入后重载这篇文档，骨架与正文的锁标记一起更新
    async function post(path, body, done) {
      const at = src;
      const got = await env.api(`papers/${encodeURIComponent(at.pid)}/skeleton/${path}?doc=${encodeURIComponent(at.doc)}`, { method: 'POST', body });
      env.toast(done(got));
      env.emit('reload', { pid: at.pid, doc: at.doc });
    }
    async function submitSheet(form, send) {
      const controls = [...form.querySelectorAll('button, select, input, textarea')].filter((el) => !el.disabled);
      const status = form.querySelector('.doc-error');
      controls.forEach((el) => { el.disabled = true; });
      status.hidden = true;
      try {
        await send();
        if (sheet?.form === form) closeSheet();
      } catch (err) {
        status.textContent = err.message;
        status.hidden = false;
        controls.forEach((el) => { el.disabled = false; });
      }
    }
    async function clickLock(btn) {
      const key = btn.dataset.lock;
      const held = lockOf(key);
      if (!held) {
        btn.disabled = true;
        try {
          await post('lock', lockTarget(key), (got) => `已锁定 ${got.locked.length} 段`);
        } catch (err) {
          env.toast(err.message, true);
          btn.disabled = false;
        }
        return;
      }
      if (sheet?.key === key) { closeSheet(); return; }
      const form = document.createElement('form');
      const changed = tampered(key);
      form.innerHTML = (changed ? '<div class="seg" role="group" aria-label="处理方式"><button type="button" data-do="unlock" aria-pressed="true">解锁</button>' +
        '<button type="button" data-do="lock" aria-pressed="false">按现在的文字重新锁定</button></div>' : '') + '<p class="doc-error" role="status" hidden></p>';
      let action = 'unlock';
      form.addEventListener('click', (ev) => {
        const b = ev.target.closest('[data-do]');
        if (!b) return;
        action = b.dataset.do;
        form.querySelectorAll('[data-do]').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      });
      const input = window.Composer(form, { label: '理由', placeholder: changed ? '写下理由' : '解锁理由', action: '确认', cancel: closeSheet });
      form.addEventListener('submit', (ev) => {
        ev.preventDefault();
        submitSheet(form, () => post(action, { ...lockTarget(key), reason: input.value.trim() },
          (got) => (action === 'lock' ? '已重新锁定' : `已解锁 ${got.unlocked.length} 段`)));
      });
      openSheet(key, form);
      input.focus({ preventScroll: true });
    }

    const guessPart = (ref, parts) => (ref === 'front' ? 'abstract' in parts && 'abstract'
      : Object.keys(parts).find((k) => ref.toLowerCase().includes(k.slice(0, 5)))
        || ('results_analysis' in parts && /result/i.test(ref) && 'results_analysis')
        || ('experiments' in parts && /eval|experiment/i.test(ref) && 'experiments')) || '';
    async function openProfile() {
      const key = docKey();
      const at = src;
      let got;
      try {
        got = await env.api(`papers/${encodeURIComponent(at.pid)}/skeleton/budget?doc=${encodeURIComponent(at.doc)}`);
      } catch (err) { env.toast(err.message, true); return; }
      if (!src || docKey() !== key || tab !== 'text') return;
      const form = document.createElement('form');
      form.setAttribute('aria-label', '套用期刊画像');
      form.innerHTML = '<label class="skel-map"><span>期刊画像</span><select name="profile">' +
        got.profiles.map((p) => `<option value="${esc(p.name)}">${esc(p.title)}</option>`).join('') + '</select></label><p class="muted"></p><div></div>' +
        '<label class="check"><input type="checkbox" name="overwrite"><span>覆盖已有预算</span></label>' +
        '<p class="doc-error" role="status" hidden></p>' +
        '<div class="skel-sheet-bar"><button type="button" class="btn ghost" data-close>取消</button><button type="submit" class="btn primary">套用</button></div>';
      const chosen = () => got.profiles.find((p) => p.name === form.elements.profile.value);
      const rows = form.querySelector('div');
      const fill = () => {
        const { parts, sample, method_note: note } = chosen();
        form.querySelector('p').textContent = [sample?.source, note].filter(Boolean).join('。');
        rows.innerHTML = got.sections.map((s) => `<label class="skel-map"><span>${esc(s.title || s.ref)}</span><select data-ref="${esc(s.ref)}"><option value="">不设</option>` +
          Object.entries(parts).map(([k, v]) => `<option value="${esc(k)}"${guessPart(s.ref, parts) === k ? ' selected' : ''}>${esc(v.title || k)}</option>`).join('') + '</select></label>').join('');
      };
      fill();
      form.elements.profile.addEventListener('change', fill);
      form.querySelector('[data-close]').addEventListener('click', closeSheet);
      form.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeSheet(); });
      form.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const mapping = Object.fromEntries([...rows.querySelectorAll('select')].filter((x) => x.value).map((x) => [x.dataset.ref, x.value]));
        submitSheet(form, () => post('budget', { profile: chosen().name, mapping, overwrite: form.elements.overwrite.checked },
          (r) => `已写入 ${Object.keys(r.written).length} 处预算` + (r.skipped.length ? `，保留已有的 ${r.skipped.length} 处` : '')));
      });
      openSheet('budget', form);
      form.elements.profile.focus({ preventScroll: true });
    }
    function totalHtml() {
      const len = data.length;
      if (!len) return '';
      const source = len.journal ? `<span title="${esc([len.journal, len.source].filter(Boolean).join('\n'))}">区间为同类论文常见范围，只作参考</span>` : '';
      const left = len.locked_words && len.left != null ? `<span>已定稿 ${len.locked_words}，剩余额度 ${len.left}，未定稿现有 ${len.open_now}</span>` : '';
      return `<div class="skel-total"><b>全文</b>${lengthHtml(len, len, '全文')}${left}${source}</div>`;
    }

    // 顺读和逐段盲读分开打开。读完所选范围才取作者与读者的对照。
    function renderFlow() {
      const rows = data.views.flow;
      if (!rows) {
        tree.innerHTML = '<p class="muted">当前服务尚未加载顺读功能。服务更新后刷新页面即可使用。</p>';
        return;
      }
      const refs = new Map(data.skeleton.sections.map((s) => [s.ref, s.title || s.ref]));
      for (const r of rows) if (!refs.has(r.section)) refs.set(r.section, r.title);
      tree.innerHTML = '<form class="skel-sequence">' +
        '<select aria-label="顺读范围" name="section"><option value="">全文</option>' +
        [...refs].map(([ref, name]) => `<option value="${esc(ref)}">${esc(name)}</option>`).join('') + '</select>' +
        '<button class="btn small" type="button" data-plan>看作者思路</button>' +
        '<button class="btn small" type="button" data-edges>读段落首尾</button>' +
        '<div class="skel-step-start"><select name="lang" aria-label="盲读语言">' +
        blindLangs().map((l) => `<option value="${esc(l)}"${l === skelLang() ? ' selected' : ''}>${esc(BLIND_LANG[l])}</option>`).join('') +
        '</select><input name="session" aria-label="盲读会话名" placeholder="盲读会话名" required>' +
        '<button class="btn small primary">逐段盲读</button></div></form>' +
        '<div class="skel-sequence-results"><p class="muted">顺着每段留下的问题，读下一段怎样开头。想先盲读，可以直接输入会话名，每读一段记下自己的疑问。用相同的范围、语言和名称可以继续或回看。</p></div>';
      const form = tree.querySelector('.skel-sequence');
      const results = tree.querySelector('.skel-sequence-results');
      let mode;
      const show = (choice) => {
        mode = choice;
        const ref = form.elements.section.value;
        const selection = rows.filter((r) => !ref || r.path.includes(ref));
        form.querySelector('[data-plan]').setAttribute('aria-pressed', mode === 'plan');
        form.querySelector('[data-edges]').setAttribute('aria-pressed', mode === 'edges');
        results.innerHTML = !mode ? '' : flowHtml(selection, mode === 'edges');
      };
      form.querySelector('[data-plan]').onclick = () => show('plan');
      form.querySelector('[data-edges]').onclick = () => show('edges');
      form.onchange = (ev) => { if (ev.target.tagName === 'SELECT' && (mode || results.querySelector('article'))) show(mode); };
      form.onsubmit = (ev) => {
        ev.preventDefault();
        const params = new URLSearchParams(new FormData(form));
        params.set('doc', src.doc);
        show(null);
        openSteps(`papers/${encodeURIComponent(src.pid)}/skeleton/`, params, results);
      };
    }

    function flowHtml(rows, edges = false) {
      const line = (label, text, cls = '') => text ? `<p class="${cls}"><span>${esc(label)}</span>${esc(text)}</p>` : '';
      let last;
      return rows.filter((r) => !edges || r.lead).map((r, index) => {
        const heading = last === r.section ? '' : `<h3>${esc(r.title)}</h3>`;
        last = r.section;
        const link = r.planned ? esc(r.id) : `<button type="button" data-para="${esc(r.id)}">${esc(r.id)}</button>`;
        if (edges) return heading + `<article>${link}${esc(r.lead)}` +
          (r.lead === r.tail ? '' : `<p>… ${esc(r.tail)}</p>`) + '</article>';
        const main = r.focus || r.learns || (!r.stale && r.claim) || r.lead;
        const a = r.read;
        const limits = (r.stop_after ? line('停笔', `第${r.stop_after}句`) : '') + line('留后', r.defer.join(' · '));
        const incoming = r.incoming.filter((q) => q.id !== rows[index - 1]?.id);
        const warnings = r.issues.filter((i) => i.code !== 'reader_overrun' ||
          !r.issues.some((other) => other.code === 'reader_deferred' && other.sentence === i.sentence));
        return heading + '<article>' +
          incoming.map((q) => line('接 ' + q.id, q.question, 'skel-question')).join('') +
          `<div>${link}${r.planned ? ' 〔待写〕' : r.stale ? ' <em>骨架过期</em>' : ''} <strong>${esc(main)}</strong></div>` +
          line('读前', r.expects) + (r.focus ? line('读后', r.learns) : '') +
          (r.lead !== main && (r.incoming.length || r.read) ? line('首句', r.lead, 'skel-original') : '') +
          line('讲到这里', r.stop_when) +
          (limits ? `<details><summary>展开取舍</summary>${limits}</details>` : '') +
          warnings.map((issue) => line('核对', issue.message, 'skel-attention')).join('') +
          line('先铺垫', r.bridge) + line(r.answer_at ? '→ ' + r.answer_at : '接下来', r.next, 'skel-question') +
          (a ? '<aside>' + line('实读', a.learns) +
            (a.next ? line('实际疑问', a.next + ' → ' + (a.answered_at || '本次未解'), a.answered_at ? '' : 'skel-attention') : '') +
            line('卡住的地方', a.why, 'skel-attention') + '</aside>' : '') + '</article>';
      }).join('') || '<p class="muted">所选范围没有论证段。</p>';
    }

    function openSteps(base, params, results) {
      const dlg = document.createElement('dialog');
      dlg.className = 'skel-step';
      dlg.setAttribute('aria-label', '逐段盲读');
      dlg.innerHTML = '<button type="button" class="btn small ghost" data-end>退出</button><div>正在读稿…</div><p role="alert"></p>';
      dlg.querySelector('[data-end]').onclick = () => dlg.close();
      dlg.onclose = () => dlg.remove();
      app.append(dlg);
      dlg.showModal();
      const body = dlg.querySelector('div');
      const error = dlg.querySelector('[role=alert]');
      async function advance(response) {
        error.textContent = '';
        const button = body.querySelector('button');
        if (button) button.disabled = true;
        try {
          const page = await env.api(base + 'blind-step?' + params, response && { method: 'POST', body: response });
          if (!dlg.open) return;
          if (page.done) {
            body.textContent = '读完了，正在对照…';
            const rows = await env.api(base + 'flow?' + params);
            if (!dlg.open) return;
            results.innerHTML = `<p>${esc(params.get('session'))} · 已读完 ${page.count} 段，${Object.keys(page.pending).length} 个问题在本次阅读中未解。</p>` + flowHtml(rows);
            dlg.close();
            return;
          }
          const pending = Object.entries(page.pending);
          body.innerHTML = `<h3>${esc(page.title)} · ${page.count + 1} / ${page.total}</h3>` +
            `<p class="skel-step-text">${esc(page.sentences.join(params.get('lang') === 'zh' ? '' : ' '))}</p>` +
            '<form><label>这一段读懂了什么？<textarea name="learns" rows="2" required></textarea></label>' +
            (pending.length ? '<fieldset><legend>这段解答了哪些疑问？</legend>' +
              pending.map(([id, q]) => `<label><input type="checkbox" name="resolved" value="${esc(id)}"> ${esc(q)}</label>`).join('') + '</fieldset>' : '') +
            '<label>读到这里，接下来想知道什么？<textarea name="next" rows="2" placeholder="没有可以留空"></textarea></label>' +
            '<label>哪里打断了思路？<textarea name="why" rows="2" placeholder="可记下那句话或当时的困惑"></textarea></label>' +
            `<button class="btn primary">${page.count + 1 === page.total ? '提交并对照' : '记下并读下一段'}</button></form>`;
          body.querySelector('form').onsubmit = (ev) => {
            ev.preventDefault();
            const f = new FormData(ev.target);
            advance({ id: page.id, token: page.token, learns: f.get('learns'), next: f.get('next'), why: f.get('why'), resolved: f.getAll('resolved') });
          };
          dlg.scrollTop = 0;
          body.querySelector('textarea').focus({ preventScroll: true });
        } catch (err) {
          if (!body.querySelector('form')) body.textContent = '逐段盲读';
          error.textContent = err.message;
          if (button) button.disabled = false;
        }
      }
      advance();
    }

    function mindTools() {
      const btn = (act, label, tip) => `<button type="button" class="btn small" data-mind="${act}" aria-label="${tip}" title="${tip}">${label}</button>`;
      return '<span class="skel-mind-tools">' + btn('in', '＋', '放大') + btn('out', '－', '缩小') + btn('fit', '适应', '适应窗口') + '</span>';
    }

    function menuItems() {
      if (!data?.skeleton || tab === 'story' || tab === 'flow') return [];
      const para = tree.querySelector('.skel-flash[data-para]')?.dataset.para;
      const items = src ? env.linkMenu({ kind: 'skeleton', paper: src.pid, doc: src.doc, para }, '论证骨架') : [];
      const toggle = (label, checked, run) => items.push({ label, checked, run });
      const filter = host.tools.querySelector('.skel-filter');
      if (!filter.offsetWidth) toggle('只看有问题的', onlyIssues, () => host.tools.querySelector('.skel-filter').click());
      if (tab === 'mind') {
        items.push({ label: '全部展开', run: () => mindAction('all') }, { label: '默认折叠', run: () => mindAction('reset') });
      } else toggle('显示标注', showAnn, () => {
        showAnn = !showAnn;
        env.prefs.set('plugin:skeleton:annotations', showAnn);
        app.classList.toggle('ann', showAnn);
      });
      if (tab === 'text') items.push({ label: '套用期刊画像', run: openProfile });
      if (!blindReports[blindLang]) {
        items.push({ info: Object.keys(blindReports).length < blindLangs().length ? '正在载入盲读报告…' : '暂无盲读报告。可用 skeleton blind-compare --reader reader.json 生成后重新载入。' });
      } else {
        toggle('盲读对照 · ' + BLIND_LANG[blindLang], blindOn, () => {
          blindOn = !blindOn;
          env.prefs.set(BLIND_PREF, blindOn);
          if (onlyIssues) mindView = null;
          render();
        });
        const other = otherOf(blindLang);
        if (other !== blindLang && blindReports[other]) {
          items.push({ label: '切换到' + BLIND_LANG[other] + '盲读', run() { blindLang = other; render(); } });
        }
      }
      return items;
    }

    function blindLegend() {
      const overlapHelp = blindLang !== skelLang() ? ` title="${BLIND_LANG[blindLang]}作答与${BLIND_LANG[skelLang()]}骨架的词面重叠通常较低，请按原意核对"` : '';
      return `<span class="skel-blind-legend">${BLIND_LANG[blindLang]}盲读<span class="skel-blind-low"${overlapHelp}>◇ 可能读偏</span>` +
        (tab === 'mind' ? '<span class="skel-blind-match">蓝框 较高重叠</span>' : '') +
        '<span class="skel-blind-loose">□ 读着散</span><span class="skel-blind-break">× 有断裂</span></span>';
    }

    // ---- 疑点小圆点：每处只留一个点（颜色按最严重级别），悬停看问题文字；“只看有问题的”时问题文字直接展开
    const secIssues = (ref) => data.issues.filter((i) => i.section === ref && !i.para);
    const globalIssues = () => data.issues.filter((i) => !i.para && !i.section);
    const paraIssues = (pid) => (data.paras[pid] || { issues: [] }).issues;
    function dotHtml(list) {
      const lv = worst(list);
      return lv ? `<span class="skel-dot ${lv}" aria-label="${list.length} 个问题" title="${esc(issueLines(list).join('\n'))}"></span>` : '';
    }
    const issuesHtml = (list) => (onlyIssues ? list.map((i) => `<p class="skel-issue ${i.level}">${esc(i.message)}</p>`).join('') : '');
    const blindProblem = (p) => p && (blindLow(p) || p.loose || p.breaks.length);

    // 断裂记的是后一句。英文报告只有句数对齐时才带骨架 rel / link。
    function alignedBreak(p, b) {
      return !sentencesStale(p.id) && b.sentence >= 2 && b.sentence <= (p.sentences || []).length && b.prev && b.cur &&
        (blindLang !== skelLang() ? b.rel || b.link : !paraIssues(p.id).some((i) => i.code === 'sentence_count'));
    }

    function introHtml() {
      const sk = data.skeleton;
      const qs = data.views.by_question;
      return `<div class="skel-thesis">${esc(sk.thesis || '（未写 thesis）')}${dotHtml(globalIssues())}</div>` + totalHtml() +
        readerHtml(blindReport()?.thesis) +
        (homesOf(sk.parts).length ? `<div class="skel-sec-outline">${outlineHtml(sk)}</div>` : '') +
        (qs.length ? `<ul class="skel-qs">${qs.map(({ q, text }) => `<li><b>${esc(q)}</b> ${esc(text)}</li>`).join('')}</ul>` : '') +
        issuesHtml(globalIssues());
    }

    // ---- 主场 key 的可读形式：“主场 res-06：claim 前 20 字”，悬停看完整 claim 与所在节；点它跳到主场段
    const keyLabel = (key) => data.views.labels[key] || `${key}（无主场）`;
    function keyTip(key) {
      const h = (claimsByKey.get(key) || { homes: [] }).homes[0];
      return h ? `主场 ${h.para}（${h.path}）\n${h.text}` : `“${key}”没有对应的主场`;
    }
    function citesHtml(cites) {
      if (!cites || !cites.length) return '';
      const home = (k) => { const h = (claimsByKey.get(k) || { homes: [] }).homes[0]; return h ? ` data-para="${esc(h.para)}"` : ''; };
      if (cites.length > 2) {
        return `<span class="skel-cite" title="${esc(cites.map((k) => keyLabel(k)).join('\n'))}">→ 引用 ${cites.length} 个主场</span>`;
      }
      return cites.map((k) => `<span class="skel-cite"${home(k)} title="${esc(keyTip(k))}">→${esc(keyLabel(k))}</span>`).join('');
    }
    const partLabel = (value) => Object.hasOwn(data.views.part_labels, value) ? data.views.part_labels[value] : value;
    const partList = (values, sep) => homesOf(values).map(partLabel).join(sep);
    const partNotes = (x) => [
      [x.parts, '分', ' · '], [x.takes_from, '接自', '、'], [x.supports, '支撑', '、'],
    ].filter(([values]) => homesOf(values).length).map(([values, label, sep]) => `${label}：${partList(values, sep)}`);
    const sentencesStale = (pid) => paraIssues(pid).some((i) => i.code === 'sentences_stale');
    const qTags = (qs) => (qs || []).map((q) => `<span class="skel-q">${esc(q)}</span>`).join('');

    // 选填承接字段：承上（与上一段的关系）、接（接住前文的什么）、支撑（本节 answer 的哪部分）
    function linksHtml(x) {
      const parts = [['from', '承上'], ['link', '接']].filter(([f]) => x[f]).map(([f, k]) => `${k}：${homesOf(x[f]).join('、')}`);
      if (x.takes_from) parts.push(`接自：${partList(x.takes_from, '、')}`);
      if (x.supports) parts.push(`支撑：${partList(x.supports, '、')}`);
      return parts.length ? `<span class="skel-links">${esc(parts.join('；'))}</span>` : '';
    }
    // 选填支撑链与要点：全文 / 节的 parts（答案拆成几部分）、段的 points（本段要点），紧凑小字
    function outlineHtml(x) {
      const parts = [];
      if (x.focus) parts.push(`重点 ${esc(x.focus)}`);
      if (x.stop_when) parts.push(`讲到 ${esc(x.stop_when)}`);
      if (homesOf(x.parts).length) parts.push(`分：${esc(partList(x.parts, ' · '))}`);
      if (homesOf(x.points).length) parts.push(`要点：${homesOf(x.points).map((v, k) => `<b>${k + 1}</b> ${esc(v)}`).join(' · ')}`);
      return parts.length ? `<span class="skel-outline">${parts.join('；')}</span>` : '';
    }

    // ---- 文本视图：全文主张 → 节（按层级缩进）→ 段（作用 + 主张）→ 句。默认节展开、段折叠，可逐个折叠 / 展开；
    // 问题 / 关系 / key 等标注（.skel-ann）只在“显示标注”时出现
    function nodeHtml(node) {
      const sec = node.sec;
      const inner = node.children.map(nodeHtml).join('');
      const paras = (sec.paras || []).filter((p) => !onlyIssues || data.paras[p.id] || blindProblem(blindPara(p.id)));
      if (onlyIssues && !paras.length && !secIssues(sec.ref).length && !inner) return '';
      const title = sec.title || sec.ref;
      const qa = sectionQa(sec);
      const outline = outlineHtml(sec) || sec.supports || sec.takes_from ? `<div class="skel-sec-outline skel-ann">${outlineHtml(sec)}${linksHtml(sec)}</div>` : '';
      return `<details class="skel-sec d${LEVEL_DEPTH[sec.level] || 0}" data-open="s:${esc(sec.ref)}"${onlyIssues || isOpen('text', 's:' + sec.ref, true) ? ' open' : ''}>` +
        `<summary><span class="skel-title">${esc(title)}</span>` +
        `<span class="skel-ann">${qTags(sec.answers)}${sec.summary ? '<span class="skel-sum" title="总结性节（摘要/前置、引言、结论）">总结性</span>' : ''}` +
        `${sec.ref !== title ? `<span class="skel-ref">${esc(sec.ref)}</span>` : ''}</span>${dotHtml(secIssues(sec.ref))}<span class="skel-gauge">${lengthHtml(data.length?.sections.find((r) => r.ref === sec.ref), data.length, title)}` +
        `${(sec.paras || []).length || inner ? lockHtml('s:' + sec.ref, title) : ''}</span>` +
        (sec.answer ? `<span class="skel-answer">${esc(sec.answer)}</span>` : '') + '</summary>' +
        issuesHtml(secIssues(sec.ref)) + qa + outline + paras.map(paraHtml).join('') + inner + '</details>';
    }

    function sectionQa(sec) {
      const reader = blindSection(sec.ref);
      const question = sec.question ? `<div><span class="skel-k">问</span><span>${esc(sec.question)}</span></div>` : '';
      const flow = SECTION_FLOW.map(([field, label]) => {
        const author = sec[field] ? `<div class="skel-flow"><span class="skel-k">${label}</span><span>${esc(sec[field])}</span></div>` : '';
        return author + readerHtml(reader?.['reader_' + field], '读者' + label);
      }).join('');
      return question || flow ? `<div class="skel-qa">${question}${flow}</div>` : '';
    }

    function paraHtml(p) {
      const reading = blindPara(p.id);
      const flags = reading ? blindFlags(reading) : [];
      const badges = flags.map(([kind, label]) => `<span class="skel-blind-tag skel-blind-${kind}">${label}</span>`).join('');
      const checks = badges ? `<span class="skel-blind-tags">${badges}</span>` : '';
      const loose = reading?.loose ? blindDetail('skel-blind-loose', '读着散', `<div>${esc(reading.loose.why)}</div>`) : '';
      const breaks = reading?.breaks || [];
      const inLine = breaks.filter((b) => alignedBreak(p, b));
      const notes = loose + breaks.filter((b) => !inLine.includes(b)).map(breakHtml).join('');
      const tip = [p.role, ...(p.answers || []), ...homesOf(p.home).map((h) => `主场 ${h}`)].filter(Boolean).join(' · ');
      const ann = `<span class="skel-ann skel-tags">${qTags(p.answers)}` +
        homesOf(p.home).map((h) => `<span class="skel-home" title="本段是主张 “${esc(h)}” 的主场">⌂ 主场 ${esc(h)}</span>`).join('') +
        `${citesHtml(p.cites)}</span><span class="skel-ann">${linksHtml(p)}${outlineHtml(p)}</span>`;
      const headHtml = `<span class="skel-rb rc-${esc(p.role || 'none')}">${esc(p.role || '?')}</span>` +
        `<span class="skel-pbody"><span class="skel-claim" title="${esc(tip)}">${p.planned ? '<span class="skel-planned-tag" title="骨架里先写、尚无正文的段">待写</span>' : ''}` +
        `${esc(p.claim || (NO_CLAIM.includes(p.role) ? '—' : '（缺 claim）'))}</span>${readerHtml(reading?.reader)}${checks}${ann}${issuesHtml(paraIssues(p.id))}</span>${dotHtml(paraIssues(p.id))}` +
        (p.planned || (paraIssues(p.id).some((i) => i.code === 'unknown_para') && !lockOf('p:' + p.id)) ? '' : `<span class="skel-gauge">${lengthHtml(data.length?.paras[p.id], data.length, p.id)}${lockHtml('p:' + p.id, p.id)}</span>`);
      const cls = p.planned ? 'skel-para skel-planned' : 'skel-para';
      const sents = p.sentences || [];
      if (!sents.length) return `<div class="${cls}" data-para="${esc(p.id)}">${headHtml}</div>${notes}`;
      const open = (onlyIssues && (notes || inLine.length)) || isOpen('text', 'p:' + p.id, false);
      const stale = sentencesStale(p.id);
      return `<details class="${cls}" data-open="p:${esc(p.id)}"${open ? ' open' : ''}>` +
        `<summary data-para="${esc(p.id)}">${headHtml}</summary>${notes}<ol class="skel-sents">` +
        sents.map((s, k) => {
          const gap = inLine.filter((b) => b.sentence === k + 1).map(breakHtml).join('');
          return (gap ? `<li class="skel-blind-gap">${gap}</li>` : '') + sentHtml(p.id, s, k + 1, stale);
        }).join('') + '</ol></details>';
    }

    function sentHtml(pid, s, n, stale) {
      return `<li${stale ? ' class="skel-sent-stale"' : ''} data-para="${esc(pid)}" data-sent="${n}" title="${esc([s.role, s.rel].filter(Boolean).join(' · '))}">` +
          `<span class="skel-srole rc-${esc(s.role || 'none')}">${esc(s.role || '?')}</span>` +
          (s.rel ? `<span class="skel-rel skel-ann">${esc(s.rel)}</span>` : '') +
          `<span class="skel-gist">${esc(s.gist || s.hint || '—')}</span>${dotHtml(sentIssues(pid, n))}` +
          (stale ? '<span class="skel-stale-tag">过期</span>' : '') +
          (s.point != null ? `<span class="skel-outline skel-ann" title="本句服务的要点">→要点 ${esc(s.point)}</span>` : '') +
          ((s.answers || []).length || (s.cites || []).length
            ? `<span class="skel-tags skel-stags skel-ann">${qTags(s.answers)}${citesHtml(s.cites)}</span>` : '') +
          (s.link ? `<span class="skel-links skel-stags skel-ann">接：${esc(s.link)}</span>` : '') + '</li>';
    }
    const sentIssues = (pid, n) => paraIssues(pid).filter((i) => i.sentence === n);


    // ---- 导图视图：中心全文主张 → 节 → 段主张 → 句，横向树（左根右叶）。手写 SVG，布局为“叶子等距、父居中”的整齐树。
    // 节点 = { key, kind, text, tip, badge, dflt, own（本节点的问题）, kids }；dflt = 默认是否展开
    function mindNodes() {
      const sk = data.skeleton;
      const para = (p) => {
        const reading = blindPara(p.id);
        const breaks = reading?.breaks || [];
        const aligned = breaks.filter((b) => alignedBreak(p, b));
        const stale = sentencesStale(p.id);
        const kids = (p.sentences || []).map((s, k) => ({
          key: `t:${p.id}:${k + 1}`, kind: 'sent', para: p.id, text: s.gist || s.hint || '—', badge: s.role || '?',
          tip: [s.role, s.rel, stale && '过期'].filter(Boolean).join(' · '), stale, own: sentIssues(p.id, k + 1), kids: [],
          breaks: aligned.filter((b) => b.sentence === k + 1),
          blindIssue: aligned.some((b) => b.sentence === k + 1 || b.sentence === k + 2),
        }));
        const text = p.claim || (NO_CLAIM.includes(p.role) ? '—' : '（缺 claim）');
        const flags = reading ? blindFlags(reading) : [];
        const overlap = reading?.reader ? (blindLow(reading) ? 'low' : 'match') : '';
        const tip = reading ? [`骨架：${text}`, reading.reader && `读者：${reading.reader}`,
          overlap && `重叠 ${reading.overlap}`, reading.loose && `读着散：${reading.loose.why}`, ...breaks.flatMap(breakLines)] : [`${p.role || '?'}：${text}`];
        return { key: `p:${p.id}`, kind: 'para', para: p.id, badge: p.role || '?', text,
          tip: [...tip, ...partNotes(p)].filter(Boolean).join('\n'),
          own: paraIssues(p.id).filter((i) => !i.sentence || i.sentence > kids.length),
          kids, dflt: false, overlap, flags, blindIssue: flags.length };
      };
      const sec = (n) => ({ key: `s:${n.sec.ref}`, kind: 'sec', text: n.sec.title || n.sec.ref, tip: sectionMindTip(n.sec), own: secIssues(n.sec.ref),
        dflt: n.sec.level === 'section', kids: [...(n.sec.paras || []).map(para), ...n.children.map(sec)] });
      const reader = blindReport()?.thesis;
      return { key: 'root', kind: 'root', text: sk.thesis || '（未写 thesis）', tip: [...partNotes(sk), reader && `读者：${reader}`].filter(Boolean).join('\n'), own: globalIssues(), dflt: true,
        kids: sectionTree(sk.sections).map(sec) };
    }
    function sectionMindTip(sec) {
      const reader = blindSection(sec.ref);
      const lines = partNotes(sec);
      if (!reader) return [sec.answer, ...lines].filter(Boolean).join('\n');
      if (!sec.takes && !sec.gives) {
        if (sec.question) lines.push(`骨架问：${sec.question}`);
        if (sec.answer) lines.push(`骨架答：${sec.answer}`);
      }
      for (const [field, label] of SECTION_FLOW) {
        if (sec[field]) lines.push(`骨架${label}：${sec[field]}`);
        if (reader['reader_' + field]) lines.push(`读者${label}：${reader['reader_' + field]}`);
      }
      return lines.join('\n');
    }
    const subIssues = (n) => [...n.own, ...n.kids.flatMap(subIssues)];
    // “只看有问题的”：只留自身或后代有问题的节点
    function pruneMind(n) {
      const kids = n.kids.map(pruneMind).filter(Boolean);
      return n.own.length || n.blindIssue || kids.length ? { ...n, kids } : null;
    }

    function mindShell() {
      return '<div class="skel-mind"><svg class="skel-mind-svg"><g class="skel-mind-g"></g></svg></div>';
    }

    function drawMind() {
      const svg = tree.querySelector('.skel-mind-svg');
      if (!svg) return;
      const root = onlyIssues ? pruneMind(mindNodes()) : mindNodes();
      if (!root) {
        svg.querySelector('.skel-mind-g').innerHTML = '';
        mindBox = { w: 1, h: 1 };
        mindFit();
        return;
      }
      // 布局：先定每个节点的宽与行，再按列累加 x
      const cols = [];
      const all = [];
      let row = 0;
      (function place(n, depth, parent) {
        n.depth = depth;
        n.parent = parent;
        n.open = onlyIssues || isOpen('mind', n.key, n.dflt);
        n.label = clip(n.text, MIND_MAXW[n.kind]);
        n.bw = n.badge ? badgeW(n.badge) : 0;
        const flags = n.flags?.length || 0;
        n.w = textW(n.label) + n.bw + 20 + flags * 14 + (flags && n.kids.length ? MIND_TOGGLE_R : 0);
        cols[depth] = Math.max(cols[depth] || 0, n.w);
        n.shown = n.open ? n.kids : [];
        if (n.shown.length) {
          n.shown.forEach((k) => place(k, depth + 1, n));
          n.y = (n.shown[0].y + n.shown[n.shown.length - 1].y) / 2;
        } else n.y = row++ * MIND_ROW;
        all.push(n);
      }(root, 0, null));
      const xs = cols.map((_, d) => cols.slice(0, d).reduce((a, w) => a + w + MIND_GAP, 0));
      all.forEach((n) => { n.x = xs[n.depth]; });
      mindBox = { w: xs[xs.length - 1] + cols[cols.length - 1] + 12, h: Math.max(row, 1) * MIND_ROW };

      const link = (n) => {
        const [x1, y1] = [n.parent.x + n.parent.w + MIND_TOGGLE_R, n.parent.y + MIND_NODE_H / 2];
        const [x2, y2] = [n.x, n.y + MIND_NODE_H / 2];
        const mx = (x1 + x2) / 2;
        return `<path class="skel-ml" d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}"/>`;
      };
      // 断裂用红线直接连接相邻两句。原有树枝仍指向段节点。
      const breakLink = (n) => {
        if (!n.breaks?.length) return '';
        const prev = n.parent.shown[n.parent.shown.indexOf(n) - 1];
        const y1 = prev.y + MIND_NODE_H / 2;
        const y2 = n.y + MIND_NODE_H / 2;
        return `<path class="skel-mbreak" d="M${n.x - 1},${y1} h-10 V${y2} h10"><title>${esc(n.breaks.flatMap(breakLines).join('\n'))}</title></path>`;
      };
      const nodeSvg = (n) => {
        const issues = n.open ? n.own : subIssues(n);   // 折叠的节点把后代的问题汇总到自己身上
        const lv = worst(issues);
        const lead = n.kind === 'para' ? n.tip || `${n.badge}：${n.text}` : [n.text, n.tip].filter(Boolean).join('\n');
        const tip = [lead, ...issueLines(issues)].join('\n');
        const text = (n.badge ? `<text class="skel-mb rc-${esc(n.badge)}" x="9" y="${MIND_NODE_H / 2}">${esc(n.badge)}</text>` : '') +
          `<text class="skel-mtext" x="${n.badge ? n.bw + 4 : 10}" y="${MIND_NODE_H / 2}">${esc(n.label)}</text>`;
        const toggle = n.kids.length
          ? `<g class="skel-mt" transform="translate(${n.w},${MIND_NODE_H / 2})"><circle r="${MIND_TOGGLE_R}"/><text>${n.open ? '−' : n.kids.length}</text></g>` : '';
        const dot = lv ? `<circle class="skel-mdot ${lv}" cx="0" cy="0" r="4.5"/>` : '';
        const symbols = { low: '◇', loose: '□', break: '×' };
        const badgeRight = n.w - 9 - (n.kids.length ? MIND_TOGGLE_R : 0);
        const flags = (n.flags || []).map(([kind, label], i) =>
          `<text class="skel-mblind skel-blind-${kind}" x="${badgeRight - (n.flags.length - 1 - i) * 14}" y="${MIND_NODE_H / 2}" aria-label="${label}">${symbols[kind]}</text>`).join('');
        const overlap = n.overlap ? ` blind-${n.overlap}` : '';
        return `<g class="skel-mn k-${n.kind}${lv ? ` has-${lv}` : ''}${overlap}${n.stale ? ' skel-sent-stale' : ''}" data-key="${esc(n.key)}"${n.para ? ` data-para="${esc(n.para)}"` : ''}` +
          ` data-dflt="${n.dflt ? 1 : 0}" transform="translate(${n.x},${n.y})"><title>${esc(tip)}</title>` +
          `<rect width="${n.w}" height="${MIND_NODE_H}" rx="6"/>${text}${flags}${toggle}${dot}</g>`;
      };
      svg.querySelector('.skel-mind-g').innerHTML = all.filter((n) => n.parent).map(link).join('') + all.map(breakLink).join('') + all.map(nodeSvg).join('');
      if (!mindView) mindFit(); else mindApply();
    }
    function mindApply() {
      const g = tree.querySelector('.skel-mind-g');
      if (g) g.setAttribute('transform', `translate(${mindView.x},${mindView.y}) scale(${mindView.k})`);
    }
    function mindFit() {
      const svg = tree.querySelector('.skel-mind-svg');
      const [w, h] = [svg.clientWidth, svg.clientHeight];
      const k = Math.min(Math.max(Math.min((w - 40) / mindBox.w, (h - 40) / mindBox.h), 0.1), 1.3);
      mindView = { k, x: (w - mindBox.w * k) / 2, y: (h - mindBox.h * k) / 2 };
      mindApply();
    }
    function mindZoom(factor, cx, cy) {
      const svg = tree.querySelector('.skel-mind-svg');
      const [px, py] = [cx == null ? svg.clientWidth / 2 : cx, cy == null ? svg.clientHeight / 2 : cy];
      const k = Math.min(Math.max(mindView.k * factor, 0.1), 3);
      mindView = { k, x: px - (px - mindView.x) * (k / mindView.k), y: py - (py - mindView.y) * (k / mindView.k) };
      mindApply();
    }
    // 展开全部：把所有有子节点、默认却折叠的节点记为“相反”，默认已展开的则不记
    function mindExpandAll() {
      (function walk(n) { if (n.kids.length && !n.dflt) folds.mind.add(n.key); n.kids.forEach(walk); }(mindNodes()));
      (function walk(n) { if (n.kids.length && n.dflt) folds.mind.delete(n.key); n.kids.forEach(walk); }(mindNodes()));
      env.prefs.set(foldKey('mind'), [...folds.mind]);
    }
    function mindAction(act) {
      if (act === 'in') mindZoom(1.25);
      else if (act === 'out') mindZoom(0.8);
      else if (act === 'fit') mindFit();
      else {
        if (act === 'all') mindExpandAll(); else { folds.mind.clear(); env.prefs.set(foldKey('mind'), []); }
        drawMind();
      }
    }
    // 拖动平移：按下后在 window 上跟踪，移动超过 4 px 记为拖动（随后的 click 不再触发节点操作）
    let dragged = false;
    tree.addEventListener('pointerdown', (ev) => {
      if (!ev.target.closest('.skel-mind-svg') || ev.button !== 0) return;
      dragged = false;
      const [sx, sy, v0] = [ev.clientX, ev.clientY, { ...mindView }];
      const move = (e) => {
        if (Math.hypot(e.clientX - sx, e.clientY - sy) > 4) dragged = true;
        if (dragged) { mindView = { ...v0, x: v0.x + e.clientX - sx, y: v0.y + e.clientY - sy }; mindApply(); }
      };
      const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    });
    tree.addEventListener('wheel', (ev) => {
      if (!ev.target.closest('.skel-mind-svg')) return;
      ev.preventDefault();
      const at = tree.querySelector('.skel-mind-svg').getBoundingClientRect();
      mindZoom(Math.exp(-ev.deltaY * 0.0015), ev.clientX - at.left, ev.clientY - at.top);
    }, { passive: false });


    function setTab(t) {
      tab = t;
      env.prefs.set('plugin:skeleton:view', tab);
      host.body.scrollTop = 0;
      render();
    }
    function flashIn(el) {
      el.scrollIntoView({ block: 'center' });
      el.classList.remove('skel-flash');
      void el.offsetWidth;
      el.classList.add('skel-flash');
    }
    // 从正文段首的骨架主张点过来：切到文本视图，展开该段所在节及其祖先节，滚到该段并闪烁
    function reveal(target) {
      if (!data || !data.skeleton) { pending = target; return; }
      const hit = paraIndex(data.skeleton).get(String(target.para));
      if (!hit) { env.toast(`骨架里没有段落 ${target.para}`); return; }
      const secs = data.skeleton.sections;
      const open = (ref) => { if (!isOpen('text', 's:' + ref, true)) toggleFold('text', 's:' + ref); };
      let d = LEVEL_DEPTH[hit.section.level] || 0;
      open(hit.section.ref);
      for (let j = secs.indexOf(hit.section) - 1; j >= 0 && d > 0; j -= 1) {
        const dj = LEVEL_DEPTH[secs[j].level] || 0;
        if (dj < d) { open(secs[j].ref); d = dj; }
      }
      if (onlyIssues) { onlyIssues = false; env.prefs.set('plugin:skeleton:onlyIssues', false); }
      setTab('text');
      const sel = CSS.escape(target.para);
      const el = tree.querySelector(`div.skel-para[data-para="${sel}"], .skel-para > summary[data-para="${sel}"]`);
      if (el) flashIn(el);
    }

    // 点段 / 句：跳到焦点阅读窗口里的该段并闪烁（没有阅读窗口时打开正文）
    function jump(pid) {
      if (!src.win || !env.isVisible(src.win.id)) { env.showDoc(src.pid, src.doc, 'p-' + pid); return; }
      let el = src.win.rowElOf(pid);
      if (!el) { env.toast(`阅读窗口当前视图里没有段落 ${pid}`); return; }
      if (el.hidden || !el.offsetParent) el = src.win.reveal(el) || el;
      src.win.scrollTo(el);
      src.win.flash(el);
    }
    // 导图节点：点右缘的小圆或节 / 根节点展开收起；点段与句跳到正文
    function clickMindNode(node, ev) {
      if (ev.target.closest('.skel-mt') || !node.dataset.para) {
        toggleFold('mind', node.dataset.key);
        drawMind();
      } else jump(node.dataset.para);
    }
    host.tools.addEventListener('click', (ev) => {
      const b = ev.target.closest('.skel-tabs button');
      if (b) setTab(b.dataset.tab);
      if (ev.target.dataset.mind) mindAction(ev.target.dataset.mind);
      if (ev.target.matches('.skel-filter')) {
        onlyIssues = !onlyIssues;
        env.prefs.set('plugin:skeleton:onlyIssues', onlyIssues);
        mindView = null;
        render();
        if (!host.menu) host.tools.querySelector('.skel-filter').focus({ preventScroll: true });
      }
    });
    host.body.addEventListener('click', (ev) => {
      const lock = ev.target.closest('[data-lock]');
      if (lock) { ev.preventDefault(); clickLock(lock); return; }
      const node = ev.target.closest('.skel-mn');
      if (node) { if (!dragged) clickMindNode(node, ev); return; }
      const t = ev.target.closest('[data-para]');
      if (!t) return;
      if (t.tagName === 'SUMMARY') {  // 句子级段落的摘要行：点 claim 跳转（不折叠），点别处只折叠 / 展开
        if (!ev.target.closest('.skel-claim')) return;
        ev.preventDefault();
      }
      jump(t.dataset.para);
    });
    host.body.addEventListener('toggle', (ev) => {  // 记住文本视图里与默认相反的节与段（toggle 不冒泡，用捕获）
      const key = ev.target.dataset && ev.target.dataset.open;
      if (!key || onlyIssues) return;
      if (ev.target.open !== (key[0] === 's')) { if (!folds.text.has(key)) toggleFold('text', key); } else if (folds.text.has(key)) toggleFold('text', key);
    }, true);

    const offs = [
      env.on('focus', () => follow()),
      env.on('skeleton-load', (id) => { if (id === env.focusedDoc()?.id) follow(); }),
      env.on('doc', (e) => { if (e.kind !== 'scroll' && e.kind !== 'filter' && e.id === (env.focusedDoc() || {}).id) follow(); }),
      env.on('reload', (e) => { if (src && e.pid === src.pid) follow(true); }),
    ];
    follow();
    return {
      dirty, menuItems, serialize: () => ({}),
      open: (target) => {
        if (dirty()) { env.toast('请先保存或取消骨架草稿', true); return false; }
        if (target?.para) reveal(target);
      },
      resized: () => { if (tree.querySelector('.skel-mind-svg')) mindFit(); },
      destroy: () => { loadId += 1; src = null; offs.forEach((off) => off()); },
    };
  }
})();
