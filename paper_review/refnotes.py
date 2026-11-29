"""共享文献笔记：paper-session/evidence/refnotes/<bib 键>.md（不入库）。

一篇被引文献只读一次：读的代理把文献信息、各页关键摘录（原文、页码、节号）与中文翻译写进笔记，其他批次代理
核实同一文献的主张时先读笔记，缺页时再补摘录。笔记只是工作材料，不是证据：写进主张的 excerpt 仍要逐字来自 PDF，
由 ``evidence check`` 机械核对。

笔记头部是简单的 ``key: value`` 头信息（schema、bib、status、reader、updated）：
- status = empty（只有模板）/ reading（有代理在读，reader 是谁）/ done（通读完，关键页已摘录）；
- 写操作都在 ``refnotes/.lock`` 的文件锁内、整体原子替换，多个代理同时追加不会互相覆盖。
"""

from __future__ import annotations

import contextlib
import fcntl
import re
from pathlib import Path

from .evidence import EvidenceError, atomic_write, now

SCHEMA = "paper_review.refnote.v1"
STATES = ("empty", "reading", "done")
KEY = re.compile(r"^[A-Za-z0-9_:.+-]+$")


class RefNotes:
    def __init__(self, media: Path):
        self.root = media / "refnotes"

    def path(self, key: str) -> Path:
        if not KEY.match(key or ""):
            raise EvidenceError(f"bib 键不合法：{key}")
        return self.root / f"{key}.md"

    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / ".lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    # -- 头信息 ----------------------------------------------------------------
    @staticmethod
    def split(text: str) -> tuple[dict[str, str], str]:
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m:
            return {}, text
        head = {}
        for line in m[1].splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                head[k.strip()] = v.split("#", 1)[0].strip()
        return head, text[m.end():]

    @staticmethod
    def join(head: dict[str, str], body: str) -> str:
        order = ["schema", "bib", "status", "reader", "updated"]
        keys = order + [k for k in head if k not in order]
        lines = [f"{k}: {head.get(k, '')}".rstrip() for k in keys]
        return "---\n" + "\n".join(lines) + "\n---\n" + body

    def read(self, key: str) -> tuple[dict[str, str], str] | None:
        path = self.path(key)
        if not path.is_file():
            return None
        return self.split(path.read_text(encoding="utf-8"))

    # -- 模板 ------------------------------------------------------------------
    @staticmethod
    def template(key: str, source: dict | None, claims: list[str]) -> str:
        s = source or {}
        ids = " / ".join(x for x in (f"DOI {s['doi']}" if s.get("doi") else "",
                                      f"arXiv {s['arxiv']}" if s.get("arxiv") else "") if x) or "（无）"
        head = {"schema": SCHEMA, "bib": key, "status": "empty", "reader": "", "updated": now()}
        body = f"""# {s.get('title') or key}

- 作者：{', '.join(s.get('authors') or []) or '（待补）'}
- 年份 / 出处：{s.get('year', '')} · {s.get('venue', '')}
- 标识：{ids}
- 本地 PDF：{s.get('pdf') or '（没有本地 PDF，见 missing-pdfs-for-user.md）'}
- 被引主张：{', '.join(claims) or '（无）'}

## 文献要点（中文，3–5 句：问题、方法、关键假设、主要结论）

（待补）

## 关键摘录

<!-- 每条一个小节，标题写“p.<PDF 页码> §<节号或标题> <定位>”。原文逐字复制自 pdftotext 输出（evidence check 会逐字比对），
     页码用 PDF 文件的页序（pdftotext -f/-l 的页码），不是期刊印刷页码。示例：

### p.3 §II-B 式 (7) 下一段
> The scale matrix is estimated by ...

译文：尺度矩阵由……估计。
-->

## 读者记录
"""
        return RefNotes.join(head, body)

    def init(self, key: str, source: dict | None, claims: list[str]) -> bool:
        """不存在才建；返回是否新建。"""
        with self.locked():
            path = self.path(key)
            if path.is_file():
                return False
            atomic_write(path, self.template(key, source, claims))
            return True

    # -- 状态与追加 --------------------------------------------------------------
    def set_state(self, key: str, state: str, by: str, force: bool = False) -> dict[str, str]:
        if state not in STATES:
            raise EvidenceError(f"status 只能是 {' / '.join(STATES)}")
        with self.locked():
            got = self.read(key)
            if got is None:
                raise EvidenceError(f"没有笔记 {key}，先 --op init")
            head, body = got
            if state == "reading" and head.get("status") == "reading" and head.get("reader") not in ("", by) \
                    and not force:
                raise EvidenceError(f"{key} 正由 {head['reader']} 在读（{head.get('updated')}）；等它写完再读笔记，"
                                    "确认对方已停止时可加 --force 接手")
            head.update(status=state, reader=by if state == "reading" else (by or head.get("reader", "")),
                        updated=now())
            body = body.rstrip("\n") + f"\n- {now()} {by or '?'}：{state}\n"
            atomic_write(self.path(key), self.join(head, body))
            return head

    def append(self, key: str, text: str, by: str) -> None:
        """把一段 Markdown（通常是若干“### p.N §x”摘录小节）插到“## 读者记录”之前。"""
        if not text.strip():
            raise EvidenceError("追加内容为空")
        with self.locked():
            got = self.read(key)
            if got is None:
                raise EvidenceError(f"没有笔记 {key}，先 --op init")
            head, body = got
            marker = "\n## 读者记录"
            block = "\n" + text.strip("\n") + "\n"
            body = body.replace(marker, block + marker, 1) if marker in body else body.rstrip("\n") + "\n" + block
            body = body.rstrip("\n") + f"\n- {now()} {by or '?'}：追加摘录\n"
            head["updated"] = now()
            atomic_write(self.path(key), self.join(head, body))

    def listing(self) -> list[dict[str, str]]:
        out = []
        for path in sorted(self.root.glob("*.md")) if self.root.is_dir() else []:
            head, body = self.split(path.read_text(encoding="utf-8"))
            body = re.sub(r"<!--.*?-->", "", body, flags=re.S)  # 模板里的示例不计
            out.append({"bib": head.get("bib", path.stem), "status": head.get("status", ""),
                        "reader": head.get("reader", ""), "updated": head.get("updated", ""),
                        "excerpts": str(len(re.findall(r"^### p\.", body, re.M)))})
        return out
