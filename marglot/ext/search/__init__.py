"""本地派生搜索服务，写入仅发生在显式重建或公开更新调用。"""
from __future__ import annotations

from ...plugins import CORE_EVENTS, Plugin
from ...search import SearchEngine, routes
from .sources import BUILTIN_SOURCES


def setup(ctx):
    for name, scan in BUILTIN_SOURCES.items():
        ctx.add_search_source(name, scan=scan)
    holder = {}

    def invalidate(pid=None):
        if 'engine' in holder:
            holder['engine'].invalidate(pid)

    ctx.provide('invalidate', invalidate)
    ctx.on('round.submitted', lambda *_a, **_k: invalidate())
    if 'activity.changed' in CORE_EVENTS:
        ctx.on('activity.changed', lambda pid, change: invalidate(pid))

    def register(app, services):
        engine = SearchEngine(services['registry'])
        holder['engine'] = engine
        routes(app, engine)
    ctx.add_routes(register)


SEARCH = Plugin(name='search', version='1', summary='本地中文与英文FTS搜索，可重建派生索引。',
                setup=setup, display_name='全局搜索', default=False, category='阅读与导航',
                capabilities=('write:<state>/search/（可重建索引）',))
