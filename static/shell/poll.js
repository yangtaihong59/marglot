// 轮询稿件更新（每 20 秒，页面在后台时不查），按各工作区绑定的论文分别查：
//   - 稿件、构建或 Git 状态变了（/version 的签名与窗口载入时不同）：在打开着该文档的窗口顶部出提示条“重新载入”；
//   - 批注被别处改了（统筹回复、另一浏览器）：重新取这篇论文的批注，各窗口重画；有窗口正在写批注时这次先不动。
'use strict';
(function () {
  const env = window.Tiling.env;
  const notesStamp = (d) => d.annotations.length + '|' + d.annotations.map((n) => n.updated_at).sort().pop() + '|' +
    d.rounds.map((r) => r.round + ':' + (r.submitted_at || '')).join(',');

  // 打开着的阅读窗口，按（论文、文档、对比基准）分组：同一份载入结果只查一次签名。
  function docGroups() {
    const groups = new Map();
    for (const w of env.windows()) {
      const i = w.app === 'doc' && w.inst.info();
      if (!i || !i.data) continue;
      const key = `${i.pid}|${i.doc}|${i.base}`;
      if (!groups.has(key)) groups.set(key, { ...i, wins: [] });
      groups.get(key).wins.push(w.inst);
    }
    return [...groups.values()];
  }

  async function checkDoc(g) {
    const q = new URLSearchParams();
    if (g.doc !== 'main') q.set('doc', g.doc);
    if (g.base) q.set('base', g.base);
    const v = await env.api(`papers/${g.pid}/version?${q}`);
    if (v.signature === g.data.signature) return;
    if (g.pid === '_briefs') { env.reloadDoc(g.pid, g.doc); return; }
    for (const inst of g.wins) inst.showBanner('稿件、构建或 Git 状态已更新。', '重新载入', () => env.reloadDoc(g.pid, g.doc));
  }

  // 与本页手里的批注比（正在写批注时这次先不动，下次再比）。
  async function checkNotes(pid) {
    const store = env.review(pid);
    const data = await env.api(`papers/${pid}/annotations`);
    if (notesStamp(data) === notesStamp({ annotations: store.notes, rounds: store.rounds })) return;
    if (!document.querySelector('.note-editor')) await store.refreshNotes();
  }

  async function poll() {
    if (document.hidden) return;
    const docs = docGroups();
    const notePids = new Set(env.papersInUse());
    for (const g of docs) notePids.add(g.pid);
    if (env.windows().some((w) => w.app === 'briefs')) notePids.add('_briefs');
    const jobs = [...docs.map(checkDoc), ...[...notePids].map(checkNotes)];
    await Promise.allSettled(jobs);   // 服务暂不可用时下次再试
  }

  const WAKE_MIN_MS = 3000;
  let lastWake = 0;
  function wakePoll() {
    if (document.hidden) return;
    const now = Date.now();
    if (now - lastWake < WAKE_MIN_MS) return;
    lastWake = now;
    poll();
  }

  document.addEventListener('DOMContentLoaded', () => setInterval(poll, 20000));
  document.addEventListener('visibilitychange', () => { if (!document.hidden) wakePoll(); });
  window.addEventListener('pageshow', (ev) => { if (ev.persisted) wakePoll(); });
  env.poll = poll;   // 测试用：立即查一次
})();
