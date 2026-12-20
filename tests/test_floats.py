"""图表浮动体的逻辑位置（floats.relocate）：锚点、段号前缀、首次引用、整体移动与不可移动的情形。"""

from __future__ import annotations

from marglot.ext.floats import relocate as floats
from marglot.ext.latex.structure import Block, EnvEntry

FIG = "\\begin{figure}[!t]\\includegraphics{a.pdf}\\caption{A}\\label{fig:%s}\\end{figure}"


def block(pid: str, content: str, kind: str = "para", env=None, meta=None) -> tuple[dict, Block]:
    item = Block(pid, "s.tex", 1, content, content, env or [], meta or {})
    return {"type": "block", "key": "b:" + pid, "id": pid, "kind": kind, "part": "main", "cells": {"zh": {}, "en": {}}}, item


def heading(title: str) -> tuple[dict, None]:
    return {"type": "heading", "key": "h:section:" + title, "level": "section", "cells": {"zh": {"text": title, "number": ""}}}, None


def run(spec, prefix_rule=True):
    rows = [r for r, _ in spec]
    items = {r["key"]: it for r, it in spec}
    out, warnings = floats.relocate(rows, lambda row, lang: items.get(row["key"]), "zh", prefix_rule)
    return [r.get("id") or r["key"] for r in out], out, warnings


def test_first_ref_moves_float_after_referencing_paragraph():
    ids, out, _ = run([
        heading("引言"),
        block("intro-01", "开头"),
        block("intro-11", FIG % "concept", "figure"),
        block("intro-02", "见图~\\ref{fig:concept}"),
        block("intro-03", "其后"),
    ])
    assert ids == ["h:section:引言", "intro-01", "intro-02", "intro-11", "intro-03"]
    moved = next(r for r in out if r.get("relocated"))
    assert moved["relocated"]["rule"] == "first-ref" and moved["relocated"]["source_after"] == "intro-01"
    assert [r["source_order"] for r in out] == [0, 1, 3, 2, 4]


def test_float_already_after_first_ref_stays():
    ids, out, _ = run([block("a-01", "见图~\\ref{fig:x}"), block("a-02", "中间"), block("a-03", FIG % "x", "figure")])
    assert ids == ["a-01", "a-02", "a-03"] and not any(r.get("relocated") for r in out)


def test_prefix_rule_and_switch():
    spec = [
        heading("引言"),
        block("intro-02", "见图~\\ref{fig:arch}"),
        block("meth-03", FIG % "arch", "figure"),
        block("intro-10", "其后"),
        heading("方法"),
        block("meth-01", "方法开头"),
        block("meth-15", "框架见图~\\ref{fig:arch}"),
        block("meth-16", "其后"),
    ]
    ids, out, _ = run(spec)
    assert ids.index("meth-03") == ids.index("meth-15") + 1
    assert next(r for r in out if r.get("relocated"))["relocated"]["rule"] == "prefix"
    for row, _ in spec:
        row.pop("relocated", None)
    ids, out, _ = run(spec, prefix_rule=False)
    assert ids.index("meth-03") == ids.index("intro-02") + 1 and not any(r.get("relocated") for r in out)


def test_explicit_anchor_and_source_pin():
    ids, _, _ = run([block("a-01", FIG % "x", "figure", meta={"after": "a-03"}), block("a-02", "x"), block("a-03", "y"),
                     block("a-04", "见图~\\ref{fig:x}")])
    assert ids == ["a-02", "a-03", "a-01", "a-04"]
    ids, _, _ = run([block("a-01", FIG % "x", "figure", meta={"after": "source"}), block("a-02", "见图~\\ref{fig:x}")])
    assert ids == ["a-01", "a-02"]
    ids, _, warnings = run([block("a-01", FIG % "x", "figure", meta={"after": "nope"}), block("a-02", "\\ref{fig:x}")])
    assert ids == ["a-01", "a-02"] and warnings[0]["code"] == "float_anchor_unknown"


def test_multi_block_table_moves_as_unit():
    table = EnvEntry("table", "\\begin{table}[!t]")
    ids, _, _ = run([
        block("r-01", "设置\n\\begin{table}[!t]\\centering"),
        block("tab:x", "\\caption{X}\\label{tab:x}", "table", env=[EnvEntry("table", table.begin, 0, 0)]),
        block("tab:x-body", "\\begin{tabular}{c}1\\end{tabular}", "table", env=[EnvEntry("table", table.begin, 0, 1)]),
        block("tab:x-note", "注", "table", env=[EnvEntry("table", table.begin, 0, 2)]),
        block("r-02", "见表~\\ref{tab:x}"),
    ])
    assert ids == ["r-01", "r-02", "tab:x", "tab:x-body", "tab:x-note"]


def test_float_whose_image_lives_in_previous_paragraph_is_not_moved():
    env = [EnvEntry("figure*", "\\begin{figure*}[!t]", 0, 1)]
    ids, _, _ = run([
        block("m-11", "正文\n\\begin{figure*}[!t]\\centering\\includegraphics{t.pdf}"),
        block("fig:t", "\\caption{T}\\label{fig:t}", "figure", env=env),
        block("m-12", "见图~\\ref{fig:t}"),
    ])
    assert ids == ["m-11", "fig:t", "m-12"]


def test_paragraph_with_trailing_float_is_not_moved():
    ids, _, _ = run([block("e-01", "问题列表。\n" + FIG % "d", "figure"), block("e-02", "见图~\\ref{fig:d}")])
    assert ids == ["e-01", "e-02"]
