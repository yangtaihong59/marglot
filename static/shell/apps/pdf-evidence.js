// PDF 批注阅读扩展。只消费宿主提供的文本位置、阅读窗口与公开服务，不修改 PDF.js 的文字节点。
'use strict';
(function () {
  window.Tiling.readerExt('pdf', 'pdf-view', { name: 'pdf-notes', attach });
  const notes = window.Tiling.env.ui.noteCards.register('pdf', {
    owner: 'pdf-view', actions: ['agree', 'question', 'followup', 'close', 'reopen'],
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
      <div class="pe-selection" hidden>${Object.entries(kinds).map(([k, v]) => `<button type="button" data-kind="${k}">${v}</button>`).join('')}</div>
      <form class="pe-compose" hidden></form>`;
    const rail = document.createElement('aside');
    rail.className = 'pe-rail';
    rail.setAttribute('aria-label', reference ? '文献批注' : '稿件 PDF 批注');
    rail.hidden = true;
    const deck = document.createElement('div');
    deck.className = 'pe-deck';
    rail.append(deck);
    const lines = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    lines.setAttribute('class', 'pe-lines');
    lines.setAttribute('aria-hidden', 'true');
    root.append(bar, rail, lines);
    root.classList.add('pe-reader');
    const $ = (sel) => bar.querySelector(sel);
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
      $('.pe-tools').insertAdjacentHTML('afterbegin', '<span class="pe-hint">选中文字即可批注</span>');
    }
    const message = (s) => { $('.pe-message').textContent = s; };
    let file, endpoint, data, draft, selection, destination;
    let seq = 0, saving = false, ready = false, narrow = false, show = true, active, pendingJump;
    let frames = [], before = 0, frameId = 0, paintNeeded = false, align = false;
    const locations = new Map();
    const idOf = (el) => el?.closest('[data-id]')?.dataset.id;
    const element = (id) => deck.querySelector(`[data-id="${CSS.escape(id)}"]`);
    const find = (id) => data?.items.find((x) => x.id === id);
    const claimText = (x) => x?.statement || x?.anchor?.zh || x?.anchor?.en || '';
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

    const can = (item, action) => item?.actions?.includes(action) ?? !['close', 'reopen'].includes(action);
    function cardHtml(x) {
      const page = x.page || x.rects?.[0]?.page;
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
      const title = [x.from_previous_build ? '旧版批注' : '', x.claim, x.para, page ? `第 ${page} 页` : ''].filter(Boolean).join(' · ');
      const action = (name, label, key = name) => can(x, name)
        ? notes.button(key, { label, data: { act: name } }) : '';
      return notes.frame({
        id: x.id, style: 'pe-card', focusable: true,
        head: `<span class="pe-origin${asked ? ' pe-user' : ''}">${esc(role)}</span><span>${esc(title)}</span>
          ${x.closed ? '<span class="review-closed">已完结</span>' : ''}
          <span class="pe-status">${['ambiguous', 'missing'].includes(x.location) ? '待定位' : ''}</span>`,
        body: `<blockquote>${esc(x.original)}</blockquote>
        ${line('译文', x.translation || (x.kind === 'note' ? '' : '待翻译'))}
        ${line('本文表述', statement(x))}
        ${line('备注', x.notes)}
        ${x.kind === 'note' && !evaluated ? '' : `<section class="pe-verdict"><strong>${evaluated ? 'Agent 摘录评价' : '摘录评价'} · ${VERDICT[x.verdict] || '待核查'}</strong>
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
        footer: `<button type="button" data-act="jump">PDF 原句</button>
          ${x.para ? '<button type="button" data-act="paper">本文段落</button>' : ''}
          ${action('agree', '认可')}${action('question', '质疑')}${action('request', '追问', 'followup')}
          ${x.closed ? action('reopen') : action('close')}
          <button type="button" data-act="copy">复制链接</button>`,
      });
    }

    function place() {
      const small = root.clientWidth < 630;
      if (small !== narrow) { narrow = small; show = !small; }
      root.classList.toggle('pe-narrow', narrow);
      rail.hidden = !show || !frames.length;
      toggle.textContent = !rail.hidden ? (narrow ? '看 PDF' : '收起批注') : `批注 ${frames.length}`;
      toggle.setAttribute('aria-expanded', String(!rail.hidden));
      root.style.setProperty('--pe-head', bar.offsetHeight + 'px');
      schedule(false, true);
    }
    const observer = new ResizeObserver(place);
    observer.observe(root);
    observer.observe(bar);
    const cards = new ResizeObserver(() => schedule());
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
        f.card.querySelector('.pe-status').textContent = hit.state;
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
        if (!rail.hidden && align) rail.scrollTop = Math.max(0, (element(active)?.offsetTop || 0) - 12);
        align = false;
        return;
      }
      const reserve = Math.max(0, 10 - ordered[0].top);
      for (const f of ordered) f.card.style.top = f.top + reserve + 'px';
      const end = ordered.at(-1);
      deck.style.height = Math.max(scroll.scrollHeight + reserve, end.top + end.height + reserve + 14) + 'px';
      if (align || before !== reserve) rail.scrollTop = scroll.scrollTop + reserve;
      before = reserve;
      align = false;
      const base = root.getBoundingClientRect();
      const edge = area.right - base.left - 6;
      const paths = [];
      for (const f of ordered) {
        const a = f.marks?.map((el) => el.getBoundingClientRect()).find((r) =>
          r.bottom > area.top && r.top < area.bottom && r.left < area.right && r.right > area.left);
        if (!a) continue;
        const b = f.card.getBoundingClientRect();
        const x = Math.min(edge, a.right - base.left), y = a.bottom - base.top;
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

    function resetForm() {
      draft = null;
      form.hidden = true;
      form.replaceChildren();
      place();
    }
    function compose(payload, title, required) {
      if (draft || saving) { form.querySelector('textarea')?.focus(); return; }
      if (reference) $('.pe-summary').open = false;
      $('.pe-selection').hidden = true;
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
      form.hidden = false;
      const input = notes.compose(form, payload.id ? 'reply' : 'new', {
        label: title, placeholder: required ? '写下你的问题或看法' : '补充给 Agent 的要求（可选）',
        action: payload.kind === 'note' ? '保存批注' : '提交给 Agent', required,
        cancel: () => { if (!saving) resetForm(); },
      });
      input.focus({ preventScroll: true });
      place();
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
        const changing = ['close', 'reopen'].includes(payload.action);
        const result = changing
          ? await notes.transition(env, file.pid || host.state.pid, payload.id, payload.action,
            reference ? { bib, doc: doc || 'main', para: para || '', claim: claim || '', fingerprint } : { doc, lang, fingerprint })
          : await env.api(endpoint, { method: 'POST', body: { fingerprint, ...payload } });
        if (seq !== request) return;
        const known = new Set(data.items.map((x) => x.id));
        accept(result);
        const created = data.items.find((x) => !known.has(x.id));
        active = payload.id || created?.id || active;
        if (find(active) && !visible(find(active))) scope.value = 'all';
        resetForm();
        selection = null;
        getSelection().removeAllRanges();
        show = true;
        render(false);
        const notice = { agree: '已认可这条摘录', close: '批注已完结', reopen: '已撤回完结', locate: '定位已更新' };
        env.activity.notify(file.pid || host.state.pid, changing ? result : null, notice[payload.action] || (payload.kind === 'note' ? '批注已保存' : '已提交给 Agent'));
      } catch (error) {
        if (request === seq) env.toast(error.message || '保存失败，请重试', true);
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
      if (!frames.length) {
        message('在 PDF 中选择文字，可以批注或提交给 Agent');
        return;
      }
      show = !show;
      place();
    });
    listen(bar, 'pointerdown', (ev) => { if (ev.target.closest('[data-kind]')) ev.preventDefault(); });
    listen(bar, 'click', (ev) => {
      const btn = ev.target.closest('button');
      if (!btn) return;
      if (btn.dataset.act === 'refresh') load(!data);
      if (btn.dataset.page) {
        if (reference) $('.pe-summary').open = false;
        if (narrow) { show = false; place(); }
        goToPage(+btn.dataset.page);
      }
      if (btn.dataset.kind && selection) {
        const kind = btn.dataset.kind;
        if (kind === 'locate') submit({ action: 'locate', id: active, page: selection.page, rects: selection.rects });
        else compose({ action: 'create', kind, ...selection }, kinds[kind], kind === 'note');
      }
    });
    // 拖选结束再展开工具条，防止文字层在按住鼠标时移动。
    let dragging = false;
    function readSelection() {
      if (!ready || draft || !data || saving || dragging || events.signal.aborted) return;
      selection = text.selection();
      const tools = $('.pe-selection');
      tools.hidden = !selection;
      const relink = tools.querySelector('[data-kind=locate]');
      if (relink) relink.remove();
      if (selection && active && can(find(active), 'locate') && locations.get(active)?.state === '待定位') {
        tools.insertAdjacentHTML('beforeend', '<button type="button" data-kind="locate">标定当前摘录</button>');
      }
    }
    scroll.addEventListener('pointerdown', () => { dragging = true; }, { capture: true, signal: events.signal });
    function finishSelection() {
      if (!dragging) return;
      dragging = false;
      requestAnimationFrame(readSelection);
    }
    for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, finishSelection, { capture: true, signal: events.signal });
    listen(document, 'selectionchange', readSelection);

    const change = (action) => (item) => {
      if (draft) return env.toast('请先保存或取消正在写的批注', true);
      if (can(item, action)) submit({ id: item.id, action });
    };
    const ask = (action) => (item) => {
      if (!can(item, action)) return;
      active = item.id;
      compose({ id: item.id, action }, action === 'question' ? '质疑摘录' : '向 Agent 追问', true);
    };
    const dispatch = notes.bind({
      close: change('close'), reopen: change('reopen'), agree: change('agree'),
      question: ask('question'), followup: ask('request'),
    });
    function activate(ev) {
      const id = idOf(ev.target);
      const x = find(id);
      if (!x || dispatch(ev.target, x)) return;
      const act = ev.target.closest('[data-act]')?.dataset.act;
      if (!act && (ev.target.closest('summary, details') || !getSelection().isCollapsed)) return;
      if (act === 'copy') {
        env.objects.copyMenu(ev.target.closest('button'), pdfLink({ note: id, claim: x.claim }), x.original.slice(0, 56));
      } else if (act === 'paper') {
        env.openLink({ kind: 'paper', paper: host.state.pid, doc: x.doc || file.doc, para: x.para });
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
    listen(rail, 'click', activate);
    listen(rail, 'keydown', (ev) => {
      if (ev.target.matches('.pe-card') && ev.key === 'Enter') activate(ev);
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
    listen(scroll, 'scroll', () => schedule(false, true));
    listen(rail, 'scroll', () => {
      if (!narrow && !rail.hidden && !align) {
        const y = Math.min(scroll.scrollHeight - scroll.clientHeight, Math.max(0, rail.scrollTop - before));
        if (Math.abs(scroll.scrollTop - y) > 1) scroll.scrollTop = y;
      }
      schedule();
    });
    for (const event of ['pointerdown', 'wheel', 'touchstart']) listen(scroll, event, () => { pendingJump = null; });
    function close() {
      seq++;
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
      $('.pe-selection').hidden = true;
      bar.hidden = true;
      place();
    }
    const dirty = () => !!draft || saving;
    const offHistory = env.on('history', ({ pid, ref }) => {
      if (!dirty() && pid === (file.pid || host.state.pid) && ['ref', 'pdf'].includes(ref?.kind)) load(false);
    });
    return {
      beforeOpen() {
        if (!dirty()) return true;
        env.toast('请先提交或取消 PDF 批注', true);
        return false;
      },
      provides: { pdfLink, selectPdfText: () => !bar.hidden && root.classList.contains('pe-select-text') },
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
      resize() { schedule(true, true); },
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
        bar.remove();
        rail.remove();
        lines.remove();
        root.classList.remove('pe-reader', 'pe-select-text', 'pe-narrow');
        root.style.removeProperty('--pe-head');
      },
    };
  }
})();
