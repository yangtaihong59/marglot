// 离线草稿（插件 drafts）：保存新批注遇到网络失败时，文档窗口经 env.drafts.add 把请求
// 暂存在本浏览器（偏好键 drafts）；网络恢复、每 15 秒或点顶栏“待发送 n 条”时用原请求 ID 补发（服务端按请求 ID 去重）。
// 顶栏计数是当前工作区论文的草稿；补发时各论文的草稿都发。插件未启用时 env.drafts 不存在，网络失败直接报错。
'use strict';
(function () {
  const env = window.Tiling.env;
  if (!env.plugins.has('drafts')) return;
  const chip = () => document.getElementById('draft-chip');
  let memDrafts = [];   // 浏览器禁用存储时只存在内存里

  function drafts() {
    const stored = env.prefs.get('drafts', null);
    return Array.isArray(stored) ? stored : memDrafts;
  }
  function saveDrafts(list) {
    memDrafts = list;
    env.prefs.set('drafts', list);
    updateChip();
  }
  function add(draft) { saveDrafts([...drafts().filter((x) => x.rid !== draft.rid), draft]); }

  function updateChip() {
    const pid = env.paper();
    const n = drafts().filter((d) => d.pid === pid).length;
    chip().hidden = n === 0;
    chip().textContent = `待发送 ${n} 条`;
    chip().title = '网络失败时暂存在本浏览器的批注；恢复后自动补发（沿用原请求 ID，不会重复），点击立即重试';
  }

  // 逐条补发：网络仍不通就停下等下次；服务端拒绝（如所在段落已删）的丢弃并提示。
  let flushing = false;
  async function flush() {
    if (flushing || !drafts().length) return;
    flushing = true;
    const sent = new Set();
    try {
      for (const d of drafts()) {
        try {
          await env.api(`papers/${d.pid}/annotations`, { method: 'POST', timeoutMs: 15000, body: d.body });
          sent.add(d.pid);
        } catch (err) {
          if (err.network) break;
          env.toast(`暂存批注被服务端拒绝：${err.message}`, true);
        }
        saveDrafts(drafts().filter((x) => x.rid !== d.rid));
      }
    } finally { flushing = false; }
    for (const pid of sent) await env.review(pid).refreshNotes();
    if (sent.size) env.toast('已补发暂存的批注');
  }

  env.drafts = { add };
  document.addEventListener('DOMContentLoaded', () => {
    chip().addEventListener('click', flush);
    window.addEventListener('online', flush);
    setInterval(flush, 15000);
    env.on('focus', updateChip);     // 换工作区、换论文时计数跟着变
    env.on('progress', updateChip);  // 文档窗口载入完（启动时）
    flush();
  });
})();
