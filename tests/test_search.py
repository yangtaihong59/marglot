"""真实FTS5、中文、动态来源和对象可见性；仅虚构稿件。"""
from __future__ import annotations

import hashlib
import sqlite3

from marglot.briefs import BRIEFS_PAPER_ID

from marglot.objects import reference
from marglot.plugins import Plugin
from test_pdf_evidence import client, HEADERS, literature  # noqa: F401

API = '/api/papers/demo/search'


def snapshot(root):
    return {str(p.relative_to(root)): (p.is_dir(), p.stat().st_mtime_ns,
            None if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()) for p in root.rglob('*')}


def test_chinese_fts_and_readonly(demo_cfg, tmp_path):
    state = tmp_path/'state'
    with client(demo_cfg, state, ('search',)) as c:
        before = snapshot(state)
        assert c.get(API).json()['index']['status'] == 'missing'
        assert snapshot(state) == before
        assert c.post(API+'/rebuild').status_code == 403
        r = c.post(API+'/rebuild', headers=HEADERS)
        assert r.status_code == 200 and r.json()['count'] > 0, r.text
        assert r.json()['unavailable'] == []
        before = snapshot(state)
        view = c.get(API, params={'q':'并排阅读','type':'manuscript'}).json()
        assert view['total'] and all(x['ref']['kind']=='paper' for x in view['items']), view
        assert c.get(API, params={'q':'并排'}).json()['total']
        assert c.get(API, params={'q':'review'}).json()['total']
        assert c.get(API, params={'q':'" OR * --'}).status_code == 200
        assert c.get(API, params={'limit':101}).status_code == 400
        assert c.get(API, params={'source':'unknown'}).status_code == 400
        assert snapshot(state) == before
        with sqlite3.connect(state/'demo/search/index.sqlite') as db:
            assert db.execute("SELECT sql FROM sqlite_master WHERE name='fulltext'").fetchone()[0].startswith('CREATE VIRTUAL TABLE')


def test_filters_change_refresh_and_new_plugin(demo_cfg, tmp_path):
    records = ['中文标本独有词']
    def setup(ctx):
        def scan(registry,pid):
            for n,text in enumerate(records):
                yield dict(key=n,type='specimen',title='样本',text=text,status='review',assignee='agent1',
                           ref=reference('doc',dict(paper=pid,doc='main')))
        ctx.add_search_source('specimens',scan=scan)
    custom=Plugin('search-specimens','1','测试来源',setup)
    state=tmp_path/'state'
    with client(demo_cfg,state,('search',),custom) as c:
        assert c.post(API+'/rebuild',headers=HEADERS).status_code==200
        filters={'q':'独有词','source':'specimens','type':'specimen','status':'review','assignee':'agent1'}
        result=c.get(API,params=filters).json()
        assert result['total']==1 and result['filters']['assignee']==['agent1'],result
        assert not c.get(API,params={**filters,'assignee':'other'}).json()['items']
        records[:]=['变化后的新内容']
        engine=c.app.state.registry.plugins.services['search','invalidate']
        engine('demo')
        assert c.get(API).json()['index']['status']=='stale'
        assert c.post(API+'/rebuild',headers=HEADERS).status_code==200
        assert not c.get(API,params=filters).json()['items']
        assert c.get(API,params={'q':'新内容','source':'specimens'}).json()['total']==1
    with client(demo_cfg,state,('search',),custom,disable=('search-specimens',)) as c:
        assert 'specimens' not in c.get(API).json()['sources']
        assert not c.get(API,params={'q':'新内容'}).json()['items']


def test_tasks_and_source_failure(demo_cfg,tmp_path):
    def setup(ctx):
        def scan(*_): raise RuntimeError('private path must not leak')
        ctx.add_search_source('broken',scan=scan)
    with client(demo_cfg,tmp_path/'state',('search',),Plugin('search-broken','1','',setup)) as c:
        c.headers.update(HEADERS)
        assert c.post('/api/papers/demo/tasks',json={'action':'create','title':'审核检索状态','assignee':'agent1'}).status_code==200
        data=c.post(API+'/rebuild').json()
        assert data['unavailable']==['broken']
        result=c.get(API,params={'q':'检索状态','type':'task','assignee':'agent1','status':'open'}).json()
        assert result['total']==1 and result['items'][0]['ref']['kind']=='doc',result
        assert 'private path' not in str(result)


