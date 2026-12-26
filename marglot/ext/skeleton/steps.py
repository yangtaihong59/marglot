# SPDX-License-Identifier: MPL-2.0

"""逐段盲读只看正文和读者自己的记录。交卷后才能取下一段。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from hashlib import sha256

from . import blind


def _key(doc, lang, section, session):
    if not session or not session.strip():
        raise ValueError("逐段盲读需要非空的 --session 名称")
    return json.dumps([doc, lang, section or "", session.strip()], ensure_ascii=False)


def _answer(value, pid, token, pending):
    if not isinstance(value, dict) or value.get("id") != pid or value.get("token") != token:
        raise ValueError("段号或版本不符。请重新读取本次盲读的当前段")
    for key in ("learns", "next", "why"):
        if not isinstance(value.get(key, ""), str):
            raise ValueError(f"{key} 应为文字")
    if not value.get("learns", "").strip():
        raise ValueError("请用自己的话写下读懂了什么，没读懂也可以直说")
    resolved = value.get("resolved", [])
    if not isinstance(resolved, list) or any(not isinstance(k, str) or k not in pending for k in resolved):
        raise ValueError("resolved 应为段号列表，只选本段解答的未解问题")
    return dict(id=pid, learns=value["learns"].strip(), next=value.get("next", "").strip(),
                why=value.get("why", "").strip(), resolved=list(dict.fromkeys(resolved)))


def read(state, doc, lang, section, session, sections, response=None, *, report=False):
    key = _key(doc, lang, section, session)
    paras = [(s, p, sentences) for _, s in blind._select(sections, section) for p in s.paras
             if (sentences := blind._sentences(p))]
    if not paras:
        raise ValueError("这个范围没有可读的正文段")
    if len(set(p.id for _, p, _ in paras)) != len(paras):
        raise ValueError("段号重复，请先核对正文段号")
    source = [(s.ref, s.title, p.id, p.sha, sentences) for s, p, sentences in paras]
    version = sha256(json.dumps([key, source], ensure_ascii=False).encode()).hexdigest()
    path = state / "skeleton" / "steps.sqlite"
    writing = response is not None
    if writing:
        path.parent.mkdir(parents=True, exist_ok=True)
    # 首次预览不建库。写入时在同一事务内重新核对位置，两个窗口不能重复推进。
    with closing(sqlite3.connect(path if writing or path.exists() else ":memory:")) as conn, conn:
        if writing:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, version TEXT, answers TEXT)")
        saved = conn.execute("SELECT version, answers FROM sessions WHERE key=?", (key,)).fetchone()
        if saved and saved[0] != version:
            raise ValueError("这次盲读的正文或顺序已变。请换一个会话名重读，旧记录保留")
        answers = json.loads(saved[1]) if saved else []
        pending = {}

        def remember(a):
            for pid in a["resolved"]:
                pending.pop(pid)
            if a["next"]:
                pending[a["id"]] = a["next"]

        for answer in answers:
            remember(answer)
        if writing:
            if len(answers) == len(paras):
                raise ValueError("本次盲读已结束")
            now = len(answers)
            answer = _answer(response, paras[now][1].id, f"{version[:16]}-{now}", pending)
            answers.append(answer)
            remember(answer)
            conn.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)",
                         (key, version, json.dumps(answers, ensure_ascii=False)))
    n = len(answers)
    done = n == len(paras)
    if report:
        if not done:
            raise ValueError(f"这次盲读尚未完成（{n}/{len(paras)}），请先用 blind-step 读完所选范围")
        return answers
    result = dict(done=done, count=n, total=len(paras), pending=pending)
    if not done:
        sec, p, sentences = paras[n]
        result.update(id=p.id, token=f"{version[:16]}-{n}", title=blind._title(sec), sentences=sentences)
    return result
