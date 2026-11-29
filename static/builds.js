// 内置插件 builds（前端）：文档面板里的构建状态、PDF/解析/编译时间与“编译并解析”按钮。
// 后端插件 builds 经钩子 doc.status 给文档清单每项加 status，经 doc.compile 执行 POST /rebuild?compile=1。
(function () {
  'use strict';
  const BUILD_STATE = { ok: ['已构建', 'ok'], stale: ['PDF 比源文件旧', 'warn'], missing: ['无 PDF', 'warn'],
    failed: ['编译失败', 'bad'], building: ['编译中', 'warn'], 'parse-error': ['解析失败', 'bad'] };

  window.Marglot.plugin('builds', (ctx) => {
    const { api, esc, toast, fmtTime, S } = ctx;
    return {
      docItem(d) {
        const st = d.status || {};
        const [label, cls] = BUILD_STATE[st.state] || [st.state || '–', ''];
        const parsed = st.parsed && st.parsed.parsed_at ? `解析 ${fmtTime(st.parsed.parsed_at)}` : '';
        const compiled = st.compile && st.compile.finished_at ? `编译 ${fmtTime(st.compile.finished_at)}${st.compile.ok ? '' : '（失败）'}` : '';
        return {
          badge: `<span class="bstate ${cls}" title="${esc(Object.entries(st.pdf || {}).map(([l, p]) => `${l}: ${p.pdf || ''}`).join('\n'))}">${esc(label)}</span>`,
          parts: [`PDF ${fmtTime(st.last_built) || '–'}`, parsed, compiled],
          extra: st.parsed && st.parsed.ok === false ? `<div class="warn small">${esc(st.parsed.error)}</div>` : '',
          buttons: st.can_compile ? '<button class="link" type="button" data-act="compile">编译并解析</button>' : '',
        };
      },
      actions: {
        compile: {
          refresh: true,
          async run({ did }) {
            const q = new URLSearchParams();
            if (did !== 'main') q.set('doc', did);
            q.set('compile', '1');
            toast('正在编译，完成后自动刷新…');
            const res = await api(`papers/${S.pid}/rebuild?${q.toString()}`, { method: 'POST' });
            if (res.compile && !res.compile.skipped && !res.compile.ok) toast('编译失败，日志见 paper-session/review/builds/', true);
            else toast('已编译并重新解析');
          },
        },
      },
    };
  });
})();
