// 文档行 → HTML（应用“阅读”用）。数据按窗口传入（view = { data, view, ... }）；段头徽标、操作按钮与说明行来自窗口的各部分
// （文档扩展与批注，钩子 rowBadges / rowActions / headingActions / rowPrefix / foldMarks）。每段末尾留批注区 .notes。
'use strict';
(function () {
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LANG_NAME = { zh: '中文', en: '英文' };
  const BRIEF_STATE = { waiting: '等用户决定', running: '运行中', blocked: '受阻', paused: '已暂停', done: '已完成' };
  const HEADING_TAG = { part: 'h2', chapter: 'h2', section: 'h2', subsection: 'h3', subsubsection: 'h4' };
  const pidOf = (row) => row.id || row.key;
  const rowDomId = (row, i) => (row.id ? 'p-' + row.id : 'r-' + i);
  const anchorId = (lang, key) => `L-${lang}-${key}`;
  // 节号：单独的罗马 / 阿拉伯数字后加句点（否则无衬线体的“I”像一条竖线）；III-A 这类保持原样。
  const fmtNum = (n) => (/^([IVXLC]+|\d+)$/.test(String(n)) ? `${n}.` : String(n));
  const isChanged = (row) => !!row.deleted || ['zh', 'en'].some((l) => row.changed && row.changed[l]);

  // 各部分给的段头徽标、按钮与说明行。
  const collect = (parts, hook, row, view) => parts.map((x) => (x[hook] ? x[hook](row, view) || '' : '')).join('');

  function headingHtml(row, i, view, parts) {
    const tag = HEADING_TAG[row.level] || 'h4';
    const cell = (lang) => {
      const c = row[lang];
      if (!c) return `<${tag} class="${lang} missing" data-lang="${lang}">（${LANG_NAME[lang]}稿无此标题）</${tag}>`;
      const id = c.anchor ? ` id="${esc(anchorId(lang, c.anchor))}"` : '';
      const num = c.number ? `<span class="hnum">${esc(fmtNum(c.number))}</span>` : '';
      return `<${tag} class="${lang}" lang="${lang === 'zh' ? 'zh-CN' : 'en'}" data-lang="${lang}"${id}>${num}${c.html}</${tag}>`;
    };
    const pidLink = row.id ? `<a class="pid" href="#${esc(rowDomId(row, i))}">${esc(row.id)}</a>` : '';
    const missing = !row.zh || !row.en ? ' missing-side' : '';
    return `<section class="row heading lvl-${row.level}${missing}${isChanged(row) ? ' is-changed' : ''}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `<div class="row-head">${pidLink}<span class="badges">${collect(parts, 'rowBadges', row, view)}</span>` +
      `<span class="row-actions">${collect(parts, 'headingActions', row, view)}</span></div>` +
      `<div class="heading-cells">${cell('zh')}${cell('en')}</div><div class="notes"></div></section>`;
  }

  function cellHtml(row, lang, view) {
    const c = row[lang];
    const L = lang === 'zh' ? 'zh-CN' : 'en';
    const baseRef = view.data.header.base.ref;
    if (row.deleted) {
      const d = row.diff && row.diff[lang];
      return `<div class="cell ${lang}" data-lang="${lang}" lang="${L}">` +
        (d ? `<div class="diff"><div class="diff-legend">已删除（基准 ${esc(baseRef)} 中的原文）</div>${d}</div>` : `<div class="cell missing">（${LANG_NAME[lang]}基准中也没有）</div>`) + '</div>';
    }
    if (!c && row.changed && row.changed[lang] === 'deleted' && row.diff && row.diff[lang]) {
      return `<div class="cell ${lang} cut" data-lang="${lang}" lang="${L}"><div class="diff">` +
        `<div class="diff-legend">${LANG_NAME[lang]}本轮已删除（基准 ${esc(baseRef)} 中的原文）</div>${row.diff[lang]}</div></div>`;
    }
    if (!c) return `<div class="cell ${lang} missing" data-lang="${lang}">${LANG_NAME[lang]}稿中没有这个编号</div>`;
    return `<div class="cell ${lang}" data-lang="${lang}" lang="${L}"><div class="content">${c.html}</div></div>`;
  }

  function mediaHtml(row) {
    if (!row.media_shared || !row.media || !row.media.length) return '';
    return `<div class="media">${row.media.map((m) => (m.pdf
      ? `<span class="fig-img fig-pdf" data-src="${esc(m.url)}" role="img" aria-label="${esc(m.name)}"></span>`
      : `<img src="${esc(m.url)}" alt="${esc(m.name)}" loading="lazy" data-zoom="1">`)).join('')}</div>`;
  }

  function blockHtml(row, i, view, parts) {
    const cls = ['row', 'block', 'kind-' + row.kind];
    if (row.wide) cls.push('wide');
    if (row.deleted) cls.push('deleted');
    if (row.media_shared && row.media && row.media.length) cls.push('media-shared');
    if (isChanged(row)) cls.push('is-changed');
    const where = ['zh', 'en'].filter((l) => row[l]).map((l) => `${LANG_NAME[l]} ${row[l].file}:${row[l].line}`).join('\n');
    const label = row.unmarked ? '未编号' : pidOf(row);
    const head = `<div class="row-head"><a class="pid" href="#${esc(rowDomId(row, i))}" title="${esc(where)}">${esc(label)}</a>` +
      `<span class="badges">${collect(parts, 'rowBadges', row, view)}</span>` +
      (row.deleted ? '' : `<span class="row-actions">${collect(parts, 'rowActions', row, view)}</span>`) + '</div>';
    return `<section class="${cls.join(' ')}" data-index="${i}" data-pid="${esc(pidOf(row))}" id="${esc(rowDomId(row, i))}">` +
      `${head}${collect(parts, 'rowPrefix', row, view)}${mediaHtml(row)}<div class="cells">${cellHtml(row, 'zh', view)}${cellHtml(row, 'en', view)}</div>` +
      '<div class="notes"></div></section>';
  }

  function foldBarHtml(rows, info, view, parts) {
    const list = rows.slice(info.first, info.last + 1);
    const ids = list.map((r) => String(pidOf(r)).replace(/^h:[a-z]*:/, ''));
    const n = list.length;
    const range = n > 1 ? `（${ids[0]}…${ids[n - 1]}）` : `（${ids[0]}）`;
    const marks = parts.map((x) => (x.foldMarks ? x.foldMarks(list, view) || '' : '')).join('');
    return `<div class="fold-bar" data-run="${info.run}" data-miss="${info.side}"><button type="button" class="fold-toggle" aria-expanded="false">` +
      `<span class="fold-caret">▸</span><span class="fold-label">${info.side === 'en' ? '英文' : '中文'}缺 ${n} 段${esc(range)}，点击展开</span></button>` +
      `<span class="fold-marks">${marks}</span></div>`;
  }

  // 单侧段落：连续只有中文或只有英文的段落合并成一个折叠条；缺失一侧是本轮删掉的（基准中有）不折叠。
  function oneSidedRuns(rows) {
    const cut = (row, l) => !!(row.changed && row.changed[l] === 'deleted');
    const sideOf = (row) => (row.deleted || row.part === 'supp' ? null
      : (!row.zh && row.en && !cut(row, 'zh') ? 'zh' : (row.zh && !row.en && !cut(row, 'en') ? 'en' : null)));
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
    const fields = [];
    if (brief.summary) fields.push(`<div class="bh-field"><dt>现状</dt><dd>${esc(brief.summary)}</dd></div>`);
    if (brief.next) fields.push(`<div class="bh-field"><dt>下一步</dt><dd>${esc(brief.next)}</dd></div>`);
    if (brief.eta) fields.push(`<div class="bh-field"><dt>预计</dt><dd>${esc(brief.eta)}</dd></div>`);
    if (Array.isArray(brief.paths) && brief.paths.length) {
      const paths = brief.paths.map((p) => `<code>${esc(p)}</code>`).join('');
      fields.push(`<div class="bh-field"><dt>路径</dt><dd class="bh-paths">${paths}</dd></div>`);
    }
    const fmt = window.Tiling?.env?.fmtTime ? window.Tiling.env.fmtTime(brief.updated) : (brief.updated || '');
    const ver = brief.version ? ` · v${brief.version}` : '';
    const area = brief.area ? `<span class="br-area">${esc(brief.area)}</span>` : '';
    return `<header class="brief-head"><div class="bh-meta">` +
      `<span class="br-st st-${esc(state)}"><span class="br-dot st-${esc(state)}"></span>${esc(BRIEF_STATE[state] || state)}</span>` +
      `<span class="br-sess">${esc(brief.session || '')}</span>${area}<span class="grow"></span>` +
      `<span class="br-time" title="${esc(brief.updated || '')}">${esc(fmt)}${esc(ver)}</span></div>` +
      `<h1 class="bh-title">${esc(brief.title || brief.id)}</h1>` +
      (fields.length ? `<dl class="bh-fields">${fields.join('')}</dl>` : '') +
      '</header>';
  }

  // 整篇文档 → HTML。
  function documentHtml(view, parts) {
    const rows = view.data.rows;
    const brief = view.data.header && view.data.header.brief;
    const runs = brief ? new Map() : oneSidedRuns(rows);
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

  window.DocRender = Object.freeze({ documentHtml, esc, isChanged, pidOf, anchorId, rowDomId });
})();
