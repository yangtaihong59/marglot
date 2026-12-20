"""从提交轮次比较中文段落的句子改动。"""

from difflib import SequenceMatcher
from pathlib import Path

from ...providers import GitProvider
from ...tools import SubprocessError
from .skeleton import parse_doc
from .source import parse


def churn(doc, repo: Path, rounds: list[dict]) -> dict[str, int]:
    """与倒数第二个已提交轮次比较，返回当前正文中改动 ≥3 句的段。"""
    submitted = sorted((r for r in rounds if r["submitted_at"]), key=lambda r: r["round"])
    if len(submitted) < 2:
        return {}
    base = submitted[-2]
    commit = base.get("snapshot_sha") or base.get("commit_sha")
    if not commit:
        return {}
    try:
        provider = GitProvider(repo, commit, doc.root.relative_to(repo).as_posix())
        old = parse(Path(doc.main(doc.langs()[0])), [Path(".")], provider=provider)
    except (OSError, SubprocessError, UnicodeError):
        return {}

    before = {p.id: p.sentences() for sec in old for p in sec.paras}
    changed = {}
    for sec in parse_doc(doc):
        for p in sec.paras:
            ops = SequenceMatcher(None, before.get(p.id, []), p.sentences()).get_opcodes()
            n = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")
            if n >= 3:
                changed[p.id] = n
    return changed
