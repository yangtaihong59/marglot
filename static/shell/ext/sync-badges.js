// 文档扩展 sync-badges（后端插件 lang-sync 提供同步状态）：段头的逐段同步状态徽标与检查告警、缺段折叠条上的状态标记。
// lang-sync（v2）给 N 语状态，徽标写明“待跟进 / 分歧 / 缺此段”涉及哪些语言，
// 并在段头提供“对齐这一段”与分歧时的“以 X 为准”（只改同步状态、不改文字；写入走服务端同一写入守卫）。
'use strict';
(function () {
  const SYNC_BADGE = {
    unmarked: ['未编号', 'plain', '没有 %%¶ 编号行的文字'],
    monolingual: ['单语', 'plain', '本文档只有一种语言'],
  };
  // lang-sync（v2）的 N 语状态：标签带语言，由 row.sync.langs（语言 → 状态）算出。
  const V2 = {
    synced: () => ['已同步', 'ok synced', '各语言指纹与上次对齐一致'],
    ahead: (l, nm) => [`待跟进 ${of(l, 'behind', nm)}`, 'warn', '某一种语言改了，其余语言还没有跟进'],
    behind: (l, nm) => [`待跟进 ${of(l, 'behind', nm)}`, 'warn', '这些语言还没有跟进另一种语言的改动'],
    diverged: (l, nm) => [`分歧：${of(l, 'diverged', nm)}`, 'bad', '这些语言各自改了：选“以 X 为准”或改完后“对齐这一段”'],
    missing: (l, nm) => [`缺此段（${of(l, 'missing', nm)}）`, 'bad', '这些语言的稿子里没有这个编号'],
    deleted_in: (l, nm) => [`已删于 ${of(l, 'deleted_in', nm)}`, 'bad', '这些语言删掉了这一段'],
    unaligned: () => ['未对齐', 'plain', '还没有登记过对齐点：改完确认各语言一致后点“对齐这一段”'],
  };
  const ALIGNABLE = new Set(['ahead', 'behind', 'diverged', 'unaligned']);
  const env = window.Tiling.env;
  const esc = (s) => env.esc(s);
  // 语言名取自画像（/document 的 profiles[lang].label），没有画像时退回语言码。
  const namer = (view) => (c) => ((view && view.data && view.data.profiles && view.data.profiles[c]) || {}).label || ({ zh: '中文', en: '英文', es: '西班牙文' })[c] || c;
  function of(langs, status, nm) {
    const hit = Object.entries(langs || {}).filter(([, st]) => st === status).map(([c]) => (nm ? nm(c) : c));
    return hit.length ? hit.join('、') : '—';
  }
  const isV2 = (sync) => !!(sync && sync.langs && V2[sync.state]);
  const badgeOf = (state, sync, view) => (isV2(sync) ? V2[state](sync.langs, namer(view)) : (SYNC_BADGE[state] || V2[state]?.({}) || [state, 'plain', '']));

  function rowBadges(row, view) {
    if (!row.sync || row.sync.state === 'deleted') return '';
    const [label, cls, tip] = badgeOf(row.sync.state, row.sync, view);
    const warnings = row.sync.warnings || [];
    return `<span class="badge sync ${cls}" title="${esc(tip)}">${label}</span>` +
      (warnings.length ? `<span class="badge chk warn" title="${esc(warnings.map((w) => JSON.stringify(w)).join('\n'))}">检查 ${warnings.length}</span>` : '');
  }

  function foldMarks(list, view) {
    const states = {};
    for (const r of list) if (r.sync && r.sync.state) states[r.sync.state] = (states[r.sync.state] || 0) + 1;
    const sample = (st) => list.find((r) => r.sync && r.sync.state === st)?.sync;
    const warns = list.reduce((c, r) => c + ((r.sync && r.sync.warnings) || []).length, 0);
    return Object.entries(states).map(([st, c]) => {
      const [label, cls, tip] = badgeOf(st, sample(st), view);
      return `<span class="badge ${cls}" title="${esc(tip)}">${label}${c > 1 ? ' ×' + c : ''}</span>`;
    }).join('') + (warns ? `<span class="badge warn" title="同步检查告警">检查 ${warns}</span>` : '');
  }

  // ---------------------------------------------------------------- lang-sync：对齐与“以 X 为准”（每个窗口一份）
  const ALIGN_BTN = '<button class="btn ghost act-align" type="button" title="把这一段当前各语言的状态登记为已对齐">对齐这一段</button>';
  const prefBtn = (lang, name) => `<button class="btn ghost act-prefer" type="button" data-lang="${esc(lang)}" aria-label="以 ${esc(name)} 为准（只改同步状态，不改文字）" title="以 ${esc(name)} 为准：其余有改动的语言标为已跟进，不改文字">以 ${esc(name)} 为准</button>`;

  function syncPart(win) {
    const busy = new Set();     // 正在提交的段：防重复点击，失败后按钮恢复可重试
    async function post(rowEl, action, body, okText) {
      const id = rowEl.dataset.pid;
      if (busy.has(id)) return;
      busy.add(id);
      const buttons = [...rowEl.querySelectorAll('.act-align, .act-prefer')];
      const labels = buttons.map((b) => b.textContent);
      buttons.forEach((b) => { b.disabled = true; b.textContent = '提交中…'; });
      try {
        await env.api(`papers/${encodeURIComponent(win.pid)}/docs/${encodeURIComponent(win.doc)}/sync/${action}`, { method: 'POST', body });
        env.toast(okText);
        await env.reloadDoc(win.pid, win.doc);
      } catch (err) {
        env.toast(`${action === 'align' ? '对齐' : '以此为准'}失败：${err.message}`, true);
        buttons.forEach((b, i) => { b.disabled = false; b.textContent = labels[i]; });
      } finally { busy.delete(id); }
    }
    return {
      rowBadges, foldMarks,
      rowActions(row, view) {
        const sync = row.sync;
        if (row.deleted || !isV2(sync) || !ALIGNABLE.has(sync.state)) return '';
        const divergers = sync.state === 'diverged' ? Object.entries(sync.langs).filter(([, st]) => st === 'diverged').map(([c]) => c) : [];
        return ALIGN_BTN + divergers.map((c) => prefBtn(c, namer(view)(c))).join('');
      },
      clicks: {
        '.act-align': (el) => post(el, 'align', { ids: [el.dataset.pid] }, '已对齐这一段'),
        '.act-prefer': (el, t) => {
          const lang = t.closest('.act-prefer').dataset.lang;
          return post(el, 'prefer', { id: el.dataset.pid, prefer: lang }, `已按 ${lang} 为准标记`);
        },
      },
    };
  }

  // “已同步”标记的显示开关在应用“设置”里（偏好 synced，默认显示）。
  window.Tiling.docExt('sync-badges', { attach: (win) => syncPart(win) });
})();
