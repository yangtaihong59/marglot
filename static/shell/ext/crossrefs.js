// 在阅读窗口按段查引用，或从对象回查每一处来源。跳转沿用对象目录。
'use strict';
(function ({ env, docExt }) {
  const { ui } = env;
  const kind = { figure: '图', table: '表', equation: '公式', section: '章节', label: '标签' };
  const status = { unresolved: '找不到定义', ambiguous: '标签重名', unknown: '扫描不完整' };

  function show(win, selected) {
    const paper = win.pid;
    const input = ui.input({ type: 'search', label: '查找引用对象', placeholder: '输入标签、标题或编号，如 图 3', maxLength: 300 });
    const form = document.createElement('form');
    const filters = ui.row(), message = ui.row(), list = ui.stack();
    message.setAttribute('role', 'status');
    list.classList.add('cr-list');
    const submit = ui.button({ label: '查找', kind: 'primary' });
    submit.type = 'submit';
    form.append(input, submit);
    let seq = 0, current = {}, history = [];
    const dialog = ui.dialog({ title: '双向引用', initialFocus: input, children: [form, filters, message, list],
      onClose: () => { seq++; } });
    dialog.classList.add('cr-dialog');
    const button = (label, onClick) => ui.button({ label, kind: 'ghost', onClick });
    const jump = (obj) => {
      dialog.close();
      env.objects.open(obj.ref);
    };
    function render(row) {
      const def = row.command === 'label';
      const target = def ? row : row.target;
      const block = document.createElement('article');
      const name = document.createElement('strong');
      const actions = ui.row();
      const location = document.createElement('small');
      const excerpt = document.createElement('p');
      name.textContent = [def ? '定义' : '引用', target && (kind[target.kind] || target.kind),
        target?.number, target?.number_status === 'stale' && '（旧编号）', row.label,
        row.destination && '→ ' + [row.destination.doc, row.destination.lang, row.destination.label].join(' · '),
        status[row.status]].filter(Boolean).join('  ');
      location.textContent = [row.doc, row.lang, row.section, row.para, row.file + ':' + row.line + ':' + row.column].filter(Boolean).join(' · ');
      excerpt.textContent = def && row.title ? row.title : row.context;
      if (row.ref) actions.append(button(def ? '打开定义' : '打开引用段', () => jump(row)));
      if (!def && target?.ref) actions.append(button('打开定义', () => jump(target)));
      if (target && target.status !== 'ambiguous') {
        const label = '被引 ' + target.count + ' 次 · ' + target.paragraphs + ' 段';
        if (def && current.key === row.label && current.lang === row.lang && current.doc === row.doc && !current.status) {
          actions.append(document.createTextNode(label));
        } else {
          actions.append(button(label, () => load({ key: target.label, doc: target.doc, lang: target.lang })));
        }
      }
      block.append(name, location, excerpt, actions);
      list.append(block);
    }
    async function load(opts, back = false) {
      if (seq && !back) history.push(current);
      current = opts;
      input.value = opts.key || '';
      const id = ++seq;
      list.replaceChildren();
      filters.replaceChildren();
      if (history.length) filters.append(button('返回', () => load(history.pop(), true)));
      for (const [value, label] of [['', '全部对象'], ['unused', '未被引用'], ['unresolved', '未解析'], ['ambiguous', '重名']]) {
        const el = button(label, () => load(value ? {status: value} : {}));
        el.setAttribute('aria-pressed', String((opts.status || '') === value && !opts.para && !opts.key));
        filters.append(el);
      }
      message.textContent = '正在读取稿件…';
      try {
        const data = await env.api('papers/' + encodeURIComponent(paper) + '/crossrefs?' + new URLSearchParams(opts));
        if (id !== seq || !dialog.open) return;
        const caption = opts.para ? opts.doc + ' · ' + opts.para : opts.key || '全篇';
        message.textContent = caption + (data.total ? ' · ' + data.total + ' 条记录' : ' · 没有匹配记录') +
          (data.warnings.length ? ' · 部分文档未能读取，结果不完整' : '');
        data.items.forEach(render);
        if (data.next_offset !== null) list.append(button('下一页', () => load({...opts, offset: data.next_offset})));
        list.scrollTop = 0;
      } catch (e) { if (id === seq) message.textContent = e.message; }
    }
    form.onsubmit = (e) => { e.preventDefault(); load({ key: input.value.trim() }); };
    load(selected);
  }

  docExt('crossrefs', { attach(win) {
    const available = () => win.pid !== '_briefs';
    const action = (row) => available() && !row.deleted ?
      '<button type="button" class="btn ghost act-crossrefs" title="查看本段的引用与被引位置">引用</button>' : '';
    return {
      rowActions: action, headingActions: action,
      menuItems: () => available() && env.prefs.get('showCrossrefs', false) === true ? [{ label: '双向引用', run: () => show(win, {}) }] : [],
      clicks: { '.act-crossrefs': (el) => {
        const row = win.rowOf(el);
        const label = Object.values(row.cells || {}).find(c => c?.anchor)?.anchor;
        show(win, row.id ? { doc: win.doc, para: row.id } : label ? { doc: win.doc, key: label } : {});
      } },
    };
  } });
})(window.Tiling);
