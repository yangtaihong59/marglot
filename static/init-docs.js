// 内置插件 init-docs（前端）：文档面板底部“生成/查看 paper-review.toml”按钮与清单对话框（插槽 dialogs）。
// 后端插件 init-docs 提供 GET /api/papers/{pid}/docs/declaration（只返回文本，网页不写稿件目录）。
(function () {
  'use strict';
  const DIALOG = `<dialog id="toml-dialog">
  <form method="dialog">
    <h3>文档清单 <code id="toml-path"></code></h3>
    <p class="muted small">把下面的内容保存为论文目录下的 paper-review.toml，或在 tools/paper-review 下运行：<br><code id="toml-cmd"></code><br>
    网页不写稿件目录；保存后刷新页面即生效，无需重启服务。id 是批注库的文档维度，定下后不要改。</p>
    <textarea id="toml-text" rows="18" readonly spellcheck="false"></textarea>
    <div class="dialog-actions"><button value="cancel" class="btn primary" type="submit">关闭</button></div>
  </form>
</dialog>`;

  window.Marglot.plugin('init-docs', (ctx) => {
    const { api, esc, toast, $, S } = ctx;

    async function showDeclaration() {
      try {
        const d = await api(`papers/${S.pid}/docs/declaration`);
        $('#toml-path').textContent = d.path;
        $('#toml-text').value = d.toml;
        $('#toml-cmd').textContent = d.command;
        $('#toml-dialog').showModal();
      } catch (err) { toast(err.message, true); }
    }

    return {
      slots: { dialogs: DIALOG },
      docsFoot: (info) => `<button class="link" type="button" data-act="declaration">${info.declared ? '查看' : '生成'} ${esc('paper-review.toml')}</button>`,
      actions: { declaration: { refresh: false, run: showDeclaration } },
    };
  });
})();
