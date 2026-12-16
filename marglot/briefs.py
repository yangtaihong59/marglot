# SPDX-License-Identifier: MPL-2.0

"""全局简报库：存储、并发版本锁、会话权限、图片资源与统一批注库接入。

目录结构（主配置 [briefs] dir 可覆盖，未配置时默认 $XDG_DATA_HOME/marglot/briefs/）：
  briefs/<id>.json     一条简报一个文件（临时文件 + rename 原子写）
  assets/<filename>    简报引用的本地图片
  annotations.sqlite   与论文共用同一套 Store 表结构（paper="_briefs"，doc=<brief_id>）
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import store as storemod
from .store import Store, StoreError

BRIEFS_PAPER_ID = "_briefs"
BRIEF_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
ASSET_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
ALLOWED_IMAGE_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                      ".webp": "image/webp", ".gif": "image/gif"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024

BRIEF_STATES = ("waiting", "running", "blocked", "paused", "done")
STATE_RANK = {name: index for index, name in enumerate(BRIEF_STATES)}
STATE_LABELS = {"waiting": "等用户决定", "running": "运行中", "blocked": "受阻", "paused": "已暂停", "done": "已完成"}
DECISION_ID_RE = re.compile(r"[a-z0-9_-]{1,80}")
DECISION_TYPES = ("single", "multi", "text")
_DECISION_FIELDS = frozenset(("id", "question", "type", "options", "recommend"))
_OPTION_FIELDS = frozenset(("label", "detail"))

_STR_FIELDS = ("area", "title", "summary", "next", "eta", "updated", "detail")
_CONTENT_FIELDS = ("id", "session", "state", "paths", "order", "decisions", *_STR_FIELDS)
BRIEF_FIELDS = frozenset((*_CONTENT_FIELDS, "version", "source"))
REQUIRED_FIELDS = frozenset(("id", "session", "state"))
_BOARD_ASSET_RE = re.compile(r'(!\[[^\]]*\]\()((?:\./)?assets/([^)\s"]+))((?:\s+"[^"]*")?\))')


class BriefError(StoreError):
    """简报读写、版本冲突或会话权限错误。"""


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def briefs_dir(cfg=None) -> Path:
    """解析简报库路径：优先主配置 [briefs] dir（相对路径按配置文件所在目录解析），默认 $XDG_DATA_HOME/marglot/briefs/。"""
    raw = ((getattr(cfg, "extra", None) or {}).get("briefs") or {}).get("dir")
    if raw:
        base = Path(raw).expanduser()
        return (base if base.is_absolute() else cfg.path.parent / base).resolve()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return (data_home / "marglot" / "briefs").resolve()


def validate_id(brief_id: str) -> str:
    bid = str(brief_id or "").strip()
    if not BRIEF_ID_RE.fullmatch(bid):
        raise BriefError("简报 id 不合法（须以字母或数字开头，仅含字母、数字、_ 与 -，不超过 80 字符）")
    return bid


def validate_session(session: str) -> str:
    sess = str(session or "").strip()
    if not sess or len(sess) > 120:
        raise BriefError("session 不能为空，且不超过 120 字符")
    return sess


def _validate_decisions(raw) -> list[dict]:
    """校验简报 decisions 数组（每题含 id/question/type/options/recommend）。"""
    if not isinstance(raw, list):
        raise BriefError("字段 decisions 必须是数组")
    seen_ids: set[str] = set()
    cleaned: list[dict] = []
    for idx, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise BriefError(f"decisions[{idx}] 必须是对象")
        unknown = sorted(set(item) - _DECISION_FIELDS)
        if unknown:
            raise BriefError(f"decisions[{idx}] 含不支持的字段：{', '.join(unknown)}")
        did = str(item.get("id") or "").strip()
        if not DECISION_ID_RE.fullmatch(did):
            raise BriefError(f"decisions[{idx}].id 不合法（须为 1–80 位小写字母、数字、_ 或 -）")
        if did in seen_ids:
            raise BriefError(f"decisions 中存在重复的 id：{did}")
        seen_ids.add(did)
        question = item.get("question")
        if not isinstance(question, str) or not question.strip():
            raise BriefError(f"decisions[{idx}].question 必须是非空字符串")
        dtype = str(item.get("type") or "single").strip()
        if dtype not in DECISION_TYPES:
            raise BriefError(f"decisions[{idx}].type 必须是 {'/'.join(DECISION_TYPES)}，收到：{dtype!r}")

        entry: dict = {"id": did, "question": question.strip(), "type": dtype}
        raw_opts = item.get("options")
        labels: list[str] = []
        if raw_opts is not None:
            if not isinstance(raw_opts, list):
                raise BriefError(f"decisions[{idx}].options 必须是数组")
            opts: list[dict] = []
            seen_labels: set[str] = set()
            for oidx, opt in enumerate(raw_opts, 1):
                if not isinstance(opt, dict):
                    raise BriefError(f"decisions[{idx}].options[{oidx}] 必须是对象")
                opt_unknown = sorted(set(opt) - _OPTION_FIELDS)
                if opt_unknown:
                    raise BriefError(f"decisions[{idx}].options[{oidx}] 含不支持的字段：{', '.join(opt_unknown)}")
                label = opt.get("label")
                if not isinstance(label, str) or not label.strip():
                    raise BriefError(f"decisions[{idx}].options[{oidx}].label 必须是非空字符串")
                label = label.strip()
                if label in seen_labels:
                    raise BriefError(f"decisions[{idx}].options 中存在重复的 label：{label}")
                seen_labels.add(label)
                labels.append(label)
                clean_opt: dict = {"label": label}
                if (detail := opt.get("detail")) is not None:
                    if not isinstance(detail, str):
                        raise BriefError(f"decisions[{idx}].options[{oidx}].detail 必须是字符串")
                    if detail.strip():
                        clean_opt["detail"] = detail.strip()
                opts.append(clean_opt)
            if opts:
                entry["options"] = opts

        if dtype in ("single", "multi") and len(labels) < 2:
            raise BriefError(f"decisions[{idx}]（{dtype}）至少需要 2 个选项")

        rec = item.get("recommend")
        if rec is not None:
            label_set = set(labels)
            if isinstance(rec, str):
                rec_s = rec.strip()
                if rec_s not in label_set:
                    raise BriefError(f"decisions[{idx}].recommend（{rec_s!r}）不在 options 中")
                entry["recommend"] = rec_s
            elif isinstance(rec, list) and rec and all(isinstance(r, str) for r in rec):
                rec_list = [r.strip() for r in rec]
                if dtype == "single" and len(rec_list) > 1:
                    raise BriefError(f"decisions[{idx}]（single）的 recommend 最多 1 项")
                missing = [r for r in rec_list if r not in label_set]
                if missing:
                    raise BriefError(f"decisions[{idx}].recommend 不在 options 中：{', '.join(missing)}")
                entry["recommend"] = list(dict.fromkeys(rec_list))
            else:
                raise BriefError(f"decisions[{idx}].recommend 必须是选项 label 或非空 label 数组")
        cleaned.append(entry)
    return cleaned


def record_warnings(record: dict) -> list[str]:
    """对合法但缺少决策信息的简报给出非阻塞警告。"""
    warnings: list[str] = []
    if record.get("state") == "waiting":
        has_decisions = bool(record.get("decisions"))
        has_marker = "要你定" in (record.get("detail") or "")
        if not has_decisions and not has_marker:
            warnings.append("state 为 waiting，但既无 decisions、detail 也不含“要你定”；建议补充 decisions 决策卡")
    return warnings


def _validate_record(data: dict) -> dict:
    """校验并规整一条简报记录（调用方已保证 id/session/version 合法）。"""
    unknown = sorted(set(data) - BRIEF_FIELDS)
    if unknown:
        raise BriefError(f"不支持的字段：{', '.join(unknown)}")
    state = str(data.get("state") or "running").strip()
    if state not in BRIEF_STATES:
        raise BriefError(f"state 必须是 {'/'.join(BRIEF_STATES)}，收到：{state!r}")
    clean: dict = {"id": data["id"], "session": data["session"], "state": state, "version": data["version"]}
    for key in _STR_FIELDS:
        if (val := data.get(key)) is not None:
            if not isinstance(val, str):
                raise BriefError(f"字段 {key} 必须是字符串")
            clean[key] = val
    if (paths := data.get("paths")) is not None:
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise BriefError("字段 paths 必须是字符串数组")
        clean["paths"] = list(paths)
    if (order := data.get("order")) is not None:
        if isinstance(order, bool) or not isinstance(order, (int, float)):
            raise BriefError("字段 order 必须是数字")
        clean["order"] = order
    if (decisions := data.get("decisions")) is not None:
        clean["decisions"] = _validate_decisions(decisions)
    if (source := data.get("source")) is not None:
        if not isinstance(source, dict):
            raise BriefError("字段 source 必须是对象")
        clean["source"] = dict(source)
    return clean


def content_digest(record: dict) -> str:
    """简报核心内容字段的确定性摘要（不含 version / source），用于判断导入条目是否被改过。"""
    body = {k: record[k] for k in _CONTENT_FIELDS if k in record and record[k] is not None}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _sort_key(brief: dict) -> tuple:
    order = brief.get("order")
    updated = brief.get("updated") or ""
    # 同组内：先按 order 升序，无 order 的按 updated 降序，再按 id 升序
    return (STATE_RANK.get(brief.get("state", "running"), 9), 0 if order is not None else 1,
            float(order) if order is not None else 0.0, tuple(-ord(c) for c in updated), brief.get("id", ""))


def brief_signature(brief: dict) -> str:
    """简报内容签名（用于前端自动刷新比对）。"""
    raw = json.dumps(brief, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"v{brief.get('version', 0)}-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _atomic_write(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}.", suffix=".tmp")
    temp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


class BriefsStore:
    """全局简报库的读写、乐观锁、会话隔离与图片资源管理。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.items_dir = self.root / "briefs"
        self.assets_dir = self.root / "assets"
        self.db_path = self.root / "annotations.sqlite"
        self._lock_path = self.root / ".briefs.lock"
        # 只允许撤回本服务中用户亲自完结且内容仍未改变的版本。
        self._completed: dict[str, str] = {}

    @contextmanager
    def _locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with self._lock_path.open("a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def _path(self, brief_id: str) -> Path:
        return self.items_dir / f"{validate_id(brief_id)}.json"

    def _read_path(self, path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise BriefError(f"简报不存在：{path.stem}", 404) from None
        except (OSError, ValueError) as exc:
            raise BriefError(f"简报文件损坏（{path.name}）：{exc}", 500) from None

    def _save_record(self, path: Path, merged: dict) -> dict:
        record = _validate_record(merged)
        _atomic_write(path, (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return record

    def _load_owned(self, path: Path, sess: str, if_version: int | None, action: str) -> dict:
        existing = self._read_path(path)
        if existing.get("session") != sess:
            raise BriefError(f"简报 {path.stem} 属于会话 {existing.get('session')}，会话 {sess} 无权{action}", 403)
        cur_ver = existing.get("version", 0)
        if if_version is None:
            raise BriefError(f"简报 {path.stem} 已存在（当前版本 {cur_ver}），修改必须提供 --if-version", 409)
        if if_version != cur_ver:
            raise BriefError(f"版本冲突：期望版本 {if_version}，当前版本 {cur_ver}", 409)
        return existing

    def get(self, brief_id: str) -> dict:
        return self._read_path(self._path(brief_id))

    def list(self, *, session: str | None = None, state: str | None = None) -> list[dict]:
        if state is not None and state not in BRIEF_STATES:
            raise BriefError(f"state 必须是 {'/'.join(BRIEF_STATES)}")
        if not self.items_dir.is_dir():
            return []
        items: list[dict] = []
        for path in sorted(self.items_dir.glob("*.json")):
            if path.name.startswith("."):
                continue
            try:
                rec = self._read_path(path)
            except BriefError:
                continue
            if (not session or rec.get("session") == session) and (not state or rec.get("state") == state):
                items.append(rec)
        items.sort(key=_sort_key)
        return items

    def set(self, brief_id: str, payload: dict, *, session: str, if_version: int | None = None) -> dict:
        """新建或整体替换简报。新建不得带 if_version；替换已有条目须校验 session 归属与 if_version。"""
        path = self._path(brief_id)
        bid, sess = path.stem, validate_session(session)
        if payload.get("id") is not None and str(payload["id"]).strip() != bid:
            raise BriefError(f"JSON 中的 id（{payload['id']!r}）与目标 id（{bid!r}）不一致")
        if payload.get("session") is not None and str(payload["session"]).strip() != sess:
            raise BriefError(f"JSON 中的 session（{payload['session']!r}）与 --session（{sess!r}）不一致")

        with self._locked():
            if path.is_file():
                next_ver = self._load_owned(path, sess, if_version, "修改").get("version", 0) + 1
            else:
                if if_version is not None:
                    raise BriefError(f"简报 {bid} 不存在，新建时不应传 --if-version", 409)
                next_ver = 1
            merged = {k: v for k, v in payload.items() if v is not None and k != "version"}
            merged.update({"id": bid, "session": sess, "version": next_ver})
            if not merged.get("updated"):
                merged["updated"] = now_utc()
            return self._save_record(path, merged)

    def update(self, brief_id: str, patch: dict, *, session: str, if_version: int) -> dict:
        """增量合并简报字段：仅合并给出的字段，值为 null 删除对应字段，未给 updated 自动填当前 UTC 时间。"""
        path = self._path(brief_id)
        bid, sess = path.stem, validate_session(session)
        with self._locked():
            existing = self._load_owned(path, sess, if_version, "修改")
            merged = dict(existing)
            for key, value in patch.items():
                if key not in BRIEF_FIELDS:
                    raise BriefError(f"不支持的字段：{key}")
                if key in ("id", "session") and value != (bid if key == "id" else sess):
                    raise BriefError(f"不能修改简报{'所属 ' if key == 'session' else ''}{key}")
                if key in ("version", "id", "session"):
                    continue
                if value is None:
                    if key in REQUIRED_FIELDS:
                        raise BriefError(f"必填字段 {key} 不能删除")
                    merged.pop(key, None)
                else:
                    merged[key] = value
            if "updated" not in patch:
                merged["updated"] = now_utc()
            merged["version"] = existing.get("version", 0) + 1
            return self._save_record(path, merged)

    def can_restore(self, record: dict) -> bool:
        signature = self._completed.get(record["id"])
        return bool(signature and record["state"] == "done" and signature == brief_signature(record))

    def user_complete(self, brief_id: str, *, if_version: int, restore: bool = False) -> dict:
        """用户只能完结待决简报，或撤回本次完结。会话修改仍走 _load_owned。"""
        path = self._path(brief_id)
        if type(if_version) is not int or if_version < 1:
            raise BriefError("if_version 必须是正整数")
        with self._locked():
            record = self._read_path(path)
            if record.get("id") != path.stem or record.get("version") != if_version:
                raise BriefError("简报已更新，请刷新后重试", 409)
            if restore:
                if not self.can_restore(record):
                    raise BriefError("只能撤回本次服务中用户完结且尚未更新的简报", 409)
            elif record.get("state") != "waiting":
                raise BriefError("只能完结待决简报", 409)
            changed = dict(record, state="waiting" if restore else "done",
                           version=if_version + 1, updated=now_utc())
            if _validate_record(changed) != changed:
                raise BriefError("原简报字段需要修订，不能仅变更状态", 409)
            saved = self._save_record(path, changed)
            if restore:
                self._completed.pop(path.stem, None)
            else:
                self._completed[path.stem] = brief_signature(saved)
            return saved

    def delete(self, brief_id: str, *, session: str, if_version: int) -> dict:
        path = self._path(brief_id)
        sess = validate_session(session)
        with self._locked():
            existing = self._load_owned(path, sess, if_version, "删除")
            path.unlink()
            return {"deleted": path.stem, "version": existing.get("version", 0)}

    def add_image(self, source: Path) -> dict:
        """复制图片到 assets/（按内容哈希去重命名），返回文件名与 detail 引用写法。"""
        src = Path(source).expanduser()
        if not src.is_file():
            raise BriefError(f"图片文件不存在：{source}", 404)
        ext = src.suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            raise BriefError(f"不支持的图片格式 {ext or '（无后缀）'}，仅支持：{', '.join(sorted(ALLOWED_IMAGE_EXTS))}")
        raw = src.read_bytes()
        if not raw:
            raise BriefError(f"图片文件为空：{source}")
        if len(raw) > MAX_IMAGE_BYTES:
            raise BriefError(f"图片超过 {MAX_IMAGE_BYTES // (1024 * 1024)} MiB 限制")
        digest = hashlib.sha256(raw).hexdigest()[:10]
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", src.stem).strip("-")[:48] or "img"
        filename = f"{stem}-{digest}{ext}"
        dest = self.assets_dir / filename
        if not dest.exists():
            _atomic_write(dest, raw)
        return {"filename": filename, "path": str(dest), "markdown": f"![{src.stem}](assets/{filename})"}

    def resolve_asset(self, filename: str) -> tuple[Path, str]:
        """校验并返回 assets 目录内的图片路径与 MIME 类型。"""
        if not ASSET_NAME_RE.fullmatch(filename or "") or ".." in filename:
            raise BriefError("图片文件名不合法", 400)
        media = ALLOWED_IMAGE_EXTS.get(Path(filename).suffix.lower())
        if not media:
            raise BriefError("不支持的图片格式", 400)
        base = self.assets_dir.resolve()
        target = (base / filename).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise BriefError(f"图片不存在：{filename}", 404)
        return target, media

    def _plan_board_assets(self, board_assets: Path, detail: str) -> tuple[str, list[tuple[str, bytes]], list[str]]:
        """只读扫描 detail 中引用的 assets/ 图片，规划复制清单与必要时的路径改写。"""
        if not detail:
            return detail, [], []
        assets_base = board_assets.resolve() if board_assets.is_dir() else None
        copies: dict[str, bytes] = {}
        warnings: list[str] = []

        def replace(match: re.Match) -> str:
            prefix, _orig, sub, suffix = match.groups()
            if assets_base is None:
                warnings.append(f"旧看板缺少 assets 目录，无法复制 {sub}")
                return match.group(0)
            src = (assets_base / sub).resolve()
            if not src.is_relative_to(assets_base) or not src.is_file():
                warnings.append(f"图片不存在：{sub}")
                return match.group(0)
            ext = src.suffix.lower()
            if ext not in ALLOWED_IMAGE_EXTS:
                warnings.append(f"不支持的图片格式：{sub}")
                return match.group(0)
            raw = src.read_bytes()
            if not raw or len(raw) > MAX_IMAGE_BYTES:
                warnings.append(f"图片为空或超过大小限制：{sub}")
                return match.group(0)

            # 合法的扁平文件名且目标无冲突时保留原名，否则按内容哈希命名避免覆盖
            dest_name: str
            if "/" not in sub and ".." not in sub and ASSET_NAME_RE.fullmatch(sub):
                existing_dest = self.assets_dir / sub
                if not existing_dest.exists() or existing_dest.read_bytes() == raw:
                    dest_name = sub
                else:
                    digest = hashlib.sha256(raw).hexdigest()[:10]
                    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", src.stem).strip("-")[:48] or "img"
                    dest_name = f"{stem}-{digest}{ext}"
            else:
                digest = hashlib.sha256(raw).hexdigest()[:10]
                stem = re.sub(r"[^A-Za-z0-9_-]+", "-", src.stem).strip("-")[:48] or "img"
                dest_name = f"{stem}-{digest}{ext}"

            if not (self.assets_dir / dest_name).exists() and dest_name not in copies:
                copies[dest_name] = raw
            return f"{prefix}assets/{dest_name}{suffix}"

        rewritten = _BOARD_ASSET_RE.sub(replace, detail)
        return rewritten, list(copies.items()), warnings

    def import_board(self, board_dir: Path, *, dry_run: bool = False) -> dict:
        """只读导入旧看板（<dir>/tasks/*.json 与 <dir>/assets/）到简报库。

        重复运行时：简报库里已有且未被改过的按旧看板更新，已被改过的跳过并报告；
        dry_run=True 时不写简报库任何文件、不创建目录。绝不写旧看板目录。
        """
        root = Path(board_dir).expanduser().resolve()
        tasks_dir = root / "tasks"
        if not tasks_dir.is_dir():
            raise BriefError(f"旧看板任务目录不存在：{tasks_dir}", 404)
        board_assets = root / "assets"

        counts = {"create": 0, "update": 0, "unchanged": 0, "skip": 0, "error": 0}
        items: list[dict] = []
        assets_copied: list[str] = []

        for path in sorted(tasks_dir.glob("*.json")):
            if path.name.startswith("."):
                continue
            rel_file = f"tasks/{path.name}"
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise BriefError("任务 JSON 必须是对象")
                bid = validate_id(raw.get("id") or path.stem)
                sess = validate_session(raw.get("session") or "board")
                state = str(raw.get("state") or "running").strip()
                if state not in BRIEF_STATES:
                    raise BriefError(f"不支持的 state：{state!r}")

                candidate: dict = {"id": bid, "session": sess, "state": state, "version": 1}
                for key in _STR_FIELDS:
                    if raw.get(key) is not None:
                        candidate[key] = raw[key]
                if raw.get("paths") is not None:
                    candidate["paths"] = raw["paths"]
                if raw.get("order") is not None:
                    candidate["order"] = raw["order"]
                if raw.get("decisions") is not None:
                    candidate["decisions"] = raw["decisions"]
                if not candidate.get("updated"):
                    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                    candidate["updated"] = mtime.isoformat(timespec="seconds")

                rewritten_detail, copies, warnings = self._plan_board_assets(board_assets, candidate.get("detail") or "")
                if "detail" in candidate:
                    candidate["detail"] = rewritten_detail
                validated = _validate_record(candidate)
            except (OSError, ValueError, BriefError) as exc:
                counts["error"] += 1
                items.append({"id": path.stem, "file": rel_file, "action": "error", "reason": str(exc)})
                continue

            new_digest = content_digest(validated)
            dest_path = self._path(bid)

            def apply_one():
                if not dest_path.is_file():
                    action, next_ver, reason = "create", 1, None
                else:
                    existing = self._read_path(dest_path)
                    src_meta = existing.get("source")
                    if not isinstance(src_meta, dict) or src_meta.get("kind") != "board":
                        return "skip", existing.get("version"), "简报库中已存在同名条目（非看板导入）"
                    cur_ver = existing.get("version")
                    if cur_ver != src_meta.get("version") or content_digest(existing) != src_meta.get("digest"):
                        return "skip", cur_ver, f"已在简报库中修改（当前版本 v{cur_ver}）"
                    if new_digest == src_meta.get("digest"):
                        return "unchanged", cur_ver, None
                    action, next_ver, reason = "update", (cur_ver or 1) + 1, None

                if not dry_run:
                    for fname, data_bytes in copies:
                        dest_asset = self.assets_dir / fname
                        if not dest_asset.exists():
                            _atomic_write(dest_asset, data_bytes)
                    record = dict(validated)
                    record["version"] = next_ver
                    record["source"] = {
                        "kind": "board",
                        "board": str(root),
                        "file": rel_file,
                        "digest": new_digest,
                        "version": next_ver,
                        "imported_at": now_utc(),
                    }
                    self._save_record(dest_path, record)
                return action, next_ver, reason

            if dry_run:
                action, ver, reason = apply_one()
            else:
                with self._locked():
                    action, ver, reason = apply_one()

            counts[action] += 1
            copied_names = [fname for fname, _ in copies] if action in ("create", "update") else []
            for fname in copied_names:
                if fname not in assets_copied:
                    assets_copied.append(fname)
            entry: dict = {"id": bid, "file": rel_file, "action": action, "version": ver}
            if copied_names:
                entry["assets"] = copied_names
            if warnings:
                entry["warnings"] = warnings
            if reason:
                entry["reason"] = reason
            items.append(entry)

        return {"board": str(root), "dry_run": dry_run, "counts": counts, "assets_copied": assets_copied, "items": items}

    def files_stamp(self) -> dict[str, tuple[int, int]]:
        """轻量快照：各简报文件的 (mtime_ns, size)，用于 SSE 检测更新。"""
        if not self.items_dir.is_dir():
            return {}
        return {p.stem: st for p in self.items_dir.glob("*.json")
                if not p.name.startswith(".") and (st := _stat(p)) is not None}

    def notes_stamp(self) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """批注库 SQLite 与 WAL 文件的轻量快照，用于 SSE 检测新批注或 AI 回复。"""
        return (_stat(self.db_path), _stat(self.db_path.with_name(self.db_path.name + "-wal")))


def open_briefs_store(root: Path) -> Store:
    """打开简报库的批注 SQLite（与论文共用 Store 表结构，paper="_briefs"）。"""
    path = Path(root) / "annotations.sqlite"
    if storemod.CLI_OPENER is not None:
        return storemod.CLI_OPENER(BriefsPaper(root=Path(root)), path)
    return Store(path, BRIEFS_PAPER_ID)


def actionable_open_notes(notes: list[dict]) -> list[dict]:
    """筛出待 AI 处理的批注与追问（忽略 awaiting_human；有 open 追问的已回复根不重复列出）。"""
    open_children = {
        n["parent_id"] for n in notes
        if n.get("parent_id") is not None and n.get("status") == "open" and n.get("author") == "user"
    }
    return [
        n for n in notes
        if n.get("status") == "open" and not n.get("awaiting_human") and (
            (n.get("parent_id") is None and not (n.get("reply") and n["id"] in open_children))
            or (n.get("parent_id") is not None and n.get("author") == "user")
        )
    ]


def _notes_by_doc(store: Store, allowed: set[str] | None = None) -> dict[str, list[dict]]:
    by_doc: dict[str, list[dict]] = {}
    for note in store.list():
        if allowed is None or note["doc"] in allowed:
            by_doc.setdefault(note["doc"], []).append(note)
    return by_doc


def brief_note_counts(store: Store) -> dict[str, dict[str, int]]:
    """按简报 id 统计未处理（open）与待确认（replied）批注数。"""
    counts: dict[str, dict[str, int]] = {}
    for doc_id, notes in _notes_by_doc(store).items():
        roots = [n for n in notes if not n.get("parent_id") and not (n.get("meta") or {}).get("superseded_by")]
        replied = sum(1 for n in roots if n.get("awaiting_human") or n.get("status") == "replied")
        counts[doc_id] = {"open": len(actionable_open_notes(notes)), "replied": replied, "total": len(roots)}
    return counts


def inbox_for_session(briefs: BriefsStore, store: Store, session: str) -> dict:
    """查某会话名下所有简报上待 AI 处理的批注、决策答复与追问（索引结构，含每条预览与总数）。"""
    sess = validate_session(session)
    owned = briefs.list(session=sess)
    if not owned:
        return {"session": sess, "total": 0, "briefs": []}

    by_doc = _notes_by_doc(store, {b["id"] for b in owned})
    entries, total = [], 0
    for b in owned:
        pending = actionable_open_notes(by_doc.get(b["id"], []))
        if not pending:
            continue
        total += len(pending)
        dec_map = {d["id"]: d for d in (b.get("decisions") or []) if isinstance(d, dict) and d.get("id")}
        items = []
        for n in pending:
            is_dec = n.get("kind") == "decision" and not n.get("parent_id")
            kind = "followup" if n.get("parent_id") else ("decision" if is_dec else "note")
            item: dict = {
                "id": n["id"], "parent_id": n.get("parent_id"), "kind": kind,
                "para_id": n["para_id"], "created_at": n["created_at"],
                "preview": n["text"][:60] + ("…" if len(n["text"]) > 60 else ""),
            }
            if is_dec:
                meta = n.get("meta") or {}
                did = meta.get("decision_id") or (n["para_id"][4:] if n["para_id"].startswith("dec-") else n["para_id"])
                dec = dec_map.get(did) or {}
                item["decision_id"] = did
                item["question"] = meta.get("question") or dec.get("question") or ""
                item["choices"] = list(meta.get("choices") or [])
                if meta.get("comment"):
                    item["comment"] = meta["comment"]
            items.append(item)
        entries.append({"id": b["id"], "title": b.get("title") or b["id"], "state": b.get("state", "running"),
                        "count": len(items), "notes": items})
    return {"session": sess, "total": total, "briefs": entries}


@dataclass
class BriefDoc:
    """简报作为特殊论文 _briefs 下的文档适配对象。"""

    id: str
    name: str
    kind: str = "brief"

    def langs(self) -> list[str]:
        return ["zh"]

    def as_dict(self, base: Path | None = None) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind, "kind_name": "简报",
                "langs": ["zh"], "source": "brief"}


@dataclass
class BriefsPaper:
    """将全局简报库以特殊论文 id="_briefs" 接入 Registry 与 CLI 的 note / reply 命令。"""

    root: Path
    id: str = BRIEFS_PAPER_ID
    name: str = BRIEFS_PAPER_ID
    display_name: str = "简报"
    short: str = "简报"
    is_briefs: bool = True
    settings: dict = field(default_factory=dict)

    @property
    def dir(self) -> Path:
        return self.root

    def state_dir(self, override: Path | None = None) -> Path:
        return self.root

    def docs(self) -> tuple[list[BriefDoc], dict]:
        docs = [BriefDoc(id=b["id"], name=b.get("title") or b["id"]) for b in BriefsStore(self.root).list()]
        return docs, {"declared": True, "errors": []}

    def doc(self, doc_id: str | None = None) -> BriefDoc:
        if doc_id:
            brief = BriefsStore(self.root).get(doc_id)
            return BriefDoc(id=brief["id"], name=brief.get("title") or brief["id"])
        docs, _ = self.docs()
        if not docs:
            raise KeyError("简报库为空")
        return docs[0]


def briefs_paper(cfg=None) -> BriefsPaper:
    return BriefsPaper(root=briefs_dir(cfg))
