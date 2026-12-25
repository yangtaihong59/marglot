// 正文里的一处 → 源码里的位置（window.SourceMap）。渲染结果不带源码位置，这里把两边都拆成记号（字、公式、引用），
// 整块按顺序比对，得到一一对应：同一句话、同一个词重复出现时由前后文和次序区分，编辑中的源码也照样对得上。
// 展平与分句用 sentence.js 的，与 PDF 按句定位一致。只做计算，不碰编辑器。
'use strict';
(function () {
  const S = window.Sentence;
  const MATH_ENVS = /^(?:equation|align|alignat|flalign|gather|multline|eqnarray|math|displaymath)\*?$/;
  // 参数不是正文的命令：整个略过，只记下命令的位置。
  const SILENT = /^(?:label|input|include|includegraphics|[vh]space|setlength|addtolength|setcounter|addtocounter|color|index|nocite|bibliography|bibliographystyle|graphicspath|thispagestyle|pagestyle|hypersetup)$/;
  const REF = /^(?:eq|page|[aA]uto|[cC]|name|v|sub)?ref$/;
  const CITE = /^[cC]ite[a-z]*$/;
  const MAX_EDITS = 3000;  // 两边差得太多就不逐字比对，改为找整句
  const RUN = 3;           // 两侧都对不上的零星相同字不算数

  // 比对用的字：去空白、引号与破折号统一、去重音、小写；不参与比对的给空串。
  function charKey(ch) {
    if (/[\s\u00ad\u200b\u2060]/.test(ch)) return '';
    if ('“”„"'.includes(ch)) return '"';
    if ('‘’\'`'.includes(ch)) return "'";
    if ('–—‐‑'.includes(ch)) return '-';
    return ch.normalize('NFD')[0].toLowerCase();
  }
  // 公式：渲染时去掉的编号、标签与对齐环境外壳不参与比对。
  const mathKey = (tex) => '$' + tex.replace(/(^|[^\\])%.*/g, '$1').replace(/\\(?:label|tag\*?)\s*\{[^{}]*\}|\\(?:nonumber|notag)\b|\\(?:begin|end)\s*\{[^{}]*\}/g, '')
    .replace(/\\(?:mbox|hbox)\s*\{/g, '\\text{').replace(/\\ensuremath\s*\{/g, '{').replace(/\\\\\s*\*/g, '\\\\').replace(/\s+/g, '');
  const citeKey = (keys) => 'cite:' + [...new Set(keys.split(',').map((k) => k.trim()).filter(Boolean))].sort().join();

  // 源码 → { toks: [{ k, s, e, atom }], marks: [{ s, e }] }。marks 是命令与公式的位置：渲染结果里没有原文可对的内容
  // （宏展开、编号、插图、表体）落到它上面。
  function scan(src) {
    const toks = [];
    const marks = [];
    const n = src.length;
    let i = 0;
    const atom = (k, s, e) => { toks.push({ k, s, e, atom: true }); marks.push({ s, e }); i = e; };
    const char = (ch, s, e) => { const k = charKey(ch); if (k) toks.push({ k, s, e }); i = e; };
    const closing = (close, from) => {
      for (let at = src.indexOf(close, from); at >= 0; at = src.indexOf(close, at + 1)) {
        let b = at;
        while (b > 0 && src[b - 1] === '\\') b -= 1;
        if ((at - b) % 2 === 0) return at;
      }
      return -1;
    };
    // 从 p 起略过可选参数与至多 most 个花括号参数；返回 [结束位置, 第一个花括号里的文字]。
    const args = (p, most) => {
      let first = null;
      for (let count = 0; ;) {
        const q = p + /^[ \t]*\n?[ \t]*/.exec(src.slice(p, p + 80))[0].length;
        if (src[q] === '[') {
          const end = src.indexOf(']', q);
          if (end < 0) return [p, first];
          p = end + 1;
        } else if (src[q] === '{' && count < most) {
          let depth = 0;
          let e = q;
          for (; e < n; e += 1) {
            if (src[e] === '\\') e += 1;
            else if (src[e] === '{') depth += 1;
            else if (src[e] === '}' && (depth -= 1) === 0) break;
          }
          if (e >= n) return [p, first];
          first ??= src.slice(q + 1, e);
          p = e + 1;
          count += 1;
        } else return [p, first];
      }
    };
    while (i < n) {
      const s = i;
      const c = src[i];
      if (c === '%') { const end = src.indexOf('\n', i); i = end < 0 ? n : end + 1; continue; }
      if (c === '$') {
        const d = src[i + 1] === '$' ? '$$' : '$';
        const end = closing(d, i + d.length);
        if (end < 0) i += d.length; else atom(mathKey(src.slice(i + d.length, end)), s, end + d.length);
        continue;
      }
      if (c === '{' || c === '}' || c === '~') { i += 1; continue; }
      if (c === '`' || c === "'") { const two = src[i + 1] === c; char(two ? '"' : c, s, s + (two ? 2 : 1)); continue; }
      if (c === '-') { char('-', s, s + /^-{1,3}/.exec(src.slice(i, i + 3))[0].length); continue; }
      if (c !== '\\') { char(c, s, s + 1); continue; }
      const name = (/^[A-Za-z@]+/.exec(src.slice(i + 1, i + 60)) || [''])[0];
      if (!name) {
        const x = src[i + 1] || '';
        if (x && '%&#$_{}'.includes(x)) { char(x, s, s + 2); continue; }
        if (x === '(' || x === '[') {
          const end = closing(x === '(' ? '\\)' : '\\]', i + 2);
          if (end >= 0) { atom(mathKey(src.slice(i + 2, end)), s, end + 2); continue; }
        }
        const accent = x && '\'`^"~=.'.includes(x) && /^\s*(?:\{\s*(\\?[A-Za-z])\s*\}|(\\?[A-Za-z]))/.exec(src.slice(i + 2, i + 12));
        if (accent) { char((accent[1] || accent[2]).slice(-1), s, s + 2 + accent[0].length); continue; }
        i += 2;
        continue;
      }
      let e = i + 1 + name.length;
      if (src[e] === '*') e += 1;
      if (name === 'begin') {
        const [end, env] = args(e, 1);
        const close = MATH_ENVS.test(env || '') ? src.indexOf(`\\end{${env}}`, end) : -1;
        if (close >= 0) { atom(mathKey(src.slice(end, close)), s, close + env.length + 6); continue; }
        marks.push({ s, e: end });
        i = /^(?:tabular|array|longtable|minipage|adjustbox)/.test(env || '') ? args(end, env.endsWith('*') || env === 'tabularx' ? 2 : 1)[0] : end;
        continue;
      }
      if (name === 'end') { i = args(e, 1)[0]; continue; }
      if (CITE.test(name)) { const [end, keys] = args(e, 1); atom(citeKey(keys || ''), s, end); continue; }
      if (REF.test(name)) { const [end, key] = args(e, 1); atom('ref:' + (key || '').trim(), s, end); continue; }
      if (SILENT.test(name)) { const end = args(e, /^(?:set|addto)/.test(name) ? 2 : 1)[0]; marks.push({ s, e: end }); i = end; continue; }
      marks.push({ s, e });
      i = name === 'href' ? args(e, 1)[0] : e;  // 网址不显示，只显示后面的文字
    }
    return { toks, marks };
  }

  // 展平后的一格（Sentence.flatten）→ 记号；at 为它在格内文字里的起点。划掉的文字（对比里的 del）在源码里已经没有，
  // 标 gone，不参与比对。
  function rendered(flat) {
    const out = [];
    let last = null;
    for (const p of flat.parts) {
      const el = p.math || p.node.parentElement;
      const gone = !!el.closest('del.d, .diff-legend');
      if (p.math) { out.push({ k: mathKey(p.math.dataset.tex || ''), at: p.start, end: p.end, gone, atom: true }); last = null; continue; }
      const ref = el.closest('.citegroup') || el.closest('.cite[data-cite], .xref');
      if (ref) {  // 一处引用整体算一个记号
        if (last && last.ref === ref) { last.end = p.end; continue; }
        const cites = ref.matches('.xref') ? null : [...(ref.matches('.cite') ? [ref] : ref.querySelectorAll('.cite'))].map((x) => x.dataset.cites || x.dataset.cite).join();
        let key = '';
        try { key = decodeURIComponent((ref.getAttribute('href') || '').split('#').pop()).replace(/^L-[^-]+-/, ''); } catch { /* 不是合法的转义：不比对 */ }
        last = { k: cites ? citeKey(cites) : 'ref:' + key, at: p.start, end: p.end, gone, atom: true, ref };
        out.push(last);
        continue;
      }
      last = null;
      for (let i = 0; i < p.node.data.length; i += 1) {
        const k = charKey(p.node.data[i]);
        if (k) out.push({ k, at: p.start + i, end: p.start + i + 1, gone });
      }
    }
    return out;
  }

  // Myers 差分：a、b 为记号数组，返回 a[i] 对应的 b 下标（没有为 -1）；差得太多时返回 null。
  function align(a, b) {
    const map = new Int32Array(a.length).fill(-1);
    let lo = 0;
    let [x1, y1] = [a.length, b.length];
    while (lo < x1 && lo < y1 && a[lo] === b[lo]) { map[lo] = lo; lo += 1; }
    while (x1 > lo && y1 > lo && a[x1 - 1] === b[y1 - 1]) { x1 -= 1; y1 -= 1; map[x1] = y1; }
    const n = x1 - lo;
    const m = y1 - lo;
    if (!n || !m) return map;
    const max = Math.min(n + m, MAX_EDITS);
    const v = new Int32Array(2 * max + 3);
    const mid = max + 1;
    const trace = [];
    for (let d = 0; d <= max; d += 1) {
      trace.push(v.slice(mid - d - 1, mid + d + 2));
      for (let k = -d; k <= d; k += 2) {
        let x = k === -d || (k !== d && v[mid + k - 1] < v[mid + k + 1]) ? v[mid + k + 1] : v[mid + k - 1] + 1;
        while (x < n && x - k < m && a[lo + x] === b[lo + x - k]) x += 1;
        v[mid + k] = x;
        if (x < n || x - k < m) continue;
        let y = m;  // 找到了：往回走，记下相同的
        x = n;
        for (let e = d; e >= 0; e -= 1) {
          const t = trace[e];
          const at = (q) => t[q + e + 1];
          const kk = x - y;
          const from = kk === -e || (kk !== e && at(kk - 1) < at(kk + 1)) ? kk + 1 : kk - 1;
          const px = e ? at(from) : 0;
          const py = e ? px - from : 0;
          while (x > px && y > py && a[lo + x - 1] === b[lo + y - 1]) { x -= 1; y -= 1; map[lo + x] = lo + y; }
          x = px;
          y = py;
        }
        return map;
      }
    }
    return null;
  }
  // 两侧（渲染结果与源码）都接不上邻居的零星相同字，多半是碰巧，去掉。
  function prune(map, a, size) {
    for (let i = 0; i < map.length;) {
      if (map[i] < 0) { i += 1; continue; }
      let j = i + 1;
      while (j < map.length && map[j] === map[j - 1] + 1) j += 1;
      const before = i > 0 && map[i - 1] < 0 && (map.slice(0, i).findLast((x) => x >= 0) ?? -1) < map[i] - 1;
      const next = map.slice(j).find((x) => x >= 0) ?? size;
      const after = j < map.length && map[j] < 0 && next > map[j - 1] + 1;
      if (j - i < RUN && before && after && !a.slice(i, j).some((t) => t.atom)) map.fill(-1, i, j);
      i = j;
    }
  }

  // flats：同一块源码对应的各格（按源码顺序，Sentence.flatten 的结果）；which、index：点在第几格的第几个字，after 为点在这个字的后半边。
  // 返回 { pos, from, to }：光标位置与要亮起的那一句在源码里的范围；这一块没有可定位的内容时为 null。
  function locate(flats, which, index, after, src) {
    const { toks, marks } = scan(src);
    const cells = flats.map(rendered);
    const base = cells.slice(0, which).reduce((x, c) => x + c.length, 0);
    const all = cells.flat();
    const kept = all.filter((t) => !t.gone);
    const got = align(kept.map((t) => t.k), toks.map((t) => t.k)) || new Int32Array(kept.length).fill(-1);
    prune(got, kept, toks.length);
    const map = new Int32Array(all.length).fill(-1);
    kept.forEach((t, i) => { t.i = i; });
    all.forEach((t, i) => { if (!t.gone) map[i] = got[t.i]; });

    const mine = cells[which];
    if (!mine.length) return null;
    let local = mine.findIndex((t) => index < t.end);  // 点在空白上：算后一个字
    if (local < 0) { local = mine.length - 1; after = true; } else if (mine[local].at > index) after = false;
    const sents = S.sentences(flats[which].text);
    const sent = sents.find((x) => mine[local].at >= x.start && mine[local].at < x.end) || { start: 0, end: Infinity };
    const inSent = mine.map((t, i) => i).filter((i) => mine[i].at >= sent.start && mine[i].at < sent.end).map((i) => i + base);
    const me = local + base;

    // 这一句对上的太少（内容在渲染时换了位置、或两边差得太多）：整句在源码里恰好出现一次才采用。
    const live = inSent.filter((i) => !all[i].gone);
    if (live.length >= RUN && live.filter((i) => map[i] >= 0).length < live.length * 0.4) {
      const want = live.map((i) => all[i].k);
      const hits = [];
      for (let p = 0; p + want.length <= toks.length && hits.length < 2; p += 1) if (want.every((k, q) => toks[p + q].k === k)) hits.push(p);
      if (hits.length === 1) live.forEach((i, q) => { map[i] = hits[0] + q; });
    }
    const inside = new Set(inSent);
    // 记号 i 前后最近的对上的记号之间的源码区间；先在本句里找（本句搬了位置时，外面的不可靠）。
    const near = (i, step) => {
      for (let j = i + step; j >= 0 && j < all.length; j += step) if (map[j] >= 0 && inside.has(j)) return toks[map[j]];
      for (let j = i + step; j >= 0 && j < all.length; j += step) if (map[j] >= 0 && !inside.has(j)) return toks[map[j]];
      return null;
    };
    const gap = (i) => {
      const [p, q] = [near(i, -1), near(i, 1)];
      const s = p ? p.e : 0;
      return [s, Math.max(s, q ? q.s : src.length)];
    };
    const skip = (p, end) => p + /^(?:\s|%[^\n]*(?:\n|$))*/.exec(src.slice(p, end))[0].length;
    // 源码里没有原文的内容：落到夹在中间的命令、公式或引用开头；没有命令就是前后文之间（改掉或删掉的地方）。
    const place = (i) => {
      const [s, e] = gap(i);
      const mark = !all[i].gone && marks.find((m) => m.s >= s && m.s < e);
      if (mark) return mark;
      const p = all[i].gone && s ? s : Math.min(skip(s, e), e);
      return { s: p, e: p };
    };
    const spot = (i) => (map[i] >= 0 ? toks[map[i]] : place(i));

    const at = spot(me);
    const pos = after && map[me] >= 0 && !toks[map[me]].atom ? at.e : at.s;
    // 句子的范围：第一个记号到最后一个记号，带上紧贴着的外壳（\textbf{ … }）。
    const spots = (live.length ? live : inSent).map(spot);
    let from = Math.min(...spots.map((x) => x.s));
    let to = Math.max(...spots.map((x) => x.e));
    from -= (/(?:\\[A-Za-z]+\*?\s*\{|\{)+$/.exec(src.slice(Math.max(0, from - 80), from)) || [''])[0].length;
    to += /^\}*/.exec(src.slice(to))[0].length;
    return { pos, from: Math.min(from, pos), to: Math.max(to, pos) };
  }

  window.SourceMap = Object.freeze({ locate, scan });
})();
