// 内置插件 shortcuts-help（前端）：设置里的“快捷键”一节（插槽 settings-section）、设置标题栏的“快捷键”按钮
// （插槽 settings-head）与 ? 键。条目来自核心（ctx.keyHelp）与各插件声明的 keyHelp，按 order 排在一起；
// 旧写法的插件仍可把 <dt>/<dd> 放进本节末尾的 keys 插槽。插件关闭时这些界面都不存在，快捷键本身照常可用。
(function () {
  'use strict';
  const NOTE = '自动隐藏开启时，向下滚动顶栏收起，向上滚动或鼠标移到页面顶端时出现。以上设置保存在本浏览器。';

  window.Marglot.plugin('shortcuts-help', (ctx) => {
    const { $, keyHelp, openSettings } = ctx;
    const OWN = { order: 80, keys: '<kbd>?</kbd>', text: '显示快捷键' };

    // 按 order 排（同 order 保持声明顺序）；条目里的 keys 是 <dt> 的 HTML（插件自己写的 <kbd>），text 按纯文本转义。
    function section() {
      const entries = [...keyHelp(), OWN].map((e, i) => ({ ...e, i })).sort((a, b) => a.order - b.order || a.i - b.i);
      const items = entries.map((e) => `<dt>${e.keys}</dt><dd>${ctx.esc(e.text)}</dd>`).join('\n      ');
      return `<section data-section="keys"><h4>快捷键</h4>
    <dl class="keys">
      ${items}
      <template data-slot="keys"></template>
    </dl>
    <p class="set-note">${NOTE}</p>
  </section>`;
    }

    return {
      hotkeys: { '?': () => openSettings('keys') },
      // 插槽内容在 mount 前一次性生成：此时各插件的 keyHelp 都已登记。
      get slots() {
        return {
          'settings-head': '<button id="open-keys" class="link" type="button" title="快捷键（?）">快捷键</button>',
          'settings-section': section(),
        };
      },
      mount() { $('#open-keys').addEventListener('click', () => openSettings('keys')); },
    };
  });
})();
