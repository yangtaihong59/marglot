// 内置插件 drafts（前端）：离线草稿。网络失败时把新批注暂存在 localStorage（读写都 try/catch），
// 恢复后用原请求 ID 补发（不会重复）；顶栏“待发送 n 条”胶囊（插槽 bar-drafts）点击立即重试。
// 核心在保存批注遇到网络失败时调用钩子 offline.add(draft)；没有这个插件时直接报错，不暂存。
(function () {
  'use strict';
  const CHIP = '<button id="draft-chip" class="nv-chip draft-chip bar-chip" type="button" hidden></button>';

  window.Marglot.plugin('drafts', (ctx) => {
    const { $, S, api, prefs, toast } = ctx;
    let memDrafts = [];
    function drafts() {
      const stored = prefs.get('drafts', null);
      return Array.isArray(stored) ? stored : memDrafts;
    }
    function saveDrafts(list) { memDrafts = list; prefs.set('drafts', list); updateDraftChip(); }
    function addDraft(d) { saveDrafts([...drafts().filter((x) => x.rid !== d.rid), d]); }
    function updateDraftChip() {
      const chip = $('#draft-chip');
      if (!chip) return;
      const n = drafts().filter((d) => d.pid === S.pid).length;
      chip.hidden = n === 0;
      chip.textContent = `待发送 ${n} 条`;
      chip.title = '网络失败时暂存在本浏览器的批注；恢复后自动补发（沿用原请求 ID，不会重复），点击立即重试';
    }
    let flushing = false;
    async function flushDrafts() {
      if (flushing || !S.pid) return;
      const mine = drafts().filter((d) => d.pid === S.pid);
      if (!mine.length) return;
      flushing = true;
      let sent = 0;
      try {
        for (const d of mine) {
          try {
            await api(`papers/${d.pid}/annotations`, { method: 'POST', timeoutMs: 15000, body: d.body });
            saveDrafts(drafts().filter((x) => x.rid !== d.rid));
            sent += 1;
          } catch (err) {
            if (err.network) break;  // 还没恢复：下次再试
            saveDrafts(drafts().filter((x) => x.rid !== d.rid));  // 服务端拒绝（如本轮已提交的段落被删）：丢弃并提示
            toast(`暂存批注被服务端拒绝：${err.message}`, true);
          }
        }
      } finally { flushing = false; }
      if (sent) {
        await ctx.loadNotes();
        ctx.rerenderAllNotes();
        toast(`已补发 ${sent} 条暂存批注`);
      }
    }

    return {
      slots: { 'bar-drafts': CHIP },
      mount() {
        $('#draft-chip').addEventListener('click', () => flushDrafts());
        window.addEventListener('online', () => flushDrafts());
        setInterval(() => flushDrafts(), 15000);
      },
      docLoaded() { updateDraftChip(); flushDrafts(); },
      offline: { add: addDraft },
    };
  });
})();
