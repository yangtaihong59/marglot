"""按语言的标题序列（/document 的 toc_langs 字段）：每种语言各自一份节级标题表，再在两侧之间配对。

文档的行按编号把两种语言对齐；中英两侧的标题挂在不同编号上、或章节结构不一致时，同一个标题会落在两行。
这里不按行，而是按各语言自己的源码顺序列出标题，再只在可靠时配对：

1. 两侧标题带同一个交叉引用标签（且层级相同）；
2. 否则两侧标题所在段落的编号相同（独立编号的标题用自身编号，其余用其后第一个编号块，且层级相同）；
3. 两样都配不上就不配。

每条标题覆盖的行 = 该语言源码顺序里，从它到下一个同级或更高级标题之前的所有条目（含下级小节），
以行的 key 列表（``order``）加区间 ``[start, end)`` 表示；行的位置可能被行变换调整，key 不变。
顶级标题（该语言里最高的一级）另给 ``struct``：两侧下级标题不一致时列出差异，供界面低调提示。
"""

from __future__ import annotations

from .model import SECTION_LEVELS, Item

RANK = {level: i for i, level in enumerate(SECTION_LEVELS)}


def heading_pids(items: list[Item]) -> list[str | None]:
    """每个条目所在段落的编号：块与独立编号的标题用自身编号，其余标题用其后第一个编号块（没有时为 None）。"""
    out: list[str | None] = [None] * len(items)
    following: str | None = None
    for index in range(len(items) - 1, -1, -1):
        item = items[index]
        if item.id and not item.id.startswith("~"):
            following = item.id
        out[index] = item.id if item.id else following
    return out


def language_entries(items: list[Item], keys: list[str]) -> tuple[list[dict], list[str]]:
    """一种语言的节级标题表与行顺序（行 key 列表）。"""
    order = list(keys)
    pids = heading_pids(items)
    entries = []
    for pos, item in enumerate(items):
        if item.type != "heading" or item.level not in SECTION_LEVELS:
            continue
        entries.append({"key": keys[pos], "level": item.level, "starred": item.starred, "number": item.number,
                        "title": item.title or item.text, "label": item.label, "pid": pids[pos],
                        "start": pos, "end": len(order), "pair": None, "pair_by": None})
    for i, entry in enumerate(entries):
        for later in entries[i + 1:]:
            if RANK[later["level"]] <= RANK[entry["level"]]:
                entry["end"] = later["start"]
                break
    return entries, order


def pair_entries(zh: list[dict], en: list[dict]) -> None:
    """先按相同标签、再按相同段落编号配对（层级须相同，层级加该键在本侧唯一）；配不上的保持 None。"""
    def unique(entries: list[dict], field: str) -> dict:
        seen: dict = {}
        for i, e in enumerate(entries):
            if e[field]:
                value = (e["level"], e[field])
                seen[value] = None if value in seen else i
        return {k: v for k, v in seen.items() if v is not None}

    for field in ("label", "pid"):
        zh_by, en_by = unique(zh, field), unique(en, field)
        for value, i in zh_by.items():
            j = en_by.get(value)
            if j is None or zh[i]["pair"] is not None or en[j]["pair"] is not None:
                continue
            zh[i]["pair"], en[j]["pair"] = j, i
            zh[i]["pair_by"] = en[j]["pair_by"] = field


def children(entries: list[dict], i: int) -> list[int]:
    rank = RANK[entries[i]["level"]]
    out = []
    for j in range(i + 1, len(entries)):
        if RANK[entries[j]["level"]] <= rank:
            break
        out.append(j)
    return out


def label_of(entry: dict) -> str:
    return " ".join(x for x in (entry["number"], entry["title"]) if x)


def structure_diff(own: list[dict], other: list[dict]) -> None:
    """顶级标题的 struct：本侧没有对应节（unpaired），或两侧下级标题不一致（extra 本侧多出、missing 本侧缺少）。"""
    if not own or not other:
        return
    top = min(RANK[e["level"]] for e in own)
    for i, entry in enumerate(own):
        if RANK[entry["level"]] != top:
            continue
        mine = children(own, i)
        if entry["pair"] is None:
            entry["struct"] = {"unpaired": True, "extra": [], "missing": []}
            continue
        theirs = children(other, entry["pair"])
        theirs_set, mine_set = set(theirs), set(mine)
        extra = [label_of(own[j]) for j in mine if own[j]["pair"] not in theirs_set]
        missing = [label_of(other[j]) for j in theirs if other[j]["pair"] not in mine_set]
        if extra or missing:
            entry["struct"] = {"unpaired": False, "extra": extra, "missing": missing}


def language_outlines(items: dict[str, list[Item]], keys: dict[str, list[str]],
                      ghosts: list[tuple[str, dict[str, str | None]]]) -> dict:
    """items/keys：各语言的条目与行 key；ghosts：基准中有、当前已删除的行 [(行 key, {语言: 其前一个仍存在的行 key})]，
    插进该语言行顺序里对应位置之后（覆盖它的标题照常计入）。"""
    out: dict[str, dict] = {}
    for lang in items:
        entries, order = language_entries(items[lang], keys[lang])
        out[lang] = {"entries": entries, "order": order}
    names = [lang for lang in out if out[lang]["entries"]]
    if len(names) >= 2:  # 以第一种语言为主干，其余各自与它配对（两种语言时与旧行为一致）
        head = out[names[0]]
        for other in names[1:]:
            pair_entries(head["entries"], out[other]["entries"])
            structure_diff(head["entries"], out[other]["entries"])
            structure_diff(out[other]["entries"], head["entries"])
    for lang, data in out.items():
        inserted: dict[str | None, list[str]] = {}
        for key, after in ghosts:
            inserted.setdefault(after.get(lang), []).append(key)
        if not inserted:
            continue
        shift = [0] * (len(data["order"]) + 1)  # shift[p]：原位置 p 之前插入的行数
        order = list(inserted.get(None, []))
        count = len(order)
        for pos, key in enumerate(data["order"]):
            shift[pos] = count
            order.append(key)
            extra = inserted.get(key, [])
            order.extend(extra)
            count += len(extra)
        shift[len(data["order"])] = count
        for entry in data["entries"]:
            entry["start"] += shift[entry["start"]]
            # 区间末端：紧接在本节最后一行之后插入的已删行属于本节。
            entry["end"] += shift[entry["end"]] if entry["end"] < len(data["order"]) else count
        data["order"] = order
    return out
