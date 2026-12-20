"""内置只读搜索适配；新插件直接add_search_source，无须修改此清单。"""
from __future__ import annotations

import json
from html.parser import HTMLParser

from ... import activity, notes, tasks
from ...objects import reference


class PlainText(HTMLParser):
    """从宿主已渲染的段落提取文字，不执行HTML或读取稿件外部资源。"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_html(value):
    parser = PlainText()
    parser.feed(value)
    return " ".join(parser.parts)


def strings(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(strings(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(strings(v) for v in value)
    return ""


def needs(*plugins):
    def decorate(fn):
        fn.plugins = plugins
        return fn
    return decorate


@needs('source-latex')
def manuscripts(registry, pid):
    paper = registry.paper(pid)
    if getattr(paper, 'is_briefs', False):
        return
    for doc in paper.docs()[0]:
        built = registry.state(pid, doc.id).get().doc
        for row in built['rows']:
            if row.get('deleted'):
                continue
            for lang, cell in (row.get('cells') or {}).items():
                cell = cell or {}
                text = cell.get('text') or plain_html(cell.get('html', ''))
                if text:
                    yield dict(key=[doc.id, row['id'], lang], type='manuscript', title=f'{doc.name} · {row["id"]} · {lang}',
                               text=text, ref=reference('paper', dict(paper=paper.id, doc=doc.id), dict(para=row['id'])))
        for lang, entries in built.get('bib', {}).items():
            for key, entry in entries.items():
                # Cited metadata remains searchable without a downloaded PDF.
                yield dict(key=[doc.id, 'bib', lang, key], type='reference',
                           title=entry.get('title') or key, text=strings([key, entry]),
                           ref=reference('doc', dict(paper=paper.id, doc=doc.id)))


def annotations(registry, pid):
    data = notes.index(registry, pid)
    if data['unavailable']:
        raise ValueError('部分批注来源暂时不可读')
    for row in data['items']:
        if row.get('ref'):
            yield dict(key=[row['source'], row['id'], row['target']], type='annotation',
                       title=row['text'][:80], text=strings([row['text'], row['history'], row['location']]),
                       status='closed' if row['closed'] else row.get('status', 'open'), ref=row['ref'])


def briefs(registry, pid):
    # Briefs are scoped to their own workspace, not silently copied into every paper's search.
    if not getattr(registry.paper(pid), 'is_briefs', False):
        return
    for brief in registry.briefs.list():
        yield dict(key=brief['id'], type='brief', title=brief['title'], text=strings(brief),
                   status=brief.get('state', ''), ref=reference('brief', dict(brief=brief['id'])))


def task_history(registry, pid):
    for row in tasks.listing(registry, pid)['tasks']:
        yield dict(key=row['id'], type='task', title=row['title'],
                   text=strings([row['title'], row['text'], row['history'], row['artifacts']]),
                   status=row['status'], assignee=row['assignee'], ref=row['ref'])
    for row in activity.snapshot(registry, pid).get('events', []):
        if row.get('ref'):
            yield dict(key=['event', row['id']], type='history', title=row['title'], text=strings(row), ref=row['ref'])


@needs('video-review')
def subtitles(registry, pid):
    paper = registry.paper(pid)
    name = paper.settings.get('search_subtitles')
    if not name:
        return
    if not isinstance(name, str):
        raise ValueError('search_subtitles必须为论文内登记的JSON清单')
    path = (paper.dir / name).resolve()
    if not path.is_relative_to(paper.dir.resolve()) or path.suffix != '.json':
        raise ValueError('字幕清单超出论文目录')
    for number, row in enumerate(json.loads(path.read_text())):
        yield dict(key=number, type='subtitle', title='字幕', text=row['text'],
                   ref=reference('video', dict(paper=paper.id), dict(t=str(row.get('start', 0))), row['version']))


def manuscript_stamp(registry, pid):
    paper = registry.paper(pid)
    if getattr(paper, 'is_briefs', False):
        return []
    return [registry.state(paper.id, doc.id).content_signature() for doc in paper.docs()[0]]


manuscripts.stamp = manuscript_stamp
BUILTIN_SOURCES = dict(manuscripts=manuscripts, annotations=annotations,
                       briefs=briefs, tasks=task_history, subtitles=subtitles)
