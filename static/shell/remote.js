// 界面遥控（DESIGN.md §10）：命令行 marglot ui …（因而 MCP）经服务端推来指令，本页按白名单执行并应答。
// 下行是 SSE（/api/ui/events，断线由浏览器自动重连）；页面编号每次载入新生成。键盘、鼠标、可见性变化、切工作区时
// 报告最近活跃、当前工作区与形态（最多每秒一次），服务端据此把不指定页面的指令发给最近活跃的页面。
// 指令只能是 ACTIONS 里的几种，参数都是数据；本页不执行任意代码。
'use strict';
(function () {
  const T = window.Tiling;
  const env = T.env;
  const C = window.WmCore;
  const S = window.Sentence;
  const ID = 'p' + Math.random().toString(36).slice(2, 8);
  // view 参数：任意语言码、'a|b'（双栏左右语言）、dual / 旧值 both（文档前两种语言双栏）。
  const viewToken = (v) => (v === 'both' ? 'dual' : String(v || ''));

  // ---------------------------------------------------------------- 指令
  const wsOf = (id) => C.workspaceOf(T.state, id);
  function needWindow(id) {
    if (!T.state.windows[id]) throw new Error(`没有窗口 ${id}`);
    return id;
  }
  // 窗口的描述：应用与应用自己的状态（阅读窗口为 pid、doc、view、base、anchor）。没去过的工作区里的窗口还没有实例，用记录的状态。
  function describe(id) {
    const rec = T.state.windows[id];
    const inst = env.instance(id);
    return { id, app: rec.app, floating: C.isFloating(T.state.workspaces[wsOf(id)], id), ...(inst ? inst.serialize() : rec.state) };
  }

  function layout() {
    const s = T.state;
    const workspaces = Object.entries(s.workspaces).map(([n, ws]) => ({
      n: +n, paper: ws.paper || null, focus: ws.focus, fullscreen: ws.fullscreen, tree: ws.tree, windows: C.allIds(ws).map(describe),
    }));
    return { client: ID, mode: T.mode, active: s.active, focus: (s.workspaces[s.active] || {}).focus || null,
      apps: T.apps().map((a) => a.name), workspaces };
  }

  // 开窗：与启动器相同（在焦点窗口处 dwindle 切分）。阅读窗口可以开多个；别的应用每个工作区一个（已开着就聚焦）。
  async function open({ app, paper, doc, lang, workspace, round, status }) {
    const spec = T.apps().find((a) => a.name === app);
    if (!spec) throw new Error(`没有应用 ${app}（可用：${T.apps().map((a) => a.name).join('、')}）`);
    if (app === 'briefs') {
      const res = await env.openBriefs({ workspace });
      return { window: res.briefs, workspace: res.workspace };
    }
    if (workspace || (paper && paper !== env.paper())) T.showWorkspace(workspace, paper);
    const pid = paper || env.paper();
    let id;
    if (spec.paper) {
      if (!pid) throw new Error('当前工作区还没有论文：加 --paper');
      id = T.open({ app, state: { pid, doc: doc || 'main', ...(lang ? { view: lang } : {}) } });
    } else {
      // 批注列表窗口可带筛选（round / status）：新开时作初始状态，已开着时经 open(target) 改筛选。
      const filter = round || status ? { ...(round ? { round: String(round) } : {}), ...(status ? { status: status === 'any' ? '' : status } : {}) } : undefined;
      id = env.showApp(app, { ...(doc ? { doc } : {}), ...(lang ? { lang } : {}), ...(filter || {}) }, filter);
    }
    return { window: id, workspace: T.state.active };
  }

  // 阅读窗口载入好（并等窗口动画结束）后的实例。
  function docReady(pid, doc) {
    return new Promise((resolve) => setTimeout(() => env.whenDoc(pid, doc, resolve), S.SETTLE_MS));
  }

  // 跳到段落（或其中一句）并高亮这一句与另一种语言里的对应句；pdf 为真时 PDF 窗口也跳过去。
  async function goto({ paper, doc = 'main', para, sentence, quote, lang, pdf }) {
    env.showDoc(paper, doc);
    const inst = await docReady(paper, doc);
    const win = inst.win;
    const el = win.rowElOf(para);
    if (!el) throw new Error(`${doc} 里没有段落 ${para}`);
    let side = lang || (win.viewState ? win.viewState.langs[0] : 'zh');
    let found = null;
    if (sentence) {
      found = S.nth(el, side, sentence - 1);
      if (!found) throw new Error(`段落 ${para} 的${(win.data && win.data.profiles && win.data.profiles[side] && win.data.profiles[side].label) || side}没有第 ${sentence} 句`);
    } else if (quote) {
      for (const l of lang ? [lang] : (win.viewState ? win.viewState.langs : ['zh', 'en'])) {
        found = S.match(el, l, S.norm(quote).out);
        if (found) { side = l; break; }
      }
      if (!found) throw new Error(`段落 ${para} 里找不到“${quote}”`);
    }
    const { target, marks } = S.highlight(win, el, side, found);
    if (target !== null) S.scrollTo(win.scroller, target);
    if (pdf) {
      const locate = win.part('pdfLocate');
      if (!locate) throw new Error('没有启用 PDF 阅读器，不能 --pdf');
      locate({ para, lang: side, text: found ? found.text : '' });
    }
    // 高亮了什么：每种语言一句（或相邻两句）的文字，整段为 null。
    const highlight = Object.fromEntries(marks.map((m) => [m.lang, m.el ? null : m.flat.text.slice(m.start, m.end).trim()]));
    return { window: win.id, para, highlight };
  }

  function workspace({ n, paper }) {
    T.showWorkspace(n, paper, true);
    return { workspace: T.state.active, paper: env.paper() };
  }

  function focus({ window: id }) {
    needWindow(id);
    if (wsOf(id) !== T.state.active) T.showWorkspace(wsOf(id));
    T.run('select', id);
    return { window: id, workspace: T.state.active };
  }

  function close({ window: id }) {
    T.run('close', null, needWindow(id));
    return { closed: id };
  }

  // 关闭整个工作区（窗口与论文绑定；有未保存的源码修改时页面先确认，取消则 closed 为 0），页面上同样给撤销提示。
  function closeWorkspace({ n }) {
    return { workspace: n, closed: T.closeWorkspace(n) };
  }

  function view({ window: id, view: v }) {
    const inst = env.instance(needWindow(id));
    if (!inst || !inst.setView) throw new Error(`窗口 ${id} 不是打开过的阅读窗口`);
    const want = viewToken(v);
    inst.setView(want);
    const got = inst.serialize().view;
    if (want !== 'dual' && !want.includes('|') && got !== want) throw new Error(`窗口 ${id} 的文档没有语言 ${want}`);
    return { window: id, view: got };
  }

  function briefs({ workspace }) {
    return env.openBriefs({ workspace });
  }

  const ACTIONS = { layout, open, goto, workspace, focus, close, 'close-workspace': closeWorkspace, view, briefs };

  async function execute(cmd) {
    let reply;
    try {
      if (!Object.hasOwn(ACTIONS, cmd.action)) throw new Error(`不支持的指令 ${cmd.action}`);
      reply = { id: cmd.id, ok: true, result: await ACTIONS[cmd.action](cmd.args || {}) };
    } catch (err) {
      reply = { id: cmd.id, ok: false, error: err.message };
    }
    env.api('ui/ack', { method: 'POST', body: reply }).catch(() => {});  // 服务端不在了就算了
  }

  // ---------------------------------------------------------------- 连接、多标签租约调度与活跃报告
  const MAX_SSE = 2;
  const PEER_TTL_MS = 45000;
  const HEARTBEAT_MS = 15000;
  const DISCOVERY_MS = 40;
  let source = null;
  let started = false;
  let suspended = false;
  let readyToOpen = false;
  let initTimer = 0;
  let lastActive = Date.now();
  let lastBroadcast = 0;
  const peers = new Map();  // 同源其他标签页 → { activeAt, visible, seenAt }
  let channel = null;
  let timer = 0;
  let active = false;

  function broadcast(type) {
    if (!channel) return;
    try {
      channel.postMessage({ type, id: ID, activeAt: lastActive, visible: !document.hidden });
    } catch { /* 通道已关闭时忽略 */ }
  }

  function prunePeers(now = Date.now()) {
    for (const [id, info] of peers) {
      if (now - info.seenAt > PEER_TTL_MS) peers.delete(id);
    }
  }

  // 同源最多保持 MAX_SSE 条 SSE：可见标签页优先，其次按最近活跃降序，再按编号字典序降序确定性打破平局。
  function shouldConnect() {
    const now = Date.now();
    prunePeers(now);
    const list = [{ id: ID, activeAt: lastActive, visible: !document.hidden }];
    for (const [id, info] of peers) list.push({ id, activeAt: info.activeAt, visible: !!info.visible });
    list.sort((a, b) => ((b.visible ? 1 : 0) - (a.visible ? 1 : 0)) || (b.activeAt - a.activeAt) || (b.id > a.id ? 1 : b.id < a.id ? -1 : 0));
    return list.findIndex((x) => x.id === ID) < MAX_SSE;
  }

  function report(isActive) {
    if (!source) return;
    active = active || isActive;
    if (!timer) timer = setTimeout(send, 1000);
  }
  function send() {
    timer = 0;
    if (!source) { active = false; return; }
    const body = { active, mode: T.mode, workspace: T.state.active, paper: env.paper(), visible: !document.hidden };
    active = false;
    env.api(`ui/clients/${ID}`, { method: 'POST', body }).catch(() => {});  // 还没连上时下次再报
  }

  function openSource() {
    if (source) return false;
    const s = new EventSource(`api/ui/events?client=${ID}&mode=${T.mode}`);
    source = s;
    s.onopen = () => {
      if (source !== s) return;
      report(false);
      env.emit('sse-open');
      // 断线期间可能切换过插件或完成了后台版本检查。
      env.api('plugins').then((data) => env.emit('plugins', data.enabled)).catch(() => {});
      if (env.checkUpdate) env.checkUpdate();
    };
    s.onmessage = (ev) => {
      if (source !== s) return;
      const cmd = JSON.parse(ev.data);
      if (cmd.event === 'plugins') env.emit('plugins', cmd.enabled);
      else if (cmd.event === 'update') env.emit('update', cmd.status);
      else if (cmd.event === 'upgrade') env.emit('upgrade', cmd);
      else if (cmd.event === 'restarting') env.emit('restarting', cmd);
      else if (cmd.event === 'briefs') {
        const changed = Array.isArray(cmd.changed) ? cmd.changed : [];
        if (changed.length) changed.forEach((id) => env.reloadDoc('_briefs', id));
        else env.reloadDoc('_briefs');
        env.emit('briefs', cmd);
      } else if (cmd.event === 'briefs-notes') {
        if (!document.querySelector('.note-editor')) env.review('_briefs').refreshNotes().catch(() => {});
        env.emit('briefs', cmd);
      } else execute(cmd);
    };
    return true;
  }

  function closeSource(notifyServer = false, keepalive = false) {
    if (timer) { clearTimeout(timer); timer = 0; active = false; }
    if (!source) return false;
    const s = source;
    source = null;
    s.close();
    if (notifyServer) {
      fetch(`api/ui/clients/${ID}`, {
        method: 'POST',
        headers: { 'X-Paper-Review': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify({ disconnect: true, visible: !document.hidden }),
        keepalive,
      }).catch(() => {});
    }
    return true;
  }

  function syncLease() {
    if (suspended) {
      closeSource(true, false);
      return;
    }
    if (shouldConnect()) {
      if (readyToOpen) openSource();
    } else {
      closeSource(true, false);
    }
  }

  function markActive(forceBroadcast = false) {
    if (suspended) return;
    const now = Date.now();
    lastActive = now;
    readyToOpen = true;
    if (initTimer) { clearTimeout(initTimer); initTimer = 0; }
    const wasDisconnected = !source;
    if (forceBroadcast || wasDisconnected || now - lastBroadcast >= 1000) {
      lastBroadcast = now;
      broadcast('state');
    }
    syncLease();
    if (wasDisconnected && source) {
      if (env.poll) env.poll();
      report(true);
    } else {
      report(true);
    }
  }

  function connect() {
    if (started) return;
    started = true;
    if (typeof BroadcastChannel === 'function') {
      try {
        channel = new BroadcastChannel('marglot-remote');
        channel.onmessage = (ev) => {
          const msg = ev.data;
          if (!msg || !msg.id || msg.id === ID) return;
          const now = Date.now();
          if (msg.type === 'bye') {
            peers.delete(msg.id);
            syncLease();
            return;
          }
          if (msg.type === 'hello' || msg.type === 'state' || msg.type === 'beat') {
            peers.set(msg.id, { activeAt: Number(msg.activeAt) || 0, visible: !!msg.visible, seenAt: now });
            if (msg.type === 'hello' && !suspended) broadcast('state');
            syncLease();
          }
        };
      } catch { channel = null; }
    }
    for (const name of ['keydown', 'pointerdown', 'wheel']) {
      document.addEventListener(name, () => markActive(false), { capture: true, passive: true });
    }
    window.addEventListener('focus', () => markActive(true));
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        markActive(true);
      } else {
        lastBroadcast = Date.now();
        broadcast('state');
        syncLease();
        report(false);
      }
    });
    window.addEventListener('pagehide', () => {
      suspended = true;
      if (initTimer) { clearTimeout(initTimer); initTimer = 0; }
      broadcast('bye');
      closeSource(true, true);
    });
    window.addEventListener('pageshow', (ev) => {
      if (!ev.persisted) return;
      suspended = false;
      readyToOpen = true;
      lastActive = Date.now();
      broadcast('hello');
      syncLease();
      if (env.poll) env.poll();
    });
    env.on('wm', () => report(false));
    env.on('mode', () => report(false));
    setInterval(() => {
      if (suspended) return;
      broadcast('beat');
      syncLease();
    }, HEARTBEAT_MS);

    broadcast('hello');
    if (channel) {
      initTimer = setTimeout(() => {
        initTimer = 0;
        readyToOpen = true;
        syncLease();
      }, DISCOVERY_MS);
    } else {
      readyToOpen = true;
      syncLease();
    }
  }

  env.on('ready', connect);
})();
