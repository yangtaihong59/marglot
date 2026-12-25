// 单窗口、单播放器。批注保存在服务端，窗口状态只含定位信息。
'use strict';
(function () {
  const cards = window.Tiling.env.ui.noteCards.register('video', { owner: 'video-review', actions: ['reply', 'followup', 'close', 'reopen'] });
  const status = window.Tiling.env.ui.noteCards.statusNames;
  const actions = { reply: '回复', accept: '接受', revise: '再改', reopen: '撤回完结' };
  const sec = (s) => Number(s.toFixed(3));
  const stamp = (s) => {
    const ms = Math.round(1000 * s);
    const hours = Math.floor(ms / 3600000);
    const minutes = Math.floor(ms / 60000) % 60;
    return (hours ? hours + ':' + String(minutes).padStart(2, '0') : minutes) + ':' + ((ms % 60000) / 1000).toFixed(3).padStart(6, '0');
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
      const paths = {
        sidebar: 'M3 4h18v16H3zM15 4v16',
        play: 'M7 4l12 8-12 8z', pause: 'M8 5v14m8-14v14',
        prev: 'M5 5v14M19 5L9 12l10 7z', next: 'M19 5v14M5 5l10 7-10 7z',
        mute: 'M3 9h4l5-4v14l-5-4H3zM16 9q3 3 0 6M19 6q6 6 0 12',
        silent: 'M3 9h4l5-4v14l-5-4H3zM16 10l5 5m0-5-5 5',
        fullscreen: 'M3 9V4h6m6 0h6v5m0 6v5h-6m-6 0H3v-5',
        in: 'M15 4H8v16h7', out: 'M9 4h7v16H9', clear: 'M6 6l12 12M18 6L6 18',
        link: 'M9 15l6-6m-3-3 2-2a4.25 4.25 0 0 1 6 6l-3 3m-5 5-2 2a4.25 4.25 0 0 1-6-6l3-3',
        start: 'M3 4h18v13H9l-5 4v-4H3zM8 10h8m-4-4v8',
      };
      const icon = key => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[key]}"/></svg>`;
      const control = (key, title, glyph = key, extra = '') =>
        `<button class="vr-icon vr-${key}" data-do="${key}" title="${title}" aria-label="${title}">${icon(glyph)}${extra}</button>`;
      // 本窗控件都在标题栏一行里，重新扫描、添加视频等低频操作在 ⋯ 菜单（menuItems）。
      host.tools.innerHTML = `
        <button type="button" class="picker doc-picker vr-picker" data-do="picker" aria-expanded="false" title="切换视频版本">
          <span class="picker-label win-current">选择视频</span></button>
        <span class="spacer"></span>
        <button type="button" class="ib vr-share" data-do="share" aria-expanded="false" title="复制视频链接" aria-label="复制视频链接" hidden>${icon('link')}</button>
        <button type="button" class="ib vr-sidebar" data-do="sidebar" aria-expanded="true" title="显示或收起批注" hidden>
          ${icon('sidebar')}<span class="vr-word">批注</span><span class="vr-count"></span></button>`;
      body.innerHTML = `
      <div class="vr-pane">
        <select class="vr-version" tabindex="-1" aria-label="视频版本"></select>
        <div class="vr-links vr-pop" role="group" aria-label="复制视频链接" hidden>
          <div class="vr-row"><span>当前时间</span>${copyOptions('time')}</div>
          <div class="vr-row vr-range"><label>从 <input class="vr-from" type="number" min="0" step="0.001"> 秒</label>
            <label>到 <input class="vr-until" type="number" min="0" step="0.001"> 秒</label>${copyOptions('range')}</div>
          <div class="vr-row"><span>整个视频</span>${copyOptions('whole')}</div>
        </div>
        <div class="vr-browser vr-pop" hidden>
          <input type="search" class="vr-filter" placeholder="搜索文件名、版本或日期" aria-label="搜索视频版本">
          <div class="vr-options"></div>
        </div>
        <form class="vr-row vr-add-form" hidden>
          <input required placeholder="video/其他版本.mp4" aria-label="论文内视频相对路径">
          <button class="btn primary">添加</button>
          <button class="btn ghost" type="button" data-do="add-cancel">取消</button>
        </form>
        <div class="vr-msg" role="status"></div>
        <div class="vr-grid">
          <section class="vr-player" tabindex="0" aria-label="播放与时间轴" hidden>
            <div class="vr-stage">
              <video preload="metadata" playsinline></video>
              <canvas aria-label="画面标记"></canvas>
            </div>
            <div class="vr-controls">
              <div class="vr-clock"><output></output><span></span></div>
              <div class="vr-tools">
                ${control('in', '设置入点 (I)')}${control('out', '设置出点 (O)')}
                <span class="vr-region">入点 / 出点</span>
                ${control('preview', '播放选中区间', 'play')}
                ${control('clear', '清除区间')}
              </div>
              <div class="vr-transport">
                ${control('prev', '后退 0.1 秒 (←)')}
                ${control('play', '播放 (空格)')}
                ${control('next', '前进 0.1 秒 (→)')}
              </div>
              <div class="vr-audio">
                ${control('mute', '静音')}
                <input class="vr-volume" type="range" min="0" max="1" step=".01" value="1" aria-label="音量">
                <select class="vr-speed" aria-label="播放速度" title="播放速度">
                  ${[.25,.5,.75,1,1.25,1.5,2].map(v => `<option value="${v}" ${v === 1 ? 'selected' : ''}>${v}×</option>`).join('')}
                </select>
                ${control('fullscreen', '切换全屏')}
              </div>
              ${control('start', '暂停批注 (M)', 'start', '暂停批注')}
            </div>
            <div class="vr-edit">
              <div class="vr-timeline">
                <div class="vr-ruler"></div>
                <canvas class="vr-thumbs"></canvas>
                <div class="vr-track"></div>
                <div class="vr-selection" hidden></div><i class="vr-head"></i>
                <input class="vr-seek" type="range" min="0" max="1" step="0.001" value="0" aria-label="播放位置">
              </div>
            </div>
          </section>
          <section class="vr-inspector">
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
            <div class="vr-notes"></div>
          </section>
        </div>
      </div>`;
      const pane = body.firstElementChild;
      const $ = (q) => host.tools.querySelector(q) || pane.querySelector(q);
      const lock = (on) => { pane.inert = host.tools.inert = on; };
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
        note: selected || undefined, folded: grid.classList.contains('collapsed'), end: segment?.end });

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
        ruler();
        filmstrip();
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
        $('.vr-sidebar').disabled = !!next;
        for (const b of pane.querySelectorAll('.vr-prev,.vr-next,.vr-in,.vr-out,.vr-clear,.vr-preview')) b.disabled = !!next;
        if (next) {
          sidebar(true);
          $('.vr-inspector').scrollTop = 0;
          selected = null;
          $('article.active')?.classList.remove('active');
          $('form.vr-compose strong').textContent = stamp(next.start);
          if (range() && Math.abs(next.start - from.valueAsNumber) < .01) $('.vr-end').value = until.value;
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

      const grid = $('.vr-grid'), browser = $('.vr-browser'), filter = $('.vr-filter');
      function sidebar(show) {
        grid.classList.toggle('collapsed', !show);
        $('.vr-sidebar').setAttribute('aria-expanded', String(show));
      }
      function options() {
        const search = filter.value.trim().toLowerCase();
        $('.vr-options').innerHTML = Array.from(select.options).filter(o => o.text.toLowerCase().includes(search))
          .map(o => `<button class="vr-option" data-version="${o.value}" aria-pressed="${o.selected}">
            <b>${esc(o.text.split(' · ').slice(-3)[0].split('/').pop())}</b><small>${esc(o.text)}</small></button>`).join('') || '<p>未找到视频</p>';
      }
      function picker(show) {
        browser.hidden = !show;
        $('.vr-picker').setAttribute('aria-expanded', String(show));
        if (show) {
          share(false);
          filter.value = '';
          filter.placeholder = '搜索 ' + select.length + ' 个版本的文件名或日期';
          options();
          filter.focus();
        }
      }
      const links = $('.vr-links');
      function share(show) {
        links.hidden = !show;
        $('.vr-share').setAttribute('aria-expanded', String(show));
        if (show) {
          picker(false);
          links.querySelector('button').focus();
        }
      }
      filter.oninput = options;
      browser.onkeydown = e => {
        if (e.isComposing) return;
        if (e.key === 'Enter' && e.target === filter) $('.vr-option')?.click();
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          (e.target === filter ? $('.vr-option') : e.key === 'ArrowDown'
            ? e.target.nextElementSibling : e.target.previousElementSibling || filter)?.focus();
        }
      };
      function dismiss(ev) {
        if (!browser.hidden && !browser.contains(ev.target) && !$('.vr-picker').contains(ev.target)) picker(false);
        if (!links.hidden && !links.contains(ev.target) && !$('.vr-share').contains(ev.target)) share(false);
      }
      document.addEventListener('pointerdown', dismiss);
      const line = $('.vr-timeline'), from = $('.vr-from'), until = $('.vr-until');
      function range() {
        const a = from.valueAsNumber, b = until.valueAsNumber;
        const valid = a >= 0 && b > a && b <= video.duration + .001;
        const box = $('.vr-selection');
        box.hidden = !valid;
        if (valid) {
          box.style.left = a / video.duration * 100 + '%';
          box.style.width = (b - a) / video.duration * 100 + '%';
        }
        $('.vr-region').textContent = valid ? stamp(a) + ' – ' + stamp(b)
          : from.value ? '入点 ' + stamp(a) : '入点 / 出点';
        $('.vr-preview').hidden = !valid;
        $('.vr-clear').hidden = !from.value && !until.value;
        return valid;
      }
      function clearPlayback() {
        if (segment) { segment = null; message(''); }
      }
      from.oninput = until.oninput = () => { clearPlayback(); range(); };
      function mark(key) {
        const t = sec(video.currentTime);
        clearPlayback();
        if (key === 'clear') {
          from.value = until.value = '';
        } else if (key === 'in') {
          from.value = t;
          if (t >= until.valueAsNumber) until.value = '';
        } else {
          if (!from.value) from.value = 0;
          if (t <= from.valueAsNumber) return env.toast('出点需晚于入点', true);
          until.value = t;
        }
        range();
      }
      function ruler() {
        const d = video.duration, width = line.clientWidth;
        if (!Number.isFinite(d) || !d || !width) return;
        const step = d / Math.max(1, Math.floor(width / 85));
        const base = 10 ** Math.floor(Math.log10(step));
        const tick = [1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200]
          .find(x => x >= step && step >= 1) || [1, 2, 5, 10].find(x => x * base >= step) * base;
        const labels = [];
        for (let t = 0; t < d && t / d * width < width - 64; t += tick) {
          labels.push(`<span style="left:${100 * t / d}%">${stamp(t).slice(0, tick < 1 ? -2 : -4)}</span>`);
        }
        $('.vr-ruler').innerHTML = labels.join('');
        $('.vr-ruler').style.backgroundSize = (tick * 20 / d) + '% 5px';
      }
      // 独立解码器串行抽取有限帧。切版、关窗时终止请求，不改播放头。
      const strip = $('.vr-thumbs');
      let sampler;
      function stopSampling() {
        if (!sampler) return;
        sampler.onseeked = sampler.onloadedmetadata = sampler.onerror = null;
        sampler.removeAttribute('src');
        sampler.load();
        sampler = null;
      }
      const previews = [];
      function filmstrip() {
        if (!previews.length || !strip.clientWidth || !strip.clientHeight) return;
        const count = Math.min(previews.length, Math.ceil(strip.clientWidth / 74));
        const slot = Math.ceil(2 * strip.clientWidth / count), height = strip.clientHeight * 2;
        strip.width = slot * count;
        strip.height = height;
        const ctx = strip.getContext('2d');
        for (let i = 0; i < count; i++) {
          const frame = previews[Math.floor((i + .5) * previews.length / count)];
          if (!frame) continue;
          const scale = Math.max(slot / frame.width, height / frame.height);
          const w = slot / scale, h = height / scale;
          ctx.drawImage(frame, (frame.width - w) / 2, (frame.height - h) / 2, w, h, i * slot, 0, slot, height);
        }
      }
      observer.observe(strip);
      function thumbnails() {
        stopSampling();
        const count = Math.max(3, Math.min(12, Math.ceil(line.clientWidth / 100)));
        previews.length = count;
        const v = sampler = document.createElement('video');
        let index = 0;
        v.muted = v.playsInline = true;
        v.preload = 'metadata';
        const sample = () => { v.currentTime = (index + .5) / count * v.duration; };
        v.onloadedmetadata = () => Number.isFinite(v.duration) && v.duration > 0 ? sample() : stopSampling();
        v.onseeked = () => {
          if (v !== sampler || dead) return;
          const frame = previews[index] = document.createElement('canvas');
          const ratio = 240 / Math.max(v.videoWidth, v.videoHeight);
          frame.width = Math.max(1, Math.round(v.videoWidth * ratio));
          frame.height = Math.max(1, Math.round(v.videoHeight * ratio));
          frame.getContext('2d').drawImage(v, 0, 0, frame.width, frame.height);
          filmstrip();
          if (++index === count) stopSampling();
          else sample();
        };
        v.onerror = stopSampling;
        v.src = video.currentSrc;
      }
      let raf;
      // 时刻提示与手动选中分开，播放不抢回复焦点，也不滚动侧栏。
      let cues = [];
      function highlight() {
        const t = video.currentTime;
        for (const {note, article, marker} of cues) {
          const active = t >= note.start && t <= (note.end ?? note.start + .5);
          article.classList.toggle('playing', active);
          marker?.classList.toggle('playing', active);
        }
      }
      function clock() {
        seek.value = video.currentTime;
        $('output').textContent = stamp(video.currentTime);
        $('.vr-head').style.left = clamp(video.currentTime / (video.duration || 1)) * 100 + '%';
      }
      function tick() {
        clock();
        if (!video.paused && !dead) raf = requestAnimationFrame(tick);
      }
      function scrub(ev) {
        const box = line.getBoundingClientRect();
        seek.value = clamp((ev.clientX - box.left) / box.width) * video.duration;
        seek.oninput();
        clock();
        highlight();
      }
      line.onpointerdown = ev => {
        if (draft || ev.button || ev.target.closest('button') || !Number.isFinite(video.duration)) return;
        video.pause();
        line.setPointerCapture(ev.pointerId);
        player.focus({preventScroll:true});
        scrub(ev);
      };
      line.onpointermove = ev => { if (line.hasPointerCapture(ev.pointerId)) scrub(ev); };
      video.onclick = () => { player.focus(); $('.vr-play').click(); };
      $('.vr-speed').onchange = e => { video.playbackRate = video.defaultPlaybackRate = Number(e.target.value); };
      $('.vr-volume').oninput = e => { video.volume = Number(e.target.value); video.muted = !video.volume; };
      function symbol(key, glyph, title) {
        const button = $('.vr-' + key);
        button.innerHTML = icon(glyph);
        button.title = title;
        button.setAttribute('aria-label', title);
      }
      video.onvolumechange = () => {
        const quiet = video.muted || !video.volume;
        symbol('mute', quiet ? 'silent' : 'mute', quiet ? '取消静音' : '静音');
        $('.vr-volume').value = quiet ? 0 : video.volume;
      };
      pane.onkeydown = host.tools.onkeydown = e => {
        if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
        if (e.key === 'Escape' && (!browser.hidden || !links.hidden)) {
          const entry = browser.hidden ? $('.vr-share') : $('.vr-picker');
          picker(false);
          share(false);
          entry.focus();
          e.preventDefault();
          e.stopPropagation();
          return;
        }
        if (draft || (e.target !== player && !e.target.closest('.vr-player button'))) return;
        if (e.key === ' ' && e.target !== player) return;
        const key = ({' ': 'play', arrowleft: 'prev', arrowright: 'next', i:'in', o:'out', m:'start'})[e.key.toLowerCase()];
        if (!key) return;
        e.preventDefault();
        e.stopPropagation();
        $('[data-do=' + key + ']').click();
      };

      function timeline() {
        const d = video.duration;
        $('.vr-track').innerHTML = !Number.isFinite(d) || !d ? '' : notes.map((n) =>
          `<button data-jump="${n.id}" title="${span(n)}" aria-label="跳至 ${span(n)}" class="vr-${n.status}"
            style="left:${clamp(n.start / d) * 100}%;width:${clamp(((n.end || n.start) - n.start) / d) * 100}%"></button>`).join('');
        const articles = pane.querySelectorAll('.vr-notes article');
        const markers = line.querySelectorAll('[data-jump]');
        cues = notes.map((note, i) => ({note, article: articles[i], marker: markers[i]}));
        highlight();
      }
      function render() {
        const replies = new Map([...pane.querySelectorAll('.vr-reply')].map((el) => [el.closest('article').dataset.id, el.value]));
        $('.vr-count').textContent = notes.length;
        $('.vr-sidebar').setAttribute('aria-label', '显示或收起批注，共 ' + notes.length + ' 条');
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
            id: n.id, focusable: true, style: `vr-${n.status} ${selected === n.id ? 'active' : ''}`, headClass: 'vr-row',
            head: `<button class="btn small" data-jump="${n.id}">${span(n)}</button>
              <small>${status[n.status]}</small>
              <button class="btn small ghost" data-do="link" aria-expanded="false" title="复制批注链接" aria-label="复制批注链接">${icon("link")}</button>`,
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
            footerClass: 'vr-row', footer: (closed ? '' : '<button class="btn small ghost" data-do="respond">回复</button>') + revise + stateButton,
          });
        }).join('') || (version ? '<p>暂停到想讨论的画面，点「暂停批注」。</p>' : '');
        for (const img of pane.querySelectorAll('.vr-shot img')) frames.observe(img);
        for (const response of pane.querySelectorAll('.vr-response')) {
          const article = response.closest('article');
          const input = cards.compose(response, 'reply', {
            label: '回复视频批注', placeholder: '回复或写下再改要求', action: '回复',
            value: replies.get(article.dataset.id) || '',
            cancel: () => { input.value = ''; input.dispatchEvent(new Event('input')); input.blur(); response.hidden = true; },
          });
          response.hidden = !input.value;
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
        sidebar(true);
        selected = id;
        if (segment) message('');
        segment = null;
        from.value = until.value = '';
        range();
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
      // 使用 click 统一鼠标和触屏，拖动选字、折叠截图与编辑操作由子控件处理。
      const list = $('.vr-notes');
      const controls = 'button,a,input,textarea,select,label,form,details,summary,.vr-note-links,[contenteditable],[role=button]';
      let press;
      list.onpointerdown = ev => {
        press = { x: ev.clientX, y: ev.clientY, ignore: !!ev.target.closest(controls) };
      };
      list.onpointermove = ev => {
        if (press && ev.buttons && Math.hypot(ev.clientX - press.x, ev.clientY - press.y) > 7) press.ignore = true;
      };
      list.onpointercancel = () => { press = null; };
      list.onclick = ev => {
        const article = ev.target.closest('article');
        const ignore = press?.ignore;
        press = null;
        if (!article || busy || ev.defaultPrevented || ev.button || ev.shiftKey || ev.ctrlKey || ev.altKey || ev.metaKey ||
            ignore || ev.target.closest(controls)) return;
        const selection = window.getSelection();
        if (selection && !selection.isCollapsed && selection.containsNode(article, true)) return;
        jump(article.dataset.id);
      };
      list.onkeydown = ev => {
        if (!ev.target.matches('article') || busy || ev.defaultPrevented || ev.isComposing ||
            ev.shiftKey || ev.ctrlKey || ev.altKey || ev.metaKey || !['Enter', ' '].includes(ev.key)) return;
        ev.preventDefault();
        ev.stopPropagation();
        if (!ev.repeat) jump(ev.target.dataset.id);
      };
      async function refresh(id) {
        if (!version) return;
        const token = serial;
        const data = await env.api(path());
        if (dead || token !== serial) return;
        notes = data.notes.sort((a, b) => a.start - b.start);
        render();
        if (id) jump(id);
      }
      async function open(target = {}, add) {
        if (!discard()) { select.value = version?.id || ''; return false; }
        const token = ++serial;
        lock(true);
        video.pause();
        const next = target.pid || env.paper();
        message('正在读取视频版本…');
        try {
          if (!next || next === '_briefs') return message('请先选择论文。');
          const result = await env.api(base(next), add ? { method: 'POST', body: { path: add } } : {});
          if (dead || token !== serial) return;
          pid = next;
          picker(false);
          if (add) $('.vr-add-form').hidden = true;
          // 切换整篇论文时，窗口壳只改 pid，旧版本、时间和批注均不能带到新论文。
          if (target.videoPaper && target.videoPaper !== pid) target = { pid };
          const wanted = result.added || target.version;
          version = wanted ? result.versions.find((v) => v.id === wanted) : result.versions[0];
          select.replaceChildren(...result.versions.map((v) =>
            new Option((v.available ? '' : '旧版 · ') + v.path + ' · ' + new Date(v.modified * 1000).toLocaleString() + ' · ' + v.id.slice(0, 7), v.id)));
          select.value = version?.id || '';
          stopSampling();
          previews.length = 0;
          strip.width = 0;
          $('.vr-picker .picker-label').textContent = version ? (version.available ? '' : '旧版 · ') + version.path.split('/').pop() : '选择视频';
          $('.vr-picker').title = version ? version.path + '（点按切换，共 ' + select.length + ' 版）' : '切换视频版本';
          sidebar(target.note || !version?.available || !(target.folded ?? grid.classList.contains('collapsed')));
          selected = null;
          notes = [];
          compose(null);
          player.hidden = !version?.available;
          $('.vr-sidebar').hidden = $('.vr-share').hidden = player.hidden;
          share(false);
          $('.vr-grid').classList.toggle('archive', player.hidden);
          video.removeAttribute('src');
          video.load();
          render();
          if (!version) return message(wanted ? '没有找到指定版本。' : '将 MP4 放入论文的 video/out/，再从标题栏 ⋯ 选「重新扫描视频版本」。video/ 下的其他视频用「添加视频…」。');
          queuedTime = Number.isFinite(target.time) ? Math.max(0, target.time) : 0;
          segment = !target.note && target.end > queuedTime ? { start: queuedTime, end: target.end } : null;
          from.value = segment ? String(queuedTime) : '';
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
        } finally { if (token === serial) lock(false); }
      }

      video.onloadedmetadata = () => {
        if (Number.isFinite(video.duration)) seek.max = video.duration;
        if (segment && segment.end > video.duration + .001) {
          segment = null;
          message('区间超出视频时长，已退出区间播放。');
        }
        if (queuedTime > video.duration + .001) message('链接时间超出视频时长，已暂停在片尾。');
        video.currentTime = Math.min(queuedTime, video.duration);
        $('.vr-clock span').textContent = Number.isFinite(video.duration) ? ' / ' + stamp(video.duration) : '';
        ruler();
        range();
        clock();
        thumbnails();
        timeline();
        paint();
      };
      video.onerror = () => message('无法播放。请刷新版本，或使用浏览器支持的 MP4 编码。');
      video.onplay = () => {
        if (segment && video.currentTime >= segment.end) video.currentTime = segment.start;
        symbol('play', 'pause', '暂停 (空格)');
        cancelAnimationFrame(raf);
        tick();
      };
      video.onpause = () => { symbol('play', 'play', '播放 (空格)'); cancelAnimationFrame(raf); clock(); env.persist(); };
      video.ontimeupdate = () => {
        highlight();
        if (segment && !video.paused && video.currentTime >= segment.end) {
          video.pause();
          video.currentTime = segment.end;
        }
        clock();
        const n = current();
        if (n && (video.currentTime < n.start - .05 || video.currentTime > (n.end ?? n.start + .1))) {
          selected = null;
          $('article.active')?.classList.remove('active');
          paint();
        }
      };
      seek.oninput = () => {
        if (segment) {
          segment = null;
          message('');
          from.value = until.value = '';
          range();
        }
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
      $('.vr-add-form').onsubmit = (ev) => {
        ev.preventDefault();
        open({ pid }, $('.vr-add-form input').value.trim());
      };
      async function write(url, data, article, transition) {
        if (busy) return;
        busy = true;
        lock(true);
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
        finally { busy = false; lock(false); }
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
        if (!input.value.trim()) { input.closest('form').hidden = false; input.focus(); return; }
        write(path() + '/' + note.id, { action, text: input.value }, article);
      };
      const change = (action) => (note, button, article) => {
        if (article.querySelector('.vr-reply')?.value.trim()) return env.toast('请先发送或取消这条回复', true);
        write(null, null, article, action);
      };
      const dispatch = cards.bind({ reply: reply('reply'), followup: reply('revise'), close: change('close'), reopen: change('reopen') });
      function startNote() {
        try { compose({ start: sec(video.currentTime), marks: [], frame: snapshot() }); }
        catch (e) { fail(e); }
      }
      pane.onclick = host.tools.onclick = (ev) => {
        const b = ev.target.closest('button');
        if (!b || busy) return;
        if (b.dataset.version) {
          picker(false);
          open({pid, version:b.dataset.version});
          return;
        }
        if (b.dataset.copy) return copyLink(b);
        if (b.dataset.tool) chooseTool(b.dataset.tool);
        if (b.dataset.jump) jump(b.dataset.jump);
        if (b.dataset.noteAction && b.type !== 'submit') {
          return dispatch(b, notes.find((n) => n.id === b.closest('article').dataset.id));
        }
        switch (b.dataset.do) {
          case 'play': if (video.paused) video.play().catch(fail); else video.pause(); break;
          case 'mute':
            video.muted = !video.muted && video.volume > 0;
            if (!video.volume) video.volume = 1;
            break;
          case 'picker': picker(browser.hidden); break;
          case 'share': share(links.hidden); break;
          case 'sidebar': sidebar(grid.classList.contains('collapsed')); host.save(); break;
          case 'fullscreen':
            if (document.fullscreenElement === pane) document.exitFullscreen().catch(fail);
            else if (pane.requestFullscreen) pane.requestFullscreen().catch(fail);
            else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
            else env.toast('浏览器不支持全屏', true);
            break;
          case 'prev': case 'next':
            video.pause();
            seek.value = video.currentTime + (b.dataset.do === 'prev' ? -.1 : .1);
            seek.oninput();
            break;
          case 'in': case 'out': case 'clear': mark(b.dataset.do); break;
          case 'preview':
            if (!range()) break;
            segment = { start: from.valueAsNumber, end: until.valueAsNumber };
            video.currentTime = segment.start;
            video.play().catch(fail);
            break;
          case 'start':
            video.pause();
            if (video.readyState < 2 || video.seeking) return env.toast('请等待画面加载完成。', true);
            if (range() && Math.abs(video.currentTime - from.valueAsNumber) > .001) {
              const token = serial;
              const t = from.valueAsNumber;
              video.addEventListener('seeked', () => {
                if (serial === token && !dead && !draft && !busy && video.paused && Math.abs(video.currentTime - t) < .01) startNote();
              }, { once:true });
              video.currentTime = t;
            } else startNote();
            break;
          case 'respond': {
            const reply = b.closest('article').querySelector('.vr-response');
            reply.hidden = false;
            reply.querySelector('textarea').focus();
            break;
          }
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
          case 'add-cancel': $('.vr-add-form').hidden = true; break;
          case 'undo': draft.marks.pop(); paint(); break;
        }
      };
      // 链接新开窗口时，宿主会在创建后立即 open，避免再读一次默认版本。
      const offHistory = env.on('history', e => {
        if (!dead && !busy && !dirty() && e.pid === pid && e.ref?.kind === 'video') refresh().catch(fail);
      });
      queueMicrotask(() => { if (!dead && !serial) open(host.state); });
      return {
        open, serialize: location, dirty,
        menuItems: () => [
          ...(!$('.vr-share').hidden && !$('.vr-share').offsetWidth ? [{ label: '复制视频链接…', run: () => share(true) }] : []),
          { label: '刷新批注', disabled: !version, run: () => { if (!busy) refresh().catch(fail); } },
          { label: '重新扫描视频版本', run: () => { if (!busy) open({ pid }); } },
          { label: '添加视频…', run: () => { $('.vr-add-form').hidden = false; $('.vr-add-form input').focus(); } },
        ],
        destroy() {
          dead = true;
          stopSampling();
          document.removeEventListener('pointerdown', dismiss);
          cancelAnimationFrame(raf);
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
