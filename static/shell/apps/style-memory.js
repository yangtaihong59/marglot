// 写作倾向。只保存所选层，草稿留在当前窗口。
'use strict';
(function () {
  const advice = '建议不超过每层 8 条/每条 60 字，条目越多模型越难照做，建议先合并或删减';
  const length = (s) => Array.from(s.trim()).length;
  const over = (items) => items.length > 8 || items.some((i) => length(i.text) > 60);
  const ids = (s) => s.trim().split(/[，,\s]+/).filter(Boolean).map(Number);
  const label = { paper: '本论文', global: '全局' };

  window.Tiling.app('style', {
    label: '写作倾向', plugin: 'style-memory',
    launchItems: () => [{ label: '写作倾向', hint: '本论文与全局写法', state: {}, single: true }],
    create(host) {
      const { env, tools, body } = host;
      const { esc } = env;
      const head = tools.closest('.win-head');
      head.classList.add('style-head');
      head.querySelector('.win-more').textContent = '▾';
      body.innerHTML = '<div class="app-pane style-pane"></div>';
      const pane = body.firstChild;
      const drafts = new Map();
      let scope = host.state.scope || 'paper', pid, data, version = 0, busy = false, dead = false;
      const key = () => pid + '/' + scope;
      const path = () => 'papers/' + encodeURIComponent(pid) + '/style';
      const lookup = (id) => data[scope].items.find((i) => i.id === id);
      const current = (v) => !dead && version === v && pid === env.paper();
      const missed = (draft) => draft && draft.rev !== data[scope].rev;

      function message(text) {
        pane.querySelector('.sm-error').textContent = text;
      }
      async function load(error = '') {
        const v = ++version;
        if (pid !== env.paper()) {
          pid = env.paper();
          data = null;
          tools.replaceChildren();
          host.setTitle('写作倾向');
          pane.textContent = pid ? '正在读取倾向…' : '先在工作区打开一篇论文。';
        }
        if (!pid) return;
        host.setTitle('写作倾向 · ' + env.paperName(pid));
        try {
          const fresh = await env.api(path());
          if (!current(v)) return;
          if (!error && data && data.paper.rev === fresh.paper.rev && data.global.rev === fresh.global.rev) return;
          data = fresh;
          render();
          if (error) message(error);
        } catch (e) {
          if (current(v)) {
            if (data) message(e.message);
            else pane.textContent = e.message + '。修正后重新聚焦窗口。';
          }
        }
      }
      function row(item, index) {
        const refs = item.sources.map((ref) => scope === 'paper'
          ? `<button class="link" data-source="${ref}">#${ref}</button>`
          : `<span class="sm-path">${esc(ref.paper)} #${ref.id}</span>`).join(' ');
        const command = (act, name, disabled = false) =>
          `<button class="btn ghost" data-act="${act}" ${disabled ? 'disabled' : ''}>${name}</button>`;
        return `<article class="sm-row" data-id="${item.id}"><span class="sm-order">${index + 1}</span>` +
          `<div><button class="sm-text" data-act="edit" title="编辑倾向">${esc(item.text)}</button>` +
          `<div class="sm-meta">${item.locked ? '<span class="sm-lock">已锁定</span>' : ''}` +
          `<span>来源 ${refs}</span><span>${esc(item.by)}</span></div></div>` +
          `<details><summary aria-label="第 ${index + 1} 条操作" title="条目操作">⋯</summary><div>` +
          command('up', '上移', index === 0) + command('down', '下移', index + 1 === data[scope].items.length) +
          (item.locked ? command('unlock', '解锁') : command('lock', '锁定')) +
          (scope === 'paper' ? command('promote', '提升为全局') : '') + command('delete', '删除') + '</div></details></article>';
      }
      function editor(draft) {
        const changed = missed(draft);
        const saved = draft.id && lookup(draft.id);
        return '<form class="sm-edit">' +
          (changed ? `<p class="sm-warning">版本冲突，请核对新版。${draft.id ? esc(saved ? saved.text : '原条目已删除') : ''}</p>` : '') +
          `<textarea rows="3" aria-label="倾向文字" placeholder="写一条适用条件和具体写法">${esc(draft.text)}</textarea>` +
          '<div class="sm-fields"><label>来源批注 <input aria-label="来源批注号" placeholder="1–3 个编号，空格分隔" value="' +
          esc(draft.refs) + '"></label><button class="btn" type="button" data-act="verify">核对原文</button></div>' +
          (scope === 'global' && draft.id ? '<small>留空保留原来源，填写则用本论文批注替换。</small>' : '') +
          '<div class="sm-check"></div><div class="sm-fields"><span class="sm-count"></span>' +
          '<button type="button" class="btn ghost" data-act="cancel">取消</button>' +
          `<button class="btn primary" ${changed && draft.id && !saved ? 'disabled' : ''}>保存并锁定</button></div></form>`;
      }
      function count() {
        const n = length(drafts.get(key()).text);
        const span = pane.querySelector('.sm-count');
        span.textContent = n + '/60 字';
        span.classList.toggle('sm-warning', n > 60);
      }
      function render() {
        const draft = drafts.get(key());
        tools.innerHTML = '<div class="seg" aria-label="倾向范围">' + Object.keys(label).map((s) => {
          const items = data[s].items;
          return `<button data-scope="${s}" aria-pressed="${scope === s}" class="${over(items) ? 'sm-warning' : ''}">` +
            `${label[s]} <span>${items.length}/8</span></button>`;
        }).join('') + '</div><button class="ib sm-add" title="新增倾向" aria-label="新增倾向">＋</button>';
        tools.querySelector('.sm-add').disabled = !!draft;
        const items = data[scope].items;
        let html = '<div class="sm-error" role="alert"></div><div class="sm-context"></div>';
        if (scope === 'global') html += '<p class="muted">对所有仓库生效。同一句只显示一次，冲突时按论文层执行。</p>';
        if (over(items)) html += `<p class="sm-warning">${advice}。</p>`;
        if (draft && (!draft.id || !lookup(draft.id))) html += editor(draft);
        if (!items.length && !draft) html += '<p class="muted">还没有倾向。点 ＋ 新增，用已回复的作者批注作依据。</p>';
        html += items.map((item, i) => draft && draft.id === item.id ? editor(draft) : row(item, i)).join('');
        pane.innerHTML = html;
        if (draft) count();
      }
      function edit(item) {
        if (drafts.has(key())) return message('请先保存或取消当前编辑。');
        drafts.set(key(), { rev: data[scope].rev, id: item?.id, text: item?.text || '',
          refs: item && scope === 'paper' ? item.sources.join(' ') : '' });
        render();
        pane.querySelector('textarea').focus();
      }
      function switchTo(s) {
        scope = s;
        host.save();
        render();
      }
      tools.onclick = (e) => {
        const button = e.target.closest('button');
        if (!button || busy) return;
        if (button.dataset.scope) switchTo(button.dataset.scope);
        else edit();
      };
      function sourceText(n) {
        const flags = [n.closed ? '已接受' : '未接受', n.revised && '有追问', n.declined && '未采纳'].filter(Boolean);
        return `#${n.id} · 第 ${n.round} 轮 · ${flags.join(' · ')}\n${n.text}\n回复　${n.reply}`;
      }
      async function verify() {
        const output = pane.querySelector('.sm-check');
        const refs = ids(drafts.get(key()).refs);
        if (!refs.length || refs.length > 3) { output.textContent = '请填 1–3 个批注号'; return; }
        try {
          const notes = await Promise.all(refs.map((id) => env.api(path() + '/sources?id=' + id)));
          if (output.isConnected && refs.join() === ids(drafts.get(key()).refs).join()) output.textContent = notes.map(sourceText).join('\n\n');
        } catch (e) { output.textContent = e.message; }
      }
      async function showSource(id) {
        const v = version;
        try {
          const store = env.review(pid);
          await store.loadNotes();
          if (!current(v)) return;
          const source = await env.api(path() + '/sources?id=' + id);
          if (!current(v)) return;
          const doc = await env.loadDocument(pid, source.doc);
          if (!current(v)) return;
          if (!doc.rows.some((r) => r.id === source.para_id)) {
            pane.querySelector('.sm-context').textContent = sourceText(source);
            return;
          }
          env.showDoc(pid, source.doc, null);
          env.whenDoc(pid, source.doc, ({ win }) => {
            if (!current(v)) return;
            win.part('notes').show(source.root);
            const child = win.root.querySelector(`.note-child[data-cid="${id}"]`);
            if (child) { child.scrollIntoView({ block: 'nearest' }); win.flash(child); }
          });
        } catch (e) { if (current(v)) message(e.message); }
      }

      async function save(op) {
        const dest = op.action === 'promote' ? 'global' : scope;
        const after = data[dest].items.filter((i) => i.id !== op.id || dest !== scope || !['edit', 'delete'].includes(op.action));
        if (op.action === 'promote') after.push(lookup(op.id));
        if (op.text !== undefined) after.push(op);
        if (after.length <= 30 && !after.some((i) => length(i.text) > 200) && over(after)) {
          if (!confirm(advice + '。仍要保存？')) return;
          op.over_limit = true;
        }
        const v = ++version, k = key();
        const controls = [...pane.querySelectorAll('button, input, textarea'), ...tools.querySelectorAll('button')].filter((b) => !b.disabled);
        busy = true;
        controls.forEach((b) => b.disabled = true);
        let error = '';
        try {
          await env.api(path(), { method: 'POST', body: { scope, rev: data[scope].rev, ...op } });
          if (['add', 'edit'].includes(op.action)) drafts.delete(k);
        } catch (e) { error = e.message; }
        if (current(v)) await load(error);
        busy = false;
        controls.forEach((b) => b.disabled = false);
        if (!error && op.action === 'promote' && current(v + 1)) {
          env.toast('已复制，保留论文原条。', false, { label: '查看全局', run: () => { if (current(v + 1)) switchTo('global'); } });
        }
      }
      pane.oninput = (e) => {
        const draft = drafts.get(key());
        if (e.target.matches('textarea')) { draft.text = e.target.value; count(); }
        else { draft.refs = e.target.value; pane.querySelector('.sm-check').textContent = ''; }
      };
      pane.onsubmit = (e) => {
        e.preventDefault();
        if (busy) return;
        const d = drafts.get(key());
        if (missed(d) && !confirm('已核对新版，确定按当前输入保存？')) return;
        const op = { action: d.id ? 'edit' : 'add', id: d.id, text: d.text };
        if (!d.id || scope === 'paper' || d.refs.trim()) op.sources = ids(d.refs);
        save(op);
      };
      pane.onclick = (e) => {
        const button = e.target.closest('button');
        if (!button || busy) return;
        if (button.dataset.source) return showSource(+button.dataset.source);
        const action = button.dataset.act;
        if (!action) return;
        if (action === 'cancel') { drafts.delete(key()); render(); return; }
        if (action === 'verify') return verify();
        const item = lookup(+button.closest('article').dataset.id);
        if (action === 'edit') return edit(item);
        if (drafts.has(key())) return message('请先保存或取消当前编辑。');
        if (action === 'delete' && !confirm(`删除${label[scope]}倾向「${item.text}」？`)) return;
        if (action === 'promote' && !confirm(`「${item.text}」将跨仓库生效，保留论文原条。确认提升为全局？`)) return;
        if (action === 'unlock' && !confirm('解锁后，获授权的 Agent 可以修改此条。确认解锁？')) return;
        const index = data[scope].items.indexOf(item);
        if (action === 'up' || action === 'down') return save({ action: 'move', id: item.id, to: index + (action === 'up' ? 0 : 2) });
        save({ action, id: item.id });
      };
      const off = env.on('focus', (id) => { if (pid !== env.paper() || (id === host.id && !busy)) load(); });
      load();
      return {
        open: () => load(), serialize: () => ({ scope }), dirty: () => drafts.size > 0,
        destroy: () => { dead = true; off(); },
      };
    },
  });
})();
