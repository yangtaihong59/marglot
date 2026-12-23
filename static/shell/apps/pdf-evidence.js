// PDF 批注阅读扩展。只消费宿主提供的文本位置、阅读窗口与公开服务，不修改 PDF.js 的文字节点。
'use strict';
(function () {
  window.Tiling.readerExt('pdf', 'pdf-view', { name: 'pdf-notes', attach });
  const notes = window.Tiling.env.ui.noteCards.register('pdf', {
    owner: 'pdf-view', actions: ['edit', 'delete', 'agree', 'question', 'followup', 'close', 'reopen'],
  });
  const KINDS = { note: '普通批注', evidence: '关联为证据', translate: '翻译', judge: '判断支持', explain: '解释' };
  const VERDICT = { direct: '直接支持', partial: '部分支持', contradiction: '矛盾', background: '背景', pending: '待核查' };
  const WHOLE = { support: '支持', partial: '部分支持', refute: '反驳', unknown: '不确定', confirm: '认可', reject: '有疑问' };
  const FIELDS = { question: '研究问题', method: '方法', conclusion: '结论', limitations: '局限性', relation: '与本文关系' };

  // 来源只描述身份、可用操作和请求。选字、排版、绘制与提交共享同一生命周期。
  const manuscript = {
    kinds: { note: '普通批注', translate: '翻译', judge: '请 Agent 核查', explain: '解释' },
    matches: (res, file) => res.doc === file.doc && res.lang === file.lang,
    url: (file) => `papers/${encodeURIComponent(file.pid)}/pdf/${encodeURIComponent(file.lang)}/annotations?${new URLSearchParams({ doc: file.doc })}`,
  };
  const literature = {
    kinds: KINDS,
    matches: (res, file) => res.bib === file.bib,
    url(file, pid) {
      const q = new URLSearchParams({ bib: file.bib, doc: file.doc || 'main' });
      for (const k of ['para', 'claim']) if (file[k]) q.set(k, file[k]);
      return `papers/${encodeURIComponent(pid)}/pdf/reference/evidence?${q}`;
    },
  };

  function attach({ host, root, env, scroll, text, goToPage, reference }) {
    const source = reference ? literature : manuscript;
    const kinds = source.kinds;
    const esc = env.esc;
    const events = new AbortController();
    const listen = (el, name, fn) => el.addEventListener(name, fn, { signal: events.signal });
    const bar = document.createElement('section');
    bar.className = 'pe-bar';
    bar.hidden = true;
    bar.innerHTML = `<div class="pe-tools">
      <details class="pe-summary"><summary>摘要</summary><div class="pe-digest"></div></details>
      <select class="pe-scope" aria-label="批注范围"><option value="current">当前引用</option><option value="paper">本文全部</option><option value="all">全部批注</option></select>
      <button class="pe-touch" type="button" aria-pressed="false" title="开启后长按选择文字，关闭后长按定位正文">选字</button>
      <button class="pe-toggle" type="button" aria-expanded="false">批注</button>
      <button type="button" data-act="refresh" title="刷新批注" aria-label="刷新批注">↻</button>
      </div><div class="pe-message" role="status"></div>
      <form class="pe-compose" hidden></form>`;
    const rail = document.createElement('aside');
    rail.className = 'pe-rail';
    rail.setAttribute('aria-label', reference ? '文献批注' : '稿件 PDF 批注');
    rail.hidden = true;
    const deck = document.createElement('div');
    deck.className = 'pe-deck notes-side';
    rail.append(deck);
    const lines = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    lines.setAttribute('class', 'pe-lines');
    lines.setAttribute('aria-hidden', 'true');
    const quick = document.createElement('button');
    quick.type = 'button';
    quick.className = 'pe-quick btn primary small';
    quick.textContent = '＋ 批注';
    quick.hidden = true;
    quick.setAttribute('aria-label', '批注所选 PDF 文字');
    const content = document.createElement('div');
    content.className = 'pe-content';
    const viewer = scroll.querySelector('.pdfViewer');
    scroll.append(content);
    content.append(viewer, rail);
    const tools = bar.querySelector('.pe-tools');
    host.tools.append(tools);
    root.append(bar, lines, quick);
    root.classList.add('pe-reader');
    const $ = (sel) => bar.querySelector(sel) || tools.querySelector(sel);
    const scope = $('.pe-scope'), toggle = $('.pe-toggle'), form = $('.pe-compose');
    const touch = $('.pe-touch');
    function touchMode(on) {
      touch.setAttribute('aria-pressed', String(on));
      root.classList.toggle('pe-select-text', on);
    }
    listen(touch, 'click', () => touchMode(touch.getAttribute('aria-pressed') !== 'true'));
    if (reference) {
      touch.title = '开启后长按选择文字';
    } else {
      scope.remove();
      $('.pe-summary').remove();

    }
    const message = (s) => { $('.pe-message').textContent = s; };
    let file, endpoint, data, draft, selection, destination;
    let seq = 0, saving = false, ready = false, narrow = false, show = true, active, pendingJump;
    let frames = [], frameId = 0, paintNeeded = false, align = false;
    const locations = new Map();
    const idOf = (el) => el?.closest('[data-id]')?.dataset.id;
    const element = (id) => deck.querySelector(`[data-id="${CSS.escape(id)}"]`);
    const find = (id) => data?.items.find((x) => x.id === id);
    const claimText = (x) => x?.statement || Object.values(x?.anchor?.quote || {}).find(Boolean) || '';
    function statement(item) {
      if (claimText(item) || !item.claim) return claimText(item);
      return claimText(data.items.find((x) => x.claim === item.claim && claimText(x)));
    }
    const current = (x) => file.claim ? x.claim === file.claim :
      file.para ? x.para === file.para && (!x.doc || x.doc === file.doc) : x.current;
    const visible = (x) => !reference || scope.value === 'all' || (scope.value === 'paper' ? x.claim || x.para : current(x));

    function summary(s = {}) {
      $('.pe-digest').innerHTML = `<p class="pe-meta">${s.kind === 'agent' ? 'Agent 摘要' : '原文摘取'} ${esc(s.notice)}</p>` +
        Object.entries(FIELDS).map(([key, title]) => {
          const source = s.sources?.find((x) => x.field === key && x.page);
          return `<p><b>${title}</b> ${esc(s[key] || '待补充')}${source ?
            ` <button type="button" data-page="${+source.page}" title="${esc(source.quote)}">第 ${+source.page} 页</button>` : ''}</p>`;
        }).join('') + (s.sources || []).filter((x) => x.field === 'excerpt').map((x) =>
          `<p><b>原文片段</b> ${esc(x.quote)} <button type="button" data-page="${+x.page}">第 ${+x.page} 页</button></p>`).join('');
    }

    const can = (item, action) => item?.actions?.includes(action) ?? !['edit', 'close', 'reopen', 'delete'].includes(action);
    const personal = x => x.kind === 'note' && x.history?.[0]?.author === 'user';
    const removable = x => can(x, 'delete') && x.revision != null;
    const reviewable = x => !personal(x) && (x.kind === 'evidence' || x.translation ||
      (x.verdict && x.verdict !== 'pending') || x.history?.some(h => h.author === 'agent'));
    function isReplied(x) {
      if (x.closed) return false;
      if (personal(x)) {
        const thread = x.history.slice(1).filter(h => h.text && ['reply', 'request', 'question'].includes(h.action));
        return thread.at(-1)?.author === 'agent';
      }
      const queued = data?.tasks?.some((t) => t.item === x.id && t.status === 'pending');
      if (x.pending ?? queued) return false;
      return reviewable(x) && x.history?.at(-1)?.action !== 'agree';
    }
    function personalCard(x, page) {
      const thread = x.history.slice(1).filter(h => h.text && ['reply', 'request', 'question'].includes(h.action));
      const replied = thread.at(-1)?.author === 'agent';
      const status = x.closed ? 'closed' : replied ? 'replied' : 'open';
      const actions = x.closed && can(x, 'reopen') ? notes.button('reopen', { style: 'btn small act-reopen' }) :
        replied && can(x, 'close') && can(x, 'request') ? notes.judgement() : '';
      const where = [x.from_previous_build ? '旧版批注' : '', page ? `第 ${page} 页` : ''].filter(Boolean).join(' · ');
      return notes.read({
        id: x.id, status, style: 'pe-card', focusable: true,
        meta: `<span class="when">${esc(where)}</span><span class="pe-status"></span>`,
        tools: notes.tools(can(x, 'edit') && x.revision != null, removable(x)),
        quote: x.original, text: x.history[0].text,
        replies: thread.map(h => h.author === 'agent' ? notes.replyHtml({ reply: h.text, reply_by: 'Agent' }) :
          `<div class="note-child"><div class="nc-meta">追问</div><div class="note-text">${esc(h.text)}</div></div>`).join(''),
        footer: '<span class="grow"></span>' + actions,
      });
    }

    function cardHtml(x) {
      const page = x.page || x.rects?.[0]?.page;
      if (personal(x)) return personalCard(x, page);
      const source = x.claim && data.items.find((other) => other.claim === x.claim && other.overall?.status_name);
      const ck = x.overall?.status_name ? x.overall : source?.overall;
      const asked = x.history?.[0]?.author === 'user' && x.history[0].action === 'create';
      const role = asked ? (x.kind === 'note' ? '我的批注' : '我的提问 · ' + (kinds[x.kind] || '核查')) :
        x.history?.[0]?.author === 'agent' && x.history[0].action === 'create' ? 'Agent 标注' : reference ? '主张摘录' : 'PDF 批注';
      const evaluated = x.verdict && x.verdict !== 'pending';
      // 完结会暂停派发，原任务仍保留 pending，供撤回时恢复。
      const queued = data.tasks?.some((t) => t.item === x.id && t.status === 'pending');
      const pending = !x.closed && (x.pending ?? queued);
      const line = (k, v) => v ? `<p><b>${k}</b> ${esc(v)}</p>` : '';
      const title = [x.from_previous_build ? '旧版批注' : '', x.claim, x.para,
        page ? `第 ${page} 页` : ''].filter(Boolean).join(' · ');
      return notes.frame({
        id: x.id, style: 'pe-card pe-evidence', focusable: true,
        head: `<span class="pe-origin${asked ? ' pe-user' : ''}">${esc(role)}</span><span>${esc(title)}</span>
          ${x.closed ? '<span class="review-closed">已完结</span>' : ''}
          <span class="pe-status">${['ambiguous', 'missing'].includes(x.location) ? '待定位' : ''}</span>
          <span class="pe-actions">
            ${removable(x) ? notes.button('delete', {label: '删除', title: '删除这条批注'}) : ''}
            <button type="button" class="pe-card-more" data-act="more" aria-haspopup="menu" aria-expanded="false" aria-label="更多批注操作">···</button>
          </span>`,
        body: `<details class="pe-quote"><summary><span>${esc(x.original)}</span><span class="pe-quote-label">引文</span></summary><blockquote>${esc(x.original)}</blockquote></details>
        ${line('译文', x.translation || (x.kind === 'note' ? '' : '待翻译'))}
        ${line('本文表述', statement(x))}
        ${line('备注', x.notes)}
        ${(!evaluated && x.kind !== 'evidence') ? '' : `<section class="pe-verdict"><strong>${evaluated ? 'Agent 摘录评价' : '摘录评价'} · ${VERDICT[x.verdict] || '待核查'}</strong>
        ${line('理由', x.reason)}${line('建议', x.suggestion)}</section>`}
        ${x.claim && ck?.status_name ? `<details><summary>整条主张 · ${esc(ck.status_name)}</summary>
          ${(ck.ai || []).map((a) => line(esc(a.model), [WHOLE[a.verdict] || a.verdict, a.reason].filter(Boolean).join(' · '))).join('')}
          ${ck.author ? line('作者', [WHOLE[ck.author.verdict], ck.author.note].filter(Boolean).join(' · ')) : ''}
          <button data-act="claim" type="button">查看核实详情</button></details>` : ''}
        ${notes.history(x.history, (h) => ({
          label: ({ question: '我的质疑', request: '我的追问',
            create: h.author === 'agent' ? 'Agent 标注' : x.kind === 'note' ? '批注' : '我的问题' })[h.action] ||
            (h.author === 'agent' ? 'Agent 回复' : '我'),
          text: h.text || ({ agree: '已认可这条摘录', close: '已完结', reopen: '已撤回完结' })[h.action],
        }))}
        ${pending ? '<p class="pe-meta">已交给 Agent，等待核查</p>' : ''}
        ${x.closed && queued ? '<p class="pe-meta">核查已暂停，撤回完结后恢复待办</p>' : ''}`,
        footer: '',
      });
    }

    function place() {
      const small = root.clientWidth < 630;
      if (small !== narrow) { narrow = small; show = !small || !!inline && form.parentNode !== root; }
      root.classList.toggle('pe-narrow', narrow);
      deck.style.setProperty('--rail-frame-max', Math.max(180, scroll.clientHeight - 24) + 'px');
      rail.hidden = !show || !frames.length;
      const label = !rail.hidden ? (narrow ? '看 PDF' : '收起批注') : `批注 ${frames.length}`;
      if (toggle.textContent !== label) toggle.textContent = label;   // 拖动中每帧都会走到这里，没变就不弄脏布局
      toggle.setAttribute('aria-expanded', String(!rail.hidden));
      root.style.setProperty('--pe-head', bar.offsetHeight + 'px');
      const hadRail = content.classList.contains('pe-with-rail');
      content.classList.toggle('pe-with-rail', !rail.hidden && !narrow);
      if (hadRail !== content.classList.contains('pe-with-rail')) scroll.dispatchEvent(new Event('pdf-layout'));
      tools.hidden = bar.hidden;
      schedule(false, true);
    }
    const observer = new ResizeObserver(place);
    observer.observe(root);
    observer.observe(bar);
    const cards = new ResizeObserver(() => {
      if (inline && form.contains(document.activeElement)) reveal = true;
      schedule();
    });
    function render(jump = false) {
      cards.disconnect();
      clearInk();
      const entries = data.items.filter(visible);
      if (!entries.some((x) => x.id === active)) active = (entries.find(current) || entries[0])?.id;
      deck.innerHTML = entries.map(cardHtml).join('');
      frames = entries.map((item, index) => {
        const card = deck.children[index];
        cards.observe(card);
        return { card, item };
      });
      const empty = !entries.length && data.items.length ? '此范围暂无批注，可切换到全部批注' : '';
      message([empty, ...(data.warnings || [])].filter(Boolean).join(' · '));
      place();
      schedule(true, true);
      if (jump && active) focus(active, true);
    }

    function clearInk() {
      scroll.querySelectorAll('.pe-mark').forEach((el) => el.remove());
      locations.clear();
    }
    function paint() {
      if (!ready) return;
      for (const f of frames) {
        const hit = text.locate(f.item);
        locations.set(f.item.id, hit);
        const status = f.card.querySelector('.pe-status');
        if (status) status.textContent = hit.state;
        // PDF.js 只重建部分页。复用其余页上的标记，避免缩放和后台加载导致目标闪断。
        f.marks ||= [];
        let used = 0;
        for (const r of hit.rects) {
          const page = text.page(r.page);
          if (!page) continue;
          const mark = f.marks[used] || document.createElement('span');
          f.marks[used++] = mark;
          mark.classList.add('pe-mark');
          mark.dataset.id = f.item.id;
          mark.setAttribute('aria-hidden', 'true');
          Object.assign(mark.style, { left: r.x * 100 + '%', top: r.y * 100 + '%', width: r.w * 100 + '%', height: r.h * 100 + '%' });
          if (mark.parentNode !== page) page.append(mark);
        }
        f.marks.splice(used).forEach((el) => el.remove());
        f.first = f.marks[0];
      }
    }

    function schedule(repaint = false, sync = false) {
      paintNeeded ||= repaint;
      align ||= sync;
      if (!frameId) frameId = requestAnimationFrame(layout);
    }
    function layout() {
      frameId = 0;
      if (paintNeeded) { paintNeeded = false; paint(); }
      if (!ready || !frames.length) { lines.replaceChildren(); return; }
      const area = scroll.getBoundingClientRect();
      for (const f of frames) {
        f.card.classList.toggle('active', f.item.id === active);
        const target = f.first || text.page(f.item.page);
        f.top = target ? target.getBoundingClientRect().top - area.top + scroll.scrollTop : 12;
        f.height = f.card.offsetHeight;
      }
      for (const el of scroll.querySelectorAll('.pe-mark')) el.classList.toggle('active', el.dataset.id === active);
      const ordered = [...frames].sort((a, b) => a.top - b.top);
      if (!rail.hidden && !narrow) window.Tiling.env.ui.marginLayout.arrange(ordered, element(active));
      const jump = frames.find((f) => pendingJump && f.item.id === pendingJump);
      if (jump && (jump.first || !jump.item.page || locations.get(jump.item.id)?.state !== '待载入')) {
        pendingJump = null;
        if (jump.first) {
          // 先确保目标卡完整可读。相邻卡能一起放下时，保留它们的上下边框。
          const room = Math.max(12, area.height - jump.height - 12);
          const previous = jump.top - ordered[0].top + 12;
          const last = ordered.at(-1);
          const next = area.height - (last.top + last.height - jump.top) - 12;
          const gap = narrow || rail.hidden ? area.height / 3 : Math.min(room,
            Math.max(previous <= room ? previous : 12, Math.min(area.height / 3, next > 0 ? next : room)));
          scroll.scrollTop = Math.max(0, jump.top - gap);
        }
      }
      if (rail.hidden || narrow) {
        lines.replaceChildren();
        if (!rail.hidden && align) scroll.scrollTop = Math.max(0, (element(active)?.offsetTop || 0) - 12);
        align = false;
        return;
      }
      for (const f of ordered) f.card.style.top = f.top + 'px';
      const end = ordered.at(-1);
      deck.style.height = Math.max(0, end.top + end.height + 24) + 'px';
      if (reveal) {
        reveal = false;
        form.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
      align = false;
      const base = root.getBoundingClientRect();
      const edge = rail.getBoundingClientRect().left - base.left - 5;
      const paths = [];
      for (const f of ordered) {
        if (f.item.id !== active) continue;
        const a = f.marks?.map((el) => el.getBoundingClientRect()).find((r) =>
          r.bottom > area.top && r.top < area.bottom && r.left < area.right && r.right > area.left);
        if (!a) continue;
        const b = f.card.getBoundingClientRect();
        // 连线只在纸张外的留白中行进，双栏文本不被横线穿过。
        const pageEdge = f.first.closest('.page').getBoundingClientRect().right - base.left;
        const x = Math.min(edge, pageEdge + 2), y = a.bottom - base.top;
        const d = window.Tiling.env.ui.marginLayout.path(x, y, edge, b.left - base.left - 4, b.top - base.top + 14);
        paths.push(`<path class="${f.item.id === active ? 'active' : ''}" d="${d}"/>`);
      }
      lines.innerHTML = paths.join('');
    }

    function focus(id, jump) {
      const item = find(id);
      if (!item) return;
      active = id;
      if (jump) {
        pendingJump = id;
        if (ready) goToPage(item.page || item.rects?.[0]?.page);
      }
      schedule(false, true);
    }

    // 桌面让编辑器占据同一张旁注卡的位置。触屏沿用阅读框底部输入面板。
    let inline, reveal = false;
    function focusInput(input, toEnd = false) {
      if (!input) return;
      if (document.activeElement === input && getSelection()?.type === 'None') input.blur();
      input.focus({ preventScroll: true });
      if (toEnd) {
        input.setSelectionRange(input.value.length, input.value.length);
        input.scrollTop = input.scrollHeight;
      }
    }
    function resetForm(cancel = false) {
      const session = inline;
      inline = null;
      reveal = false;
      if (session) {
        bar.append(form);
        form.className = 'pe-compose';
        form.removeAttribute('style');
        delete form.dataset.id;
        scope.disabled = false;
        if (cancel) { active = session.active; show = session.show; }
      }
      draft = null;
      form.hidden = true;
      form.replaceChildren();
      if (session && cancel) {
        render();
        scroll.scrollTop = session.top;
        scroll.focus({ preventScroll: true });
      } else if (!session) place();
    }
    function write(payload) {
      const item = find(payload.id);
      const editing = payload.action === 'edit';
      const reply = payload.action === 'request';
      inline = { active, show, top: scroll.scrollTop };
      draft = payload;
      scope.disabled = true;
      quick.hidden = true;
      getSelection().removeAllRanges();
      const cancel = () => { if (!saving) resetForm(true); };
      form.hidden = false;
      if (reply) {
        form.classList.add('followup-form');
        element(item.id).append(form);
      } else {
        const anchor = item || { ...payload, id: 'draft', location: 'manual' };
        form.dataset.id = anchor.id;
        if (narrow || env.mode() !== 'desk') {
          root.append(form);
          form.classList.add('pe-sheet');
        } else {
          const existing = frames.find(f => f.item.id === anchor.id);
          if (existing) {
            cards.unobserve(existing.card);
            existing.card.replaceWith(form);
            existing.card = form;
          } else {
            deck.append(form);
            frames.push({ card: form, item: anchor });
          }
          cards.observe(form);
          show = true;
          active = anchor.id;
        }
      }
      const input = reply ? notes.followup(form, { cancel }) : notes.editor(form, {
        editing, where: (item || payload).page ? `第 ${(item || payload).page} 页` : '',
        quote: (item || payload).original, value: item?.history[0].text, cancel,
      });
      if (item) active = item.id;
      reveal = true;
      place();
      schedule(true, true);
      focusInput(input, true);
    }
    function compose(payload, title, required) {
      if (draft || saving) { focusInput(form.querySelector('textarea')); return; }
      if (reference) $('.pe-summary').open = false;
      quick.hidden = true;
      if (payload.kind === 'note' || payload.action === 'edit' ||
          (payload.action === 'request' && personal(find(payload.id)))) return write(payload);
      if (!getSelection().isCollapsed) getSelection().removeAllRanges();
      draft = payload;
      const claimOptions = new Map();
      if (file.claim) claimOptions.set(file.claim, file.para);
      for (const x of data.items) if (x.claim) claimOptions.set(x.claim, x.para);
      const quote = payload.original || find(payload.id)?.original;
      form.innerHTML = `<div class="pe-caption"><strong>${esc(title)}</strong><span>${esc(quote)}</span></div>`;
      if (payload.action === 'create' && payload.kind !== 'note' && claimOptions.size) {
        const selected = file.claim || find(active)?.claim;
        form.insertAdjacentHTML('beforeend', `<label>本文主张 <select name="claim"><option value="">当前引用</option>${
          [...claimOptions].map(([id, para]) => `<option value="${esc(id)}" ${id === selected ? 'selected' : ''}>${esc(id)} · ${esc(para)}</option>`).join('')
        }</select></label>`);
      }
      if (reference && payload.action === 'create') {
        form.insertAdjacentHTML('beforeend', `<details class="pe-more-kinds"><summary>更多选项</summary><div class="pe-selection">${Object.entries(kinds).map(([k, v]) => `<button type="button" data-kind="${k}" aria-pressed="${k === payload.kind}">${v}</button>`).join('')}${active && can(find(active), 'locate') && locations.get(active)?.state === '待定位' ? '<button type="button" data-kind="locate">标定当前摘录</button>' : ''}</div></details>`);
      }
      form.hidden = false;
      const input = notes.compose(form, payload.id ? 'reply' : 'new', {
        label: title, placeholder: required ? '写下你的问题或看法' : '补充给 Agent 的要求（可选）',
        action: payload.kind === 'note' ? '保存批注' : '提交给 Agent', required,
        cancel: () => { if (!saving) resetForm(); },
      });
      place();
      focusInput(input, true);
    }

    function pdfLink({ page, note, claim }) {
      if (!file || !data) return null;
      const target = reference ? { kind: 'ref', bib: file.bib, claim: claim || undefined } : { kind: 'pdf', lang: file.lang };
      return { ...target, paper: file.pid || host.state.pid, doc: file.doc || 'main', page, note, fingerprint: data.fingerprint };
    }
    // PDF.js 和批注并行加载。两者都就绪才执行一次定位，避免稍后异步刷新把用户拉回原处。
    function visit() {
      if (!destination || !data || !ready) return;
      const { note, page, fingerprint } = destination;
      destination = null;
      if (fingerprint && fingerprint !== data.fingerprint) return env.toast('PDF 版本已变化', true);
      if (note) {
        const hit = find(note);
        if (!hit) return env.toast('未找到该 PDF 批注', true);
        active = note;
        if (!visible(hit)) scope.value = 'all';
        show = !narrow;
        render(false);
        focus(note, true);
      } else if (page) goToPage(+page);
    }

    function accept(result) {
      if (result.version !== file.version || !source.matches(result, file)) throw new Error('PDF 版本已变，请重新打开后核查');
      data = result;
      if (reference) summary(data.summary);
      clearTimeout(poll);
      if (data.items.some((x) => x.pending) ||
          data.tasks?.some((t) => t.status === 'pending' && (!t.item || !find(t.item)?.closed))) {
        poll = setTimeout(() => {
          if (!draft && !saving && env.isVisible(host.id)) load(false);
        }, 15000);
      }
    }
    let poll;
    async function load(initial, restore = false) {
      if (!endpoint || draft || saving) return;
      const request = ++seq;
      if (initial && reference) message('正在读取摘要与批注…');
      try {
        const result = await env.api(endpoint);
        if (seq !== request || draft) return;
        const unchanged = !initial && JSON.stringify(data) === JSON.stringify(result);
        accept(result);
        if (unchanged) return;
        readSelection();
        if (initial) {
          scope.value = file.para || file.claim ? 'current' : 'all';
          show = !narrow;
        }
        render(initial && !restore && !destination?.page && !destination?.note && data.items.some(current));
        visit();
      } catch (error) {
        if (seq === request) message(`批注暂不可用 · ${error.message}`);
      }
    }

    async function submit(payload) {
      if (saving || !data) return;
      const request = ++seq;
      saving = true;
      const controls = [...root.querySelectorAll('.pe-compose :is(button,textarea,select), .pe-card button')].filter((x) => !x.disabled);
      controls.forEach((x) => { x.disabled = true; });
      try {
        const { fingerprint } = data;
        const { bib, doc, para, claim, lang } = file;
        const changing = ['close', 'reopen', 'delete', 'edit'].includes(payload.action);
        const result = changing
          ? await notes.transition(env, file.pid || host.state.pid, payload.id, payload.action,
            reference ? { bib, doc: doc || 'main', para: para || '', claim: claim || '', fingerprint } : { doc, lang, fingerprint }, payload.revision, payload.action === 'edit' ? payload.text : undefined)
          : await env.api(endpoint, { method: 'POST', body: { fingerprint, ...payload } });
        if (seq !== request) return;
        const known = new Set(data.items.map((x) => x.id));
        accept(result);
        const created = data.items.find((x) => !known.has(x.id));
        active = payload.id || created?.id || active;
        if (find(active) && !visible(find(active))) scope.value = 'all';
        const session = inline;
        const returnFocus = session && (root.contains(document.activeElement) || document.activeElement === document.body);
        resetForm();
        selection = null;
        // 个人输入框打开时已清空旧选区。保存返回前可能已经在选下一句，不能清除或抢焦点。
        const selecting = dragging || !getSelection().isCollapsed;
        if (!session && root.contains(getSelection().anchorNode)) getSelection().removeAllRanges();
        show = session && narrow ? session.show : true;
        render(false);
        if (session && narrow && !show) scroll.scrollTop = session.top;
        if (returnFocus && !selecting) scroll.focus({ preventScroll: true });
        if (session && selecting) requestAnimationFrame(readSelection);
        if (session || payload.action === 'delete') {
          env.emit('history', { pid: file.pid || host.state.pid, ref: { kind: reference ? 'ref' : 'pdf' } });
        }
        const notice = { edit: '批注已保存', delete: '批注已删除', agree: '已认可这条摘录', close: '批注已完结', reopen: '已撤回完结', locate: '定位已更新' };
        env.activity.notify(file.pid || host.state.pid, changing ? result : null, notice[payload.action] || (payload.kind === 'note' ? '批注已保存' : '已提交给 Agent'));
      } catch (error) {
        if (request === seq) {
          env.toast(error.message || '保存失败，请重试', true);
          if (error.status === 409 && payload.action === 'delete') queueMicrotask(() => load(false));
        }
      } finally {
        saving = false;
        controls.forEach((x) => { x.disabled = false; });
      }
    }
    listen(form, 'submit', (ev) => {
      ev.preventDefault();
      if (!draft) return;
      const payload = { ...draft, text: form.elements.text.value.trim() };
      if (form.elements.claim?.value) {
        payload.claim = form.elements.claim.value;
        const target = data.items.find((x) => x.claim === payload.claim && claimText(x));
        if (target) payload.statement = claimText(target);
      }
      submit(payload);
    });

    listen(scope, 'change', () => {
      if (!data) return;
      show = true;
      render(false);
    });
    listen(toggle, 'click', () => {
      if (inline) return focusInput(form.querySelector('textarea'));
      if (!frames.length) {
        message('在 PDF 中选择文字，可以添加批注');
        return;
      }
      show = !show;
      place();
    });
    listen(tools, 'pointerdown', (ev) => { if (ev.target.closest('[data-kind]')) ev.preventDefault(); });
    const controlsClick = (ev) => {
      const btn = ev.target.closest('button');
      if (!btn) return;
      if (btn.dataset.act === 'refresh') load(!data);
      if (btn.dataset.page) {
        if (reference) $('.pe-summary').open = false;
        if (narrow) { show = false; place(); }
        goToPage(+btn.dataset.page);
      }
      if (btn.dataset.kind && selection && !saving) {
        const kind = btn.dataset.kind;
        if (kind === 'locate') submit({ action: 'locate', id: active, page: selection.page, rects: selection.rects });
        else {
          const value = form.querySelector('textarea')?.value || '';
          const payload = { action: 'create', ...selection, kind };
          if (draft?.action === 'create') resetForm();
          compose(payload, kinds[kind], kind === 'note');
          const input = form.querySelector('textarea');
          if (input && value) { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); }
          focusInput(input, true);
        }
      }
    };
    listen(bar, 'click', controlsClick);
    listen(tools, 'click', controlsClick);

    // 拖选结束再展开工具条，防止文字层在按住鼠标时移动。
    let dragging = false;
    function readSelection() {
      if (!ready || draft || !data || saving || dragging || events.signal.aborted) { quick.hidden = true; return; }
      selection = text.selection();
      quick.hidden = true;
      if (!selection) return;
      const range = getSelection().getRangeAt(0);
      const rect = range.getBoundingClientRect(), area = scroll.getBoundingClientRect();
      const left = Math.max(8, area.left), right = Math.min(window.innerWidth - 8, area.right);
      const top = Math.max(8, area.top), bottom = Math.min(window.innerHeight - 8, area.bottom);
      if (rect.bottom < top || rect.top > bottom || rect.right < left || rect.left > right) return;
      quick.hidden = false;
      const w = quick.offsetWidth, h = quick.offsetHeight;
      if (right - left < w || bottom - top < h) { quick.hidden = true; return; }
      let x = Math.max(left, Math.min(rect.right - w, right - w));
      const below = rect.bottom + 8;
      const y = below + h <= bottom ? below : rect.top - h - 8;
      if (y < top || y + h > bottom) { quick.hidden = true; return; }
      const outside = rect.right + 8;
      if (outside + w <= right) {
        // 只命中测试几个采样点，不遍历文字层；右侧留白时避免压住下一行。
        quick.hidden = true;
        const clear = [[outside + 2, y + 2], [outside + w - 2, y + 2],
          [outside + w / 2, y + h / 2], [outside + 2, y + h - 2], [outside + w - 2, y + h - 2]]
          .every(([px, py]) => !document.elementFromPoint(px, py)?.closest('.textLayer span'));
        if (clear) x = outside;
        quick.hidden = false;
      }
      quick.style.left = x + 'px';
      quick.style.top = y + 'px';
    }
    listen(quick, 'pointerdown', (ev) => ev.preventDefault());
    listen(quick, 'mousedown', (ev) => ev.preventDefault());
    listen(quick, 'click', () => {
      if (!selection || draft || saving) return;
      compose({ action: 'create', kind: 'note', ...selection }, kinds.note, true);
    });
    listen(document, 'keydown', (ev) => { if (ev.key === 'Escape') quick.hidden = true; });
    listen(window, 'resize', () => { quick.hidden = true; });

    scroll.addEventListener('pointerdown', () => { dragging = true; quick.hidden = true; }, { capture: true, signal: events.signal });
    function finishSelection(ev) {
      if (!dragging) return;
      dragging = false;
      if (ev.type === 'pointercancel') { quick.hidden = true; return; }
      requestAnimationFrame(readSelection);
    }
    for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, finishSelection, { capture: true, signal: events.signal });
    listen(document, 'selectionchange', readSelection);

    const change = (action) => (item) => {
      if (draft) return env.toast('请先保存或取消正在写的批注', true);
      if (can(item, action)) submit({ id: item.id, action });
    };
    const ask = (action) => (item) => {
      if (!can(item, action) || draft || saving) return;
      active = item.id;
      compose({ id: item.id, action }, action === 'question' ? '质疑摘录' : '向 Agent 追问', true);
    };
    async function remove(item) {
      if (saving || !removable(item)) return;
      if (draft) return env.toast('请先保存或取消正在写的批注', true);
      const context = file;
      const history = item.history || [];
      if (item.pending || history.some(h => ['reply', 'request', 'question'].includes(h.action))) {
        const excerpt = (history[0]?.text || item.original).slice(0, 60);
        if (!await env.ui.confirm({
          title: '删除整条批注？', message: '“' + excerpt + '” 的追问、回复和相关待办也会一起移除。',
          accept: '删除批注', danger: true,
        })) return;
      }
      // 等待用户确认时，窗口、PDF 或后台轮询结果都可能已改变。
      if (events.signal.aborted || saving || draft || context !== file || find(item.id)?.revision !== item.revision) {
        return env.toast('批注已变化，请重新查看后操作', true);
      }
      submit({ action: 'delete', id: item.id, revision: item.revision });
    }
    const dispatch = notes.bind({
      delete: remove, edit: item => compose({ action: 'edit', id: item.id, revision: item.revision }),
      followup: ask('request'), close: change('close'), reopen: change('reopen'),
    });
    let menu;
    function more(anchor, item) {
      if (anchor.getAttribute('aria-expanded') === 'true') return menu?.close();
      const items = [];
      function add(action, label, run, key = action) {
        if (can(item, action)) items.push({ label, data: { noteAction: key, act: action }, onClick: () => run(item) });
      }
      add('request', '追问', ask('request'), 'followup');
      if (reference && excerpt && item.kind === 'evidence' && !draft && !saving) {
        items.push({ label: '核查所选文字', data: { act: 'excerpt' }, onClick: () => {
          selection = excerpt || text.selection();
          if (!selection) return env.toast('请先在 PDF 中选择文字');
          active = item.id;
          compose({ action: 'create', ...selection, kind: 'judge' }, kinds.judge, false);
        } });
      }
      if (reviewable(item)) {
        add('agree', '认可', change('agree'));
        add('question', '质疑', ask('question'));
      }
      if (item.closed) add('reopen', '撤回完结', change('reopen'));
      else add('close', '完结', change('close'));
      if (item.para) items.push({ label: '本文段落', data: { act: 'paper' },
        onClick: () => env.openLink({ kind: 'paper', paper: host.state.pid, doc: item.doc || file.doc, para: item.para }) });
      items.push({ label: '复制链接', data: { act: 'copy' },
        onClick: () => env.objects.copyMenu(anchor, pdfLink({ note: item.id, claim: item.claim }), item.original.slice(0, 56)) });
      menu = env.ui.dropdown({ anchor, items, onClose: () => { menu = null; } });
    }
    function activate(ev) {
      if (ev.target.closest('form')) return;
      const moreReply = ev.target.closest('.reply-more');
      if (moreReply) return notes.expand(moreReply);
      const id = idOf(ev.target);
      const x = find(id);
      if (!x || dispatch(ev.target, x)) return;
      const button = ev.target.closest('[data-act]');
      const act = button?.dataset.act;
      if (!act && (ev.target.closest('summary, details') || !getSelection().isCollapsed)) return;
      if (act === 'more') {
        more(button, x);
      } else if (act === 'claim') {
        const doc = x.doc || file.doc;
        const pid = host.state.pid;
        env.showDoc(pid, doc);
        env.whenDoc(pid, doc, (inst) => {
          const open = inst.win.part('showClaim');
          if (open) open(x.claim); else env.toast('核实详情扩展未启用', true);
        });
      } else {
        if (narrow) { show = false; place(); }
        focus(id, true);
      }
    }
    // 从文献的证据卡打开核查时，菜单获得焦点前先记住所选范围。
    let excerpt;
    listen(rail, 'pointerdown', ev => {
      if (reference && ev.target.closest('.pe-card-more')) excerpt = text.selection();
    });
    listen(rail, 'click', activate);
    listen(rail, 'keydown', (ev) => {
      if (!ev.isComposing && ev.keyCode !== 229 && ev.target.matches('.pe-card') && ev.key === 'Enter') activate(ev);
    });
    // 覆盖色块不接收指针，拖选原文仍由 PDF.js 处理。仅无选区的单击进行几何命中。
    listen(scroll, 'click', (ev) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey || ev.shiftKey || !getSelection().isCollapsed || ev.target.closest('a')) return;
      const page = ev.target.closest('.page');
      if (!page) return;
      const marks = [...page.querySelectorAll('.pe-mark')].filter((el) => {
        const r = el.getBoundingClientRect();
        return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      });
      const ids = [...new Set(marks.map(idOf))];
      if (!ids.length) return;
      show = true;
      place();
      focus(ids[(ids.indexOf(active) + 1) % ids.length], false);
    });
    listen(scroll, 'scroll', () => { quick.hidden = true; schedule(false, true); });
    for (const event of ['pointerdown', 'wheel', 'touchstart']) listen(scroll, event, () => { pendingJump = null; });
    function close() {
      seq++;
      excerpt = null;
      clearTimeout(poll);
      ready = false;
      destination = file = endpoint = data = selection = pendingJump = active = null;
      cards.disconnect();
      frames = [];
      clearInk();
      deck.replaceChildren();
      lines.replaceChildren();
      if (reference) {
        $('.pe-summary').open = false;
        $('.pe-digest').replaceChildren();
      }
      message('');
      quick.hidden = true;
      bar.hidden = true;
      place();
    }
    const dirty = () => !!draft || saving;
    const offHistory = env.on('history', ({ pid, ref }) => {
      if (file && !dirty() && pid === (file.pid || host.state.pid) && ['ref', 'pdf'].includes(ref?.kind)) load(false);
    });
    return {
      beforeOpen() {
        if (!dirty()) return true;
        env.toast('请先提交或取消 PDF 批注', true);
        return false;
      },
      provides: { pdfNoteKeys: {
        create() {
          if (draft || saving) { focusInput(form.querySelector('textarea')); return true; }
          if (!data || !ready || !endpoint) return false;
          selection = text.selection();
          if (!selection?.original) { env.toast('请先在 PDF 中选择文字'); return true; }
          compose({ action: 'create', ...selection, kind: 'note' }, kinds.note, true);
          return true;
        },
        step(dir) {
          if (draft || saving) { focusInput(form.querySelector('textarea')); return true; }
          const unclosed = frames.filter(f => !f.item.closed);
          const pool = unclosed.filter(f => isReplied(f.item));
          const available = (pool.length ? pool : unclosed).sort((a, b) => a.top - b.top);
          if (!available.length) return false;
          const i = available.findIndex(f => f.item.id === active);
          const next = available[i < 0 ? (dir < 0 ? available.length - 1 : 0) : (i + dir + available.length) % available.length];
          show = true; place(); focus(next.item.id, true); return true;
        },
        stepOpen(dir) {
          if (draft || saving) { focusInput(form.querySelector('textarea')); return true; }
          if (!data || !ready || !endpoint) return false;
          const available = frames.filter(f => !f.item.closed && !isReplied(f.item)).sort((a, b) => a.top - b.top);
          if (!available.length) { env.toast('没有待处理的批注'); return true; }
          const i = available.findIndex(f => f.item.id === active);
          const next = available[i < 0 ? (dir < 0 ? available.length - 1 : 0) : (i + dir + available.length) % available.length];
          show = true; place(); focus(next.item.id, true); return true;
        },
        toggle() { if (draft || saving) { focusInput(form.querySelector('textarea')); return; } toggle.click(); },
      }, pdfNoteMenu: () => !file ? [] : [
        ...(reference ? [{ label: '批注范围', select: scope }, { label: '文献摘要', run: () => { $('.pe-summary').open = !$('.pe-summary').open; } }] : []),
        { label: '选择 PDF 文字', checked: root.classList.contains('pe-select-text'), run: () => touch.click() },
        { label: '刷新 PDF 批注', run: () => load(!data) },
      ], pdfNoteWidth: () => !rail.hidden && !narrow ? rail.offsetWidth + 12 : 0, pdfLink, selectPdfText: () => !bar.hidden && root.classList.contains('pe-select-text') },
      close,
      open(target, opts) {
        close();
        if (!reference && !opts.annotations) return;
        file = target;
        destination = file.destination;
        ready = opts.ready;
        endpoint = source.url(file, host.state.pid);
        bar.hidden = false;
        place();
        load(true, opts.restore);
      },
      navigate(link) { destination = link; visit(); },
      pages() {
        ready = true;
        visit();
        if (pendingJump) goToPage(find(pendingJump)?.page);
        schedule(true, true);
      },
      textLayer() { schedule(true, true); },
      resize() { quick.hidden = true; schedule(true, true); },
      dirty,
      destroy() {
        offHistory();
        seq++;
        clearTimeout(poll);
        events.abort();
        cards.disconnect();
        observer.disconnect();
        cancelAnimationFrame(frameId);
        clearInk();
        quick.remove();
        bar.remove();
        rail.remove();
        tools.remove();
        content.replaceWith(viewer);
        lines.remove();
        root.classList.remove('pe-reader', 'pe-select-text', 'pe-narrow');
        root.style.removeProperty('--pe-head');
      },
    };
  }
})();
