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
    function transition(env, pid, id, action, target = {}) {
      if (sources.get(source) !== kit || !allowed.has(action) || !['close', 'reopen'].includes(action)) throw new Error('不支持此状态操作');
      return env.api(`papers/${encodeURIComponent(pid)}/notes`, {
        method: 'POST', body: { source, action, id, target },
      });
    }
    const unregister = () => { if (sources.get(source) === kit) sources.delete(source); };
    const kit = Object.freeze({ frame, history, button, compose, bind, transition, unregister });
    sources.set(source, kit);
    return kit;
  }
  window.NoteCards = Object.freeze({ statusNames, register, get: (source) => sources.get(source) });
})();