def test_persisted_pdf_and_no_reader_side_effects(demo_cfg, literature, tmp_path):  # noqa: F811
    state = tmp_path/'state'
    with client(demo_cfg, state, ('search','pdf-view','evidence')) as c:
        # Only synthetic fixture is opened once; search must not open a new reader or queue tasks.
        response = c.get('/api/papers/demo/pdf/reference/evidence', params={'bib':'sample','doc':'main'})
        assert response.status_code == 200, response.text
        reader = state/'demo/pdf-evidence/reader.sqlite'
        before = reader.read_bytes()
        tasks_before = c.get('/api/papers/demo/tasks').json()
        assert c.post(API+'/rebuild', headers=HEADERS).status_code == 200
        view = c.get(API, params={'q':'compares','source':'pdf'}).json()
        assert view['total'] and view['items'][0]['ref']['kind'] == 'ref', view
        assert reader.read_bytes() == before
        assert c.get('/api/papers/demo/tasks').json() == tasks_before
        # A separate workspace has neither a reader DB nor a search index.
        assert c.get(f'/api/papers/{BRIEFS_PAPER_ID}/search').json()['index']['status'] == 'missing'
        assert not (state/BRIEFS_PAPER_ID/'pdf-evidence/reader.sqlite').exists()


def test_changed_manuscript_is_not_latest_hit(demo_cfg, tmp_path):
    with client(demo_cfg, tmp_path/'state', ('search',)) as c:
        c.headers.update(HEADERS)
        assert c.post(API+'/rebuild').status_code == 200
        assert c.get(API, params={'q':'并排阅读','source':'manuscripts'}).json()['total']
        root = demo_cfg.paper('demo').dir/'manuscript-ieee'
        section = next(path for path in root.rglob('*.tex') if '并排阅读' in path.read_text())
        section.write_text(section.read_text().replace('并排阅读', '变化后文字'))
        stale = c.get(API, params={'q':'并排阅读','source':'manuscripts'}).json()
        assert stale['index']['status'] == 'stale' and not stale['items']
        assert c.post(API+'/rebuild').status_code == 200
        assert c.get(API, params={'q':'变化后文字','source':'manuscripts'}).json()['total']


def test_brief_decisions_and_paper_isolation(demo_cfg, tmp_path):
    with client(demo_cfg, tmp_path/'state', ('search',)) as c:
        c.headers.update(HEADERS)
        c.app.state.registry.briefs.set('search-decision', {
            'title':'选题决策', 'state':'waiting', 'detail':'简报细节隔离词',
            'decisions':[{'id':'choice','question':'是否采用稀疏方案','type':'single',
                          'options':[{'label':'稀疏方案'},{'label':'密集方案'}]}]},session='synthetic')
        endpoint=f'/api/papers/{BRIEFS_PAPER_ID}/search'
        assert c.post(endpoint+'/rebuild').status_code==200
        view=c.get(endpoint,params={'q':'稀疏方案','type':'brief'}).json()
        assert view['total']==1 and view['items'][0]['ref']['kind']=='brief',view
        assert c.post(API+'/rebuild').status_code==200
        assert not c.get(API,params={'q':'稀疏方案'}).json()['items']


def test_reference_metadata_without_pdf(demo_cfg,tmp_path):
    root=demo_cfg.paper('demo').dir/'manuscript-ieee'
    (root/'references.bib').write_text('@article{search-paper,title={Registered Catalog Metadata},author={Synthetic Author},year={2026}}')
    main=root/'main.tex'
    main.write_text(main.read_text().replace('\\end{document}','\\cite{search-paper}\n\\end{document}'))
    with client(demo_cfg,tmp_path/'state',('search',)) as c:
        assert c.post(API+'/rebuild',headers=HEADERS).status_code==200
        view=c.get(API,params={'q':'Registered Catalog','type':'reference'}).json()
        assert view['total'] and view['items'][0]['title']=='Registered Catalog Metadata',view
        assert view['items'][0]['ref']['identity']=={'paper':'demo','doc':'main'}


def test_replies_and_task_history(demo_cfg,tmp_path):
    with client(demo_cfg,tmp_path/'state',('search',)) as c:
        c.headers.update(HEADERS)
        store=c.app.state.registry.store('demo')
        item=store.create(para_id='intro-01',text='原批注问题')
        store.reply(item['id'],'replied','回复记录可检索')
        task=c.post('/api/papers/demo/tasks',json={'action':'create','title':'审阅记录'}).json()
        task=c.post('/api/papers/demo/tasks',json={'action':'claim','id':task['id'],'revision':task['revision'],'assignee':'qa'}).json()
        updated=c.post('/api/papers/demo/tasks',json={'action':'block','id':task['id'],'revision':task['revision'],'text':'等待独特原件'} )
        assert updated.status_code==200,updated.text
        assert c.post(API+'/rebuild').status_code==200
        reply=c.get(API,params={'q':'回复记录可检索','type':'annotation'}).json()
        assert reply['total'] and reply['items'][0]['ref']['kind']=='note',reply
        history=c.get(API,params={'q':'等待独特原件','source':'tasks'}).json()
        assert history['total'],history


