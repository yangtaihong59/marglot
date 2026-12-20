// 每篇论文一份的审阅数据（批注、轮次、逐文档的已读记录），同一论文的所有阅读窗口共用。
// 数据有变化时发壳内事件 'review'（{ pid, kind: 'notes' | 'reads', doc }），各窗口与顶栏据此重画，
// 所以同一段在两个窗口里的批注与已读总是一致。数据走 /annotations 与 /reads。
'use strict';
(function () {
  const stores = new Map();
  const { statusNames } = window.NoteCards;
  const displayStatus = (note) => note.awaiting_human ? 'replied' : note.status;

  const isSuperseded = (n) => n.kind === 'decision' && Boolean(n.meta?.superseded_by);
  function reopenButton(note, extra = '') {
    if (note.status !== 'closed' || isSuperseded(note)) return '';
    return window.Tiling.env.ui.noteCards.get('doc').button('reopen', {
      style: `btn small act-reopen ${extra}`, data: { id: note.id }, title: '撤回整串批注的完结，保留原回复与追问',
    });
  }

  // 阅读与批注列表共用正文顺序。跨段优先原锚点，其次用仍在的段落，全部删除的排在文末。
  function orderedRoots(notes, rows) {
    const order = new Map(rows.filter((r) => !r.deleted).map((r, i) => [r.id || r.key, i]));
    const position = (n) => order.get(n.anchor) ?? rows.length;
    return notes.filter((n) => !n.parent_id).map((n) => ({
      ...n, anchor: order.has(n.para_id) ? n.para_id : n.para_ids.find((pid) => order.has(pid)),
    })).sort((a, b) => position(a) - position(b) || a.id - b.id);
  }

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
      marking: new Set(), // 正在全文标记的文档，同一文档的其他窗口也防止重复提交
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
      notesLoad = null;
      await store.loadNotes();
      env.emit('review', { pid, kind: 'notes' });
    };
    // 同一批注提交期间，其他阅读窗口和列表也不重复发送请求。
    const changing = new Set();
    store.setThreadClosed = async (id, closed, button) => {
      if (changing.has(id)) return;
      changing.add(id);
      button.disabled = true;
      try {
        const result = await window.Tiling.env.ui.noteCards.get('doc').transition(env, pid, id, closed ? 'close' : 'reopen');
        await store.refreshNotes();
        env.activity.notify(pid, result, closed ? '批注已完结' : '已撤回完结');
      } catch (err) {
        env.toast(err.message, true);
      } finally {
        changing.delete(id);
        button.disabled = false;
      }
    };
    store.notesOf = (doc) => store.notes.filter((n) => (n.doc || 'main') === doc);
    store.roundOf = (number) => store.rounds.find((r) => r.round === number);
    // 本轮：第一个未提交的轮次。
    store.currentRound = () => store.rounds.find((r) => !r.submitted_at) || null;
    store.editable = (note) => { const r = store.roundOf(note.round); return !r || !r.submitted_at; };

    store.pending = (doc) => {
      const roots = store.notesOf(doc).filter((n) => !n.parent_id);
      return {
        open: roots.filter((n) => displayStatus(n) === 'open' && (pid === '_briefs' || !store.editable(n))).length,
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
    const readItem = (row, read) => ({ para_id: row.id || row.key, read, shas: Object.fromEntries(Object.entries(row.cells || {}).map(([l, c]) => [l, c?.sha ?? null])) });
    async function putReads(doc, body) {
      const data = await env.api(`papers/${pid}/reads?${docQuery(doc)}`, { method: 'PUT', body });
      store.reads.set(doc, data.reads);
      env.emit('review', { pid, kind: 'reads', doc, batch: !!body.items });
      return data.previous;
    }
    store.setRead = (doc, row, read) => putReads(doc, readItem(row, read));
    store.markAll = async (doc, rows) => {
      const items = rows.map((row) => readItem(row, true));
      const previous = await putReads(doc, { items });
      const undo = items.map(({ para_id }) => previous[para_id]
        ? { para_id, restore: previous[para_id] } : { para_id, read: false });
      return () => putReads(doc, { items: undo });
    };
    return store;
  }

  window.Review = Object.freeze({ of, statusNames, displayStatus, orderedRoots, isSuperseded, reopenButton });
})();
