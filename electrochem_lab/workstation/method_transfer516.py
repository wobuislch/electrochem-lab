"""Transfer a single identity-free analysis method without applying it to any data."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import hashlib
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from unicodedata import category, normalize
from uuid import uuid4

from ..desktop import project as core
from .comparison_csv_check5121 import _measure_sizes, _stat_stamp, _volume
from .lab_trace import _ordinary, guard_output
from .method_card516 import (
    encode_method_card, method_card_output_path, project_recipe, read_method_card, recipe_sha256,
)
from .raw_export import _publish_new
from .source_copy5_11_3 import _protect_source_locations


_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_SCOPE = frozenset(("project_id", "window", "document", "generation"))
_IMPORT = _SCOPE | {"intent", "recipe", "recipe_sha256", "seal"}
_EXPORT = _IMPORT | {"source_name", "source_workflow_id", "saved_project_sha256", "intent_id"}
AUDIT_EVENT = "明确导入本地纯方法卡"


def _digest(data):
    return sha256(core._dump(data)).hexdigest()


def _seal(data):
    return {**data, "seal": _digest(data)}


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _scope(service):
    return dict(project_id=service.project["id"], window=service.draft_path.name,
                document=id(service.project), generation=service.generation)


def _confirmed(service, token, fields, intent):
    if (not isinstance(token, dict) or set(token) != fields or token["intent"] != intent
            or type(token["generation"]) is not int
            or any(token[k] != value for k, value in _scope(service).items())):
        raise ValueError("方法卡预览已过期或属于另一个工程窗口，请重新选择。")
    try:
        if (not _matches(token["recipe_sha256"], _SHA)
                or token["seal"] != _digest({k: v for k, v in token.items() if k != "seal"})
                or token["recipe_sha256"] != recipe_sha256(token["recipe"])):
            raise ValueError("方法卡预览内容或摘要不一致，请重新选择。")
    except (TypeError, KeyError, OverflowError) as exc:
        raise ValueError("方法卡预览无效，请重新选择。") from exc


def _saved_stamp(path, volume):
    if _volume(path) != volume:
        raise ValueError("正式源工程所在卷发生变化，请重开核对。")
    return _stat_stamp(_ordinary(path).lstat())


def _checked_disk(origin):
    """Verify the explicit formal source bytes without holding the edit lock."""
    try:
        path, expected = origin
        volume = _volume(path)
        stamp = _saved_stamp(path, volume)
        _, actual = _measure_sizes(path, lambda size: 0 < size <= core.MAX_PROJECT_BYTES,
                                   lambda: None, payload_limit=core.MAX_PROJECT_BYTES)
        if actual != expected or _saved_stamp(path, volume) != stamp:
            raise ValueError()
        return path, volume, stamp
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("导出前无法核对正式源工程，文件可能已变化、移走或当前不可读；请重开核对。") from exc


def _still_on_disk(check):
    path, volume, stamp = check
    try:
        if _saved_stamp(path, volume) == stamp:
            return
    except (OSError, ValueError):
        pass
    raise ValueError("正式源工程在核验后已变化，请重开核对。")


def _source(service, name):
    """Use the clean, formally loaded/saved revision, not a pending draft."""
    p = service.project
    origin = getattr(p, "_origin", None)
    if (service.dirty or service.path is None or not isinstance(origin, tuple) or len(origin) != 2
            or Path(service.path) != origin[0] or not _matches(origin[1], _SHA)):
        raise ValueError("请先正式保存源工程，再明确选择其中的分析方法。")
    if not isinstance(name, str) or name not in p["workflows"]:
        raise ValueError("请选择源工程一条确切的已保存方法。")
    wid = p["lab52"]["workflow_ids"].get(name)
    template = p["workflows"][name]
    if not _matches(wid, _ID) or not isinstance(template, dict) or template.get("name") != name:
        raise ValueError("该方法的正式编号或名称不一致。")
    recipe = project_recipe(template)
    return dict(source_name=name, source_workflow_id=wid, saved_project_sha256=origin[1],
                recipe=recipe, recipe_sha256=recipe_sha256(recipe))


def preview_method_export(service, name):
    """Read one recipe in the current stable saved source without altering it."""
    with service._lock:
        token = _seal(dict(intent="export", intent_id=uuid4().hex,
            **_scope(service), **_source(service, name)))
        origin = service.project._origin
    proof = _checked_disk(origin)
    with service._lock:
        _export_confirmed(service, token)
        _still_on_disk(proof)
        return deepcopy(token)


def _export_confirmed(service, token):
    _confirmed(service, token, _EXPORT, "export")
    if (not _matches(token["intent_id"], _ID)
            or token["intent_id"] in getattr(service, "_consumed_method_exports", ())):
        raise ValueError("方法卡导出预览已使用，请重新确认。")
    if any(token[k] != value for k, value in _source(service, token["source_name"]).items()):
        raise ValueError("源方法、正式工程版本或可移交参数已改变，请重新预览。")


def _target(service, selected):
    path = method_card_output_path(selected)
    guard_output(service.project, path)
    _protect_source_locations(service, path)
    return path


def write_method_export(service, token, path):
    """Atomically create one new file; no source project, history or setting changes."""
    token = deepcopy(token)
    with service._lock:
        _export_confirmed(service, token)
        selected = _target(service, path)
        contents = encode_method_card(token["recipe"])
        origin = service.project._origin
    fingerprint = sha256(contents).hexdigest()
    temporary = None
    try:
        with NamedTemporaryFile(mode="wb", dir=selected.parent, prefix=".ecl-method-card-",
                                suffix=".part", delete=False) as fp:
            temporary = Path(fp.name)
            if fp.write(contents) != len(contents):
                raise OSError("方法卡未完整写入暂存文件。")
            fp.flush()
            os.fsync(fp.fileno())
        with temporary.open("rb") as fp:
            if (os.fstat(fp.fileno()).st_size != len(contents)
                    or hashlib.file_digest(fp,"sha256").hexdigest() != fingerprint):
                raise OSError("方法卡暂存未通过字节核验。")
        proof = _checked_disk(origin)
        with service._lock:
            _export_confirmed(service, token)
            _still_on_disk(proof)
            _target(service, selected)
            used = getattr(service, "_consumed_method_exports", None)
            if used is None:
                used = service._consumed_method_exports = set()
            _publish_new(temporary, selected)
            used.add(token["intent_id"])
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return dict(recipe_sha256=token["recipe_sha256"], size_bytes=len(contents),
                file_sha256=fingerprint, filename=selected.name)


def _check_destination_project(service):
    if service.project["datasets"]:
        raise ValueError("请在还没有曲线的目标工程导入方法卡，再用它核对本工程自己的曲线。")


def preview_method_import(service, path):
    """One explicit local read. Confirmation registers this validated snapshot, not the path."""
    with service._lock:
        _check_destination_project(service)
        pinned = _scope(service)
    card = read_method_card(path)
    with service._lock:
        if pinned != _scope(service):
            raise ValueError("读取方法卡期间工程或窗口已变化，请重新选择。")
        _check_destination_project(service)
        return _seal(dict(intent="import", **pinned,
                          recipe=deepcopy(card["recipe"]), recipe_sha256=card["recipe_sha256"]))


def _name(name):
    if not isinstance(name, str):
        raise ValueError("请填写本工程的新方法名称。")
    value = name.strip()
    if not value or len(value) > 120 or any(category(c) in {"Cc","Cf","Cs","Zl","Zp"} for c in value):
        raise ValueError("请填写 1–120 字的本工程方法名称，不使用控制字符。")
    return value


def _key(name):
    return normalize("NFKC", name).casefold()


def _unique_recipe(p, name, digest):
    for alias, existing in p["workflows"].items():
        if _key(alias) == _key(name):
            raise ValueError("本工程已有同名方法，不覆盖，请改名或直接复用。")
        try:
            prior = recipe_sha256(project_recipe(existing))
        except ValueError:
            continue  # disabled legacy recipe is not scientifically equivalent
        if prior == digest:
            raise ValueError("本工程已有完全相同的纯方法内容，请直接复用，不重复登记。")


def commit_method_import(service, token, name):
    """Explicitly register a new local method and ID. The workbench cannot auto-apply it."""
    token = deepcopy(token)
    name = _name(name)
    with service._lock:
        _confirmed(service, token, _IMPORT, "import")
        _check_destination_project(service)
        p = service.project
        digest = token["recipe_sha256"]
        _unique_recipe(p, name, digest)
        # The card has no name or workflow ID. Allocate a new stable local ID
        # for the existing workflow/ELN link and only then expose both maps.
        recipe = deepcopy(token["recipe"])
        template = {"schema":1, "name":name, **recipe}
        if project_recipe(template) != recipe:
            raise ValueError("方法卡不是可移交的标准格式。")
        ids = p["lab52"]["workflow_ids"]
        wid = uuid4().hex
        if wid in ids.values():
            raise ValueError("无法分配唯一的本工程方法编号，未登记。")
        publish = {"workflows": {**p["workflows"], name:template},
                   "lab52": {**p["lab52"], "workflow_ids":{**ids,name:wid}},
                   "history":list(p["history"])}
        service._validate({**p, **publish})
        old = {key:p[key] for key in publish}
        counters = service.generation, service.dirty
        try:
            p.update(publish)
            service._change(AUDIT_EVENT, workflow_name=name, workflow_id=wid, method_card_sha256=digest)
        except BaseException:
            p.update(old)
            service.generation, service.dirty = counters
            raise
        return dict(name=name, workflow_id=wid, recipe_sha256=digest, project_saved=False)
