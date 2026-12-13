"""论文内的版本化数据节点。只计算声明的取数和汇总操作，不执行来源里的命令。"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import tomllib
import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

from ... import gitinfo
from .evidence import EvidenceError, atomic_write, file_sha256

SCHEMA = "marglot.data.v1"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SHA = re.compile(r"[a-f0-9]{64}")


class Unavailable(EvidenceError):
    """本机缺少映射、文件或版本，不能据此断定内容已变。"""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def decimal(value):
    try:
        n = Decimal(str(value))
        if n.is_finite():
            return n
    except InvalidOperation:
        pass
    raise EvidenceError(f"不是有限数值：{str(value)[:60]}")


def relative(name):
    if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts or "\\" in name:
        raise EvidenceError("需要根内的相对路径")
    return name


def inputs(node):
    if node["kind"] == "file":
        return [{"ref": node["producer"]}] if node.get("producer") else []
    return node.get("inputs", [])


def validate(node):
    if not isinstance(node, dict) or not ID.fullmatch(str(node.get("id", ""))) or node.get("schema") != SCHEMA:
        raise EvidenceError("请核对数据 ID 和 schema")
    kind = node.get("kind")
    if kind == "file":
        relative(node["rel"])
        if not ID.fullmatch(node["root"]) or not SHA.fullmatch(node["sha256"]):
            raise EvidenceError("需要根别名和完整 SHA-256")
    elif kind == "run":
        relative(node["dir"])
        if not ID.fullmatch(node["root"]) or not node["steps"]:
            raise EvidenceError("缺少运行目录或生成步骤")
        for step in node["steps"]:
            relative(step["script"])
            if not (ID.fullmatch(step["repo"]) and re.fullmatch("[a-f0-9]{40}", step["commit"])
                    and SHA.fullmatch(step["sha256"]) and isinstance(step["argv"], list)):
                raise EvidenceError("需要仓库、完整提交、脚本 SHA 和 argv")
    elif kind == "value":
        if not node.get("inputs") or not node.get("metric") or not node.get("unit") or not isinstance(node.get("scope"), dict):
            raise EvidenceError("数值需要 inputs、metric、unit 和 scope")
        if node["scope"].get("stage") not in ("formal", "preview"):
            raise EvidenceError("scope.stage 应为 formal 或 preview")
        decimal(node["value"])
    else:
        raise EvidenceError("kind 应为 file、run 或 value")
    for edge in inputs(node):
        if not ID.fullmatch(edge["ref"]):
            raise EvidenceError("上游数据 ID 无效")


def read_rows(path, edge):
    """CSV 按条件筛选多行用于汇总，指定列时只取唯一行。JSON Pointer 只取单值。"""
    if "pointer" in edge:
        obj = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        pointer = edge["pointer"]
        if pointer and not pointer.startswith("/"):
            raise EvidenceError("JSON Pointer 须以 / 起始")
        for part in pointer.split("/")[1:]:
            key = part.replace("~1", "/").replace("~0", "~")
            obj = obj[int(key)] if isinstance(obj, list) else obj[key]
        return decimal(obj)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        if not rows.fieldnames or len(set(rows.fieldnames)) != len(rows.fieldnames):
            raise EvidenceError("CSV 表头重复或缺失")
        selected = [row for row in rows if all(row[k] == str(v) for k, v in edge.get("where", {}).items())]
    if not selected or len(selected) != edge.get("rows", len(selected)):
        raise EvidenceError(f"{edge['ref']} 匹配 {len(selected)} 行，请核对筛选和预期行数")
    if "column" in edge:
        if len(selected) != 1:
            raise EvidenceError("取值需要唯一行")
        return decimal(selected[0][edge["column"]])
    return selected


def aggregate(op, values, params):
    if op == "count_eq":
        rows = [row for group in values for row in group]
        key = params["uniqueBy"]
        if len({r[key] for r in rows if r[key]}) != len(rows):
            raise EvidenceError("计数主键有重复或空值")
        if any(r[k] != str(v) for r in rows for k, v in params.get("require", {}).items()):
            raise EvidenceError("样本口径不符")
        col = params["column"]
        if any(not r[col] for r in rows):
            raise EvidenceError("计数列有空值")
        return Decimal(sum(r[col] == params["equals"] for r in rows))
    if op == "count_below_median":
        # 分组比较一组的均值和另一组的中位数（如多种子模型与对照集合）。
        groups = defaultdict(dict)
        for rows in values:
            for row in rows:
                group = groups[row[params["group"]]]
                key = row[params["key"]]
                if not key or key in group:
                    raise EvidenceError("分组内主键重复或为空")
                group[key] = row
        wins = 0
        for group in groups.values():
            def select(spec):
                rows = [r for k, r in group.items() if k.startswith(spec["prefix"])]
                if len(rows) != spec["size"]:
                    raise EvidenceError("组内样本数不符")
                return [decimal(r[params["column"]]) for r in rows
                        if all(r[k] == str(v) for k, v in spec.get("where", {}).items())]
            a, b = select(params["mean"]), select(params["median"])
            if not a or not b:
                raise EvidenceError("没有合格样本")
            wins += sum(a) / len(a) < median(b)
        return Decimal(wins)
    if op == "select" and len(values) == 1:
        return decimal(values[0])
    if op in ("sum", "min", "max", "mean"):
        numbers = [decimal(v) for v in values]
        if op == "mean":
            return sum(numbers) / len(numbers)
        return {"sum": sum, "min": min, "max": max}[op](numbers)
    raise EvidenceError(f"不支持的操作或输入数量：{op}")


class Graph:
    """一次请求共享一份依赖图和检查结果。跨请求重新读取，包括外部文件。"""

    def __init__(self, store):
        self.store = store
        self.directory = store.root / "data"
        self.nodes = {}
        self.revisions = {}
        self.results = {}
        self.files = {}
        self.preview = set()

    def path(self, key):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise EvidenceError("需要有效的数据 ID")
        return self.directory / (key + ".json")

    def node(self, key):
        path = self.path(key)
        if key not in self.nodes:
            if not path.is_file():
                raise EvidenceError(f"断链：找不到数据项 {key}")
            node = json.loads(path.read_text(encoding="utf-8"))
            validate(node)
            if node["id"] != key:
                raise EvidenceError(f"{key} 文件名与数据 ID 不符")
            self.nodes[key] = node
        return self.nodes[key]

    def rev(self, key, ancestors=()):
        if key in ancestors:
            raise EvidenceError("循环引用：" + " → ".join((*ancestors, key)))
        if key not in self.revisions:
            node = self.node(key)
            refs = [e["ref"] for e in inputs(node)]
            upstream = [self.rev(k, (*ancestors, key)) for k in refs]
            signed = {k: v for k, v in node.items() if k not in ("notes", "updated", "created")}
            self.revisions[key] = digest([signed, upstream])
            if node.get("scope", {}).get("stage") == "preview" or any(k in self.preview for k in refs):
                self.preview.add(key)
        return self.revisions[key]

    def resolve(self, alias, rel):
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "marglot/roots.toml"
        try:
            root = Path(tomllib.loads(config.read_text(encoding="utf-8"))[self.store.paper_id][alias]).expanduser()
        except (KeyError, OSError, tomllib.TOMLDecodeError, TypeError):
            raise Unavailable(f"请在 roots.toml 配置 {self.store.paper_id} 的根 {alias}") from None
        if not root.is_absolute():
            raise Unavailable(f"根 {alias} 需为绝对路径")
        root = root.resolve()
        path = (root / relative(rel)).resolve()
        if not path.is_relative_to(root) or "sealed" in path.parts or "scratch" in Path(rel).parts:
            raise EvidenceError("来源越界或位于封存、临时目录")
        return path

    def verify_run(self, node):
        if not self.resolve(node["root"], node["dir"]).is_dir():
            raise Unavailable("运行目录不可用")
        if manifest := node.get("manifest"):
            path = self.resolve(node["root"], manifest["rel"])
            if not path.is_file():
                raise Unavailable("运行清单不可用")
            if file_sha256(path) != manifest["sha256"]:
                raise EvidenceError("运行清单 SHA-256 已变")
        same_checkout = True
        for step in node["steps"]:
            repo = self.resolve(step["repo"], ".")
            commit = step["commit"]
            if gitinfo.resolve(repo, commit) != commit:
                raise Unavailable("找不到固定提交 " + commit)
            script = self.resolve(step["repo"], step["script"])
            if gitinfo.blob_sha256(repo, commit, step["script"]) != step["sha256"]:
                raise EvidenceError("固定提交中的脚本缺失或 SHA 不符")
            if gitinfo.resolve(repo, "HEAD") == commit:
                if not script.is_file():
                    raise Unavailable("缺少生成脚本")
                if file_sha256(script) != step["sha256"]:
                    raise EvidenceError("生成脚本与登记的 SHA 不符")
            else:
                same_checkout = False
        return same_checkout

    def evaluate(self, key):
        if key in self.results:
            return self.results[key]
        rev = self.rev(key)
        node = self.node(key)
        sources = inputs(node)
        parts = [self.evaluate(edge["ref"]) for edge in sources]
        info = {"rev": rev, "preview": key in self.preview}
        kind = node["kind"]
        if kind == "file":
            if node.get("access") == "sealed":
                raise Unavailable("封存文件不可读取")
            path = self.resolve(node["root"], node["rel"])
            if not path.is_file():
                raise Unavailable(f"{key} 文件不可用")
            sha = file_sha256(path)
            if sha != node["sha256"]:
                raise EvidenceError(f"{key} 文件 SHA-256 已变：{sha}")
            self.files[key] = path
            info.update(sha256=sha, level="file")
        elif kind == "run":
            info.update(level="version-only", sameCheckout=self.verify_run(node))
        else:
            values = []
            for edge, result in zip(sources, parts):
                ref = edge["ref"]
                if ref in self.files:
                    values.append(read_rows(self.files[ref], edge))
                else:
                    values.append(decimal(result["actual"]))
            params = node.get("params", {})
            actual = aggregate(node["op"], values, params)
            expected = decimal(node["value"])
            atol, rtol = decimal(node.get("atol", 0)), decimal(node.get("rtol", 0))
            if min(atol, rtol) < 0 or (node["op"].startswith("count") and (atol or rtol)):
                raise EvidenceError("容差不能为负，计数须精确")
            if abs(actual - expected) > atol + rtol * abs(expected):
                raise EvidenceError(f"{key} 登记 {expected}，复算 {actual}，差值 {actual - expected}")
            info.update(actual=str(actual), expected=str(expected), delta=str(actual - expected), unit=node["unit"],
                        level="summary")
            if node["op"] == "count_eq" and len(values) <= 50:
                info["counts"] = [sum(row[params["column"]] == params["equals"] for row in rows) for rows in values]
        self.results[key] = info
        return info

    def check(self, key):
        try:
            return {"ok": True, **self.evaluate(key)}
        except (Unavailable, OSError) as exc:
            return {"ok": False, "unavailable": True, "reason": str(exc) if isinstance(exc, Unavailable) else "来源不可读"}
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError, csv.Error) as exc:
            return {"ok": False, "reason": str(exc) if isinstance(exc, EvidenceError) else f"{key} 数据或选择器无效：{exc}"}

    def put(self, item, old_rev, write):
        node = {"schema": SCHEMA, **item}
        node.setdefault("id", "d" + uuid.uuid4().hex)
        key = node["id"]
        path = self.path(key)
        if path.exists() and Graph(self.store).rev(key) != old_rev:
            raise EvidenceError(f"{key} 已存在，更新请传 --hash 和当前完整 rev")
        validate(node)
        self.nodes[key] = node
        result = self.check(key)
        if not result["ok"]:
            raise EvidenceError(result["reason"])
        if write:
            self.directory.mkdir(parents=True, exist_ok=True)
            atomic_write(path, json.dumps(node, ensure_ascii=False, indent=2) + "\n")
        return {"id": key, "written": write, **result}

    def used_by(self, key):
        reverse = defaultdict(set)
        for path in self.directory.glob("*.json"):
            for edge in inputs(self.node(path.stem)):
                reverse[edge["ref"]].add(path.stem)
        seen = {key}
        todo = [key]
        while todo:
            for child in reverse[todo.pop()] - seen:
                todo.append(child)
                seen.add(child)
        return [{"claim": c["id"], "doc": c.get("doc", "main"), "para": c["anchor"]["para"], "ref": item["ref"]}
                for c in self.store.claims()[0] for item in c.get("evidence", []) if item.get("ref") in seen]
