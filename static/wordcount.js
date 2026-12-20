/* 正文词数 / 字数与字符数统计的纯函数（无 DOM 依赖，可在 node 中单测；浏览器中挂在 window.WordCount）。
   规则：
   - 仅统计正文文字：排除公式（.math / .katex*）及界面元素（段头、批注、折叠条、对比视图、缺段占位、脚注标记、未识别标记、节号、按钮等）；
   - 包含标题、摘要、关键词、正文段落及图表标题与表内非公式文字；已删除段（deleted）不计；
   - 中文“字数”按汉字 1 个、夹杂英文/数字词按 1 词计；英文“词数”按词计；“字符数”按空白归一后的字符数计。 */
(function (root) {
  'use strict';

  const SKIP_TAGS = new Set(['script', 'style', 'button', 'svg']);
  const SKIP_CLASSES = new Set([
    'math', 'katex', 'katex-mathml', 'katex-html',
    'row-head', 'notes', 'fold-bar', 'diff', 'diff-legend',
    'badges', 'row-actions', 'anchor', 'missing', 'cut',
    'preamble', 'unk-mark', 'unk-name', 'fn-mark', 'hnum',
  ]);
  const VOID_TAGS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr']);
  const BLOCK_TAGS = new Set([
    'p', 'div', 'li', 'ul', 'ol', 'tr', 'td', 'th', 'br', 'hr',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'figure', 'figcaption',
    'blockquote', 'dt', 'dd', 'section', 'article', 'header', 'footer', 'pre', 'table', 'thead', 'tbody',
  ]);
  const ENTITIES = { nbsp: ' ', amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", ndash: '–', mdash: '—' };
  const TAG_RE = /<(\/)?([a-zA-Z][a-zA-Z0-9:-]*)((?:"[^"]*"|'[^']*'|[^>"'])*?)(\/)?>/g;
  const CLASS_RE = /\bclass\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))/i;
  // 数字内的逗号（小数逗号 3,14、千分位 1,234）只在 zh/en 之外的语言按一个词计；zh/en 保持原口径。
  const NUM_COMMA = '[0-9]+(?:,[0-9]+)+(?:\\.[0-9]+)?';
  const WORD_BODY = "[A-Za-z0-9\\u00C0-\\u024F\\u1E00-\\u1EFF]+(?:[.'’\\-][A-Za-z0-9\\u00C0-\\u024F\\u1E00-\\u1EFF]+)*";
  const WORD_RE = new RegExp('\\p{Script=Han}|' + WORD_BODY, 'gu');
  const WORD_RE_COMMA = new RegExp('\\p{Script=Han}|' + NUM_COMMA + '|' + WORD_BODY, 'gu');
  const HAN_RE = /\p{Script=Han}/u;

  function decodeEntities(s) {
    return s.replace(/&(?:#(\d+)|#x([0-9a-fA-F]+)|([a-zA-Z]+));/g, (m, dec, hex, name) => {
      if (dec) return String.fromCodePoint(parseInt(dec, 10));
      if (hex) return String.fromCodePoint(parseInt(hex, 16));
      return Object.prototype.hasOwnProperty.call(ENTITIES, name) ? ENTITIES[name] : m;
    });
  }

  function hasSkipClass(attrs) {
    if (!attrs) return false;
    const m = CLASS_RE.exec(attrs);
    if (!m) return false;
    const raw = m[1] ?? m[2] ?? m[3] ?? '';
    for (const cls of raw.split(/\s+/)) if (SKIP_CLASSES.has(cls)) return true;
    return false;
  }

  // 从渲染后的 HTML 提取纯正文文字：整棵跳过公式与界面元素，块级边界补空格，行内标签直接拼接。
  function extractText(html) {
    if (!html) return '';
    const src = String(html).replace(/<!--[\s\S]*?-->/g, '');
    let out = '';
    let last = 0;
    let skipDepth = 0;
    TAG_RE.lastIndex = 0;
    let m;
    while ((m = TAG_RE.exec(src)) !== null) {
      if (skipDepth === 0) out += src.slice(last, m.index);
      last = TAG_RE.lastIndex;
      const closing = !!m[1];
      const tag = m[2].toLowerCase();
      const attrs = m[3];
      const selfClose = !!m[4] || VOID_TAGS.has(tag);
      if (skipDepth > 0) {
        if (closing) skipDepth -= 1;
        else if (!selfClose) skipDepth += 1;
        continue;
      }
      if (!closing && (SKIP_TAGS.has(tag) || hasSkipClass(attrs))) {
        if (!selfClose) skipDepth = 1;
        out += ' ';
      } else if (BLOCK_TAGS.has(tag)) {
        out += ' ';
      }
    }
    if (skipDepth === 0) out += src.slice(last);
    return decodeEntities(out).replace(/\s+/g, ' ').trim();
  }

  // 统计一段纯文本的词/字数与字符数。
  function countText(text, lang) {
    const norm = String(text || '').replace(/\s+/g, ' ').trim();
    if (!norm) return { words: 0, chars: 0, hasCjk: false };
    const matches = norm.match(lang && lang !== 'zh' && lang !== 'en' ? WORD_RE_COMMA : WORD_RE);
    return {
      words: matches ? matches.length : 0,
      chars: Array.from(norm).length,
      hasCjk: HAN_RE.test(norm),
    };
  }

  // 视图 -> 语言列表。view 可为 zh/en/es 等语言码、'dual'/'both'、'a|b'、{mode,langs}。
  function viewLangs(view, docLangs) {
    const dl = Array.isArray(docLangs) && docLangs.length ? docLangs : ['zh', 'en'];
    if (view && typeof view === 'object' && Array.isArray(view.langs)) return view.langs.slice();
    const v = String(view || 'dual');
    if (v === 'dual' || v === 'both') return dl.slice(0, 2);
    if (v.includes('|')) return v.split('|').filter(Boolean);
    return [v];
  }

  // 统计文档行数组（与 /document 的 rows 结构一致）；语言取自 row.cells。
  function countRows(rows, view = 'dual', docLangs = null) {
    const langs = viewLangs(view, docLangs);
    const by = {};
    for (const l of langs) by[l] = { words: 0, chars: 0 };
    for (const row of rows || []) {
      if (!row || row.deleted) continue;
      if (row.type !== 'block' && row.type !== 'heading') continue;
      for (const lang of langs) {
        const cell = row.cells && row.cells[lang];
        if (!cell || typeof cell.html !== 'string') continue;
        const c = countText(extractText(cell.html), lang);
        by[lang].words += c.words;
        by[lang].chars += c.chars;
      }
    }
    const res = { view: langs.length === 1 ? langs[0] : 'dual', langs, by, zh: by.zh || null, en: by.en || null };
    return res;
  }

  const fmtNum = (n) => Number(n || 0).toLocaleString('en-US');

  function fmtCompact(n) {
    const v = Number(n || 0);
    if (v < 1000) return String(v);
    if (v >= 100000) return `${Math.round(v / 1000)}k`;
    return `${(v / 1000).toFixed(1).replace(/\.0$/, '')}k`;
  }

  const unitOf = (lang, names) => (names && names[lang]) || (lang === 'zh' ? '字' : '词');
  const nameOf = (lang, names) => (names && names[lang]) || ({ zh: '中文', en: '英文', es: '西班牙文' }[lang] || lang);
  const shortOf = (lang, names) => (names && names[lang]) || ({ zh: '中', en: '英', es: '西' }[lang] || lang);

  // counts: countRows 的结果；opts.units / opts.names / opts.shorts 为按语言的单位、全名、简称（来自 profile）。
  function formatDoc(counts, opts = {}) {
    if (!counts) return { full: '', mid: '', short: '', title: '' };
    const langs = counts.langs || ['zh', 'en'].filter((l) => counts[l]);
    const by = counts.by || { zh: counts.zh, en: counts.en };
    const g = (l) => by[l] || { words: 0, chars: 0 };
    if (langs.length === 1) {
      const l = langs[0];
      const { words: w, chars: ch } = g(l);
      const u = unitOf(l, opts.units);
      return {
        full: `${fmtNum(w)} ${u} / ${fmtNum(ch)} 字符`,
        mid: `${fmtCompact(w)} ${u} / ${fmtCompact(ch)} 字符`,
        short: `${fmtCompact(w)} ${u}`,
        title: `正文统计（${nameOf(l, opts.names)}）：${fmtNum(w)} ${u} / ${fmtNum(ch)} 字符（不含公式与界面元素）`,
      };
    }
    const part = (f) => langs.map((l) => f(l, g(l), unitOf(l, opts.units))).join(' · ');
    const first = g(langs[0]);
    const firstU = unitOf(langs[0], opts.units);
    const second = g(langs[1]);
    return {
      full: part((l, c, u) => `${shortOf(l, opts.shorts)} ${fmtNum(c.words)} ${u} / ${fmtNum(c.chars)} 字符`),
      mid: part((l, c, u) => `${shortOf(l, opts.shorts)} ${fmtCompact(c.words)} ${u}`),
      short: first.words > 0 ? `${fmtCompact(first.words)} ${firstU}` : `${fmtCompact(second.words)} ${unitOf(langs[1], opts.units)}`,
      title: `正文统计：${langs.map((l) => { const c = g(l); return `${shortOf(l, opts.shorts)} ${fmtNum(c.words)} ${unitOf(l, opts.units)} / ${fmtNum(c.chars)} 字符`; }).join('；')}（不含公式与界面元素）`,
    };
  }

  function formatSel(sel) {
    if (!sel || (!sel.words && !sel.chars)) return null;
    const unit = sel.lang ? unitOf(sel.lang, null) : (sel.hasCjk ? '字' : '词');
    return {
      full: `选中 ${fmtNum(sel.words)} ${unit} / ${fmtNum(sel.chars)} 字符`,
      short: `选中 ${fmtCompact(sel.words)} ${unit}`,
    };
  }

  const api = {
    SKIP_CLASSES: [...SKIP_CLASSES],
    extractText,
    countText,
    countRows,
    viewLangs,
    fmtNum,
    fmtCompact,
    formatDoc,
    formatSel,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.WordCount = api;
}(typeof window !== 'undefined' ? window : globalThis));
