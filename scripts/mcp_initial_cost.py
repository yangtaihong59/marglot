# SPDX-License-Identifier: MPL-2.0

"""实测 initialize.instructions 和紧凑 tools/list.result 的 UTF-8 字节。"""

import json
import subprocess
import sys


def measure(*args):
    req = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=m, params={})) + "\n"
                  for i, m in enumerate(("initialize", "tools/list"), 1))
    raw = subprocess.check_output([sys.executable, "-m", "marglot", "mcp", *args], input=req.encode())
    init, listing = (json.loads(line)["result"] for line in raw.splitlines())
    a = len(init["instructions"].encode())
    b = len(json.dumps(listing, ensure_ascii=False, separators=(",", ":")).encode())
    return len(listing["tools"]), a, b, a + b


def breakdown(box):
    """按启用顺序计算加入每个插件后的净增量，共享参数归首个提供者。"""
    from marglot.output import compact

    rows = {}
    owners = set()
    a = b = 0
    for owner in ["core", *box.host.enabled]:
        owners.add(owner)
        i = len(box.instructions(owners).encode())
        size = len(compact({"tools": box.list(owners)}).encode())
        rows[owner] = (i - a, size - b, i + size - a - b)
        a, b = i, size
    extra = len(box.instructions().encode()) - a
    rows["personal"] = (extra, 0, extra)
    return rows


if __name__ == "__main__":
    print(*measure(*sys.argv[1:]))
