"""语言视图状态的纯函数（static/viewstate.js）：旧值 zh/both/en 的一次性转换、任意语言代码、并排的 a|b 写法（用 node 执行）。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "static" / "viewstate.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")


def run(expr: str):
    code = f"const V=require({json.dumps(str(JS))});console.log(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True).stdout)


def test_legacy_values_convert():
    assert run("V.normalize('zh',['zh','en'])") == {"mode": "single", "langs": ["zh"]}
    assert run("V.normalize('en',['zh','en'])") == {"mode": "single", "langs": ["en"]}
    assert run("V.normalize('dual',['zh','en'])") == {"mode": "pair", "langs": ["zh", "en"]}
    assert run("V.normalize('both',['zh','en'])") == {"mode": "pair", "langs": ["zh", "en"]}


def test_any_code_and_pair_syntax():
    assert run("V.normalize('es',['zh','en','es'])") == {"mode": "single", "langs": ["es"]}
    assert run("V.normalize('en|es',['zh','en','es'])") == {"mode": "pair", "langs": ["en", "es"]}
    assert run("V.normalize({mode:'pair',langs:['zh','es']},['zh','en','es'])") == {"mode": "pair", "langs": ["zh", "es"]}
    assert run("V.normalize({mode:'single',langs:['zh','es']},['zh','en','es'])") == {"mode": "single", "langs": ["zh"]}


def test_unknown_language_falls_back_to_doc_default():
    assert run("V.normalize('fr',['zh','en'])") == {"mode": "pair", "langs": ["zh", "en"]}
    assert run("V.normalize('???',['zh','en'])") is None


def test_token_round_trip():
    assert run("V.token({mode:'pair',langs:['zh','en']},['zh','en','es'])") == "dual"
    assert run("V.token({mode:'pair',langs:['zh','es']},['zh','en','es'])") == "zh|es"
    assert run("V.token({mode:'single',langs:['es']},['zh','en','es'])") == "es"
    assert run("V.normalize(V.token({mode:'pair',langs:['en','es']},['zh','en','es']),['zh','en','es'])") == {"mode": "pair", "langs": ["en", "es"]}
