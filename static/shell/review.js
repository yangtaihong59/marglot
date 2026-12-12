// 每篇论文一份的审阅数据（批注、轮次、逐文档的已读记录），同一论文的所有文档窗口共用。
// 数据有变化时发壳内事件 'review'（{ pid, kind: 'notes' | 'reads', doc }），各窗口与顶栏据此重画，
// 所以同一段在两个窗口里的批注与已读总是一致。数据走 /annotations 与 /reads。
'use strict';
(function () {
  const stores = new Map();
  const statusNames = Object.freeze({ open: '待处理', replied: '待确认', closed: '已完结' });
  const displayStatus = (note) => note.awaiting_human ? 'replied' : note.status;

  function of(pid, env) {
    if (!stores.has(pid)) stores.set(pid, createStore(pid, env));
    return stores.get(pid);
  }

  function createStore(pid, env) {
    const store = {
      pid,
      notes: [],        // 全部文档的批注（含追问）
      rounds: [],
      reads: new Map(), // 文档 → { 段落编号: 已读记录 }
    };
    let notesLoad = null;
    const readsLoad = new Map();
    const docQuery = (doc) => (doc && doc !== 'main' ? 'doc=' + encodeURIComponent(doc) : '');

    // ---- 批注
    async function fetchNotes() {
      const data = await env.api(`papers/${pid}/annotations`);
      store.notes = data.annotations;
      store.rounds = data.rounds;
    }
    store.loadNotes = () => { if (!notesLoad) notesLoad = fetchNotes().catch((err) => { notesLoad = null; throw err; }); return notesLoad; };
    // 写操作之后：重新取一次并通知所有窗口。
    store.refreshNotes = async () => {
      notesLoad = fetchNotes();
      await notesLoad;
      env.emit('review', { pid, kind: 'notes' });
    };
    store.notesOf = (doc) => store.notes.filter((n) => (n.doc || 'main') === doc);
    store.roundOf = (number) => store.rounds.find((r) => r.round === number);
    // 本轮：第一个未提交的轮次。
    store.currentRound = () => store.rounds.find((r) => !r.submitted_at) || null;
    store.editable = (note) => { const r = store.roundOf(note.round); return !r || !r.submitted_at; };

    store.pending = (doc) => {
      const roots = store.notesOf(doc).filter((n) => !n.parent_id);
      return {
        open: roots.filter((n) => displayStatus(n) === 'open' && !store.editable(n)).length,
        replied: roots.filter((n) => displayStatus(n) === 'replied').length,
      };
    };

    // ---- 已读（按文档）
    store.loadReads = (doc) => {
      if (!readsLoad.has(doc)) {
        readsLoad.set(doc, env.api(`papers/${pid}/reads?${docQuery(doc)}`)
          .then((d) => { store.reads.set(doc, d.reads); })
          .catch((err) => { readsLoad.delete(doc); throw err; }));
      }
      return readsLoad.get(doc);
    };
    store.readsOf = (doc) => store.reads.get(doc) || {};
    store.setRead = async (doc, row, read) => {
      const data = await env.api(`papers/${pid}/reads?${docQuery(doc)}`, {
        method: 'PUT',
        body: { para_id: row.id || row.key, read, zh_sha: row.zh && row.zh.sha, en_sha: row.en && row.en.sha },
      });
      store.reads.set(doc, data.reads);
      env.emit('review', { pid, kind: 'reads', doc });
    };
    return store;
  }

  window.Review = Object.freeze({ of, statusNames, displayStatus });
})();
