// 单窗口、单播放器。批注保存在服务端，窗口状态只含定位信息。
'use strict';
(function () {
  const cards = window.Tiling.env.ui.noteCards.register('video', { owner: 'video-review', actions: ['reply', 'followup', 'close', 'reopen'] });
  const status = window.Tiling.env.ui.noteCards.statusNames;
  const actions = { reply: '回复', accept: '接受', revise: '再改', reopen: '撤回完结' };
  const sec = (s) => Number(s.toFixed(3));
  const stamp = (s) => {
    const ms = Math.round(1000 * s);
    return Math.floor(ms / 60000) + ':' + ((ms % 60000) / 1000).toFixed(3).padStart(6, '0');
  };
  const span = (n) => stamp(n.start) + (n.end == null ? '' : ' – ' + stamp(n.end));
  const clamp = (x) => Math.max(0, Math.min(1, x));

  window.Tiling.registerLink('video', ({ env, link, from }) => {
    // 由宿主进入论文工作区，复用时由 open 统一处理未保存的批注和回复。
    const id = env.showApp('video', { pid: link.paper }, undefined, from);
    const instance = id && env.instance(id);
    if (!instance?.open) return false;
    return instance.open({ pid: link.paper, version: link.version, time: Number(link.t || 0), end: link.end && Number(link.end), note: link.note });
  });

  const copyOptions = (scope) => `
    <div class="vr-row vr-copy" data-scope="${scope}">
      <button type="button" class="btn small" data-copy="markdown">Markdown</button>
      <button type="button" class="btn small" data-copy="short">短链接</button>
      <button type="button" class="btn small" data-copy="web">网页地址</button>
    </div>`;

  window.Tiling.app('video', {
    label: '视频审阅', plugin: 'video-review', paper: true,
    launchItems: (env, pid) => [{
      object: env.paper() ? '' : env.paperName(pid), hint: '按秒标注画面、跟进不同版本的修改',
      state: { pid }, single: !!env.paper(),
    }],
    create(host) {
      const { body, env } = host;
      const { esc } = env;
      body.innerHTML = `
      <div class="vr-pane">
        <div class="vr-row">
          <select class="vr-version" aria-label="视频版本"></select>
          <button class="btn" data-do="reload">刷新</button>
          <button class="btn" data-do="add">添加视频</button>
        </div>
        <form class="vr-row vr-add" hidden>
          <input required placeholder="video/其他版本.mp4" aria-label="论文内视频相对路径">
          <button class="btn primary">添加</button>
        </form>
        <div class="vr-msg" role="status"></div>
        <div class="vr-grid">
          <section>
            <div class="vr-player" hidden>
              <div class="vr-stage">
                <video preload="metadata" playsinline></video>
                <canvas aria-label="画面标记"></canvas>
              </div>
              <div class="vr-track"></div>
              <input class="vr-seek" type="range" min="0" max="1" step="0.001" value="0" aria-label="播放位置">
              <div class="vr-row">
                <button class="btn vr-play" data-do="play">播放</button>
                <output>0:00</output>
                <button class="btn ghost" data-do="mute">静音</button>
                <button class="btn primary vr-start" data-do="start">暂停批注</button>
              </div>
            </div>
            <details class="vr-links" hidden>
              <summary>复制视频链接</summary>
              <div class="vr-row"><span>当前时间</span>${copyOptions('time')}</div>
              <div class="vr-row vr-range"><label>从 <input class="vr-from" type="number" min="0" step="0.001"> 秒</label>
                <label>到 <input class="vr-until" type="number" min="0" step="0.001"> 秒</label>${copyOptions('range')}</div>
              <div class="vr-row"><span>整个视频</span>${copyOptions('whole')}</div>
            </details>
            <form class="vr-compose" hidden>
              <div class="vr-row">
                <strong></strong>
                <label>至 <input type="number" min="0" step="0.001" class="vr-end" placeholder="可选"> 秒</label>
                <label><input class="vr-frame" type="checkbox" checked> 附截图</label>
              </div>
              <div class="vr-row">
                <button class="btn" type="button" data-tool="rect">矩形</button>
                <button class="btn" type="button" data-tool="arrow">箭头</button>
                <button class="btn ghost" type="button" data-do="undo">撤销标记</button>
                <small>在画面上拖动</small>
              </div>
            </form>
          </section>
          <section>
            <div class="vr-row">
              <strong class="vr-count"></strong>
              <button class="btn ghost" data-do="notes">刷新批注</button>
            </div>
            <div class="vr-notes"></div>
          </section>
        </div>
      </div>`;
      const pane = body.firstElementChild;
      const $ = (q) => pane.querySelector(q);
      const video = $('video'), canvas = $('canvas'), seek = $('.vr-seek');
      const select = $('.vr-version'), form = $('.vr-compose'), player = $('.vr-player');
      let pid = host.state.pid || env.paper(), version, notes = [], selected, draft, tool, drawing, serial = 0, dead = false, busy = false;
      let queuedTime = 0, segment = null;
      const message = (s) => { $('.vr-msg').textContent = s; };
      const fail = (e) => env.toast(e.message, true);
      const base = (paper = pid) => 'papers/' + encodeURIComponent(paper) + '/video';
      const path = () => base() + '/' + version.id + '/notes';
      const current = () => notes.find((n) => n.id === selected);
      const dirty = () => !!draft || [...pane.querySelectorAll('.vr-reply')].some((x) => x.value.trim());
      const discard = () => !busy && (!dirty() || confirm('放弃未发布的视频批注或回复？'));
      const location = () => ({ pid, videoPaper: pid, version: version?.id, time: sec(video.readyState ? video.currentTime : queuedTime),
        note: selected || undefined, end: segment?.end });

      // object-fit: contain 的有效内容区域。坐标只依赖原画幅，画布重新布局后按比例重画。
      function paint() {
        if (player.hidden || !video.videoWidth) return;
        const scale = Math.min(video.clientWidth / video.videoWidth, video.clientHeight / video.videoHeight);
        const w = video.videoWidth * scale, h = video.videoHeight * scale;
        if (!w || !h) return;
        Object.assign(canvas.style, { width: w + 'px', height: h + 'px' });
        const marks = draft?.marks || current()?.marks || [];
        draw(canvas, w, h, drawing ? marks.concat(drawing) : marks);
      }
      function draw(layer, w, h, marks) {
        const ratio = window.devicePixelRatio || 1;
        layer.width = Math.round(w * ratio);
        layer.height = Math.round(h * ratio);
        const ctx = layer.getContext('2d');
        ctx.scale(ratio, ratio);
        ctx.shadowColor = '#161616';
        ctx.shadowBlur = 3;
        ctx.strokeStyle = '#ffe256';
        ctx.lineWidth = 3;
        ctx.lineJoin = ctx.lineCap = 'round';
        for (const m of marks) {
          const x = m.x * w, y = m.y * h, u = m.u * w, v = m.v * h;
          if (m.kind === 'rect') ctx.strokeRect(x, y, u - x, v - y);
          else {
            const a = Math.atan2(v - y, u - x);
            ctx.beginPath();
            ctx.moveTo(x, y);
            ctx.lineTo(u, v);
            for (const side of [-.55, .55]) {
              ctx.moveTo(u, v);
              ctx.lineTo(u - 14 * Math.cos(a + side), v - 14 * Math.sin(a + side));
            }
            ctx.stroke();
          }
        }
      }
      const observer = new ResizeObserver(() => {
        if (!env.isVisible(host.id)) video.pause();
        paint();
      });
      observer.observe(video);
      const frames = new ResizeObserver((entries) => {
        for (const { target, contentRect: box } of entries) {
          if (!target.isConnected || !box.width || !box.height) continue;
          const n = notes.find((item) => item.id === target.closest('article').dataset.id);
          if (n) draw(target.nextElementSibling, box.width, box.height, n.marks);
        }
      });
      function point(ev) {
        const b = canvas.getBoundingClientRect();
        return [clamp((ev.clientX - b.left) / b.width), clamp((ev.clientY - b.top) / b.height)];
      }
      canvas.onpointerdown = (ev) => {
        if (!draft || busy || drawing || !ev.isPrimary || draft.marks.length >= 50) return;
        canvas.setPointerCapture(ev.pointerId);
        const [x, y] = point(ev);
        drawing = { kind: tool, x, y, u: x, v: y };
      };
      canvas.onpointermove = (ev) => {
        if (drawing && ev.isPrimary) {
          [drawing.u, drawing.v] = point(ev);
          paint();
        }
      };
      canvas.onpointerup = (ev) => {
        if (!drawing || !ev.isPrimary) return;
        const m = drawing;
        [m.u, m.v] = point(ev);
        if (Math.hypot(m.u - m.x, m.v - m.y) > .005) draft.marks.push(m);
        drawing = null;
        paint();
      };
      canvas.onpointercancel = () => { drawing = null; paint(); };

      function chooseTool(name) {
        tool = name;
        for (const b of pane.querySelectorAll('[data-tool]')) b.setAttribute('aria-pressed', b.dataset.tool === name);
      }
      const noteText = cards.compose(form, 'new', {
        label: '视频批注', action: '发布批注', placeholder: '这段画面哪里需要调整？', cancel: () => compose(null),
      });
      noteText.classList.add('vr-text');
      noteText.maxLength = 10000;
      form.querySelector('[type=submit]').classList.add('vr-save');
      form.querySelector('.composer-cancel').dataset.do = 'cancel';

      function compose(next) {
        draft = next;
        drawing = null;
        form.hidden = !next;
        form.reset();
        noteText.dispatchEvent(new Event('input'));
        canvas.classList.toggle('editing', !!next);
        seek.disabled = $('.vr-play').disabled = $('.vr-start').disabled = !!next;
        if (next) {
          selected = null;
          $('article.active')?.classList.remove('active');
          $('form.vr-compose strong').textContent = stamp(next.start);
          $('.vr-end').max = video.duration;
          chooseTool('rect');
          $('.vr-text').focus();
        }
        paint();
      }
      function snapshot() {
        const c = document.createElement('canvas');
        const scale = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));
        c.width = Math.round(video.videoWidth * scale);
        c.height = Math.round(video.videoHeight * scale);
        c.getContext('2d').drawImage(video, 0, 0, c.width, c.height);
        return c.toDataURL('image/jpeg', .82);
      }

      function timeline() {
        const d = video.duration;
        $('.vr-track').innerHTML = !Number.isFinite(d) || !d ? '' : notes.map((n) =>
          `<button data-jump="${n.id}" title="${span(n)}" aria-label="跳至 ${span(n)}" class="vr-${n.status}"
            style="left:${clamp(n.start / d) * 100}%;width:${clamp(((n.end || n.start) - n.start) / d) * 100}%"></button>`).join('');
      }
      function render() {
        const replies = new Map([...pane.querySelectorAll('.vr-reply')].map((el) => [el.closest('article').dataset.id, el.value]));
        $('.vr-count').textContent = notes.length + ' 条批注';
        frames.disconnect();
        $('.vr-notes').innerHTML = notes.map((n) => {
          const closed = n.status === 'closed';
          const transition = closed ? 'reopen' : 'close';
          const stateButton = cards.button(transition, {
            style: 'btn small', data: { action: closed ? 'reopen' : 'accept' },
            label: n.status === 'replied' ? '接受并完结' : undefined,
          });
          const revise = n.status === 'replied' ? cards.button('followup', {
            label: actions.revise, style: 'btn small', data: { action: 'revise' },
          }) : '';
          return cards.frame({
            id: n.id, style: `vr-${n.status} ${selected === n.id ? 'active' : ''}`, headClass: 'vr-row',
            head: `<button class="btn small" data-jump="${n.id}">${span(n)}</button>
              <small>${status[n.status]}</small>
              <button class="btn small ghost" data-do="link" aria-expanded="false">复制批注链接</button>`,
            body: `<div class="vr-note-links" hidden>${copyOptions('note')}</div>
              <p>${esc(n.text)}</p>
              ${n.frame ? `<details ${version.available ? '' : 'open'}><summary>查看截图</summary>
                <div class="vr-shot"><img loading="lazy" alt="批注原帧" src="api/${path()}/${n.id}/frame">
                <canvas aria-label="截图标记"></canvas></div>
                ${n.marks.length ? '<button type="button" class="btn ghost small" data-do="original">查看原图</button>' : ''}</details>` : ''}
              ${cards.history(n.history, (h) => ({
                label: (h.author === 'agent' ? 'AI' : '我') + ' · ' + actions[h.action], text: h.text || actions[h.action], style: 'vr-log',
              }))}
              ${closed ? '' : '<form class="vr-response"></form>'}`,
            footerClass: 'vr-row', footer: revise + stateButton,
          });
        }).join('') || (version ? '<p>暂停到想讨论的画面，点「暂停批注」。</p>' : '');
        for (const img of pane.querySelectorAll('.vr-shot img')) frames.observe(img);
        for (const response of pane.querySelectorAll('.vr-response')) {
          const article = response.closest('article');
          const input = cards.compose(response, 'reply', {
            label: '回复视频批注', placeholder: '回复或写下再改要求', action: '回复',
            value: replies.get(article.dataset.id) || '',
            cancel: () => { input.value = ''; input.dispatchEvent(new Event('input')); input.blur(); },
          });
          input.classList.add('vr-reply');
          input.maxLength = 10000;
          const send = response.querySelector('[type=submit]');
          send.dataset.action = 'reply';
          send.dataset.noteAction = 'reply';
          response.onsubmit = (ev) => {
            ev.preventDefault();
            dispatch(send, notes.find((n) => n.id === article.dataset.id));
          };
        }
        timeline();
        paint();
      }
      function jump(id) {
        const n = notes.find((item) => item.id === id);
        if (!n) return message('此版本没有这条批注。');
        if (draft && !discard()) return;
        if (draft) compose(null);
        selected = id;
        segment = null;
        video.pause();
        queuedTime = n.start;
        if (video.readyState) video.currentTime = n.start;
        for (const el of pane.querySelectorAll('article')) el.classList.toggle('active', el.dataset.id === id);
        const article = $('article.active');
        if (article) article.scrollIntoView({ block: 'nearest' });
        if (!player.hidden && pane.clientWidth < 840) player.scrollIntoView({ block: 'nearest' });
        paint();
        env.persist();
      }
      async function refresh(id) {
        if (!version) return;
        const token = serial;
        const data = await env.api(path());
        if (dead || token !== serial) return;
        notes = data.notes;
        render();
        if (id) jump(id);
      }
      async function open(target = {}, add) {
        if (!discard()) { select.value = version?.id || ''; return false; }
        const token = ++serial;
        pane.inert = true;
        video.pause();
        const next = target.pid || env.paper();
        message('正在读取视频版本…');
        try {
          if (!next || next === '_briefs') return message('请先选择论文。');
          const result = await env.api(base(next), add ? { method: 'POST', body: { path: add } } : {});
          if (dead || token !== serial) return;
          pid = next;
          host.setObject(env.paperName(pid));
          if (add) $('.vr-add').hidden = true;
          // 切换整篇论文时，窗口壳只改 pid，旧版本、时间和批注均不能带到新论文。
          if (target.videoPaper && target.videoPaper !== pid) target = { pid };
          const wanted = result.added || target.version;
          version = wanted ? result.versions.find((v) => v.id === wanted) : result.versions[0];
          select.replaceChildren(...result.versions.map((v) =>
            new Option((v.available ? '' : '旧版 · ') + v.path + ' · ' + new Date(v.modified * 1000).toLocaleString() + ' · ' + v.id.slice(0, 7), v.id)));
          select.value = version?.id || '';
          selected = null;
          notes = [];
          compose(null);
          player.hidden = !version?.available;
          $('.vr-links').hidden = player.hidden;
          $('.vr-links').open = false;
          $('.vr-grid').classList.toggle('archive', player.hidden);
          video.removeAttribute('src');
          video.load();
          render();
          if (!version) return message(wanted ? '没有找到指定版本。' : '将 MP4 放入论文的 video/out/ 后刷新，或添加 video/ 下的其他视频。');
          queuedTime = Number.isFinite(target.time) ? Math.max(0, target.time) : 0;
          segment = !target.note && target.end > queuedTime ? { start: queuedTime, end: target.end } : null;
          $('.vr-from').value = String(queuedTime);
          $('.vr-until').value = segment?.end ?? '';
          message(!version.available ? '原视频已移走或覆盖，仍可查看截图和讨论。' :
            segment ? '播放区间 ' + span(segment) + ' · 拖动进度条可退出区间' : '');
          if (version.available) video.src = 'api/' + base() + '/' + version.id + '/media';
          await refresh(target.note);
          if (dead || token !== serial) return false;
          host.save();
          return true;
        } catch (e) {
          if (token === serial) {
            select.value = version?.id || '';
            message(e.message);
          }
          return false;
        } finally { if (token === serial) pane.inert = false; }
      }

      video.onloadedmetadata = () => {
        if (Number.isFinite(video.duration)) seek.max = video.duration;
        if (segment && segment.end > video.duration + .001) {
          segment = null;
          message('区间超出视频时长，已退出区间播放。');
        }
        if (queuedTime > video.duration + .001) message('链接时间超出视频时长，已暂停在片尾。');
        video.currentTime = Math.min(queuedTime, video.duration);
        timeline();
        paint();
      };
      video.onerror = () => message('无法播放。请刷新版本，或使用浏览器支持的 MP4 编码。');
      video.onplay = () => {
        if (segment && video.currentTime >= segment.end) video.currentTime = segment.start;
        $('.vr-play').textContent = '暂停';
      };
      video.onpause = () => { $('.vr-play').textContent = '播放'; env.persist(); };
      video.ontimeupdate = () => {
        if (segment && !video.paused && video.currentTime >= segment.end) {
          video.pause();
          video.currentTime = segment.end;
        }
        seek.value = video.currentTime;
        $('output').textContent = stamp(video.currentTime) + ' / ' + (Number.isFinite(video.duration) ? stamp(video.duration) : '…');
        const n = current();
        if (n && (video.currentTime < n.start - .05 || video.currentTime > (n.end ?? n.start + .1))) {
          selected = null;
          $('article.active')?.classList.remove('active');
          paint();
        }
      };
      seek.oninput = () => {
        if (segment) { segment = null; message(''); }
        video.currentTime = Number(seek.value);
        host.save();
      };
      const unload = (ev) => {
        if (!dirty()) return;
        ev.preventDefault();
        ev.returnValue = '';
      };
      window.addEventListener('beforeunload', unload);
      select.onchange = () => open({ pid, version: select.value });
      $('.vr-add').onsubmit = (ev) => {
        ev.preventDefault();
        open({ pid }, $('.vr-add input').value.trim());
      };
      async function write(url, data, article, transition) {
        if (busy) return;
        busy = true;
        pane.inert = true;
        try {
          const note = transition
            ? await cards.transition(env, pid, article.dataset.id, transition, { version: version.id })
            : await env.api(url, { method: 'POST', body: data });
          if (dead) return;
          const input = article?.querySelector('.vr-reply');
          if (input) input.value = '';
          if (!article) compose(null);
          await refresh(article ? null : note.id);
          if (transition) env.activity.notify(pid, note, transition === 'close' ? '批注已完结' : '已撤回完结');
        } catch (e) { fail(e); }
        finally { busy = false; pane.inert = false; }
      }
      form.onsubmit = (ev) => {
        ev.preventDefault();
        if (!draft || busy) return;
        const end = $('.vr-end').value;
        try {
          write(path(), { ...draft, text: $('.vr-text').value, end: end ? Number(end) : null,
            frame: $('.vr-frame').checked ? draft.frame : null });
        } catch (e) { fail(e); }
      };
      function copyLink(button) {
        const scope = button.closest('[data-scope]').dataset.scope;
        const link = { kind: 'video', paper: pid, version: version.id };
        let title = '整个视频';
        if (scope === 'time') {
          link.t = sec(video.readyState ? video.currentTime : queuedTime);
          title = '视频 ' + stamp(link.t);
        } else if (scope === 'range') {
          link.t = $('.vr-from').valueAsNumber;
          link.end = $('.vr-until').valueAsNumber;
          if (!(link.t >= 0 && link.t < link.end && link.end <= video.duration + .001)) {
            return env.toast('请在视频时长内填写开始与结束秒数', true);
          }
          title = '视频 ' + span({ start: link.t, end: link.end });
        } else if (scope === 'note') {
          link.note = button.closest('article').dataset.id;
          title = '视频批注 ' + span(notes.find((n) => n.id === link.note));
        }
        return env.copyLink(link, button.dataset.copy, title);
      }
      const reply = (action) => (note, button, article) => {
        const input = article.querySelector('.vr-reply');
        if (!input.value.trim()) { input.focus(); return; }
        write(path() + '/' + note.id, { action, text: input.value }, article);
      };
      const change = (action) => (note, button, article) => {
        if (article.querySelector('.vr-reply')?.value.trim()) return env.toast('请先发送或取消这条回复', true);
        write(null, null, article, action);
      };
      const dispatch = cards.bind({ reply: reply('reply'), followup: reply('revise'), close: change('close'), reopen: change('reopen') });
      pane.onclick = (ev) => {
        const b = ev.target.closest('button');
        if (!b || busy) return;
        if (b.dataset.copy) return copyLink(b);
        if (b.dataset.tool) chooseTool(b.dataset.tool);
        if (b.dataset.jump) jump(b.dataset.jump);
        if (b.dataset.noteAction && b.type !== 'submit') {
          return dispatch(b, notes.find((n) => n.id === b.closest('article').dataset.id));
        }
        switch (b.dataset.do) {
          case 'play': if (video.paused) video.play().catch(fail); else video.pause(); break;
          case 'mute': video.muted = !video.muted; b.textContent = video.muted ? '取消静音' : '静音'; break;
          case 'start':
            video.pause();
            if (video.readyState < 2 || video.seeking) return env.toast('请等待画面加载完成。', true);
            try { compose({ start: sec(video.currentTime), marks: [], frame: snapshot() }); }
            catch (e) { fail(e); }
            break;
          case 'link': {
            const options = b.closest('article').querySelector('.vr-note-links');
            options.hidden = !options.hidden;
            b.setAttribute('aria-expanded', String(!options.hidden));
            break;
          }
          case 'original': {
            const layer = b.closest('details').querySelector('canvas');
            layer.hidden = !layer.hidden;
            b.textContent = layer.hidden ? '显示标记' : '查看原图';
            break;
          }
          case 'undo': draft.marks.pop(); paint(); break;
          case 'add': $('.vr-add').hidden = !$('.vr-add').hidden; $('.vr-add input').focus(); break;
          case 'notes': refresh().catch(fail); break;
          case 'reload': open({ pid }); break;
        }
      };
      // 链接新开窗口时，宿主会在创建后立即 open，避免再读一次默认版本。
      const offHistory = env.on('history', e => {
        if (!dead && !busy && !dirty() && e.pid === pid && e.ref?.kind === 'video') refresh().catch(fail);
      });
      queueMicrotask(() => { if (!dead && !serial) open(host.state); });
      return {
        open, serialize: location, dirty,
        destroy() {
          dead = true;
          offHistory();
          observer.disconnect();
          frames.disconnect();
          window.removeEventListener('beforeunload', unload);
          video.onpause = null;
          video.pause();
          video.removeAttribute('src');
          video.load();
        },
      };
    },
  });
})();
