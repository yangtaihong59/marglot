"""合成双栏多页 PDF：单真实滚动、密集末页卡片和引文展开。"""
from __future__ import annotations

import pytest
from conftest import serve, tbl
from marglot.server import create_app
from test_ui_pdf import open_demo, open_reader


def two_columns():
    bodies = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R 5 0 R 7 0 R] /Count 3 >>']
    for n in range(3):
        bodies.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 620 800] /Resources << /Font << /F << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> /Contents {4 + n * 2} 0 R >>')
        stream = 'BT /F 11 Tf ' + ' '.join(f'1 0 0 1 {x} {740-i*24} Tm (Column {col} page {n+1} line {i}: synthetic research.) Tj' for col,x in [('left',35),('right',330)] for i in range(27)) + ' ET'
        bodies.append(f'<< /Length {len(stream)} >>\nstream\n{stream}\nendstream')
    out = b'%PDF-1.4\n'; offsets = []
    for i,b in enumerate(bodies,1):
        offsets.append(len(out)); out += f'{i} 0 obj\n{b}\nendobj\n'.encode()
    start = len(out)
    out += f'xref\n0 {len(bodies)+1}\n0000000000 65535 f \n'.encode()
    out += ''.join(f'{o:010d} 00000 n \n' for o in offsets).encode()
    return out + f'trailer\n<< /Size {len(bodies)+1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode()


@pytest.fixture
def unified(demo_cfg,tmp_path):
    path = demo_cfg.paper('demo').manuscript / 'build/main.pdf'
    path.parent.mkdir(exist_ok=True); path.write_bytes(two_columns())
    server,thread,url = serve(create_app(demo_cfg,'demo',tmp_path/'state',plugin_table=tbl()))
    try:
        yield url+'?paper=demo'
    finally:
        server.should_exit=True; thread.join(timeout=10)


def test_single_scroll_dense_last_page(unified,browser, tmp_path):
    ctx,page,errors = open_demo(browser,unified)
    try:
        api = unified.split('?')[0]+'api/papers/demo/pdf/en/annotations?doc=main'
        data = page.request.get(api).json()
        for i in range(9):
            r=page.request.post(api,headers={'X-Paper-Review':'1','Origin':unified.split('?')[0].rstrip('/')},data={
                'action':'create','fingerprint':data['fingerprint'],'kind':'note',
                'original':'Column left page 3 line 20: synthetic research.',
                'page':3,'rects':[{'page':3,'x':.06,'y':.69,'w':.4,'h':.02}],
                'text':f'Opinion {i}: '+('Detailed synthetic review. '*18)})
            assert r.ok, r.text()
        open_reader(page)
        page.wait_for_selector('.pe-card:nth-child(9)')
        page.wait_for_timeout(300)
        assert page.locator('.pe-rail').evaluate("e=>getComputedStyle(e).overflowY") == 'visible'
        assert page.locator('.pe-card .note-body > blockquote').count() == 9
        assert not page.locator('.pe-hint').count()
        assert page.locator('.pe-tools').evaluate("e=>!!e.closest('.win-tools')")
        page.locator('.pdf-page').fill('3'); page.locator('.pdf-page').press('Enter')
        page.wait_for_timeout(250)
        page.select_option('.pdf-zoom select','1.25')
        page.wait_for_timeout(300)
        card=page.locator('.pe-card').first.bounding_box()
        viewport=page.locator('.pdf-scroll').bounding_box()
        assert card['x'] >= viewport['x'] and card['x']+card['width'] <= viewport['x']+viewport['width']
        page.screenshot(path=str(tmp_path / 'marglot-pdf-unified-columns.png'))
        # 轮动页面和卡片位移相同；旁注没有第二个独立滚动容器。
        delta=page.evaluate('''() => {const s=document.querySelector('.pdf-scroll'),p=s.querySelector('.page'),c=s.querySelector('.pe-card'); const a=p.getBoundingClientRect().top,b=c.getBoundingClientRect().top;s.scrollTop+=100;return [a-p.getBoundingClientRect().top,b-c.getBoundingClientRect().top]}''')
        assert abs(delta[0]-delta[1])<1 and delta[0]>0
        page.locator('.pdf-scroll').evaluate('e=>e.scrollTop=e.scrollHeight')
        last=page.locator('.pe-card').last
        assert last.bounding_box()['y']+last.bounding_box()['height'] <= page.locator('.pdf-scroll').bounding_box()['y']+page.locator('.pdf-scroll').bounding_box()['height']+1
        page.screenshot(path=str(tmp_path / 'marglot-pdf-unified-last-page.png'))
        assert 'Column left page 3 line 20' in last.locator('.note-body blockquote').inner_text()
        page.set_viewport_size({'width':560,'height':900})
        page.wait_for_timeout(200)
        page.locator('.pe-toggle').click()
        page.wait_for_selector('.pe-narrow .pe-rail:not([hidden])')
        assert page.locator('.pdfViewer').is_hidden()
        page.wait_for_timeout(150)
        page.screenshot(path=str(tmp_path / 'marglot-pdf-unified-narrow.png'))
        assert not errors, errors
    finally:
        ctx.close()
