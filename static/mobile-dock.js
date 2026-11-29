// 内置插件 mobile-dock（前端）：手机上把目录、视图切换、阅读进度、设置按钮搬进底部工具栏 #dock。
// 断点变化（钩子 breakpoint，初始化时也调用一次）时搬动；插件关闭时这些控件留在顶栏，#dock 隐藏。
(function () {
  'use strict';
  window.Marglot.plugin('mobile-dock', (ctx) => {
    const { $, isMobile } = ctx;
    // 同一个控件在桌面放在顶栏，在手机放进底部工具栏（拇指够得着）。元素本身不复制，按断点搬家，
    // 原位置用 <span class="slot" data-slot="id"> 占位，回到桌面时按原顺序放回。
    const DOCK = ['toc-handle', 'view-toggle', 'unread-group', 'settings-btn'];
    function placeChrome() {
      const dock = $('#dock');
      const mobile = isMobile();
      for (const id of DOCK) {
        const el = document.getElementById(id);
        const slot = document.querySelector(`.slot[data-slot="${id}"]`);
        if (!el || !slot) continue;
        if (mobile && el.parentElement !== dock) dock.appendChild(el);
        else if (!mobile && el.parentElement === dock) slot.after(el);
      }
    }

    return { api: { place: placeChrome }, breakpoint: placeChrome };
  });
})();
