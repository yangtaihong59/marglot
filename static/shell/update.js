// 顶栏新版本提示、一键升级小面板与服务重启覆盖层：只读服务端缓存（/api/update），
// 支持本机同源一键触发后台升级（POST /api/update/upgrade），经 SSE 与轮询更新进度并在重启后自动接回。
'use strict';
(function () {
  const env = window.Tiling.env;
  const POLL_MS = 30 * 60 * 1000;
  const UPGRADE_POLL_MS = 1000;
  const RESTART_POLL_MS = 350;
  const RESTART_TIMEOUT_MS = 30 * 1000;
  const UPGRADED_KEY = 'marglot:upgraded';
  const STAGES = [
    { id: 'checking', label: '检查' },
    { id: 'pulling', label: '拉取' },
    { id: 'reinstalling', label: '重装' },
    { id: 'verifying', label: '验证' },
  ];

  let state = null;
  let upgrade = null;
  let canUpgrade = true;
  let bootId = '';
  let lastFetch = 0;
  let copyTimer = 0;
  let upgradePollTimer = 0;
  let dirtyWarning = '';
  let upgradedBanner = '';
  let restarting = false;
  let restartPrevBootId = '';
  let restartVersion = '';
  let restartPollTimer = 0;
  let restartStartedAt = 0;

  const chip = () => document.getElementById('update-chip');
  const pop = () => document.getElementById('update-pop');
  const dialog = () => document.getElementById('upgrade-dialog');
  const overlay = () => document.getElementById('restart-overlay');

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

  // 与设置页一致：复用各窗口实例的 dirty()（含源码按块编辑）以及页面上未保存的输入框。
  function hasUnsavedEdits() {
    return env.windows().some(({ inst }) => inst.dirty?.()) ||
      [...document.querySelectorAll('textarea:not([readonly])')].some((el) => el.value !== el.defaultValue);
  }

  function confirmUpgrade(curLabel, latLabel) {
    const dlg = dialog();
    const desc = document.getElementById('upgrade-desc');
    const text = `从 ${curLabel} 升级到 ${latLabel}`;
    if (!dlg || typeof dlg.showModal !== 'function') return Promise.resolve(window.confirm(text));
    if (desc) desc.textContent = text;
    return new Promise((resolve) => {
      const onClose = () => resolve(dlg.returnValue === 'ok');
      dlg.addEventListener('close', onClose, { once: true });
      dlg.returnValue = 'cancel';
      dlg.showModal();
      const title = document.getElementById('upgrade-title');
      if (title) title.focus();
    });
  }

  function isUpgrading() {
    return !!(upgrade && upgrade.state === 'running');
  }

  function close(restoreFocus = false) {
    const p = pop();
    const c = chip();
    upgradedBanner = '';
    dirtyWarning = '';
    if (!p || p.hidden) return;
    p.hidden = true;
    if (c) c.setAttribute('aria-expanded', 'false');
    if (restoreFocus && c && !c.hidden) c.focus();
  }

  function updateChip() {
    const c = chip();
    if (!c) return;
    const running = isUpgrading();
    const show = running || !!(state && state.notice);
    c.hidden = !show;
    c.textContent = running ? '升级中…' : '有新版本';
    c.classList.toggle('is-upgrading', running);
  }

  function renderSteps(esc) {
    if (!upgrade || (upgrade.state !== 'running' && upgrade.state !== 'failed')) return '';
    const stages = Array.isArray(upgrade.stages) && upgrade.stages.length ? upgrade.stages : STAGES;
    const idx = stages.findIndex((s) => s.id === upgrade.stage);
    const items = stages.map((s, i) => {
      let cls = 'pending';
      let mark = String(i + 1);
      if (idx >= 0 && i < idx) { cls = 'done'; mark = '✓'; }
      else if (idx >= 0 && i === idx) {
        cls = upgrade.state === 'failed' ? 'failed' : 'active';
        mark = upgrade.state === 'failed' ? '!' : '…';
      }
      return `<li class="up-step is-${cls}" data-stage="${esc(s.id)}"><span class="up-step-dot">${mark}</span><span>${esc(s.label)}</span></li>`;
    }).join('');
    const note = upgrade.state === 'running'
      ? '<p class="up-progress-note">升级期间服务照常可用，验证通过后将自动重启。</p>'
      : '';
    const err = upgrade.state === 'failed' && upgrade.error
      ? `<pre class="up-error">${esc(upgrade.error)}</pre>`
      : '';
    return `<div class="up-progress"><ol class="up-steps" aria-label="升级进度">${items}</ol>${note}${err}</div>`;
  }

  function renderPop() {
    const p = pop();
    if (!p) return;
    const esc = env.esc;

    if (upgradedBanner) {
      p.innerHTML =
        `<div class="up-head"><h3 class="up-title" tabindex="-1">已升级到 ${esc(upgradedBanner)}</h3></div>` +
        '<p class="up-done-desc">服务已重启并恢复当前页面。</p>' +
        '<div class="up-foot"><button type="button" class="btn primary small up-done-ok">知道了</button></div>';
      const okBtn = p.querySelector('.up-done-ok');
      okBtn.addEventListener('click', () => close(false));
      return;
    }

    if (!state) return;
    const cur = (state.current && state.current.label) || '–';
    const lat = (state.latest && state.latest.label) || '–';
    const cmd = state.upgrade_command || 'marglot upgrade';
    const running = isUpgrading();
    const commits = state.commits > 0 ? `<span class="up-count">新增 ${state.commits} 个提交</span>` : '';
    const notes = state.changelog && state.changelog.length
      ? '<div class="up-notes"><div class="up-sub">更新要点</div><ul>' +
        state.changelog.map((t) => `<li>${esc(t)}</li>`).join('') + '</ul></div>'
      : '';
    const stepsHtml = renderSteps(esc);
    const warnHtml = dirtyWarning ? `<p class="up-warn" role="alert">${esc(dirtyWarning)}</p>` : '';
    const permDisabled = !canUpgrade;
    const upgradeDisabled = running || permDisabled;
    const upgradeLabel = running ? '升级中…' : '升级并重启';
    const permTitle = permDisabled ? ' title="只能在运行服务的电脑上升级"' : '';
    const permNote = permDisabled ? '<p class="up-perm">只能在运行服务的电脑上升级</p>' : '';
    const footHtml = running
      ? ''
      : '<div class="up-foot"><button type="button" class="btn ghost small up-dismiss">此版本不再提示</button></div>';

    p.innerHTML =
      `<div class="up-head"><h3 class="up-title" tabindex="-1">${running ? '正在升级' : '有新版本'}</h3>${commits}</div>` +
      `<dl class="up-meta"><dt>当前版本</dt><dd>${esc(cur)}</dd><dt>最新版本</dt><dd>${esc(lat)}</dd></dl>` +
      notes +
      stepsHtml +
      warnHtml +
      `<div class="up-cmd"><code>${esc(cmd)}</code></div>` +
      '<div class="up-actions">' +
      '<button type="button" class="btn ghost small up-copy">复制命令</button>' +
      `<button type="button" class="btn primary small up-upgrade"${upgradeDisabled ? ' disabled' : ''}${permTitle}>${upgradeLabel}</button>` +
      '</div>' +
      permNote +
      footHtml;

    const copyBtn = p.querySelector('.up-copy');
    copyBtn.addEventListener('click', async () => {
      const ok = await copyText(cmd);
      if (!ok) { env.toast('复制失败，请手动复制命令', true); return; }
      copyBtn.textContent = '已复制';
      env.toast(`已复制：${cmd}`);
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => { if (copyBtn.isConnected) copyBtn.textContent = '复制命令'; }, 2000);
    });

    const upgradeBtn = p.querySelector('.up-upgrade');
    upgradeBtn.addEventListener('click', () => triggerUpgrade(cur, lat));

    const dismissBtn = p.querySelector('.up-dismiss');
    if (dismissBtn) {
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
  }

  function positionPop() {
    const p = pop();
    if (!p) return;
    const c = chip();
    const anchor = (c && !c.hidden) ? c : document.getElementById('settings-btn');
    const w = p.offsetWidth;
    if (!anchor) {
      p.style.left = `${Math.max(8, window.innerWidth - w - 12)}px`;
      p.style.top = '48px';
      return;
    }
    const r = anchor.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8));
    p.style.left = `${left}px`;
    p.style.top = `${r.bottom + 6}px`;
  }

  function open() {
    const p = pop();
    const c = chip();
    if (!p || (!upgradedBanner && !isUpgrading() && (!state || !state.notice))) return;
    renderPop();
    p.hidden = false;
    if (c && !c.hidden) c.setAttribute('aria-expanded', 'true');
    positionPop();
    const title = p.querySelector('.up-title');
    if (title) title.focus();
  }

  function showUpgradedBanner(version) {
    upgradedBanner = version || (state && state.current && state.current.label) || '';
    if (!upgradedBanner) return;
    updateChip();
    open();
  }

  function stopUpgradePoll() {
    if (upgradePollTimer) {
      clearInterval(upgradePollTimer);
      upgradePollTimer = 0;
    }
  }

  function startUpgradePoll() {
    if (upgradePollTimer) return;
    upgradePollTimer = setInterval(async () => {
      if (restarting) { stopUpgradePoll(); return; }
      try {
        const data = await env.api('update/upgrade');
        if (typeof data.can_upgrade === 'boolean') canUpgrade = data.can_upgrade;
        if (data.boot_id) bootId = data.boot_id;
        applyUpgrade(data);
      } catch { /* 服务重启期间可能短暂不可达 */ }
    }, UPGRADE_POLL_MS);
  }

  function isStaleUpgrade(next) {
    return !!(upgrade && typeof upgrade.seq === 'number' && typeof next.seq === 'number' && next.seq < upgrade.seq);
  }

  function applyUpgrade(next) {
    if (!next || typeof next !== 'object') return;
    if (isStaleUpgrade(next)) return;
    upgrade = next;
    if (next.state === 'running') {
      dirtyWarning = '';
      startUpgradePoll();
    } else {
      stopUpgradePoll();
    }
    if (next.state === 'restarting') {
      enterRestarting(next.target_version || '', next.boot_id || bootId);
      return;
    }
    if (next.state === 'done' && next.message) {
      env.toast(next.message);
      refresh();
    }
    updateChip();
    const p = pop();
    if (p && !p.hidden) { renderPop(); positionPop(); }
  }

  async function triggerUpgrade(curLabel, latLabel) {
    if (!canUpgrade || isUpgrading() || restarting) return;
    if (hasUnsavedEdits()) {
      dirtyWarning = '有未保存的源码或编辑修改，请先保存或取消后再升级。';
      renderPop();
      positionPop();
      env.toast(dirtyWarning, true);
      return;
    }
    dirtyWarning = '';
    const confirmed = await confirmUpgrade(curLabel, latLabel);
    if (!confirmed) return;
    if (hasUnsavedEdits()) {
      dirtyWarning = '有未保存的源码或编辑修改，请先保存或取消后再升级。';
      renderPop();
      positionPop();
      env.toast(dirtyWarning, true);
      return;
    }
    try {
      const res = await env.api('update/upgrade', { method: 'POST' });
      if (res.boot_id) bootId = res.boot_id;
      applyUpgrade(res);
    } catch (err) {
      if (err.status === 403) {
        canUpgrade = false;
        renderPop();
        positionPop();
        env.toast('只能在运行服务的电脑上升级', true);
        return;
      }
      if (err.status === 409) {
        env.toast(err.message, true);
        env.api('update/upgrade').then(applyUpgrade).catch(() => {});
        return;
      }
      applyUpgrade({
        ...(upgrade || { stages: STAGES }),
        state: 'failed',
        stage: (upgrade && upgrade.stage) || 'checking',
        error: err.message,
      });
    }
  }

  function stopRestartPoll() {
    if (restartPollTimer) {
      clearInterval(restartPollTimer);
      restartPollTimer = 0;
    }
  }

  function enterRestarting(version, prevBoot) {
    const ov = overlay();
    if (version) restartVersion = version;
    if (!restarting) {
      restarting = true;
      restartPrevBootId = prevBoot || bootId;
      restartStartedAt = Date.now();
      stopUpgradePoll();
      if (env.persist) env.persist();
      const dlg = dialog();
      if (dlg && dlg.open) dlg.close('cancel');
      close(false);
    }
    if (ov) {
      const desc = ov.querySelector('.restart-desc');
      const actions = ov.querySelector('.restart-actions');
      if (desc) {
        desc.textContent = restartVersion
          ? `正在升级到 ${restartVersion}，服务恢复后将自动接回，当前工作区和阅读位置会保留。`
          : '服务恢复后将自动接回，当前工作区和阅读位置会保留。';
      }
      if (actions) actions.hidden = true;
      ov.hidden = false;
    }
    if (!restartPollTimer) {
      restartPollTimer = setInterval(checkRecovered, RESTART_POLL_MS);
    }
  }

  function leaveRestarting() {
    restarting = false;
    stopRestartPoll();
    const ov = overlay();
    if (ov) ov.hidden = true;
  }

  let checkingRecovery = false;
  async function checkRecovered() {
    if (!restarting || checkingRecovery) return;
    if (Date.now() - restartStartedAt > RESTART_TIMEOUT_MS) {
      const ov = overlay();
      if (ov) {
        const desc = ov.querySelector('.restart-desc');
        const actions = ov.querySelector('.restart-actions');
        if (desc) desc.textContent = '等待服务重启超时。如果新版本启动失败，请在终端手动运行 marglot serve 后刷新页面。';
        if (actions) actions.hidden = false;
      }
    }
    checkingRecovery = true;
    try {
      const res = await fetch('api/update', { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json().catch(() => null);
      if (!data || typeof data !== 'object') return;
      const newBoot = typeof data.boot_id === 'string' ? data.boot_id : '';
      const upState = data.upgrade && data.upgrade.state;
      // 1) 服务已完成原地重启（boot_id 变化）：保存目标版本并整页重载以加载新版本前端资源。
      if (restartPrevBootId && newBoot && newBoot !== restartPrevBootId) {
        const finalVer = (data.current && data.current.label) || restartVersion;
        try { sessionStorage.setItem(UPGRADED_KEY, JSON.stringify({ version: finalVer })); } catch { /* 忽略 */ }
        if (env.persist) env.persist();
        stopRestartPoll();
        window.location.reload();
        return;
      }
      // 2) 同进程恢复（例如重启状态已结束且未切换进程）：直接移除覆盖层并刷新面板状态。
      if (upState !== 'restarting') {
        const finalVer = (data.current && data.current.label) || restartVersion;
        leaveRestarting();
        apply(data);
        env.emit('update-state', data);
        if (!data.notice) showUpgradedBanner(finalVer);
      }
    } catch { /* 服务重启期间连接失败属预期 */ }
    finally { checkingRecovery = false; }
  }

  function apply(next) {
    if (!next || typeof next !== 'object') return;
    state = next;
    if (typeof next.can_upgrade === 'boolean') canUpgrade = next.can_upgrade;
    if (next.boot_id) {
      if (bootId && next.boot_id !== bootId) upgrade = null;
      bootId = next.boot_id;
    }
    if (next.upgrade && typeof next.upgrade === 'object' && !isStaleUpgrade(next.upgrade)) {
      upgrade = next.upgrade;
      if (upgrade.state === 'restarting') {
        enterRestarting(upgrade.target_version || '', bootId);
        return;
      }
      if (upgrade.state === 'running') startUpgradePoll();
      else stopUpgradePoll();
    }
    updateChip();
    const p = pop();
    if (!next.notice && !isUpgrading() && !upgradedBanner) close(false);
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

  function consumeUpgradedFlag() {
    let saved = null;
    try {
      const raw = sessionStorage.getItem(UPGRADED_KEY);
      if (raw) {
        sessionStorage.removeItem(UPGRADED_KEY);
        saved = JSON.parse(raw);
      }
    } catch { /* 忽略 */ }
    return saved && typeof saved.version === 'string' ? saved.version : '';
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
    const ov = overlay();
    if (ov) {
      const reloadBtn = ov.querySelector('.restart-reload');
      if (reloadBtn) reloadBtn.addEventListener('click', () => window.location.reload());
    }
    document.addEventListener('pointerdown', (ev) => {
      const dlg = dialog();
      if (dlg && dlg.open) return;
      const p = pop();
      if (!p || p.hidden) return;
      if (p.contains(ev.target) || (c && c.contains(ev.target))) return;
      close(false);
    });
    document.addEventListener('keydown', (ev) => {
      const dlg = dialog();
      if (dlg && dlg.open) return;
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

    const upgradedVer = consumeUpgradedFlag();
    refresh().then(() => {
      if (upgradedVer && !restarting) {
        const finalVer = (state && state.current && state.current.label) || upgradedVer;
        showUpgradedBanner(finalVer);
      }
    });
    setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS);
  });

  env.on('update', (next) => { apply(next); env.emit('update-state', next); });
  env.on('upgrade', (msg) => {
    if (msg && msg.boot_id) bootId = msg.boot_id;
    applyUpgrade(msg && msg.upgrade ? msg.upgrade : msg);
  });
  env.on('restarting', (msg) => {
    enterRestarting((msg && msg.version) || '', (msg && msg.boot_id) || bootId);
  });
  env.on('sse-open', () => {
    if (restarting) checkRecovered();
  });
  env.checkUpdate = refresh;
  env.updateState = () => state;
})();
