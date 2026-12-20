"""可分享的只读目标。一个请求一个目录，插件定义不随请求改变。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Collection
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlsplit

from fastapi import HTTPException

from .briefs import BRIEF_ID_RE, BRIEFS_PAPER_ID, BriefError
from .store import DOC_RE, Store, StoreError

_KIND = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_PAPER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,119}")
_PARA = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,119}")
_BAD = re.compile(r"[\x00-\x20\x7f\\]|%(?![0-9a-fA-F]{2})")


@dataclass(frozen=True)
class LinkTarget:
    kind: str
    title: str
    path: tuple[str, ...]
    resolve: Callable
    query: tuple[str, ...] = ()
    fragment: str | None = None
    plugin: str = "core"
    version_field: str | None = None
    describe_object: Callable | None = None

    def __post_init__(self):
        fields = (*self.path, *self.query, *((self.fragment,) if self.fragment else ()))
        if self.version_field and self.version_field not in self.path + self.query:
            raise ValueError("版本字段必须已在路径或查询中声明")
        if self.describe_object is not None and not callable(self.describe_object):
            raise ValueError("对象描述器不可调用")
        if not _KIND.fullmatch(self.kind) or not callable(self.resolve) or not self.title:
            raise ValueError("无效的链接注册")
        if len(set(fields)) != len(fields) or any(not _KIND.fullmatch(k) or k in {"kind", "to", "constructor"}
                                                 for k in fields):
            raise ValueError("链接参数不合法或重名")

    def describe(self) -> dict:
        return dict(kind=self.kind, title=self.title, path=list(self.path), query=list(self.query),
                    fragment=self.fragment, plugin=self.plugin)


def _match_para(ids: Collection[str], wanted: str | None, name: str) -> str | None:
    if not wanted or wanted in ids:
        return wanted
    if wanted.startswith("p-") and wanted[2:] in ids:
        return wanted[2:]
    raise ValueError(f"{name} 中没有段落 {wanted}")


def _paper(registry, link):
    paper = registry.paper(link["paper"])
    doc = registry.doc(paper.id, link["doc"])
    result = {**link, "paper": paper.id, "doc": doc.id}
    if link.get("para") or link.get("label"):
        try:
            ids, labels = registry.state(paper.id, doc.id).link_anchors()
        except Exception:
            raise ValueError(f"文档 {paper.id}/{doc.id} 暂时无法解析") from None
        if link.get("label"):
            lang = link.get("lang", "zh")
            if lang not in doc.langs():
                raise ValueError("语言必须是 " + " 或 ".join(doc.langs()))
            label = link["label"]
            languages = labels.get(label)
            if not languages:
                raise ValueError("文档中没有这个标签")
            result["lang"] = lang if lang in languages else next(iter(languages))
        else:
            wanted = _match_para(ids.keys(), link["para"], f"文档 {paper.id}/{doc.id}")
            result["para"] = ids[wanted]
    return result


def _lookup(registry, paper, link):
    lookup = registry.plugins.hook("store.lookup") if registry.plugins else Store.lookup
    if lookup is None:
        raise ValueError("当前批注存储不支持只读链接查询")
    return lookup(paper, registry.state_dir(paper.id) / "annotations.sqlite", link["kind"], link[link["kind"]])


def _note(registry, link):
    paper = registry.paper(link["paper"])
    note = _lookup(registry, paper, link)
    if not note:
        raise ValueError(f"{paper.id} 中没有批注 #{link['note']}") from None
    root = note.get("parent_id") or note["id"]
    if "reply" in link:
        child = _lookup(registry, paper, dict(link, note=link["reply"]))
        if not child or child.get("parent_id") != root:
            raise ValueError("这条回复不属于指定批注串")
    return {**link, "paper": paper.id, "doc": note.get("doc") or "main", "note": root}


def _round(registry, link):
    paper = registry.paper(link["paper"])
    if not _lookup(registry, paper, link):
        raise ValueError(f"论文 {paper.id} 中没有第 {link['round']} 轮批注")
    return {**link, "paper": paper.id}


def _brief(registry, link):
    from .briefs_md import render_brief_rows

    try:
        brief = registry.briefs.get(link["brief"])
    except BriefError:
        raise ValueError(f"简报不存在：{link['brief']}") from None
    if link.get("para"):
        ids = {r["id"] for r in render_brief_rows(brief) if r.get("id")}
        return {**link, "para": _match_para(ids, link["para"], f"简报 {brief['id']}")}
    return link


CORE_TARGETS = {target.kind: target for target in (
    LinkTarget("doc", "文档", ("paper", "doc"), _paper),
    LinkTarget("paper", "正文段落", ("paper", "doc"), _paper, fragment="para"),
    LinkTarget("label", "公式、图表或章节", ("paper", "doc", "label"), _paper, query=("lang",)),
    LinkTarget("note", "批注串", ("paper", "note"), _note, query=("reply",)),
    LinkTarget("round", "批注轮次", ("paper", "round"), _round),
    LinkTarget("brief", "简报、字段或决策", ("brief",), _brief, fragment="para"),
)}


def _params(raw: str) -> dict:
    pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=32, errors="strict")
    if len(pairs) != len(dict(pairs)):
        raise ValueError("链接参数重复")
    return dict(pairs)


def _parts(raw: str, base: str):
    if not raw or len(raw) > 4096 or _BAD.search(raw) or raw.startswith("//"):
        raise ValueError("链接格式不正确")
    parsed = urlsplit(raw)
    args = _params(parsed.query)
    fragment = unquote(parsed.fragment, errors="strict")
    if parsed.scheme == "marglot":
        if parsed.netloc or parsed.path.startswith("/"):
            raise ValueError("站内短链接不能指定主机")
        path = [unquote(x, errors="strict") for x in parsed.path.split("/")]
    else:
        if not raw.startswith("?"):
            origin = urlsplit(base)
            if (parsed.scheme not in ("http", "https") or parsed.username is not None or
                    (parsed.scheme, parsed.netloc, parsed.path or "/") !=
                    (origin.scheme, origin.netloc, origin.path or "/")):
                raise ValueError("不是本站链接")
        if "to" in args:
            path = args.pop("to").split("/")
        elif "paper" in args:
            supp = args.pop("supp", "0")
            path = ["paper", args.pop("paper"), args.pop("doc", "supp" if supp == "1" else "main")]
            match = re.fullmatch("L-(zh|en)-(.+)", fragment)
            if match:
                path = ["label", *path[1:], match[2]]
                args["lang"], fragment = match[1], ""
        else:
            raise ValueError("缺少目标类型")
    return path, args, fragment


class LinkCatalog:
    """注册表由当前启用的宿主持有。目录可独立用于只校验语法的旧 Markdown 接口。"""

    def __init__(self, registry=None):
        self.registry = registry
        self.targets = registry.plugins.links if registry and registry.plugins else CORE_TARGETS
        self.cache = {}

    def describe(self) -> list[dict]:
        return [item.describe() for item in self.targets.values()]

    def _normalize(self, link: dict) -> dict:
        kind = link.get("kind")
        spec = self.targets.get(kind)
        if not spec:
            raise ValueError("不支持的链接类型或插件未启用")
        if any(v is not None and (isinstance(v, bool) or not isinstance(v, (str, int, float))) for v in link.values()):
            raise ValueError("链接参数必须是字符串或数值")
        values = {k: str(v) for k, v in link.items() if k != "kind" and v is not None}
        if kind == "paper":
            values.setdefault("doc", "main")
        if not set(spec.path) <= values.keys() or values.keys() - {*spec.path, *spec.query, spec.fragment}:
            raise ValueError("链接缺少必需参数或包含未声明的参数")
        for k, v in values.items():
            if not v or v == "." or len(v) > 512 or _BAD.search(v) or "/" in v or ".." in v or "%" in v:
                raise ValueError("链接参数不合法")
            pattern = {"paper": _PAPER, "doc": DOC_RE, "brief": BRIEF_ID_RE, "para": _PARA}.get(k)
            if pattern and not pattern.fullmatch(v):
                raise ValueError(f"链接参数 {k} 不合法")
        if values.get("paper") == BRIEFS_PAPER_ID and kind != "note":
            raise ValueError("简报链接请使用 marglot:brief/<id>")
        if kind in ("note", "round"):
            if not re.fullmatch("[0-9]{1,18}", values[kind]) or not int(values[kind]):
                raise ValueError("编号必须为正整数")
            values[kind] = int(values[kind])
        if kind == "note" and "reply" in values:
            if not re.fullmatch("[1-9][0-9]{0,17}", values["reply"]):
                raise ValueError("回复编号必须为正整数")
            values["reply"] = int(values["reply"])
        if spec.fragment:
            values.setdefault(spec.fragment, None)
        return {"kind": kind, **values}

    def parse(self, raw: str, base: str = "") -> dict:
        parts, args, frag = _parts(raw, base)
        kind = parts[0]
        spec = self.targets.get(kind)
        if not spec:
            raise ValueError("不支持的链接类型或插件未启用")
        if kind == "paper" and len(parts) == 2:
            parts.append("main")
        if len(parts) != len(spec.path) + 1 or args.keys() - set(spec.query) or (frag and not spec.fragment):
            raise ValueError("链接路径、参数或锚点不合法")
        link = {"kind": kind, **dict(zip(spec.path, parts[1:])), **args}
        if frag:
            link[spec.fragment] = frag
        return self._normalize(link)

    def format(self, link: dict, base: str = "") -> tuple[str, str]:
        spec = self.targets[link["kind"]]
        path = "/".join([spec.kind, *(quote(str(link[k]), safe=":@") for k in spec.path)])
        q = urlencode([(k, link[k]) for k in spec.query if link.get(k) is not None])
        frag = "#" + quote(link[spec.fragment], safe=":") if spec.fragment and link.get(spec.fragment) else ""
        return ("marglot:" + path + ("?" + q if q else "") + frag,
                base + "?to=" + path + ("&" + q if q else "") + frag)

    def make(self, link: dict, base: str = "") -> dict:
        try:
            parsed = self._normalize(link)
            spec = self.targets[parsed["kind"]]
            if base:
                u = urlsplit(base)
                if u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.query or u.fragment or _BAD.search(base):
                    raise ValueError("部署基址必须为不带查询参数的 HTTP(S) 地址")
            result = spec.resolve(self.registry, parsed)
            if result.get("kind") != spec.kind:
                raise ValueError("解析器返回的目标类型不一致")
            short, web = self.format(result, base)
            if len(short) > 4096 or len(web) > 4096:
                raise ValueError("链接过长")
            return {"ok": True, "link": result, "short": short, "web": web}
        except HTTPException as exc:
            return {"ok": False, "reason": str(exc.detail)}
        except (ValueError, StoreError) as exc:
            return {"ok": False, "reason": str(exc)}
        except Exception:
            return {"ok": False, "reason": "链接目标暂时不可读取"}

    def check(self, raw: str, base: str = "") -> dict:
        try:
            parsed = self.parse(raw, base)
        except ValueError as exc:
            return {"ok": False, "reason": str(exc)}
        key = (raw, base)
        if key not in self.cache:
            self.cache[key] = self.make(parsed, base)
        return self.cache[key]

    def inline(self, raw: str, base: str) -> dict | None:
        """Markdown 只接管当前部署的站内目标，其他网页沿用普通外链。"""
        target = urlsplit(raw)
        if target.scheme in ("http", "https"):
            origin = urlsplit(base)
            if ((target.scheme, target.netloc, target.path or "/") != (origin.scheme, origin.netloc, origin.path or "/")
                    or not {"to", "paper"}.intersection(parse_qs(target.query, keep_blank_values=True))):
                return None
        resolved = self.check(raw, base)
        if not resolved["ok"]:
            return resolved
        return {**resolved, "title": self.targets[resolved["link"]["kind"]].title}
