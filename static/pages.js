// 内置插件 pages（前端）：顶栏页数胶囊（插槽 bar-status）与“信息”里的页数一行。
// 后端插件 pages 经钩子 document.payload 给 /document 响应加 pages 字段。
(function () {
  'use strict';
  const CHIP = '<span id="pages-chip" class="pages-chip bar-chip" hidden></span>';

  window.Marglot.plugin('pages', (ctx) => {
    const { $, S, LANG_NAME } = ctx;

    function pagesLine() {
      const pg = S.doc.pages;
      if (pg && S.docId !== 'main') {
        const n = pg.current[pg.lang || 'en'].main;
        return n == null ? '页数 –' : `页数 ${n}` + (pg.limit ? `/${pg.limit}` : '');
      }
      if (!pg || pg.current.en.main == null) return '页数 –';
      const d = pg.delta && pg.delta['en.main'];
      return `页数 正文 ${pg.current.en.main}/${pg.limit}（余量 ${pg.margin}）` + (d === undefined ? '' : ` · 较上轮 ${d > 0 ? '+' : ''}${d}`) +
        (pg.current.en.supp != null ? ` · 补充 ${pg.current.en.supp}` : '');
    }

    function renderPages() {
      const chip = $('#pages-chip');
      const pg = S.doc.pages;
      if (!chip || !pg) return;
      const en = pg.current.en;
      const zh = pg.current.zh;
      if (S.docId !== 'main') {
        const lang = pg.lang || 'en';
        const n = pg.current[lang].main;
        if (n == null) { chip.hidden = true; return; }
        chip.hidden = false;
        const d = pg.delta && pg.delta[lang + '.main'];
        chip.textContent = pg.limit ? `${n}/${pg.limit} 页` : `${n} 页`;
        chip.classList.toggle('over', pg.margin != null && pg.margin < 0);
        chip.classList.toggle('tight', pg.margin != null && pg.margin >= 0 && pg.margin <= 0.5);
        chip.title = `${LANG_NAME[lang] || lang}稿 ${n} 页` + (pg.limit ? `，上限 ${pg.limit} 页` : '') +
          (d === undefined ? '' : `（较上轮 ${d > 0 ? '+' : ''}${d}）`) +
          (lang === 'en' && zh.main != null ? `\n中文稿 ${zh.main} 页` : '');
        return;
      }
      if (en.main == null) { chip.hidden = true; return; }
      const fmt = (n) => (n == null ? '–' : n);
      const delta = (key) => {
        const d = pg.delta && pg.delta[key];
        return d === undefined ? '' : (d === 0 ? '（与上轮持平）' : `（较上轮 ${d > 0 ? '+' : ''}${d}）`);
      };
      const margin = pg.margin;
      chip.hidden = false;
      chip.textContent = `${en.main}/${pg.limit} 页`;  // 补充材料与中文稿页数在悬停说明里
      chip.classList.toggle('over', margin < 0);
      chip.classList.toggle('tight', margin >= 0 && margin <= 0.5);
      chip.title = `英文稿正文 ${en.main} 页，上限 ${pg.limit} 页，` + (margin >= 0 ? `余量 ${margin} 页` : `超出 ${-margin} 页`) + `${delta('en.main')}\n` +
        `英文补充材料 ${fmt(en.supp)} 页${delta('en.supp')}\n中文稿正文 ${fmt(zh.main)} 页${delta('zh.main')}，补充 ${fmt(zh.supp)} 页${delta('zh.supp')}\n` +
        (pg.previous ? '“上轮”为上一轮提交时的 PDF 页数' : '尚无上一轮的页数记录（提交下一轮时开始记录）');
    }

    return {
      slots: { 'bar-status': CHIP },
      metaLines: () => [pagesLine()],
      header: renderPages,
    };
  });
})();
