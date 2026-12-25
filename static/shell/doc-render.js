// 文档行 → HTML（应用“阅读”用）。数据按窗口传入（view = { data, view, ... }）；段头徽标、操作按钮与说明行来自窗口的各部分
// （文档扩展与批注，钩子 rowBadges / rowActions / headingActions / rowPrefix / foldMarks）。每段末尾留批注区 .notes。
'use strict';
(function () {
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LEGACY_LANGS = ['zh', 'en'];
  // 语言相关的一切（名称、lang 属性、书写系统、行里各语言的单元格）都来自 /document 的 langs 与 profiles，不再认 zh / en。
  const docLangs = (data) => (data && data.langs && data.langs.length ? data.langs : LEGACY_LANGS);
  const profOf = (data, l) => (data && data.profiles && data.profiles[l]) || {};
  const FALLBACK_LABEL = { zh: '中文', en: '英文', es: '西班牙文' };
  const labelOf = (data, l) => profOf(data, l).label || FALLBACK_LABEL[l] || profOf(data, l).native || l;
  const htmlLang = (data, l) => profOf(data, l).html_lang || (l === 'zh' ? 'zh-CN' : l);
  const cellOf = (row, l) => (row.cells && row.cells[l]) || null;
  // 只含中文、英文的稿件走原有渲染（两栏都画出来，由 CSS 切换，界面与以前完全一致）；其余稿件只画当前视图的语言（视图变了重画）。
  const isLegacy = (data) => docLangs(data).every((l) => l === 'zh' || l === 'en');
  const scopeOf = (view) => (isLegacy(view.data) ? LEGACY_LANGS : (view.vs && view.vs.langs) || docLangs(view.data).slice(0, 2));
  const langCls = (view, l) => (l === 'zh' || l === 'en' ? '' : ' s-' + (profOf(view.data, l).script || 'latin'));
  // 单语视图下，这一段缺当前语言：用别的语言的原文顶上（折叠条展开时看），记下是哪一种。
  const altLang = (row, view) => {
    const sc = scopeOf(view);
    if (isLegacy(view.data) || sc.length !== 1 || cellOf(row, sc[0])) return null;
    return docLangs(view.data).find((l) => cellOf(row, l)) || null;
  };
  const BRIEF_STATE = { waiting: '等用户决定', running: '运行中', blocked: '受阻', paused: '已暂停', done: '已完成' };
  const HEADING_TAG = { part: 'h2', chapter: 'h2', section: 'h2', subsection: 'h3', subsubsection: 'h4' };
  const pidOf = (row) => row.id || row.key;
  const rowDomId = (row, i) => (row.id ? 'p-' + row.id : 'r-' + i);
  const anchorId = (lang, key) => `L-${lang}-${key}`;
  // 节号：单独的罗马 / 阿拉伯数字后加句点（否则无衬线体的“I”像一条竖线）；III-A 这类保持原样。
  const fmtNum = (n) => (/^([IVXLC]+|\d+)$/.test(String(n)) ? `${n}.` : String(n));
  const isChanged = (row) => !!row.deleted || Object.values(row.changed || {}).some(Boolean);

  // 各部分给的段头徽标、按钮与说明行。
  const collect = (parts, hook, row, view) => parts.map((x) => (x[hook] ? x[hook](row, view) || '' : '')).join('');

  function headingCell(row, lang, view, extra) {
    const tag = HEADING_TAG[row.level] || 'h4';
    const c = cellOf(row, lang);
    const x = langCls(view, lang) + (extra || '');
    if (!c) return `<${tag} class="${lang}${x} missing" data-lang="${lang}">（${esc(labelOf(view.data, lang))}稿无此标题）</${tag}>`;
    const id = c.anchor ? ` id="${esc(anchorId(lang, c.anchor))}"` : '';
    const num = c.number ? `<span class="hnum">${esc(fmtNum(c.number))}</span>` : '';
    return `<${tag} class="${lang}${x}" lang="${esc(htmlLang(view.data, lang))}" data-lang="${lang}"${id}>${num}${c.html}</${tag}>`;
  }

  function headingHtml(row, i, view, parts) {
    const scope = scopeOf(view);
    const alt = altLang(row, view);
    const pidLink = row.id ? `<a class="pid" href="#${esc(rowDomId(row, i))}" data-copy="${esc(row.id)}" title="点击复制段号">${esc(row.id)}</a>` : '';
    const missing = scope.some((l) => !cellOf(row, l)) ? ' missing-side' : '';
    return `<section class="row heading lvl-${row.level}${missing}${isChanged(row) ? ' is-changed' : ''}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `<div class="row-head">${pidLink}<span class="badges">${collect(parts, 'rowBadges', row, view)}</span>` +
      `<span class="row-actions">${collect(parts, 'headingActions', row, view)}</span></div>` +
      `<div class="heading-cells">${scope.map((l) => headingCell(row, l, view)).join('')}${alt ? headingCell(row, alt, view, ' alt') : ''}</div><div class="notes"></div></section>`;
  }

  function cellHtml(row, lang, view, extra) {
    const c = cellOf(row, lang);
    const L = htmlLang(view.data, lang);
    const LANG_NAME = { [lang]: labelOf(view.data, lang) };
    const X = langCls(view, lang) + (extra || '');
    const baseRef = view.data.header.base.ref;
    if (row.deleted) {
      const d = row.diff && row.diff[lang];
      return `<div class="cell ${lang}${X}" data-lang="${lang}" lang="${L}">` +
        (d ? `<div class="diff"><div class="diff-legend">已删除（基准 ${esc(baseRef)} 中的原文）</div>${d}</div>` : `<div class="cell missing">（${LANG_NAME[lang]}基准中也没有）</div>`) + '</div>';
    }
    if (!c && row.changed && row.changed[lang] === 'deleted' && row.diff && row.diff[lang]) {
      return `<div class="cell ${lang}${X} cut" data-lang="${lang}" lang="${L}"><div class="diff">` +
        `<div class="diff-legend">${LANG_NAME[lang]}本轮已删除（基准 ${esc(baseRef)} 中的原文）</div>${row.diff[lang]}</div></div>`;
    }
    if (!c) return `<div class="cell ${lang}${X} missing" data-lang="${lang}">${LANG_NAME[lang]}稿中没有这个编号</div>`;
    const fieldLbl = row.kind === 'field' && lang === 'zh' && row.field_label
      ? `<span class="bf-label">${esc(row.field_label)}</span>` : '';
    return `<div class="cell ${lang}${X}" data-lang="${lang}" lang="${L}">${fieldLbl}<div class="content">${c.html}</div></div>`;
  }

  function mediaHtml(row) {
    if (!row.media_shared || !row.media || !row.media.length) return '';
    return `<div class="media">${row.media.map((m) => (m.pdf
      ? `<span class="fig-img fig-pdf" data-src="${esc(m.url)}" role="img" aria-label="${esc(m.name)}"></span>`
      : `<img src="${esc(m.url)}" alt="${esc(m.name)}" loading="lazy" data-zoom="1">`)).join('')}</div>`;
  }

  function blockHtml(row, i, view, parts) {
    if (row.kind === 'decision') {
      const did = (row.decision && row.decision.id) || '';
      return `<section class="row block kind-decision" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
        `<div class="dec-card" data-decision-id="${esc(did)}"></div><div class="notes"></div></section>`;
    }
    const cls = ['row', 'block', 'kind-' + row.kind];
    if (row.wide) cls.push('wide');
    if (row.deleted) cls.push('deleted');
    if (row.media_shared && row.media && row.media.length) cls.push('media-shared');
    if (isChanged(row)) cls.push('is-changed');
    const where = docLangs(view.data).filter((l) => cellOf(row, l)).map((l) => `${labelOf(view.data, l)} ${cellOf(row, l).file}:${cellOf(row, l).line}`).join('\n');
    const label = row.unmarked ? '未编号' : pidOf(row);
    // 段号点击即复制纯编号（data-copy）；未编号段没有可复制的编号，不给 href，显示为不可点的普通文字。
    const copy = row.unmarked ? '' : ` href="#${esc(rowDomId(row, i))}" data-copy="${esc(pidOf(row))}"`;
    const tip = row.unmarked ? where : (where ? where + '\n' : '') + '点击复制段号';
    const head = `<div class="row-head"><a class="pid"${copy} title="${esc(tip)}">${esc(label)}</a>` +
      `<span class="badges">${collect(parts, 'rowBadges', row, view)}</span>` +
      (row.deleted ? '' : `<span class="row-actions">${collect(parts, 'rowActions', row, view)}</span>`) + '</div>';
    return `<section class="${cls.join(' ')}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `${head}${collect(parts, 'rowPrefix', row, view)}${mediaHtml(row)}<div class="cells">${scopeOf(view).map((l) => cellHtml(row, l, view)).join('')}${altLang(row, view) ? cellHtml(row, altLang(row, view), view, ' alt') : ''}</div>` +
      '<div class="notes"></div></section>';
  }

  function foldBarHtml(rows, info, view, parts) {
    const list = rows.slice(info.first, info.last + 1);
    const ids = list.map((r) => String(pidOf(r)).replace(/^h:[a-z]*:/, ''));
    const n = list.length;
    const range = n > 1 ? `（${ids[0]}…${ids[n - 1]}）` : `（${ids[0]}）`;
    const marks = parts.map((x) => (x.foldMarks ? x.foldMarks(list, view) || '' : '')).join('');
    return `<div class="fold-bar" data-run="${info.run}" data-miss="${info.side}"><button type="button" class="fold-toggle" aria-expanded="false">` +
      `<span class="fold-caret">▸</span><span class="fold-label">${esc(labelOf(view.data, info.side))}缺 ${n} 段${esc(range)}，点击展开</span></button>` +
      `<span class="fold-marks">${marks}</span></div>`;
  }

  // 单侧段落：连续只有中文或只有英文的段落合并成一个折叠条；缺失一侧是本轮删掉的（基准中有）不折叠。
  function oneSidedRuns(rows, scope, langs) {
    const cut = (row, l) => !!(row.changed && row.changed[l] === 'deleted');
    const has = (row, l) => !!cellOf(row, l);
    // 并排：恰有一侧缺；单语：缺当前语言而别的语言有（缺的那侧是本轮删掉的不折叠）。
    const sideOf = (row) => {
      if (row.deleted || row.part === 'supp') return null;
      if (scope.length === 1) {
        const l = scope[0];
        return !has(row, l) && !cut(row, l) && (langs || scope).some((o) => has(row, o)) ? l : null;
      }
      const [a, b] = scope;
      if (!has(row, a) && has(row, b) && !cut(row, a)) return a;
      if (has(row, a) && !has(row, b) && !cut(row, b)) return b;
      return null;
    };
    const runs = new Map();
    let runNo = 0;
    for (let i = 0; i < rows.length;) {
      const side = sideOf(rows[i]);
      if (!side) { i += 1; continue; }
      let j = i;
      while (j + 1 < rows.length && sideOf(rows[j + 1]) === side) j += 1;
      runNo += 1;
      for (let k = i; k <= j; k += 1) runs.set(k, { run: runNo, start: k === i, side, first: i, last: j });
      i = j + 1;
    }
    return runs;
  }

  function briefHeadHtml(brief) {
    if (!brief) return '';
    const state = brief.state || 'running';
    const fmt = window.Tiling?.env?.fmtTime ? window.Tiling.env.fmtTime(brief.updated) : (brief.updated || '');
    const ver = brief.version ? ` · v${brief.version}` : '';
    const area = brief.area ? `<span class="br-area">${esc(brief.area)}</span>` : '';
    return `<header class="brief-head"><div class="bh-meta">` +
      `<span class="br-st st-${esc(state)}"><span class="br-dot st-${esc(state)}"></span>${esc(BRIEF_STATE[state] || state)}</span>` +
      `<span class="br-sess">${esc(brief.session || '')}</span>${area}<span class="grow"></span>` +
      `<span class="br-time" title="${esc(brief.updated || '')}">${esc(fmt)}${esc(ver)}</span></div>` +
      `<h1 class="bh-title">${esc(brief.title || brief.id)}</h1>` +
      '</header>';
  }

  // 整篇文档 → HTML。
  function documentHtml(view, parts) {
    const rows = view.data.rows;
    const brief = view.data.header && view.data.header.brief;
    const runs = brief ? new Map() : oneSidedRuns(rows, scopeOf(view), docLangs(view.data));
    const body = rows.map((row, i) => {
      const info = runs.get(i);
      let html = row.type === 'heading' ? headingHtml(row, i, view, parts) : blockHtml(row, i, view, parts);
      if (!info) return html;
      html = html.replace('<section class="row ', `<section data-run="${info.run}" class="row one-sided miss-${info.side} `);
      return info.start ? foldBarHtml(rows, info, view, parts) + html : html;
    }).join('');
    if (!brief) return body;
    return briefHeadHtml(brief) + (body || '<p class="brief-empty muted">（暂无详细正文）</p>');
  }

  // 一行里一种语言的单元格（按块编辑的原位预览用同一套外壳）。
  const langCellHtml = (row, lang, view) => (row.type === 'heading' ? headingCell : cellHtml)(row, lang, view);

  window.DocRender = Object.freeze({ documentHtml, langCellHtml, esc, isChanged, pidOf, anchorId, rowDomId, docLangs, profOf, labelOf, htmlLang, isLegacy, scopeOf });
})();
