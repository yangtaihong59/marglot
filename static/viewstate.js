/* 语言视图状态的纯函数（无 DOM 依赖，可在 node 中单测；浏览器中挂在 window.ViewState）。
 * 视图 = { mode: 'single' | 'pair', langs: [a] | [a, b] }。旧值 zh / en / dual / both 在读入时一次性转换。 */
(function (root) {
  'use strict';

  const LEGACY_PAIR = ['zh', 'en'];
  const isCode = (s) => typeof s === 'string' && /^[a-z]{2,3}(-[A-Za-z0-9]+)?$/.test(s);

  // 任意输入 → 规范视图；docLangs 为当前文档的语言列表（可空）。无法识别时返回 null。
  //  接受：{mode, langs}；旧值 'zh' / 'en' / 'dual' / 'both'；任意语言代码 'es'；'a|b' 或 'a,b' 形式的一对语言。
  function normalize(raw, docLangs) {
    const doc = Array.isArray(docLangs) ? docLangs.filter(Boolean) : [];
    const pairDefault = () => {
      const l = doc.length >= 2 ? doc.slice(0, 2) : (doc.length === 1 ? [doc[0]] : LEGACY_PAIR.slice());
      return { mode: l.length === 2 ? 'pair' : 'single', langs: l };
    };
    let v = null;
    if (raw && typeof raw === 'object' && Array.isArray(raw.langs) && raw.langs.length) {
      const langs = raw.langs.filter(isCode).slice(0, 2);
      if (langs.length === 2 && langs[0] !== langs[1] && raw.mode !== 'single') v = { mode: 'pair', langs };
      else if (langs.length) v = { mode: 'single', langs: [langs[0]] };
    } else if (typeof raw === 'string') {
      const s = raw.trim();
      if (s === 'dual' || s === 'both') v = pairDefault();
      else if (/[|,]/.test(s)) v = normalize({ mode: 'pair', langs: s.split(/[|,]/).map((x) => x.trim()) }, doc);
      else if (isCode(s)) v = { mode: 'single', langs: [s] };
    }
    if (!v) return null;
    if (doc.length) {
      const keep = v.langs.filter((l) => doc.includes(l));
      if (!keep.length) return pairDefault();
      v = keep.length === 2 ? { mode: v.mode === 'single' ? 'single' : 'pair', langs: v.mode === 'single' ? [keep[0]] : keep } : { mode: 'single', langs: [keep[0]] };
    }
    return v;
  }

  const langsOf = (view, docLangs) => {
    if (view && typeof view === 'object' && Array.isArray(view.langs)) return view.langs.slice();
    const v = normalize(view, docLangs);
    return v ? v.langs : (Array.isArray(docLangs) ? docLangs.slice(0, 2) : LEGACY_PAIR.slice());
  };

  // 持久化 / 遥控 / 旧测试使用的短写法：两种语言的并排叫 dual，其余并排写 a|b，单语写语言代码。
  function token(view, docLangs) {
    const v = normalize(view, docLangs) || normalize('dual', docLangs);
    if (v.mode === 'single') return v.langs[0];
    const doc = Array.isArray(docLangs) ? docLangs : LEGACY_PAIR;
    const first = doc.length >= 2 ? doc.slice(0, 2) : LEGACY_PAIR;
    return v.langs[0] === first[0] && v.langs[1] === first[1] ? 'dual' : v.langs.join('|');
  }

  const same = (a, b) => !!a && !!b && a.mode === b.mode && a.langs.join('|') === b.langs.join('|');
  const cellOf = (row, lang) => (row && row.cells && row.cells[lang]) || null;
  const hasCell = (row, lang) => !!cellOf(row, lang);

  const api = { normalize, langsOf, token, same, cellOf, hasCell };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ViewState = api;
}(typeof window !== 'undefined' ? window : globalThis));
