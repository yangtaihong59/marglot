// 单段文字的提交卡片。外层表单负责保存、重试和草稿，组件只管输入和按键。
'use strict';
(function () {
  // 不支持 field-sizing 的浏览器也要在回填、换行和窗宽变化时重新测量。
  function autoSize(input) {
    if (CSS.supports('field-sizing', 'content')) return;
    function fit() {
      const top = input.scrollTop;
      input.style.height = 'auto';
      input.style.height = input.scrollHeight + 'px';
      input.scrollTop = top;
    }
    let width;
    new ResizeObserver(() => {
      if (width === input.clientWidth) return;
      width = input.clientWidth;
      fit();
    }).observe(input);
    input.addEventListener('input', fit);
    fit();
  }

  window.Composer = function Composer(form, { label, placeholder, action, value = '', required = true, cancel }) {
    const card = document.createElement('div');
    card.className = 'composer';
    const path = action === '发送' ? 'M10 16V4 M4 10l6-6 6 6' : 'M3.5 10l4.5 4.5 8.5-9';
    card.innerHTML = '<textarea name="text" rows="1"></textarea>' +
      '<div class="composer-bar"><span class="composer-hint"></span>' +
      '<button type="button" class="btn ghost composer-cancel" title="取消（Esc）">取消</button>' +
      '<button type="submit" class="btn primary">' +
      '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" ' +
      `stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></button></div>`;
    const input = card.querySelector('textarea');
    const hint = card.querySelector('.composer-hint');
    const submit = card.querySelector('[type=submit]');
    const dismiss = card.querySelector('.composer-cancel');
    input.setAttribute('aria-label', label);
    input.placeholder = placeholder;
    input.defaultValue = value;
    input.required = required;
    hint.textContent = `Enter ${action} · Shift+Enter 换行`;
    hint.title = hint.textContent + ' · Esc 取消';
    input.setAttribute('aria-description', hint.title);
    submit.title = `${action}（Enter）`;
    submit.setAttribute('aria-label', submit.title);
    form.appendChild(card);
    autoSize(input);

    dismiss.addEventListener('click', cancel);
    card.addEventListener('keydown', (ev) => {
      if (ev.isComposing || ev.keyCode === 229) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        dismiss.click();
      } else if (ev.target === input && ev.key === 'Enter' && !ev.shiftKey && !ev.altKey) {
        ev.preventDefault();
        if (!submit.disabled) form.requestSubmit();
      }
    });
    const sync = () => { submit.disabled = dismiss.disabled || (required && !input.value.trim()); };
    input.addEventListener('input', sync);
    sync();
    return input;
  };
})();
