// 内置插件 sync-badges（前端，依赖后端插件 zh-en-sync）：逐段同步状态的徽标与检查告警（插槽 para-head）、
// 单侧段落折叠条上的状态标记、设置里的“已同步”标记开关、信息栏的同步点一行。行数据里的 sync 由 zh-en-sync 给出。
(function () {
  'use strict';
  const SYNC_BADGE = {
    aligned: ['英文已同步', 'ok synced', '中英指纹一致（zh_en_sync check）'],
    'en-pending': ['英文过期', 'warn', '中文已改，英文编号行的 zh= 指纹未更新'],
    'zh-only': ['英文缺失', 'bad', '仅中文：英文稿没有这个编号'],
    'en-only': ['中文缺失', 'bad', '仅英文：中文稿没有这个编号'],
    'en-drift': ['英文单边改动', 'warn', '中文未变而英文变了（需回写中文或登记仅英文润色）'],
    unmarked: ['未编号', 'plain', '没有 %%¶ 编号行的文字'],
    monolingual: ['单语', 'plain', '本文档只有一种语言'],
  };

  window.Marglot.plugin('sync-badges', (ctx) => {
    const { $, esc, prefs } = ctx;

    function badges(row) {
      if (!row.sync || row.sync.state === 'deleted') return '';
      const [label, cls, tip] = SYNC_BADGE[row.sync.state] || [row.sync.state, 'plain', ''];
      let out = `<span class="badge sync ${cls}" title="${esc(tip)}">${label}</span>`;
      const warnings = row.sync.warnings || [];
      if (warnings.length) {
        const text = warnings.map((w) => JSON.stringify(w)).join('\n');
        out += `<span class="badge chk warn" title="${esc(text)}">检查 ${warnings.length}</span>`;
      }
      return out;
    }

    function foldMarks(list) {
      const states = {};
      list.forEach((r) => { const st = r.sync && r.sync.state; if (st) states[st] = (states[st] || 0) + 1; });
      const warns = list.reduce((c, r) => c + ((r.sync && r.sync.warnings) || []).length, 0);
      return Object.entries(states).map(([st, c]) => {
        const [label, cls, tip] = SYNC_BADGE[st] || [st, 'plain', ''];
        return `<span class="badge ${cls}" title="${esc(tip)}">${label}${c > 1 ? ' ×' + c : ''}</span>`;
      }).join('') + (warns ? `<span class="badge warn" title="同步检查告警">检查 ${warns}</span>` : '');
    }

    function syncLine(doc) {
      const s = doc.header.sync;
      if (!s) return [];
      let line = s.tag ? `同步点 <code title="${esc(s.utc || '')}">${esc(s.tag)}</code>` : '尚未同步';
      if (s.tag && s.exists === false) line += ' <span class="warn">本地无此 tag</span>';
      if (s.check_ok === false) line += ` <span class="warn" title="${esc(s.check_error || '')}">同步检查不可用</span>`;
      else if (s.warnings) line += ` <span class="warn" title="zh_en_sync check --json 的告警数">告警 ${s.warnings}</span>`;
      return [{ order: 20, html: line }];
    }

    return {
      rowBadges: badges,
      foldMarks,
      metaLines: syncLine,
      mount() {
        const box = $('#s-synced');
        box.checked = prefs.get('synced', true);
        document.body.classList.toggle('show-synced', box.checked);
        box.addEventListener('change', (ev) => { document.body.classList.toggle('show-synced', ev.target.checked); prefs.set('synced', ev.target.checked); });
      },
    };
  });
})();
