"""用本地 vendor 的 KaTeX（node）逐条渲染两篇论文的全部数学式，确认没有解析错误。"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KATEX = Path(__file__).resolve().parents[1] / "static" / "vendor" / "katex" / "katex.min.js"
SCRIPT = r"""
const katex = require(process.argv[process.argv.length - 1]);
const items = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const bad = [];
for (const it of items) {
  try {
    katex.renderToString(it.tex, {displayMode: it.display, throwOnError: true, strict: 'ignore',
      trust: (c) => c.command === '\\htmlClass', macros: Object.assign({}, it.macros)});
  } catch (e) { bad.push({id: it.id, lang: it.lang, tex: it.tex.slice(0, 160), error: e.message.slice(0, 160)}); }
}
console.log(JSON.stringify({total: items.length, bad}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")
@pytest.mark.parametrize("pid", ["example"])
def test_all_math_renders_with_vendored_katex(built, pid):
    _, _, result = built[pid]
    doc = result.doc
    items = []
    for row in doc["rows"]:
        for lang in ("zh", "en"):
            cell = (row.get("cells") or {}).get(lang)
            if not cell or "html" not in cell:
                continue
            for match in re.finditer(r'class="math( display)?" data-tex="([^"]*)"', cell["html"]):
                items.append({"id": row.get("id") or row["key"], "lang": lang, "display": bool(match[1]),
                              "tex": html.unescape(match[2]), "macros": doc["katex_macros"][lang]})
    assert items
    proc = subprocess.run(["node", "-e", SCRIPT, str(KATEX)], input=json.dumps(items), capture_output=True,
                          text=True, timeout=300, check=True)
    report = json.loads(proc.stdout)
    assert report["bad"] == [], report["bad"][:5]
    print(f"\n[{pid}] KaTeX 渲染 {report['total']} 条数学式，0 条失败")
