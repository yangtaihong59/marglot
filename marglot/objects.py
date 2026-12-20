"""链接目录上的可序列化对象引用。身份、版本、定位分别校验。"""
from __future__ import annotations

from fastapi import Request

from .links import LinkCatalog


def reference(kind, identity, anchor=None, version=None):
    return dict(kind=kind, identity=identity, anchor=anchor or {},
                version=dict(policy="pinned", id=version) if version else dict(policy="latest"))


class ObjectCatalog:
    def __init__(self, registry):
        self.registry = registry
        self.links = LinkCatalog(registry)

    def describe(self):
        return [dict(spec.describe(), version_field=spec.version_field,
                     identity=[k for k in spec.path if k != spec.version_field],
                     anchors=[k for k in (*spec.query, spec.fragment) if k and k != spec.version_field])
                for spec in self.links.targets.values()]

    def ref(self, link):
        spec = self.links.targets[link["kind"]]
        identity = {k: link[k] for k in spec.path if k != spec.version_field}
        anchor = {k: link[k] for k in (*spec.query, spec.fragment) if k and k != spec.version_field and link.get(k) is not None}
        return reference(spec.kind, identity, anchor, link.get(spec.version_field))

    def flatten(self, ref):
        if not isinstance(ref, dict) or set(ref) - {"kind", "identity", "version", "anchor"}:
            raise ValueError("对象字段不合法")
        spec = self.links.targets.get(ref.get("kind"))
        if not spec:
            raise ValueError("对象类型未启用")
        identity, anchor = ref.get("identity"), ref.get("anchor", {})
        version = ref.get("version", {"policy": "latest"})
        if (not isinstance(identity, dict) or set(identity) != set(spec.path) - {spec.version_field}
                or not isinstance(anchor, dict) or set(anchor) - {*spec.query, spec.fragment}
                or spec.version_field in anchor or not isinstance(version, dict)):
            raise ValueError("对象身份或定位字段不合法")
        link = dict(identity, **anchor, kind=spec.kind)
        field = spec.version_field
        if version.get("policy") == "pinned" and field and version.get("id") and set(version) == {"policy", "id"}:
            link[field] = version["id"]
        elif version != {"policy": "latest"} or field in spec.path:
            raise ValueError("不支持该版本策略")
        return link

    def _details(self, link):
        kind = link["kind"]
        if kind == "brief":
            brief = self.registry.briefs.get(link["brief"])
            return dict(title=brief["title"], preview=brief.get("summary", ""))
        if kind in ("paper", "doc", "label"):
            pid, doc = link["paper"], link["doc"]
            dcfg = self.registry.doc(pid, doc)
            title = dcfg.name
            key = link.get("para") or link.get("label")
            if not key:
                return dict(preview=title)
            state = self.registry.state(pid, doc)
            lookup = state.link_previews
            return dict(title=title, preview=next((v for lang in dict.fromkeys([link.get("lang", "zh"), *dcfg.langs()]) if (v := lookup.get((lang, key)))), key))
        if kind == "note":
            source = self.registry.plugins.note_sources.get("doc")
            if source:
                for row in source.scan(self.registry, link["paper"]):
                    if row["id"] == link["note"]:
                        target = next(h for h in row["history"] if h["id"] == link.get("reply", link["note"]))
                        related = reference("paper", dict(paper=link["paper"], doc=link["doc"]), dict(para=target["para_id"]))
                        return dict(preview=target["text"], relations=[related], capabilities=["open", "copy", *row["actions"]])
        return {}

    def resolve(self, ref, base=""):
        try:
            link = self.links.parse(ref, base) if isinstance(ref, str) else self.flatten(ref)
        except (ValueError, TypeError) as exc:
            return dict(ok=False, status="disabled" if "未启用" in str(exc) else "invalid", reason="对象未启用或地址无效")
        result = self.links.make(link, base)
        if not result["ok"]:
            reason = result["reason"]
            status = "stale" if "版本" in reason or "覆盖" in reason else "ambiguous" if "歧义" in reason else "missing"
            return dict(ok=False, status=status, reason=reason)
        resolved = result["link"]
        spec = self.links.targets[resolved["kind"]]
        canonical = self.ref(resolved)
        try:
            extra = (spec.describe_object(self.registry, resolved) if spec.describe_object
                     else self._details(resolved))
        except Exception:
            return dict(ok=False, status="unavailable", reason="对象暂时无法读取")
        relations = list(extra.get("relations", []))
        if resolved.get("doc") and resolved.get("paper") and spec.kind != "doc":
            relations.append(reference("doc", dict(paper=resolved["paper"], doc=resolved["doc"])))
        summary = " · ".join(str(v) for v in (*canonical["identity"].values(), *canonical["anchor"].values()))
        return dict(**result, ref=canonical, title=extra.get("title", spec.title),
                    preview=str(extra.get("preview", summary))[:320], relations=relations,
                    status=extra.get("status", "exact"), capabilities=extra.get("capabilities", ["open", "copy"]))


def routes(app, registry):
    @app.get("/api/objects")
    def directory():
        return ObjectCatalog(registry).describe()

    @app.get("/api/objects/resolve")
    def lookup(request: Request, url: str):
        return ObjectCatalog(registry).resolve(url, str(request.base_url))

    @app.post("/api/objects/resolve")
    def resolve(request: Request, ref: dict):
        return ObjectCatalog(registry).resolve(ref, str(request.base_url))
