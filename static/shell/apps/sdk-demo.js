// 每个窗口只持有自己的目标。宿主仅在启用示例时加载本文件。
'use strict';
(() => {
  window.Tiling.app('sdk-demo', {
    plugin: 'sdk-demo', label: '插件示例',
    create({ body, state, env }) {
      const line = document.createElement('p');
      body.append(line);
      let pid;
      function open(target) {
        pid = target.pid || env.paper();
        line.textContent = '只读示例 · ' + pid;
        return true;
      }
      open(state);
      return { open, serialize: () => ({ pid }), destroy: () => line.remove() };
    }
  });
  window.Tiling.registerLink('sdk-demo', ({ env, link, from }) =>
    env.showApp('sdk-demo', { pid: link.paper }, { pid: link.paper }, from));
})();
