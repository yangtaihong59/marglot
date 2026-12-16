// 插件按来源登记可用操作。只共享交互和卡片结构，锚点、业务状态与写入结果由来源解释。
'use strict';
(function () {
  const sources = new Map();
  const esc = window.Tiling.env.esc;
  const statusNames = Object.freeze({ open: '待处理', replied: '待确认', closed: '已完结' });
  const labels = { close: '完结', reopen: '撤回完结', followup: '追问', reply: '回复', edit: '编辑', delete: '删除' };

  function register(source, { owner, actions }) {
    if (owner && !window.Tiling.env.plugins.has(owner)) return null;
    if (!/^[a-z][a-z0-9-]*$/.test(source) || sources.has(source)) throw new Error('无效或重复的批注来源：' + source);
    const allowed = new Set(actions);
    // 各槽的 HTML 由渲染方构造。普通文本（含回复原文）在此转义。
    function frame({ id, style, head, body, footer, headClass = '', bodyClass = '', footerClass = '', focusable = false }) {
      return `<article class="review-card ${esc(style)}" data-source="${source}" data-mode="read" data-id="${esc(String(id))}"${focusable ? ' tabindex="0"' : ''}>
        <header class="review-head ${headClass}">${head}</header>
        <div class="review-body ${bodyClass}">${body}</div>
        <footer class="review-actions ${footerClass}">${footer}</footer>
      </article>`;
    }
    function history(entries, describe) {
      return (entries || []).map((entry) => {
        const { label, text, meta, reply = '', style = '' } = describe(entry);
        if (meta) return `<div class="review-entry ${esc(style)}" data-cid="${esc(entry.id)}">${meta}<div class="note-text">${esc(text)}</div>${reply}</div>`;
        return text ? `<p class="review-entry ${esc(style)}"><b>${esc(label)}</b> ${esc(text)}</p>` : '';
      }).join('');
    }
    function button(action, { label = labels[action], style = '', title = '', data = {} } = {}) {
      if (!allowed.has(action)) throw new Error('未登记的批注操作：' + action);
      return window.Tiling.env.ui.button({
        label, title, plain: true, className: style, data: { ...data, noteAction: action },
      }).outerHTML;
    }
    // 处理函数仅属于当前窗口。无需全局监听，不用 DOM 字段查找任意对象方法。
    function bind(handlers) {
      const routes = new Map(Object.entries(handlers));
      for (const name of routes.keys()) if (!allowed.has(name)) throw new Error('未登记的批注操作：' + name);
      return (target, item, context) => {
        if (sources.get(source) !== kit) return false;
        const btn = target.closest('button[data-note-action]');
        const card = btn?.closest('article.review-card');
        if (!item || !card || card.dataset.source !== source || card.dataset.id !== String(item.id)) return false;
        const run = routes.get(btn.dataset.noteAction);
        if (!run) return false;
        if (!btn.disabled) run(item, btn, card, context);
        return true;
      };
    }
    function compose(form, mode, options) {
      form.classList.add('review-card');
      form.dataset.source = source;
      form.dataset.mode = mode;
      return window.Tiling.env.ui.composer(form, options);
    }
    function replyHtml(note) {
      if (!note.reply && !note.declined) return '';
      const by = note.reply_by ? esc(note.reply_by) + ' ' : '';
      const label = note.declined ? '<span class="tagchip">未采纳</span>' : '';
      const reply = note.reply || '';
      const long = reply.length > 140;
      return `<div class="note-reply${long ? ' clamp' : ''}"><span class="reply-preview"><span class="who">${by}回复</span>${label}${esc(reply)}</span></div>` +
        (long ? '<button class="link reply-more" type="button">展开回复</button>' : '');
    }
    function expand(more) {
      const clamped = more.previousElementSibling.classList.toggle('clamp');
      more.textContent = clamped ? '展开回复' : '收起回复';
    }
    function tools(edit = true, remove = true) {
      if (!edit && !remove) return '';
      return `<span class="note-tools">${edit ? button('edit', { style: 'link act-edit' }) : ''}${remove ? button('delete', { style: 'link danger act-delete' }) : ''}</span>`;
    }
    function judgement() {
      return button('close', { label: '接受', style: 'btn small act-accept', title: '接受并完结整串批注' }) +
        button('followup', { label: '再改', style: 'btn small act-redo', title: '追问或要求再改：作为这条批注的子回复，状态回到待处理' });
    }
    function read({ id, status, label, style = '', meta, tools, origin = '', quote, text, replies = '', footer, focusable }) {
      return frame({
        id, style: `note note-frame st-${status} ${style}`, focusable,
        headClass: 'note-meta', bodyClass: 'note-body', footerClass: 'note-actions',
        head: `<span class="chip st-${status}">${esc(label || statusNames[status] || status)}</span>${meta}<span class="grow"></span>${tools}`,
        body: origin + (quote ? `<blockquote>${esc(quote)}</blockquote>` : '') +
          `<div class="note-text">${esc(text)}</div>${replies}`, footer,
      });
    }
    function editor(form, { editing, number, value, quote, where, paras = [], cancel }) {
      form.classList.add('note-editor', 'note-frame');
      const span = !editing && paras.length > 1 ? `<div class="ed-span">跨 ${paras.length} 段：${esc(paras.join('、'))}</div>` : '';
      const context = span + (quote ? `<blockquote class="ed-quote" title="引文（选中的文字）">${esc(quote)}</blockquote>` : '');
      const title = editing ? '编辑批注' + (number ? ' #' + esc(String(number)) : '') : '新批注';
      form.innerHTML = `<div class="ed-head sheet-grab"><div class="ed-title">${title}${where ? `<span class="ed-sub">${esc(where)}</span>` : ''}</div></div>` +
        (context ? `<div class="note-body">${context}</div>` : '');
      return compose(form, editing ? 'edit' : 'new', {
        label: '批注内容', placeholder: '写批注…', action: '保存', value, cancel,
      });
    }
    function followup(form, { cancel }) {
      return compose(form, 'reply', { label: '追问内容', placeholder: '继续追问或说明还要怎么改…', action: '发送', cancel });
    }
    function transition(env, pid, id, action, target = {}, revision, text) {
      if (sources.get(source) !== kit || !allowed.has(action) || !['close', 'reopen', 'delete', 'edit'].includes(action)) throw new Error('不支持此状态操作');
      return env.api(`papers/${encodeURIComponent(pid)}/notes`, {
        method: 'POST', body: { source, action, id, target, revision, text },
      });
    }
    const unregister = () => { if (sources.get(source) === kit) sources.delete(source); };
    const kit = Object.freeze({ frame, read, tools, judgement, replyHtml, expand, editor, followup, history, button, compose, bind, transition, unregister });
    sources.set(source, kit);
    return kit;
  }
  window.NoteCards = Object.freeze({ statusNames, register, get: (source) => sources.get(source) });
})();
