// 按句定位与高亮（window.Sentence）：段落文字的展平、归一化与分句，中英对应句的对齐，以及在阅读窗口里短暂高亮
// 这一句与另一种语言里的对应句。PDF 阅读器的按句定位（apps/pdf.js，§4.4）与遥控的 goto（remote.js）共用。
'use strict';
(function () {
  const FLASH_MS = 1800;  // 高亮停留多久（与 content.css 的 hit-fade 动画一致）
  const SETTLE_MS = 350;  // 窗口动画（wm-view 的 ANIM_MS 300 ms）结束之后

  // ---------------------------------------------------------------- 文字：段落的扁平文本、归一化与分句
  // 段落的扁平文本（公式整体为 $tex$，与批注引文的取法一致），记下每段文字对应的 DOM 节点。
  function flatten(root) {
    const parts = [];
    let text = '';
    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === Node.TEXT_NODE) {
          parts.push({ node: child, start: text.length, end: text.length + child.data.length });
          text += child.data;
        } else if (child.nodeType === Node.ELEMENT_NODE) {
          if (child.classList.contains('math')) {
            const tex = `$${child.dataset.tex || ''}$`;
            parts.push({ math: child, start: text.length, end: text.length + tex.length });
            text += tex;
          } else if (!child.classList.contains('anchor') && !child.classList.contains('diff-legend')) {
            walk(child);
          }
        }
      }
    };
    walk(root);
    return { text, parts };
  }
  // 比对用的归一化：去空白、连字符断行、引号与破折号统一、小写；map[i] 是归一化后第 i 个字符在原文中的位置。
  function norm(text) {
    let out = '';
    const map = [];
    for (let i = 0; i < text.length; i += 1) {
      let ch = text[i];
      if (/\s/.test(ch) || ch === '­') continue;
      if (ch === '-' && i + 1 < text.length && /\s/.test(text[i + 1])) continue;
      if ('“”„"'.includes(ch)) ch = '"';
      else if ('‘’\''.includes(ch)) ch = "'";
      else if ('–—'.includes(ch)) ch = '-';
      else if (ch === 'ﬁ') { out += 'fi'; map.push(i, i); continue; } else if (ch === 'ﬂ') { out += 'fl'; map.push(i, i); continue; }
      out += ch.toLowerCase();
      map.push(i);
    }
    return { out, map };
  }
  // 句子：在 。！？；或 .!?; 后接空白处断开；公式（$…$）内不断。西班牙语：.!? 后紧跟 ¿ ¡ 也断开；
  // Sr./Sra./Dr./Dra./pág. 等缩写不断；小数逗号（3,5）本就不是断句符。
  function sentences(text) {
    const out = [];
    let start = 0;
    let inMath = false;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (ch === '$') { inMath = !inMath; continue; }
      if (inMath) continue;
      const cjk = '。！？；'.includes(ch);
      const west = '.!?;'.includes(ch) && (i + 1 >= text.length || /\s/.test(text[i + 1]) || '¿¡'.includes(text[i + 1])) &&
        !/(?:\b(?:e\.g|i\.e|et al|Fig|Figs|Eq|Eqs|Sec|Ref|Refs|vs|cf|No|Sr|Sra|Dr|Dra|pág|págs|etc|Ud|Uds)\.)$/.test(text.slice(Math.max(0, i - 6), i + 1));
      if (cjk || west) { out.push({ start, end: i + 1 }); start = i + 1; }
    }
    if (text.slice(start).trim()) out.push({ start, end: text.length });
    return out;
  }

  function caretAt(x, y) {
    if (document.caretPositionFromPoint) {
      const c = document.caretPositionFromPoint(x, y);
      return c ? { node: c.offsetNode, offset: c.offset } : null;
    }
    const r = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
    return r ? { node: r.startContainer, offset: r.startOffset } : null;
  }
  // 格子里点中的是展平文字的第几个字：{ flat, index, after }，after 为点在这个字的后半边；公式整体算一处。点不到文字时为 null。
  function pointAt(cell, x, y) {
    const flat = flatten(cell);
    const caret = caretAt(x, y);
    const part = caret && flat.parts.find((p) => p.node === caret.node || (p.math && p.math.contains(caret.node)));
    if (!part) return null;
    if (part.math) return { flat, index: part.start, after: false };
    // 光标位置在两个字之间：看点落在前一个字还是后一个字上（句号的后半边仍算这一句）。
    const range = document.createRange();
    const hit = (i) => {
      if (i < 0 || i >= part.node.data.length) return false;
      range.setStart(part.node, i);
      range.setEnd(part.node, i + 1);
      return [...range.getClientRects()].some((r) => x >= r.left && x <= r.right && y >= r.top - 2 && y <= r.bottom + 2);
    };
    const o = Math.min(caret.offset, part.node.data.length);
    const after = o > 0 && !hit(o) && (hit(o - 1) || o === part.node.data.length);
    return { flat, index: part.start + (after ? o - 1 : o), after };
  }
  // 段落格子里，点击位置所在的句子：{ flat, s: { start, end }, text }。
  function sentenceAt(cell, x, y) {
    const at = pointAt(cell, x, y);
    const flat = at ? at.flat : flatten(cell);
    const index = at ? at.index : 0;
    const all = sentences(flat.text);
    const s = all.find((it) => index >= it.start && index < it.end) || all[0];
    return s ? { flat, s, text: flat.text.slice(s.start, s.end) } : null;
  }

  const cellOf = (row, lang) => row.querySelector(`.cell[data-lang="${lang}"]`) || row.querySelector(`.heading-cells > [data-lang="${lang}"]`);
  // 段落 row 里 lang 一侧含有 snippet（已归一化）的那一句：{ flat, s, text }；找不到为 null。
  function match(row, lang, snippet) {
    const cell = cellOf(row, lang);
    if (!cell || snippet.length < 2) return null;
    const flat = flatten(cell);
    const n = norm(flat.text);
    const at = n.out.indexOf(snippet);
    if (at < 0) return null;
    const index = n.map[at];
    const s = sentences(flat.text).find((it) => index >= it.start && index < it.end);
    return s ? { flat, s, text: flat.text.slice(s.start, s.end) } : null;
  }
  // 段落 row 里 lang 一侧的第 i 句（从 0 数）；没有这一句为 null。
  function nth(row, lang, i) {
    const cell = cellOf(row, lang);
    if (!cell) return null;
    const flat = flatten(cell);
    const s = sentences(flat.text)[i];
    return s ? { flat, s, text: flat.text.slice(s.start, s.end) } : null;
  }

  // ---------------------------------------------------------------- 这一句与另一种语言里的对应句
  // 同一段两种语言的句子对齐（Gale–Church 式）：按句长（去空白的字符数）做单调对齐，每组是 1–1、1–2 或 2–1 句；
  // 一组的代价是它的句长比偏离全段句长比的程度（取对数），非 1–1 的组另加罚分。返回 a 的第 i 句所在组在 b 中的句号范围 [j0, j1)；
  // 两边分不成这样的组、或这一组的句长比偏离全段一倍以上时返回 null（对不上，不硬配）。
  const MOVES = [[1, 1, 0], [1, 2, 0.4], [2, 1, 0.4]];
  function alignSentence(a, b, i) {
    const total = (xs) => xs.reduce((x, y) => x + y, 0);
    const ratio = total(a) / Math.max(1, total(b));
    const sum = (xs, from, n) => total(xs.slice(from, from + n));
    const dev = (sa, sb) => Math.abs(Math.log(Math.max(1, sa) / Math.max(1, sb) / ratio));
    // cost[p][q]：a 的前 p 句与 b 的前 q 句对齐的最小代价；from[p][q]：最后一组的 [da, db]
    const cost = a.map(() => []).concat([[]]);
    const from = a.map(() => []).concat([[]]);
    cost[0][0] = 0;
    for (let p = 0; p <= a.length; p += 1) {
      for (let q = 0; q <= b.length; q += 1) {
        for (const [da, db, extra] of MOVES) {
          if (p < da || q < db || cost[p - da][q - db] === undefined) continue;
          const c = cost[p - da][q - db] + dev(sum(a, p - da, da), sum(b, q - db, db)) + extra;
          if (cost[p][q] === undefined || c < cost[p][q]) { cost[p][q] = c; from[p][q] = [da, db]; }
        }
      }
    }
    if (cost[a.length][b.length] === undefined) return null;
    for (let p = a.length, q = b.length; p > 0;) {
      const [da, db] = from[p][q];
      if (i >= p - da && i < p) return dev(sum(a, p - da, da), sum(b, q - db, db)) <= Math.LN2 ? [q - db, q] : null;
      p -= da;
      q -= db;
    }
    return null;
  }
  // 要高亮的几处：hit（lang 一侧找到的句子，没有为 null）与另一种语言里对应的句子（按句对齐，可能是相邻两句）；
  // 对不上（或 hit 为空）时那一侧只标整段。
  // 另一侧语言：段落里（DOM 顺序）第一个不同于 lang 的语言格；prefer 为当前视图的语言列表时优先取其中的。
  function otherLang(row, lang, prefer) {
    const have = Array.from(row.querySelectorAll('.cell[data-lang], .heading-cells > [data-lang]'))
      .map((n) => n.dataset.lang).filter((l) => l !== lang);
    const pick = (prefer || []).find((l) => l !== lang && have.includes(l));
    return pick || have[0] || (lang === 'zh' ? 'en' : 'zh');
  }
  function pairMarks(row, lang, hit, prefer) {
    const other = otherLang(row, lang, prefer);
    const mine = cellOf(row, lang);
    const theirs = cellOf(row, other);
    const marks = [hit ? { lang, flat: hit.flat, ...hit.s } : { lang, el: mine || row }];
    if (!theirs) return marks;
    const flat = flatten(theirs);
    const a = hit ? sentences(hit.flat.text) : [];
    const b = sentences(flat.text);
    const lengths = (text, list) => list.map((it) => text.slice(it.start, it.end).replace(/\s+/g, '').length);
    const i = a.findIndex((it) => it.start === (hit && hit.s.start));
    const span = i >= 0 && b.length ? alignSentence(lengths(hit.flat.text, a), lengths(flat.text, b), i) : null;
    marks.push(span ? { lang: other, flat, start: b[span[0]].start, end: b[span[1] - 1].end } : { lang: other, el: theirs });
    return marks;
  }
  // 扁平文本一段在屏幕上的矩形（每行一块）；看不见的格子（单语视图里的另一种语言）没有矩形。
  function rangeRects({ flat, start, end }) {
    const startPart = flat.parts.find((p) => start >= p.start && start < p.end);
    const endPart = flat.parts.find((p) => end > p.start && end <= p.end);
    if (!startPart || !endPart) return [];
    const range = document.createRange();
    if (startPart.math) range.setStartBefore(startPart.math); else range.setStart(startPart.node, start - startPart.start);
    if (endPart.math) range.setEndAfter(endPart.math); else range.setEnd(endPart.node, end - endPart.start);
    return lineRects(range);
  }
  // 一段 Range 的矩形，每行一块。
  function lineRects(range) {
    // 同一行里公式、链接等各自给出的矩形会叠在一起（叠处颜色加深）：按行并成一块。
    const lines = [];
    for (const r of range.getClientRects()) {
      if (r.width <= 0.5 || r.height <= 0.5) continue;
      const line = lines.find((l) => r.top < l.bottom && r.bottom > l.top && Math.abs((r.top + r.bottom) - (l.top + l.bottom)) < l.bottom - l.top);
      if (!line) { lines.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom }); continue; }
      line.left = Math.min(line.left, r.left);
      line.right = Math.max(line.right, r.right);
      line.top = Math.min(line.top, r.top);
      line.bottom = Math.max(line.bottom, r.bottom);
    }
    return lines.map((l) => ({ ...l, width: l.right - l.left, height: l.bottom - l.top }));
  }
  // 短暂高亮段落 row 里的这几处，约 1.8 s 后淡出；返回画出的矩形（按 marks 的顺序）。句子是一行行的淡底，整段是一圈细描边。
  // 覆盖层挂在段落上（.row 是定位容器），不改正文 DOM；跳过去后上方的公式、插图才排版好、高度变了，覆盖层也跟着段落走。
  function flashDoc(root, row, marks) {
    root.querySelectorAll('.sent-hit').forEach((n) => n.remove());
    const base = row.getBoundingClientRect();
    const drawn = [];
    for (const m of marks) {
      const rects = m.el ? [m.el.getBoundingClientRect()].filter((r) => r.height > 0.5) : rangeRects(m);
      for (const r of rects) {
        const d = document.createElement('div');
        d.className = m.el ? 'sent-hit whole' : 'sent-hit';
        d.style.cssText = `left:${r.left - base.left}px;top:${r.top - base.top}px;width:${r.width}px;height:${r.height}px`;
        row.appendChild(d);
        drawn.push(r);
      }
    }
    setTimeout(() => root.querySelectorAll('.sent-hit').forEach((n) => n.remove()), FLASH_MS);
    return drawn;
  }

  // 在阅读窗口 win 里高亮段落 el 的这一句（lang 一侧的 found，null 为整段）与对应句，返回让高亮落在窗口中部的滚动位置
  // （不用滚动时为 null）与要高亮的几处。先画高亮（覆盖层随正文滚动），再由调用方滚动一次：两种语言的高亮都在窗口中部
  // （双栏上下堆叠时两句可能相隔较远；放不下时以 found 那一句为准）。
  function highlight(win, el, lang, found) {
    const prefer = win.viewState ? win.viewState.langs : null;
    const row = win.reveal(el);
    win.renderMath(row);   // 公式平时进入视口附近才排版，排版会改行宽、换行：先排好再量
    const marks = pairMarks(row, lang, found, prefer);
    const rects = flashDoc(win.root, row, marks);
    if (!rects.length) rects.push(row.getBoundingClientRect());
    const box = win.scroller;
    let top = Math.min(...rects.map((r) => r.top));
    let bottom = Math.max(...rects.map((r) => r.bottom));
    if (bottom - top > box.clientHeight - 40) [top, bottom] = [rects[0].top, rects[0].bottom];
    const mid = box.scrollTop + (top + bottom) / 2 - box.getBoundingClientRect().top;
    const target = Math.round(Math.min(box.scrollHeight - box.clientHeight, Math.max(0, mid - box.clientHeight / 2)));
    return { target: Math.abs(target - box.scrollTop) > 2 ? target : null, marks };
  }
  // 滚到 highlight 给出的位置：远于两屏直接跳过去（平滑滚动要一秒多，到了高亮已经淡出）。
  function scrollTo(box, target) {
    box.scrollTo({ top: target, behavior: Math.abs(target - box.scrollTop) > 2 * box.clientHeight ? 'auto' : 'smooth' });
  }

  window.Sentence = Object.freeze({ FLASH_MS, SETTLE_MS, flatten, norm, sentences, caretAt, pointAt, sentenceAt, cellOf, match, nth,
    pairMarks, otherLang, lineRects, flashDoc, highlight, scrollTo });
})();
