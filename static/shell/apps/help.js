// 应用“帮助”：可自定义的快捷键（改 / 加 / 删组合，单条或全部恢复默认；记在本浏览器）与鼠标手势等说明。
'use strict';
(function () {
  const K = window.WmKeys;

  function rows(mod, shiftMod, plugins) {  // 不可自定义的说明（鼠标、配套应用、批注、阅读）
    const k = (s) => `<kbd>${s}</kbd>`;
    const when = (plugin, row) => (plugins.has(plugin) ? [row] : []);
    return [
      ['鼠标', [
        ['标题栏按钮', '桌面平铺窗点左右切开或上下切开，在右侧或下方新开窗口。× 关闭本窗，双击标题栏空白处切换全屏'],
        ['⋯ 或右键标题栏', '上节管理窗口，下节是本窗命令和设置。↑ ↓ 移动，空格勾选或展开下拉框。可连续调整，Esc 返回 ⋯'],
        ['拖标题栏到另一窗口', '按停靠预览贴到上 / 下 / 左 / 右半区；拖到中间交换'],
        ['拖标题栏到空处', '变为浮动窗；浮动窗拖标题栏移动、拖边与角缩放'],
        ['拖标题栏到顶栏编号', '移到该工作区（编号右上角是窗口数）'],
        ['拖动窗间缝', '调整分割比例；双击恢复一半'],
        [`${k(mod)} + 左键 / 右键拖动`, '在窗口任意处移动 / 缩放浮动窗'],
      ]],
      ['配套应用（在启动器里打开，每个工作区各开一个）', [
        ...when('toc', ['目录', '各节未读数与“改 n / 注 n”；点条目在阅读窗口里跳转，没有阅读窗口时在旁边打开“阅读 · 正文”']),
        ...when('rail', ['批注列表', '本论文全部批注（按文档和段落顺序）；点一条跳到阅读窗口的对应段落']),
        ...when('pdf-view', ['PDF', '构建出的 PDF：标题栏里切换文档、页码、缩放、搜索（⌘ / Ctrl + F）、同步滚动、目录；⌘ / Ctrl + 单击（或 ⌥ / Alt + 单击、触屏长按 PDF）段落里的一句或 PDF 文字按句互相定位，两种语言的对应句一起高亮。' +
          '与正文共用选区批注、收展与上下条快捷键，可在上方改键。PDF 无未完结批注时，上下条改为滚动。↑ / ↓ 滚动、空格 / Shift + 空格翻屏、+ / - 缩放、0 适合宽度、g 跳页、Shift + G 末页；Ctrl / ⌘ + 滚轮或双指捏合按指针处缩放']),
        ...when('evidence-ui', ['证据', '证据总览（按节 / 按状态、筛选）与单条主张的原文、签名与作者确认']),
        ['文档管理', '文档清单、构建状态、重新解析、编译、页数与提交号；生成 paper-review.toml'],
        ['设置', '在“常规”里调整外观、文档显示、阅读偏好和 mainMod。在“插件”里开关整个服务的插件'],
      ]],
      ['批注', [
        ['选中文字后点“＋ 批注”', '以选中文字为引文新建批注；跨段选中时批注挂在第一段、记下所跨段落'],
        ['段头“+ 批注”', '给整段写批注'],
        ['写批注或追问', 'Enter 保存批注或发送追问，也可用 Ctrl+Enter 或 ⌘+Enter。Shift+Enter 换行，Esc 取消'],
        ['点批注卡片 / 文中高亮', '对准引文与卡片；重叠引文再点依次切换'],
        ['阅读 ⋯ → 显示', '批注轮次和批注状态决定展开哪些卡片。这里还可选对比基准、展开改动对比、切换骨架主张'],
        ['阅读 ⋯ → 筛选', '只看未读、本轮修改、有批注或符合证据条件的段落。⋯ 带圆点时可点标签 × 取消单项，清除筛选保留显示选项'],
        ['顶栏“提交批注 (n)”', '提交当前工作区论文的本轮批注（跨文档列出）'],
        ['顶栏论文选择器', '换当前工作区的论文；每个工作区放一篇论文，窗口只能在同一论文的工作区之间移动'],
      ]],
      ['阅读', [
        ['阅读 · 当前文档 ▾', '点文档名切换正文、补充材料或审稿回复。窄窗只显示文档名和 ▾'],
        [`${k('PageUp')} / ${k('PageDown')} / ${k('空格')}`, '滚动正文（阅读窗口里 ↑ / ↓ 默认跳上 / 下一段未读，取代逐行滚动；← / → 开关对比与切换已读；输入框、菜单、弹窗与非阅读窗口里方向键保持原有行为）'],
        ['蓝线标出的段落', '点击或用键盘跳转选段。鼠标悬停只提示位置。'],
        ['点节 / 表 / 图 / 式引用', '在旁边新开窗口显示目标；Shift+点击以浮动窗打开'],
        ['悬停文献编号', '显示文献条目'],
        [k('Esc'), '关闭启动器与提示'],
      ]],
    ];
  }

  // ---------------------------------------------------------------- 可自定义的快捷键
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const caps = (chord, platform) => K.keycaps(chord, platform).map((c) => `<kbd>${esc(c)}</kbd>`).join('+');
  const isChanged = (over, id, mainMod) => Array.isArray(over[id]) && !K.sameBindings(over[id], K.defaults(id, mainMod));

  function editorHtml(env, platform, recording) {
    const over = env.keymap.get();
    const cmds = K.commands().filter((c) => !c.plugin || env.plugins.has(c.plugin));
    const groups = [...new Set(cmds.map((c) => c.group))];
    const row = (c) => {
      const keys = K.bindings(c.id, env.mainMod, over);
      const changed = isChanged(over, c.id, env.mainMod);
      const chips = keys.map((k) => {
        const name = K.keycaps(k, platform).join('+');
        return `<span class="kchip" data-chord="${esc(k)}">${caps(k, platform)}` +
          `<button type="button" class="k-del" data-id="${c.id}" data-chord="${esc(k)}" aria-label="删除组合 ${esc(name)}" title="删除组合 ${esc(name)}">×</button></span>`;
      }).join('');
      const add = recording === c.id
        ? '<span class="k-rec" role="status">按下新组合…（Esc 取消）</span>'
        : `<button type="button" class="k-add" data-id="${c.id}" aria-label="给「${esc(c.label)}」录入组合" title="给「${esc(c.label)}」录入组合">＋</button>`;
      return `<dt data-id="${c.id}"${changed ? ' class="changed"' : ''}>${chips || '<span class="muted small">未设置</span>'}${add}</dt>` +
        `<dd>${esc(c.label)}${changed ? ` <button type="button" class="link k-reset" data-id="${c.id}">恢复默认</button>` : ''}</dd>`;
    };
    const block = (g) => {
      const list = cmds.filter((c) => c.group === g);
      const body = `<dl class="keys kedit">${list.map(row).join('')}</dl>`;
      // 工作区 18 条较长：折叠，有改动或正在录入时展开
      if (g !== '工作区') return `<h4>${esc(g)}</h4>${body}`;
      const open = list.some((c) => isChanged(over, c.id, env.mainMod) || recording === c.id);
      return `<details class="kgroup"${open ? ' open' : ''}><summary><h4>工作区（1–9 逐个可改）</h4></summary>${body}</details>`;
    };
    return '<div class="khead"><p class="muted small">点 ＋ 后按下新的组合键录入，点键帽上的 × 删除；只按 Shift 或不带修饰键的组合在输入框里不生效。' +
      '改动记在本浏览器。</p></div>' + groups.map(block).join('');
  }

  window.Tiling.app('help', {
    label: '帮助',
    launchItems: () => [{ hint: '快捷键与自定义、鼠标操作', state: {}, single: true }],
    create(host) {
      const env = host.env;
      let recording = null;   // 正在录入组合的命令 id
      function render() {
        const platform = navigator.platform;
        const mod = K.label(env.mainMod, platform);
        const shiftMod = K.label(env.mainMod, platform, { shift: true });
        const note = K.isMac(platform) ? '（Mac：mainMod 为 Option ⌥，从不使用 ⌘ 组合）' : '（mainMod 为 Alt；可在设置里改为 Ctrl+Shift，改后未自定义的快捷键随之变化）';
        const scroll = host.body.firstElementChild ? host.body.firstElementChild.scrollTop : 0;
        host.body.innerHTML = `<div class="app-pane help-pane"><p class="muted">mainMod = <kbd>${mod}</kbd>${note}</p>` +
          editorHtml(env, platform, recording) +
          rows(mod, shiftMod, env.plugins).map(([title, list]) => `<h4>${title}</h4><dl class="keys">` +
            list.map(([keys, text]) => `<dt>${keys}</dt><dd>${text}</dd>`).join('') + '</dl>').join('') + '</div>';
        host.body.firstElementChild.scrollTop = scroll;
      }

      // 录入：抢在壳的快捷键之前拿到按键（捕获阶段、window 上）。
      function onRecord(ev) {
        if (!recording) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        if (ev.key === 'Escape' && !ev.ctrlKey && !ev.altKey && !ev.shiftKey) { stopRecording(); return; }
        if (ev.metaKey) { env.toast('不支持 ⌘ / Win 组合（留给浏览器与系统）', true); return; }
        const chord = K.chordOf(ev);
        if (!chord) return;   // 只按了修饰键：继续等
        assign(recording, chord);
        stopRecording();
      }
      function stopRecording() {
        recording = null;
        window.removeEventListener('keydown', onRecord, true);
        render();
      }
      // 组合已被别的命令占用：从那条命令移走（同一组合只对应一条命令）。
      function assign(id, chord) {
        const over = env.keymap.get();
        const taken = K.commands().filter((c) => c.id !== id && K.bindings(c.id, env.mainMod, over).includes(chord));
        for (const c of taken) env.keymap.set(c.id, K.bindings(c.id, env.mainMod, env.keymap.get()).filter((k) => k !== chord));
        const mine = K.bindings(id, env.mainMod, env.keymap.get());
        if (!mine.includes(chord)) env.keymap.set(id, [...mine, chord]);
        const shown = K.keycaps(chord, navigator.platform).join('+');
        if (taken.length) env.toast(`${shown} 已从「${taken.map((c) => c.label).join('」「')}」移到这里`);
      }

      host.body.addEventListener('click', (ev) => {
        const b = ev.target.closest('button');
        if (!b) return;
        const id = b.dataset.id;
        if (b.classList.contains('k-add')) {
          recording = id;
          window.addEventListener('keydown', onRecord, true);
          render();
        } else if (b.classList.contains('k-del')) {
          env.keymap.set(id, K.bindings(id, env.mainMod, env.keymap.get()).filter((k) => k !== b.dataset.chord));
        } else if (b.classList.contains('k-reset')) {
          env.keymap.set(id, null);
        }
      });
      const off = env.on('keymap', render);
      render();
      return {
        serialize: () => ({}),
        focused: render,
        menuItems() {
          const over = env.keymap.get();
          const count = Object.keys(over).filter((id) => isChanged(over, id, env.mainMod)).length;
          return count ? [{ label: '全部恢复默认…', run() {
            if (!confirm(`将本浏览器中自定义的 ${count} 个命令的快捷键全部恢复默认？`)) return;
            env.keymap.reset();
            env.toast('快捷键已全部恢复默认');
          } }] : [];
        },
        destroy() { off(); window.removeEventListener('keydown', onRecord, true); },
      };
    },
  });
})();
