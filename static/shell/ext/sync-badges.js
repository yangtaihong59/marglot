// 文档扩展 sync-badges（依赖后端插件 zh-en-sync）：段头的逐段同步状态徽标与检查告警、缺段折叠条上的状态标记。
'use strict';
(function () {
  const SYNC_BADGE = {
    aligned: ['英文已同步', 'ok synced', '中英指纹一致（zh_en_sync check）'],
    'en-pending': ['英文过期', 'warn', '中文已改，英文编号行的 zh= 指纹未更新'],
    'zh-only': ['英文缺失', 'bad', '仅中文：英文稿没有这个编号'],
    'en-only': ['中文缺失', 'bad', '仅英文：中文稿没有这个编号'],
    'en-drift': ['英文单边改动', 'warn', '中文未变而英文变了（需回写中文或登记仅英文润色）'],
    unmarked: ['未编号', 'plain', '没有 %%¶ 编号行的文字'],
    monolingual: ['单语', 'plain', '本文档只有一种语言'],
  };
  const esc = (s) => window.Tiling.env.esc(s);
  const badgeOf = (state) => SYNC_BADGE[state] || [state, 'plain', ''];

  function rowBadges(row) {
    if (!row.sync || row.sync.state === 'deleted') return '';
    const [label, cls, tip] = badgeOf(row.sync.state);
    const warnings = row.sync.warnings || [];
    return `<span class="badge sync ${cls}" title="${esc(tip)}">${label}</span>` +
      (warnings.length ? `<span class="badge chk warn" title="${esc(warnings.map((w) => JSON.stringify(w)).join('\n'))}">检查 ${warnings.length}</span>` : '');
  }

  function foldMarks(list) {
    const states = {};
    for (const r of list) if (r.sync && r.sync.state) states[r.sync.state] = (states[r.sync.state] || 0) + 1;
    const warns = list.reduce((c, r) => c + ((r.sync && r.sync.warnings) || []).length, 0);
    return Object.entries(states).map(([st, c]) => {
      const [label, cls, tip] = badgeOf(st);
      return `<span class="badge ${cls}" title="${esc(tip)}">${label}${c > 1 ? ' ×' + c : ''}</span>`;
    }).join('') + (warns ? `<span class="badge warn" title="同步检查告警">检查 ${warns}</span>` : '');
  }

  // “已同步”标记的显示开关在应用“设置”里（偏好 synced，默认显示）。
  window.Tiling.docExt('sync-badges', { rowBadges, foldMarks });
})();
