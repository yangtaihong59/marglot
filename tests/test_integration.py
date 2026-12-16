from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot.config import load
from marglot.server import create_app

ROOT = Path(__file__).resolve().parents[1]


DEFAULT_OPTIONAL = {'builds', 'skeleton', 'zh-en-sync', 'sync-badges', 'evidence', 'evidence-ui', 'round-events', 'block-edit', 'style-memory', 'search'}


def test_demo_config_and_review(tmp_path):
    from marglot.ext.zh_en_sync import BUNDLED_TOOL, tool_path

    cfg = load(ROOT / 'config.toml')
    paper = cfg.paper('example')
    assert set(cfg.extra['plugins']['enable']) == DEFAULT_OPTIONAL
    assert tool_path(paper, cfg.repo) == BUNDLED_TOOL and BUNDLED_TOOL.is_file()
    with TestClient(create_app(cfg, paper.id, tmp_path), base_url='http://127.0.0.1:8790') as client:
        assert client.get('/').status_code == 200
        assert client.get('/api/papers', headers={'Host': 'evil.example'}).status_code == 403
        doc = client.get('/api/papers/example/document').json()
        assert any(row.get('id') == 'intro-01' and row.get('zh') and row.get('en') for row in doc['rows'])
        assert client.post('/api/papers/example/annotations', json={'para_id': 'intro-01', 'text': 'test'}).status_code == 403
        response = client.post('/api/papers/example/annotations', json={'para_id': 'intro-01', 'text': 'test'}, headers={'X-Paper-Review': '1'})
        assert response.status_code == 200
        plugins = client.get('/api/plugins').json()
        names = {p['name'] for p in plugins['plugins']}
        assert len(names) == 30 and DEFAULT_OPTIONAL <= names
        assert 'word-count' in plugins['enabled']
        assert set(plugins['enabled']) == names - {'video-review','image-review'} and not plugins['errors']


def test_non_loopback_config_rejected(tmp_path):
    path = tmp_path / 'config.toml'
    path.write_text('[server]\nhost = "0.0.0.0"\n')
    with pytest.raises(ValueError):
        load(path)