def test_incremental_pdf_and_metadata(demo_cfg, tmp_path, monkeypatch):
    from marglot.ext.pages import text
    from test_pdf_evidence import pdf
    from marglot.objects import ObjectCatalog
    root = demo_cfg.paper('demo').dir/'paper-session/evidence/pdfs'
    root.mkdir(parents=True)
    for n in range(6):
        (root/f'item{n}.pdf').write_bytes(pdf([[f'Incremental document {n} original text']]))
    calls = []
    original = text.document
    def counted(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)
    monkeypatch.setattr(text, 'document', counted)
    state = tmp_path/'state'
    with client(demo_cfg, state, ('search',)) as c:
        c.headers.update(HEADERS)
        first = c.post(API+'/rebuild').json()
        assert first['unavailable'] == [] and len(calls) == 6, first
        calls.clear()
        second = c.post(API+'/rebuild').json()
        assert second['changed'] == 0 and calls == [], second
        (root/'item2.pdf').write_bytes(pdf([['Incremental replacement unique needle']]))
        third = c.post(API+'/rebuild').json()
        assert len(calls) == 1 and third['changed'] == 1 and third['removed'] == 1, third
        assert c.get(API, params={'q':'replacement unique'}).json()['total'] == 1
        (root/'item2.pdf').unlink()
        assert not c.get(API, params={'q':'replacement unique'}).json()['items']
        before = snapshot(state)
        def forbidden(*_a, **_k):
            raise AssertionError('metadata must not resolve objects')
        monkeypatch.setattr(ObjectCatalog, 'resolve', forbidden)
        assert c.get(API, params={'q':'absent-no-object-resolution'}).json()['total'] == 0
        metadata = c.get(API, params={'metadata':True}).json()
        assert metadata['items'] == [] and 'pdf-page' in metadata['filters']['type']
        assert snapshot(state) == before


def test_background_progress_coalesces_and_reads_do_not_build(demo_cfg, tmp_path):
    import threading
    import time
    entered, release = threading.Event(), threading.Event()
    calls = []
    def setup(ctx):
        def scan(registry, pid):
            calls.append(pid)
            entered.set()
            assert release.wait(10)
            yield dict(key='one', title='异步样本', text='后台唯一词',
                       ref=reference('doc', dict(paper=pid, doc='main')))
        ctx.add_search_source('slow', scan=scan)
    state = tmp_path/'state'
    with client(demo_cfg, state, ('search',), Plugin('search-slow','1','',setup)) as c:
        assert c.get(API+'/status').json()['status'] == 'missing'
        assert calls == [] and not (state/'demo/search').exists()
        c.headers.update(HEADERS)
        try:
            assert c.post(API+'/rebuild?background=true').json()['status'] == 'building'
            assert entered.wait(5)
            assert c.post(API+'/rebuild?background=true').json()['status'] == 'building'
            data = c.get(API, params={'metadata':True}).json()
            assert data['index']['status'] == 'building' and data['items'] == []
            assert len(calls) == 1
        finally:
            release.set()
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            data = c.get(API+'/status').json()
            if data['status'] != 'building':
                break
            time.sleep(.01)
        assert data['status'] == 'ready' and data['completed'] == data['total'], data
        assert c.get(API, params={'q':'后台唯一词'}).json()['total'] == 1


def test_nested_manuscript_restart_and_change(demo_cfg, tmp_path):
    root = demo_cfg.paper('demo').dir/'manuscript-ieee'
    folder = root/'custom/deep'
    folder.mkdir(parents=True)
    source = folder/'chapter.tex'
    source.write_text('%%¶ nested-01\n嵌套来源唯一词。')
    main = root/'main.tex'
    main.write_text(main.read_text().replace('\\end{document}',
                    '\\input{custom/deep/chapter}\n\\end{document}'))
    state = tmp_path/'state'
    with client(demo_cfg, state, ('search',)) as c:
        result = c.post(API+'/rebuild', headers=HEADERS).json()
        assert result['unavailable'] == [], result
        assert c.get(API, params={'q':'嵌套来源唯一词'}).json()['total']
    with client(demo_cfg, state, ('search',)) as c:
        result = c.get(API, params={'q':'嵌套来源唯一词'}).json()
        assert result['total'] and result['index']['status'] == 'ready', result
        source.write_text('%%¶ nested-01\n新的来源唯一词。')
        result = c.get(API, params={'q':'嵌套来源唯一词'}).json()
        assert not result['items'] and result['index']['status'] == 'stale', result
