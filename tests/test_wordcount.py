"""正文词数 / 字数与字符数统计纯函数（static/wordcount.js）：中文、英文、中英混排、公式与界面排除、空文档（用 node 执行）。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "static" / "wordcount.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")


def run(expr: str):
    code = f"const W = require({json.dumps(str(JS))});\nconsole.log(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True).stdout)


def test_chinese_text():
    assert run("W.countText('卡尔曼滤波与控制。')") == {"words": 8, "chars": 9, "hasCjk": True}
    assert run("W.countText('  你好，\\n  世界！  ')") == {"words": 4, "chars": 7, "hasCjk": True}


def test_english_text():
    assert run("W.countText('Hello, world!')") == {"words": 2, "chars": 13, "hasCjk": False}
    assert run("W.countText(\"model-driven Kalman's filter 3.14\")") == {"words": 4, "chars": 33, "hasCjk": False}
    assert run("W.countText('estimation–control duality')") == {"words": 3, "chars": 26, "hasCjk": False}


def test_mixed_zh_en():
    # example(1) + 提出了一个(5) + Kalman(1) + filter(1) + 框架(2) = 10
    assert run("W.countText('example 提出了一个 Kalman filter 框架。')") == {"words": 10, "chars": 31, "hasCjk": True}
    # 第(1) 3(2) 节(3) 比(4) 较(5) 了(6) L2(7) 与(8) MSE(9) 误(10) 差(11) = 11
    assert run("W.countText('第 3 节比较了 L2 与 MSE 误差')") == {"words": 11, "chars": 20, "hasCjk": True}


def test_empty_and_punctuation():
    assert run("W.countText('')") == {"words": 0, "chars": 0, "hasCjk": False}
    assert run("W.countText('   \\n\\t  ')") == {"words": 0, "chars": 0, "hasCjk": False}
    assert run("W.countText('，。！？()[]')") == {"words": 0, "chars": 8, "hasCjk": False}
    zero = {"words": 0, "chars": 0}
    assert run("W.countRows([], 'dual')") == {
        "view": "dual", "langs": ["zh", "en"], "by": {"zh": zero, "en": zero}, "zh": zero, "en": zero,
    }
    assert run("W.countRows([], 'en')") == {"view": "en", "langs": ["en"], "by": {"en": zero}, "zh": None, "en": zero}


def test_formula_and_ui_exclusion():
    # 行内公式、含 > 的 data-tex、KaTeX 嵌套渲染与块级公式均被排除，且不把两侧词粘连
    html = (
        '<p><span class="parstart">K</span><span class="parstart-rest">alman</span> '
        'filter satisfies <span class="math" data-tex="x > 0">'
        '<span class="katex"><span class="katex-mathml"><math>x&gt;0</math></span>'
        '<span class="katex-html"><span class="base">x > 0</span></span></span></span> '
        'and converges.</p>'
        '<div class="math display" data-tex="\\sum_{i=1}^n a_i = 1">'
        '<span class="katex"><span>sum a_i = 1</span></span></div>'
        '<div class="notes"><p>这是一条批注</p><button>回复</button></div>'
        '<div class="row-head"><a class="pid">intro-01</a><span class="badges">已修改</span><button>标为已读</button></div>'
    )
    assert run(f"W.extractText({json.dumps(html)})") == "Kalman filter satisfies and converges."
    assert run(f"W.countText(W.extractText({json.dumps(html)}))") == {"words": 5, "chars": 38, "hasCjk": False}


def test_count_rows_views_captions_and_deleted():
    rows = [
        {"type": "heading", "cells": {"zh": {"html": "引言"}, "en": {"html": "Introduction"}}},
        {
            "type": "block",
            "kind": "para",
            "cells": {"zh": {"html": '<p>中文正文含 <span class="math" data-tex="a+b">a+b</span> 公式。</p>'}, "en": {"html": '<p>English body with <span class="math" data-tex="a+b">a+b</span> math.</p>'}},
        },
        {
            "type": "block",
            "kind": "figure",
            "cells": {"zh": {"html": '<figure><div class="caption"><span class="cap-label">图 1</span> 系统框架</div></figure>'}, "en": {"html": '<figure><div class="caption"><span class="cap-label">Fig. 1</span> System overview</div></figure>'}},
        },
        {
            "type": "block",
            "kind": "para",
            "deleted": True,
            "cells": {"zh": {"html": "<p>已删除的旧文字</p>"}, "en": {"html": "<p>Deleted old text</p>"}},
        },
        {
            "type": "block",
            "kind": "para",
            "cells": {"zh": None, "en": {"html": "<p>English only.</p>"}},
        },
    ]
    zh = run(f"W.countRows({json.dumps(rows)}, 'zh')")
    en = run(f"W.countRows({json.dumps(rows)}, 'en')")
    dual = run(f"W.countRows({json.dumps(rows)}, 'dual')")
    # zh: 引言(2) + 中文正文含公式(7) + 图 1 系统框架(6) = 15
    assert zh["zh"]["words"] == 15 and zh["en"] is None
    # en: Introduction(1) + English body with math(4) + Fig. 1 System overview(4) + English only(2) = 11
    assert en["en"]["words"] == 11 and en["zh"] is None
    assert dual["zh"] == zh["zh"] and dual["en"] == en["en"]


def test_formatting_and_selection():
    assert run("W.fmtCompact(420)") == "420"
    assert run("W.fmtCompact(1000)") == "1k"
    assert run("W.fmtCompact(1240)") == "1.2k"
    assert run("W.fmtCompact(12500)") == "12.5k"
    doc_en = run("W.formatDoc({view:'en', zh:null, en:{words:1240, chars:7890}})")
    assert doc_en["full"] == "1,240 词 / 7,890 字符"
    assert doc_en["short"] == "1.2k 词"
    doc_zh = run("W.formatDoc({view:'zh', zh:{words:2350, chars:2800}, en:null})")
    assert doc_zh["full"] == "2,350 字 / 2,800 字符"
    assert doc_zh["short"] == "2.4k 字"
    doc_dual = run("W.formatDoc({view:'dual', zh:{words:2350, chars:2800}, en:{words:1240, chars:7890}})")
    assert doc_dual["full"] == "中 2,350 字 / 2,800 字符 · 英 1,240 词 / 7,890 字符"
    assert doc_dual["mid"] == "中 2.4k 字 · 英 1.2k 词"
    assert doc_dual["short"] == "2.4k 字"
    assert run("W.formatSel({words:120, chars:680, lang:'en', hasCjk:false})") == {
        "full": "选中 120 词 / 680 字符",
        "short": "选中 120 词",
    }
    assert run("W.formatSel({words:52, chars:60, lang:'zh', hasCjk:true})") == {
        "full": "选中 52 字 / 60 字符",
        "short": "选中 52 字",
    }
    assert run("W.formatSel({words:0, chars:0, lang:'en', hasCjk:false})") is None
