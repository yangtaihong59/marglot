// 引文：在段落里找到批注的引文并标出（mark.qmark），以及把选区换成引文文字。
// 只处理传入的元素，不碰全局。
'use strict';
(function () {
  // 把段落内容展平成文字（数学式整体记为 $tex$，与选区引文的写法一致），记下每段文字对应的 DOM 节点。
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
          } else if (!child.classList.contains('anchor')) {
            walk(child);
          }
        }
      }
    };
    walk(root);
    return { text, parts };
  }

  // 空白归一（dropSpaces 时删去全部空白），记下每个字符在原文中的位置。
  function normalizeMap(text, dropSpaces) {
    let out = '';
    const map = [];
    let space = true;
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i];
      if (/\s/.test(ch)) {
        if (dropSpaces || space) continue;
        out += ' ';
        map.push(i);
        space = true;
      } else {
        out += ch;
        map.push(i);
        space = false;
      }
    }
    if (out.endsWith(' ')) { out = out.slice(0, -1); map.pop(); }
    return { out, map };
  }

  // 按忽略规则改写文字，记下每个字符在原文中的起止。ignore = { rules: [{ re, keep, text }], protect }：每条规则的命中处换成
  // “第 1 组（keep 时）+ text”；protect 命中的片段（数学式）原样保留。证据用它忽略引用编号与交叉引用编号
  // （规则由后端给出，与锚点判定同一份）。
  function rewriteMap(text, ignore) {
    const rewrite = (seg, base) => {
      let cur = seg;
      let starts = Array.from(cur, (_, i) => base + i);
      let ends = starts.map((i) => i + 1);
      for (const rule of ignore.rules) {
        let out = '';
        const s2 = [];
        const e2 = [];
        let last = 0;
        for (const m of cur.matchAll(new RegExp(rule.re, 'g'))) {
          if (!m[0].length) continue;
          const at = m.index;
          const stop = at + m[0].length;
          for (let i = last; i < at; i += 1) { out += cur[i]; s2.push(starts[i]); e2.push(ends[i]); }
          const kept = rule.keep ? m[1] || '' : '';
          for (let i = 0; i < kept.length; i += 1) { out += kept[i]; s2.push(starts[at + i]); e2.push(ends[at + i]); }
          for (const ch of rule.text) { out += ch; s2.push(starts[Math.min(at + kept.length, stop - 1)]); e2.push(ends[stop - 1]); }
          last = stop;
        }
        for (let i = last; i < cur.length; i += 1) { out += cur[i]; s2.push(starts[i]); e2.push(ends[i]); }
        cur = out; starts = s2; ends = e2;
      }
      return { out: cur, starts, ends };
    };
    const res = { out: '', starts: [], ends: [] };
    const add = (part) => { res.out += part.out; res.starts.push(...part.starts); res.ends.push(...part.ends); };
    let last = 0;
    for (const m of ignore.protect ? text.matchAll(new RegExp(ignore.protect, 'g')) : []) {
      add(rewrite(text.slice(last, m.index), last));
      const keep = Array.from(m[0], (_, i) => m.index + i);
      add({ out: m[0], starts: keep, ends: keep.map((i) => i + 1) });
      last = m.index + m[0].length;
    }
    add(rewrite(text.slice(last), last));
    return res;
  }

  // 先按空白归一比对，找不到再删去全部空白比对（中文排版里的空格不影响引文）。
  // opts.ignore（忽略规则，见 rewriteMap）给出时，两边都按规则改写并删去空白后比对。
  function find(root, quote, opts = {}) {
    if (!root || !quote || !quote.trim()) return null;
    const flat = flatten(root);
    if (opts.ignore && opts.ignore.rules && opts.ignore.rules.length) {
      const hay0 = rewriteMap(flat.text, opts.ignore);
      const hay = normalizeMap(hay0.out, true);
      const needle = normalizeMap(rewriteMap(quote, opts.ignore).out, true).out;
      const at = needle ? hay.out.indexOf(needle) : -1;
      if (at < 0) return null;
      return { flat, start: hay0.starts[hay.map[at]], end: hay0.ends[hay.map[at + needle.length - 1]] };
    }
    for (const drop of [false, true]) {
      const hay = normalizeMap(flat.text, drop);
      const needle = normalizeMap(quote, drop).out;
      if (!needle) return null;
      const at = hay.out.indexOf(needle);
      if (at >= 0) return { flat, start: hay.map[at], end: hay.map[at + needle.length - 1] + 1 };
    }
    return null;
  }

  // 用 <mark class="cls" data-note="id"> 包住找到的文字；数学式整体加类名并记下批注编号。
  function wrap(found, cls, noteId) {
    const marks = [];
    for (const part of found.flat.parts) {
      const s0 = Math.max(found.start, part.start);
      const e0 = Math.min(found.end, part.end);
      if (s0 >= e0) continue;
      if (part.math) {
        part.math.classList.add('qmark-math');
        if (cls.includes('live')) part.math.classList.add('live');
        part.math.dataset.notes = `${part.math.dataset.notes || ''} ${noteId}`.trim();
        marks.push(part.math);
        continue;
      }
      let node = part.node;
      if (e0 - part.start < node.data.length) node.splitText(e0 - part.start);
      if (s0 > part.start) node = node.splitText(s0 - part.start);
      const mark = document.createElement('mark');
      mark.className = cls;
      mark.dataset.note = noteId;
      // 嵌套层数（重叠引文的内层另画一条下划线以便区分）。
      let depth = 1;
      for (let p = node.parentElement; p; p = p.parentElement) if (p.matches('mark.qmark')) depth += 1;
      mark.dataset.depth = String(depth);
      node.parentNode.insertBefore(mark, node);
      mark.appendChild(node);
      marks.push(mark);
    }
    return marks;
  }

  // 去掉标记（liveOnly：只去掉编辑中的实时标记）。
  function clear(root, liveOnly = false) {
    root.querySelectorAll(liveOnly ? 'mark.qmark.live' : 'mark.qmark').forEach((m) => {
      const parent = m.parentNode;
      while (m.firstChild) parent.insertBefore(m.firstChild, m);
      parent.removeChild(m);
      parent.normalize();
    });
    root.querySelectorAll('.math.qmark-math').forEach((m) => {
      const ids = liveOnly ? (m.dataset.notes || '').split(' ').filter((x) => x && x !== 'live') : [];
      if (ids.length) { m.dataset.notes = ids.join(' '); m.classList.remove('live'); return; }
      m.classList.remove('qmark-math', 'live', 'active');
      delete m.dataset.notes;
    });
  }

  // 选区 → 引文文字：公式整体换成 $tex$，去掉锚点与对比说明，空白归一，最长 2000 字。
  function textOf(range) {
    const r = range.cloneRange();
    const startEl = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    const endEl = r.endContainer.nodeType === 1 ? r.endContainer : r.endContainer.parentElement;
    const sm = startEl && startEl.closest('.math');
    const em = endEl && endEl.closest('.math');
    if (sm) r.setStartBefore(sm);
    if (em) r.setEndAfter(em);
    const frag = r.cloneContents();
    frag.querySelectorAll('.math').forEach((m) => m.replaceWith(document.createTextNode(`$${m.dataset.tex || ''}$`)));
    frag.querySelectorAll('.anchor, .diff-legend').forEach((m) => m.remove());
    return frag.textContent.replace(/\s+/g, ' ').trim().slice(0, 2000);
  }

  window.Quote = Object.freeze({ find, wrap, clear, textOf });
})();
