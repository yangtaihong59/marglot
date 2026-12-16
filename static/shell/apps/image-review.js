// 图片本身决定坐标系。框与视图同比缩放，批注始终绑定原内容指纹。
'use strict';
(() => {
  const cards = window.NoteCards.register('image', { owner: 'image-review', actions: ['close', 'reopen', 'followup'] });
  if (!cards) return;
  window.Tiling.registerLink('image', ({ env, link, from }) =>
    env.showApp('image', { pid: link.paper }, { ...link, pid: link.paper }, from));
  window.Tiling.app('image', {
    label: '图片审阅', plugin: 'image-review', paper: true,
    launchItems: (env, pid) => [{ object: env.paper() ? '' : env.paperName(pid), hint: '框选图中区域并批注', state: { pid }, single: !!env.paper() }],
    create(host) {
      const { env, body } = host;
      const { esc } = env;
      body.innerHTML = '<div class="ir-pane"><div class="ir-bar"><select aria-label="图片"></select>' +
        '<button class="btn ir-refresh">刷新</button><button class="btn ir-copy">复制链接</button></div>' +
        '<p role="status"></p><div class="ir-grid"><div class="ir-stage" hidden><img alt="" draggable="false"><div class="ir-layer"></div></div>' +
        '<section><div class="ir-editor"></div><div class="ir-notes"></div></section></div></div>';
      const find = s => body.querySelector(s);
      const stage = find('.ir-stage'), select = find('select'), layer = find('.ir-layer');
      const editor = find('.ir-editor'), list = find('.ir-notes'), img = find('img');
      let serial = 0, pid, asset, fingerprint, items = [], note, area, start, busy = false, dead = false;
      const message = text => { find('p[role=status]').textContent = text; };
      const dirty = () => busy || !!editor.firstChild;
      const route = () => 'papers/' + encodeURIComponent(pid);
      const target = () => ({ asset, fingerprint });
      const current = () => ({ pid, ...target(), ...(note ? { note } : area || {}) });
      const url = part => route() + '/images/' + encodeURIComponent(asset) + '/' + part + '?fingerprint=' + fingerprint;
      function box(rect, active, key = '') {
        const node = document.createElement('div');
        node.className = 'ir-box' + (active ? ' active' : '');
        node.dataset.key = key;
        Object.assign(node.style, { left: rect.x*100+'%', top: rect.y*100+'%', width: rect.w*100+'%', height: rect.h*100+'%' });
        layer.append(node);
      }
      function paint() {
        layer.replaceChildren();
        for (const n of items) box(n.rect, n.id === note, n.id);
        if (area) box(area, true);
        for (const card of list.children) card.classList.toggle('active', card.dataset.id === note);
      }
      function show(id) {
        note = id; area = null; paint();
      }
      function render() {
        list.innerHTML = items.map((n, i) => cards.frame({
          id: n.id, style: 'ir-card', head: '<button class="btn ghost ir-go">区域 ' + (i+1) + '</button> ' + esc(window.NoteCards.statusNames[n.status]),
          body: cards.history(n.history, h => ({label: h.author === 'agent' ? 'Agent' : '我', text: h.text})),
          footer: n.status === 'closed' ? cards.button('reopen', {style:'btn'}) :
            cards.button('followup', {style:'btn'}) + cards.button('close', {style:'btn'}),
        })).join('');
        paint();
        message('在图中拖动框选，点击已有区域查看批注。');
      }
      async function submit(action, item, text) {
        if (busy || dead) return;
        busy = true;
        try {
          const saved = ['close','reopen'].includes(action)
            ? await cards.transition(env, pid, item.id, action, target())
            : await env.api(route()+'/notes', {method:'POST',body:{source:'image',action,id:item?.id,target:target(),rect:area,text}});
          if (dead) return;
          const i = items.findIndex(n => n.id === saved.id);
          if (i < 0) items.push(saved); else items[i] = saved;
          editor.replaceChildren();
          note = saved.id; area = null;
          render();
          list.querySelector('.active')?.scrollIntoView({ block: 'nearest' });
        } catch (e) { if (!dead) message(e.message); }
        finally { busy = false; }
      }
      function compose(item) {
        const form = document.createElement('form');
        editor.replaceChildren(form);
        const input = cards.compose(form, item ? 'reply' : 'new', {
          label: item ? '追问' : '区域批注', placeholder: item ? '请继续核查…' : '这个区域有哪些问题？', action: '保存',
          cancel() { if (!busy) { form.remove(); area = null; paint(); } },
        });
        form.onsubmit = e => { e.preventDefault(); submit(item ? 'followup' : 'create', item, input.value); };
        input.focus();
      }
      const dispatch = cards.bind({ close: n => submit('close',n), reopen: n => submit('reopen',n), followup: compose });
      list.onclick = e => {
        const n = items.find(row => row.id === e.target.closest('article')?.dataset.id);
        if (!n || dirty()) return;
        show(n.id);
        if (!dispatch(e.target,n)) stage.scrollIntoView({block:'nearest'});
      };
      const point = e => {
        const r = stage.getBoundingClientRect(), clamp = v => Math.min(1, Math.max(0,v));
        return [clamp((e.clientX-r.left)/r.width),clamp((e.clientY-r.top)/r.height)];
      };
      stage.onpointerdown = e => {
        if (!e.isPrimary || e.button || dirty() || !img.naturalWidth) return;
        stage.setPointerCapture(e.pointerId);
        start = point(e);
      };
      stage.onpointermove = e => {
        if (!start || !stage.hasPointerCapture(e.pointerId)) return;
        const [x,y] = point(e), [a,b] = start;
        note = null;
        area = { x: Math.min(x,a), y: Math.min(y,b), w: Math.abs(x-a), h: Math.abs(y-b) };
        paint();
      };
      stage.onpointerup = e => {
        if (!start || !e.isPrimary) return;
        stage.onpointermove(e);
        const [x,y] = start;
        start = null;
        if (area && area.w > .003 && area.h > .003) return compose();
        const hit = items.find(({ rect:r }) => x>=r.x && x<=r.x+r.w && y>=r.y && y<=r.y+r.h);
        show(hit?.id);
        list.querySelector('.active')?.scrollIntoView({block:'nearest'});
      };
      stage.onpointercancel = () => { start=null; area=null; paint(); };
      async function load(next, seq) {
        try {
          const data = await env.api(route()+'/images');
          if (dead || seq !== serial) return;
          select.replaceChildren();
          for (const row of data.images) {
            const option = new Option(row.title + (row.unavailable ? '（不可用）' : ''), row.asset);
            option.disabled = !!row.unavailable;
            select.add(option);
          }
          const selected = data.images.find(n => !n.unavailable && (!next.asset || n.asset === next.asset));
          if (!selected) return message(next.asset ? '图片未登记或不可用。' : '暂无图片。请在论文的 images/manifest.json 中登记 PNG 或 JPEG。');
          if (next.fingerprint && next.fingerprint !== selected.fingerprint) return message('图片版本已变化，请刷新后查看新版。');
          ({ asset, fingerprint } = selected);
          select.value = asset;
          const result = await env.api(url('notes'));
          if (dead || seq !== serial) return;
          items = result.items;
          note = next.note;
          if (next.x != null) area = {x:+next.x,y:+next.y,w:+next.w,h:+next.h};
          img.alt = selected.title;
          img.src = 'api/' + url('file');
          stage.hidden = false;
          render();
          list.querySelector('.active')?.scrollIntoView({block:'nearest'});
        } catch (e) { if (!dead && seq === serial) message(e.message); }
      }
      function open(next) {
        if (dirty()) { message('请先保存或取消当前批注。'); select.value = asset; return false; }
        pid = next.pid || env.paper();
        items = []; area = note = start = asset = fingerprint = null;
        list.replaceChildren(); stage.hidden = true;
        message('正在读取图片…');
        load(next, ++serial);
        return true;
      }
      img.onerror = () => message('图片读取失败，请刷新。');
      select.onchange = () => open({pid,asset:select.value});
      find('.ir-refresh').onclick = () => open({pid,asset});
      find('.ir-copy').onclick = () => {
        if (asset) env.copyLink({kind:'image',paper:pid,...target(),...(note ? {note} : area || {})}, 'short', '图片');
      };
      queueMicrotask(() => { if (!dead && !serial) open(host.state); });
      return { open, dirty, serialize:current, destroy() { dead=true; ++serial; img.onerror=null; img.removeAttribute('src'); } };
    },
  });
})();
