"""图表浮动体的逻辑位置：前端按段落逻辑排版，不跟随为 PDF 版面而放的源码位置。

LaTeX 与 PDF 不受影响：这里只调整页面数据中各行的顺序。规则（按优先级）：

1. 显式锚点：中文主稿编号行写 ``%%¶ meth-03 after=meth-15``（英文可省；两侧不一致以中文为准），
   放到该段之后；``after=source`` 固定在源码位置。lang_sync 解析并在 stamp 时保留编号行的
   ``key=value`` 元数据，且元数据不进指纹。
2. 段号前缀错位（可在 config.toml 用 ``float_prefix_rule = false`` 关闭）：编号形如 ``<前缀>-<数字>``，
   且与前后最近的普通段落的前缀都不同（如 meth-03 夹在 intro-02 与 intro-10 之间）→ 移到第一个同前缀、引用了它的段落之后。
3. 先于首次引用：浮动体在源码中位于第一个 ``\\ref`` 它的段落之前（为版面提到页首）→ 移到该段之后。
4. 其他情况保持源码位置。

跨多个编号块的浮动体（表题、表体、表注各一块）作为一个整体移动；只在同一 part（正文 / 补充）内移动；
已删除的幽灵段不参与。被移动的行带 ``relocated``，每行带 ``source_order``（前端可切回源码顺序）。
"""

from __future__ import annotations

import re

from ...langs import cells_of

FLOAT_ENVS = {"figure", "figure*", "table", "table*"}
FLOAT_KINDS = {"figure", "table", "float-part"}
REF = re.compile(r"\\(?:ref|cref|Cref|autoref|Autoref|vref|subref)\*?\s*\{([^{}]+)\}")
LABEL = re.compile(r"\\label\s*\{([^{}]+)\}")
BEGIN_FLOAT = re.compile(r"\s*\\begin\s*\{(?:figure|table)\*?\}")
BEGIN_FLOAT_ANY = re.compile(r"\\begin\s*\{(?:figure|table)\*?\}")
VISIBLE_FLOAT = re.compile(r"\\(?:includegraphics|caption|input|TD)\b|\\begin\s*\{tabular")
PREFIXED = re.compile(r"^([A-Za-z]+)-\d+[a-z]?$")
RULES = {"anchor": "按锚点", "prefix": "按段号", "first-ref": "按首次引用"}


def _prefix(pid: str | None) -> str | None:
    match = PREFIXED.match(pid or "")
    return match.group(1) if match else None


def _float_env(item) -> tuple | None:
    for entry in getattr(item, "env", None) or []:
        if entry.name in FLOAT_ENVS:
            return entry.name, entry.begin, entry.parts
    return None


