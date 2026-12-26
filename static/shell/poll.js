// 每 20 秒检查各工作区的稿件。论文只在收到整批同步信号后自动载入；简报与批注沿用原有更新方式。
'use strict';
(function () {
  const env = window.Tiling.env;
  const notesStamp = (d) => d.annotations.length + '|' + d.annotations.map((n) => n.updated_at).sort().pop() + '|' +
    d.rounds.map((r) => r.round + ':' + (r.submitted_at || '')).join(',');

  // 同一论文、文档、对比基准的窗口共用一次签名检查；各自保留位置和草稿。
  function docGroups() {
    const groups = new Map();
    for (const w of env.windows()) {
      const i = w.app === 'doc' && w.inst.info();
      if (!i || !i.data) continue;
      const key = `${i.pid}|${i.doc}|${i.base}`;
      if (!groups.has(key)) groups.set(key, { ...i, wins: [] });
      groups.get(key).wins.push({ inst: w.inst, data: i.data });
    }
    return [...groups.values()];
  }

  async function checkDoc(g) {
    const q = new URLSearchParams();
    if (g.doc !== 'main') q.set('doc', g.doc);
    if (g.base) q.set('base', g.base);
    const v = await env.api(`papers/${g.pid}/version?${q}`);
    if (g.pid === '_briefs') {
      if (g.wins.some(({ data }) => v.signature !== data.signature)) env.reloadDoc(g.pid, g.doc);
      return;
    }
    await Promise.all(g.wins.map(({ inst, data }) => inst.syncPublished(v, data)));
  }

  // 与本页手里的批注比（正在写批注时这次先不动，下次再比）。
  async function checkNotes(pid) {
    const store = env.review(pid);
    const data = await env.api(`papers/${pid}/annotations`);
    if (notesStamp(data) === notesStamp({ annotations: store.notes, rounds: store.rounds })) return;
    if (!document.querySelector('.note-editor')) await store.refreshNotes();
  }

  let pending;
  function poll() {
    if (document.hidden || pending) return pending;
    const docs = docGroups();
    const notePids = new Set(env.papersInUse());
    for (const g of docs) notePids.add(g.pid);
    if (env.windows().some((w) => w.app === 'briefs')) notePids.add('_briefs');
    const jobs = [...docs.map(checkDoc), ...[...notePids].map(checkNotes)];
    pending = Promise.allSettled(jobs).finally(() => { pending = null; });  // 服务暂不可用时下次再试
    return pending;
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
