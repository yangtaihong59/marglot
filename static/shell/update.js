// 顶栏新版本提示与小面板：只读服务端缓存（/api/update），定期每 30 分钟读一次并接收 SSE 推送。
'use strict';
(function () {
  const env = window.Tiling.env;
  const POLL_MS = 30 * 60 * 1000;
  let state = null;
  let lastFetch = 0;
  let copyTimer = 0;

  const chip = () => document.getElementById('update-chip');
  const pop = () => document.getElementById('update-pop');

  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try { await navigator.clipboard.writeText(text); return true; } catch { /* 退回 execCommand */ }
    }
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;top:-9999px;left:-9999px;opacity:0';
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    return ok;
  }

  function close(restoreFocus = false) {
    const p = pop();
    const c = chip();
    if (!p || p.hidden) return;
    p.hidden = true;
    if (c) c.setAttribute('aria-expanded', 'false');
    if (restoreFocus && c && !c.hidden) c.focus();
  }

  function renderPop() {
    const p = pop();
    if (!p || !state) return;
    const esc = env.esc;
    const cur = (state.current && state.current.label) || '–';
    const lat = (state.latest && state.latest.label) || '–';
    const cmd = state.upgrade_command || 'marglot upgrade';
    const commits = state.commits > 0 ? `<span class="up-count">新增 ${state.commits} 个提交</span>` : '';
    const notes = state.changelog && state.changelog.length
      ? '<div class="up-notes"><div class="up-sub">更新要点</div><ul>' +
        state.changelog.map((t) => `<li>${esc(t)}</li>`).join('') + '</ul></div>'
      : '';
    p.innerHTML =
      `<div class="up-head"><h3 class="up-title" tabindex="-1">有新版本</h3>${commits}</div>` +
      `<dl class="up-meta"><dt>当前版本</dt><dd>${esc(cur)}</dd><dt>最新版本</dt><dd>${esc(lat)}</dd></dl>` +
      notes +
      `<div class="up-cmd"><code>${esc(cmd)}</code><button type="button" class="btn primary small up-copy">复制命令</button></div>` +
      '<div class="up-foot"><button type="button" class="btn ghost small up-dismiss">此版本不再提示</button></div>';

    const copyBtn = p.querySelector('.up-copy');
    copyBtn.addEventListener('click', async () => {
      const ok = await copyText(cmd);
      if (!ok) { env.toast('复制失败，请手动复制命令', true); return; }
      copyBtn.textContent = '已复制';
      env.toast(`已复制：${cmd}`);
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => { if (copyBtn.isConnected) copyBtn.textContent = '复制命令'; }, 2000);
    });

    const dismissBtn = p.querySelector('.up-dismiss');
    dismissBtn.addEventListener('click', async () => {
      const commit = state && state.latest && state.latest.commit;
      if (!commit) { close(false); return; }
      dismissBtn.disabled = true;
      try {
        const next = await env.api('update/settings', { method: 'POST', body: { dismissed_commit: commit } });
        apply(next);
        close(false);
      } catch (err) {
        dismissBtn.disabled = false;
        env.toast(err.message, true);
      }
    });
  }

  function positionPop() {
    const p = pop();
    const c = chip();
    if (!p || !c) return;
    const r = c.getBoundingClientRect();
    const w = p.offsetWidth;
    const left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8));
    p.style.left = `${left}px`;
    p.style.top = `${r.bottom + 6}px`;
  }

  function open() {
    const p = pop();
    const c = chip();
    if (!p || !c || !state || !state.notice) return;
    renderPop();
    p.hidden = false;
    c.setAttribute('aria-expanded', 'true');
    positionPop();
    const title = p.querySelector('.up-title');
    if (title) title.focus();
  }

  function apply(next) {
    if (!next || typeof next !== 'object') return;
    state = next;
    const c = chip();
    if (c) c.hidden = !next.notice;
    const p = pop();
    if (!next.notice) close(false);
    else if (p && !p.hidden) { renderPop(); positionPop(); }
  }

  async function refresh() {
    lastFetch = Date.now();
    try {
      const next = await env.api('update');
      apply(next);
      env.emit('update-state', next);
    } catch { /* 服务暂不可用或检查失败时不显示提示 */ }
  }

  document.addEventListener('DOMContentLoaded', () => {
    const c = chip();
    if (c) {
      c.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const p = pop();
        if (p && !p.hidden) close(false);
        else open();
      });
    }
    document.addEventListener('pointerdown', (ev) => {
      const p = pop();
      if (!p || p.hidden) return;
      if (p.contains(ev.target) || (c && c.contains(ev.target))) return;
      close(false);
    });
    document.addEventListener('keydown', (ev) => {
      const p = pop();
      if (!p || p.hidden || ev.key !== 'Escape') return;
      ev.preventDefault();
      ev.stopPropagation();
      close(true);
    }, true);
    window.addEventListener('resize', () => {
      const p = pop();
      if (p && !p.hidden) positionPop();
    });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && Date.now() - lastFetch >= POLL_MS) refresh();
    });
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS);
  });

  env.on('update', (next) => { apply(next); env.emit('update-state', next); });
  env.checkUpdate = refresh;
  env.updateState = () => state;
})();