def relocate(rows: list[dict], item_of, master_lang: str, prefix_rule: bool = True) -> tuple[list[dict], list[dict]]:
    """返回 (新顺序的行, 告警)。item_of(row, lang) 给出该行在某语言的源码条目（Block/Heading）或 None。"""
    for index, row in enumerate(rows):
        row["source_order"] = index
    warnings: list[dict] = []

    def item(row: dict):
        if row.get("deleted"):
            return None
        for lang in dict.fromkeys([master_lang, *cells_of(row)]):
            found = item_of(row, lang)
            if found:
                return found
        return None

    def master(row: dict):
        return None if row.get("deleted") else item_of(row, master_lang)

    def content(row: dict) -> str:
        it = item(row)
        return (getattr(it, "content", "") or "") if it is not None else ""

    # 1. 浮动体单元：起始行 + 同一浮动环境里的后续行。
    units: list[list[int]] = []
    in_unit: dict[int, int] = {}
    index = 0
    while index < len(rows):
        row = rows[index]
        if row["type"] != "block" or row.get("deleted") or row.get("kind") not in FLOAT_KINDS:
            index += 1
            continue
        members = [index]
        env = _float_env(item(row))
        j = index + 1
        while env is not None and j < len(rows):
            nxt = rows[j]
            nenv = _float_env(item(nxt)) if nxt["type"] == "block" else None
            if nenv is None or nenv[:2] != env[:2] or nenv[2] <= env[2]:
                break
            members.append(j)
            env = nenv
            j += 1
        for k in members:
            in_unit[k] = len(units)
        units.append(members)
        index = members[-1] + 1

    def movable(members: list[int]) -> bool:
        """浮动体必须完整落在单元内才能移动：单元首块以 \\begin{figure|table} 开头；或环境起点在前一块，
        但前一块里属于浮动体的部分没有可见内容（只有 \\centering 等设置）。"""
        head = rows[members[0]]
        it = item(head)
        if _float_env(it) is None:
            return bool(BEGIN_FLOAT.match(content(head)))
        if members[0] == 0:
            return False
        prev = item(rows[members[0] - 1])
        text = (getattr(prev, "content", "") or "") if prev is not None else ""
        starts = list(BEGIN_FLOAT_ANY.finditer(text))
        if not starts:
            return False
        return not VISIBLE_FLOAT.search(text[starts[-1].end():])

    # 2. 每行引用的标签。
    refs: list[set[str]] = []
    for i, row in enumerate(rows):
        it = master(row)
        text = (getattr(it, "content", "") or "") if it is not None and row["type"] == "block" else ""
        refs.append({key.strip() for group in REF.findall(text) for key in group.split(",")})
    def neighbor_prefixes(members: list[int]) -> set[str]:
        """浮动体前后最近的普通段落（同一 part、存在于主语言）的段号前缀。"""
        part = rows[members[0]].get("part", "main")
        found: set[str] = set()
        for rng in (range(members[0] - 1, -1, -1), range(members[-1] + 1, len(rows))):
            for i in rng:
                row = rows[i]
                if row["type"] != "block" or i in in_unit or row.get("deleted") or master(row) is None:
                    continue
                if row.get("part", "main") != part:
                    break
                p = _prefix(row.get("id"))
                if p:
                    found.add(p)
                break
        return found

    id_index = {row.get("id"): i for i, row in enumerate(rows)
                if row["type"] == "block" and not row.get("deleted") and i not in in_unit}

    def anchor_meta(row: dict) -> str | None:
        values = {}
        for lang in cells_of(row):
            it = None if row.get("deleted") else item_of(row, lang)
            value = (getattr(it, "metadata", None) or {}).get("after") if it is not None else None
            if value:
                values[lang] = value
        if not values:
            return None
        chosen = values.get(master_lang) or next(iter(values.values()))
        if len(set(values.values())) > 1:
            warnings.append({"code": "float_anchor_mismatch", "id": row.get("id"), "values": values, "used": chosen})
        return chosen

    # 3. 决定每个单元的目标段。
    moves: dict[int, list[tuple[int, int, str]]] = {}  # 目标行 → [(单元序号, 单元起点, 规则)]
    moved_units: set[int] = set()
    for u, members in enumerate(units):
        head = rows[members[0]]
        part = head.get("part", "main")
        labels: set[str] = set()
        for k in members:
            labels.update(LABEL.findall(content(rows[k])))
        labels = {label for label in labels if label}
        target: int | None = None
        rule = ""
        explicit = None
        for k in members:
            explicit = explicit or anchor_meta(rows[k])
        if not movable(members):
            if explicit and explicit != "source":
                warnings.append({"code": "float_not_movable", "id": head.get("id"), "after": explicit})
            continue
        if explicit:
            if explicit == "source":
                continue
            target = id_index.get(explicit)
            if target is None or rows[target].get("part", "main") != part:
                warnings.append({"code": "float_anchor_unknown", "id": head.get("id"), "after": explicit})
                continue
            rule = "anchor"
        if target is None and prefix_rule and labels:
            p = _prefix(head.get("id"))
            around = neighbor_prefixes(members)
            if p and around and p not in around:
                for i, row in enumerate(rows):
                    if (i not in in_unit and row["type"] == "block" and refs[i] & labels
                            and _prefix(row.get("id")) == p and row.get("part", "main") == part):
                        target, rule = i, "prefix"
                        break
        if target is None and labels:
            first = next((i for i, row in enumerate(rows)
                          if i not in in_unit and refs[i] & labels and row.get("part", "main") == part), None)
            if first is not None and first > members[-1]:
                target, rule = first, "first-ref"
        if target is None:
            continue
        # 目标段处在多块列表/表格中间时，放到这一组结束之后。
        target = _group_end(rows, target, item)
        moves.setdefault(target, []).append((u, members[0], rule))
        moved_units.add(u)

    if not moved_units:
        return rows, warnings

    # 4. 重排：先去掉被移动的单元，再插到目标段（及其后紧跟的幽灵段）之后。
    def previous_kept(start: int) -> str | None:
        for i in range(start - 1, -1, -1):
            if not (i in in_unit and in_unit[i] in moved_units):
                return _row_label(rows[i])
        return None

    out: list[dict] = []
    for i, row in enumerate(rows):
        if i in in_unit and in_unit[i] in moved_units:
            continue
        out.append(row)
        pending = moves.get(i)
        if not pending:
            continue
        # 目标段后紧跟的幽灵段（已删除）留在目标段旁边。
        j = i + 1
        while j < len(rows) and rows[j].get("deleted"):
            out.append(rows[j])
            j += 1
        for u, start, rule in sorted(pending, key=lambda x: x[1]):
            for n, k in enumerate(units[u]):
                moved = rows[k]
                if n == 0:
                    moved["relocated"] = {"rule": rule, "rule_name": RULES[rule], "after": _row_label(rows[i]),
                                          "source_after": previous_kept(start)}
                out.append(moved)
        moves.pop(i)
    # 上面在目标段后已提前放入的幽灵段会在原位置再出现一次：去重，保留第一次。
    seen: set[int] = set()
    result = []
    for row in out:
        if id(row) in seen:
            continue
        seen.add(id(row))
        result.append(row)
    return result, warnings


def _row_label(row: dict) -> str | None:
    if row["type"] == "heading":
        info = next((c for c in cells_of(row).values() if c), {})
        text = " ".join(x for x in (info.get("number", ""), info.get("text", "")) if x)
        return f"标题“{text[:24]}”" if text else row.get("key")
    return row.get("id") or row.get("key")


def _group_end(rows: list[dict], target: int, item) -> int:
    it = item(rows[target])
    env = [e for e in (getattr(it, "env", None) or []) if e.name not in FLOAT_ENVS]
    if not env:
        return target
    outer = (env[0].name, env[0].begin)
    j = target
    while j + 1 < len(rows) and rows[j + 1]["type"] == "block":
        nxt = item(rows[j + 1])
        nenv = [e for e in (getattr(nxt, "env", None) or []) if e.name not in FLOAT_ENVS]
        if not nenv or (nenv[0].name, nenv[0].begin) != outer:
            break
        j += 1
    return j


def recompute_sections(rows: list[dict]) -> None:
    section_index = -1
    for index, row in enumerate(rows):
        if row["type"] == "heading" and row.get("level") in ("part", "chapter", "section", "subsection", "subsubsection"):
            section_index = index
        elif row["type"] == "block":
            row["section"] = section_index
