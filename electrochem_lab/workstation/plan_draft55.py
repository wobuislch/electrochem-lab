"""Turn a selected open research task into one independent next-plan draft."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import math
import re
from types import SimpleNamespace
from unicodedata import normalize
from uuid import uuid4

from ..desktop import project as core
from .actual_conditions531 import _plain
from .lab_records import LabRecords, _validate_row


_INITIAL = frozenset({"name", "purpose", "conditions", "parameters", "method", "status"})
_PROPOSAL = frozenset({"project_id", "note_id", "task_id", "task_revision_id", "source_anchor",
                       "initial", "method_version", "token"})
_DRAFT = frozenset({"id", "project_id", "note_id", "task_id", "plan_id", "source_anchor",
                    "initial", "method_version", "created_at", "digest"})
_PARAMETERS = frozenset({"name", "value", "unit"})
_DEFAULT_NAME = "后续实验计划草稿"
_PATH = re.compile(
    r"[a-z]:[\\/]|\\\\[^\\]+\\|[a-z][a-z0-9+.-]*://|"
    r"(?:^|[\s'\"(（=])(?:/[^/\s]+/|\.{1,2}[\\/])|"
    r"(?:\b|(?<!\w))[^/\s\\]+[\\/][^\s\\/]+\.(?:csv|txt|ecl\d*|xlsx?|opju?|bin)(?!\w)",
    re.IGNORECASE,
)
_ID = re.compile(r"[0-9a-f]{32}", re.IGNORECASE)
_ID_FIELD = re.compile(
    r"(?:(?:sample|electrode|batch|acquisition|dataset|figure|run|fit|file|source)[ _.-]*"
    r"(?:id|uid|code|path|filename|file[ _-]*name|number|no)(?![a-z])|"
    r"(?:样品|电极|制备批次|批次|采集|数据集|运行|拟合|标曲)[ _-]*(?:编号|标识|号码|ID)|"
    r"(?:文件路径|原始文件|数据路径|导出路径|绝对路径)|"
    r"(?:实际值|实际条件|实际参数|实际方法|结论|observed|conclusion|actual[ _-]*(?:value|conditions?|parameters?|protocol)))",
    re.IGNORECASE,
)


def _digest(value):
    return sha256(core._dump(value)).hexdigest()


def _text(value, label, limit, *, required=False, multiline=False):
    out = _plain(value, label, limit, multiline=multiline)
    check = normalize("NFKC", out)
    if required and not any(ch.isalnum() for ch in check):
        raise ValueError(f"{label}须明确填写。")
    if _PATH.search(check):
        raise ValueError(f"{label}不能写入文件路径或网址；原比较由内部来源链接回查。")
    # Raw object IDs are not plan values. An ordinary science notation (e.g.
    # Ag/AgCl, mA/cm²) or the prose 'compare A and B' is not an identity link.
    if re.search(r"(?i)(?<![0-9a-f])[0-9a-f]{32,64}(?![0-9a-f])", check):
        raise ValueError(f"{label}不能复制旧对象 ID 或来源摘要。")
    return out


def _initial(*, name, question, conditions, parameters, method, method_version):
    name = _text(name, "新计划名称", 120) or _DEFAULT_NAME
    purpose = _text(question, "待验证的研究问题", 4000, required=True, multiline=True)
    conditions = _text(conditions, "计划条件", 4000, multiline=True)
    method = _text(method, "计划方法", 240)
    version = _text(method_version, "计划方法版本", 120)
    if bool(method) != bool(version):
        raise ValueError("请同时明确填写计划方法和方法版本，或均留空。")
    if parameters is None:
        parameters = []
    if not isinstance(parameters, list) or len(parameters) > 100:
        raise ValueError("计划参数须按名称、拟用值、单位逐项填写，至多 100 项。")
    output, seen = [], set()
    for row in parameters:
        if not isinstance(row, dict) or "name" not in row or row.keys() - _PARAMETERS:
            raise ValueError("计划参数仅允许名称、拟用值和单位，不能携带旧身份或实际值字段。")
        label = _text(row["name"], "计划参数名称", 80, required=True)
        key = normalize("NFKC", label)
        if key in seen:
            raise ValueError(f"计划参数名称重复：{label}。")
        if _ID_FIELD.search(key):
            raise ValueError(f"{label}不是可带入的计划参数。请勿填写旧身份、实际条件或结论。")
        seen.add(key)
        value = row.get("value", "")
        if value is None:
            value = ""
        if isinstance(value, str):
            value = _text(value, "参数拟用值", 160)
        elif type(value) is not int and not (type(value) is float and math.isfinite(value)):
            raise ValueError("参数拟用值须为文本、有限数值或明确留空。")
        unit = _text(row.get("unit", ""), "参数单位", 24)
        output.append(dict(name=label, value=value, unit=unit))
    result = dict(name=name, purpose=purpose, conditions=conditions, parameters=output,
                  method=method, status="已计划")
    _validate_row("plan", dict(result, id="尚未创建"))
    return result, version


def _recipe(initial, version):
    if not isinstance(initial, dict) or initial.keys() != _INITIAL:
        raise ValueError("计划草稿包含未获允许的来源字段。")
    return dict(name=initial["name"], question=initial["purpose"], conditions=initial["conditions"],
                parameters=initial["parameters"], method=initial["method"], method_version=version)


def _resolve(project, task_id, *, include_transfers=True):
    from .research_notes55 import resolve_research_task

    if not isinstance(task_id, str) or not _ID.fullmatch(task_id):
        raise ValueError("请选择本工程内具有稳定标识的研究待验证项。")
    result = resolve_research_task(project, task_id, include_transfers=include_transfers)
    if not result or result["task"]["id"] != task_id:
        raise ValueError("该研究待验证项已不存在于当前工程。")
    return result


def _proposal(service, task_id, initial, version, *, verify):
    from .source_anchor55 import capture_source

    project = service.project
    picked = _resolve(project, task_id)
    if picked["state"] != "open":
        raise ValueError("该研究待验证项已处理；不会再次生成计划。")
    note = picked["note"]
    anchor = note["source_anchor"]
    bound = capture_source(service, anchor["entry_id"], verify=verify)
    if bound["anchor"] != anchor:
        raise ValueError("原比较来源的稳定标识或摘要已变；请重新核对。")
    if bound["can_draft"] is not True or (verify and bound.get("verified") is not True):
        reasons = "；".join(str(x) for x in bound.get("reasons", ()))
        raise ValueError("原比较当前不能作为生成计划的来源。"
                         + (" " + reasons if reasons else ""))
    data = dict(project_id=project["id"], task_id=task_id, note_id=note["id"],
                task_revision_id=picked["revision_id"], source_anchor=deepcopy(anchor),
                initial=initial, method_version=version)
    return {**data, "token": _digest(data)}


def preview_plan_draft(service, task_id, *, name="", question, conditions="", parameters=None,
                       method="", method_version=""):
    """A view only. No chosen old assay facts are copied, and no plan exists yet."""
    initial, version = _initial(name=name, question=question, conditions=conditions,
                                parameters=parameters, method=method, method_version=method_version)
    with service._lock:
        return _proposal(service, task_id, initial, version, verify=False)


def commit_plan_draft(service, proposal):
    """Revalidate current authority and publish one plan and one backlink together."""
    with service._lock:
        if not isinstance(proposal, dict) or proposal.keys() != _PROPOSAL:
            raise ValueError("计划预览不完整，请重新预览。")
        p = service.project
        if proposal["project_id"] != p["id"]:
            raise ValueError("当前工程已切换，未创建计划。")
        proposal = deepcopy(proposal)
        initial, version = _initial(**_recipe(proposal["initial"], proposal["method_version"]))
        expected = _proposal(service, proposal["task_id"], initial, version, verify=False)
        if expected != proposal:
            raise ValueError("预览、研究待验证项或原比较已变化，请重新预览。")
        # Only the authoritative consent path checks referenced internal
        # archives; inspection and open/reopen do not read external originals.
        if _proposal(service, proposal["task_id"], initial, version, verify=True) != expected:
            raise ValueError("原比较依据更新，请重新预览。")

        lab = {**p["lab52"], "plans": dict(p["lab52"]["plans"])}
        staged = {**p, "lab52": lab}
        # Use the native plan validator, never duplicate project or point arrays.
        proxy = SimpleNamespace(project=staged, _lock=service._lock, _change=lambda *a, **kw: None)
        plan_id = LabRecords(proxy).save("plan", initial)
        event = dict(id=uuid4().hex, project_id=p["id"], plan_id=plan_id, note_id=expected["note_id"],
                     task_id=expected["task_id"], source_anchor=deepcopy(expected["source_anchor"]),
                     initial=deepcopy(initial), method_version=version, created_at=core._now())
        event["digest"] = _digest(event)
        ext = p["extra55"]
        revised = {**ext, "plan_drafts": [*ext["plan_drafts"], event]}
        staged["extra55"] = revised
        validate_plan_drafts(staged)

        p["lab52"] = lab
        p["extra55"] = revised
        service._change("由研究待验证项创建空计划草稿", kind="plan", object_id=plan_id,
                        draft_id=event["id"], study_task_id=event["task_id"])
        return plan_id


def validate_plan_drafts(project):
    """Validate immutable lesson→task→plan links without re-evaluating old science."""
    from .source_anchor55 import validate_source_anchor

    drafts = project["extra55"].get("plan_drafts")
    if not isinstance(drafts, list):
        raise ValueError("缺少后续计划草稿的来源登记。")
    plan_ids, task_ids, events = set(), set(), set()
    for row in drafts:
        if not isinstance(row, dict) or row.keys() != _DRAFT:
            raise ValueError("后续计划的来源记录不完整。")
        if (row["project_id"] != project["id"] or any(
                not isinstance(row[k], str) or not _ID.fullmatch(row[k])
                for k in ("id", "note_id", "task_id", "plan_id"))
                or row["plan_id"] in plan_ids or row["task_id"] in task_ids or row["id"] in events):
            raise ValueError("后续计划关联重复、跨项目或标识无效。")
        if row["plan_id"] not in project["lab52"]["plans"]:
            raise ValueError("不能删除已与研究待验证项关联的后续计划；可将计划标为取消。")
        plan_ids.add(row["plan_id"])
        task_ids.add(row["task_id"])
        events.add(row["id"])
        try:
            at = datetime.fromisoformat(row["created_at"])
        except (ValueError, TypeError) as exc:
            raise ValueError("创建后续计划的审计时间无效。") from exc
        if at.utcoffset() != timedelta(0):
            raise ValueError("创建后续计划的审计时间必须保留 UTC。")
        if row["digest"] != _digest({k: v for k, v in row.items() if k != "digest"}):
            raise ValueError("后续计划的冻结来源摘要不一致。")
        clean, version = _initial(**_recipe(row["initial"], row["method_version"]))
        if clean != row["initial"] or version != row["method_version"]:
            raise ValueError("后续计划初始快照不是许可字段格式。")
        selected = _resolve(project, row["task_id"], include_transfers=False)
        note = selected["note"]
        if (selected["state"] != "open" or note["id"] != row["note_id"]
                or note["source_anchor"] != row["source_anchor"]):
            raise ValueError("后续计划不再能匹配创建时的研究待验证项和原比较。")
        validate_source_anchor(project, row["source_anchor"])


def source_for_plan(project, plan_id):
    """Return historical creation/source data, distinct from the editable current plan."""
    if plan_id not in project["lab52"]["plans"]:
        return None
    row = next((d for d in project["extra55"]["plan_drafts"] if d["plan_id"] == plan_id), None)
    if row is None:
        return None
    from .source_anchor55 import validate_source_anchor

    validate_source_anchor(project, row["source_anchor"])
    linked = _resolve(project, row["task_id"])
    if (linked["state"] != "converted" or linked["plan_id"] != plan_id
            or linked["note"]["id"] != row["note_id"]):
        raise ValueError("后续计划的来源待办或当前计划 ID 不匹配。")
    live = project["lab52"]["plans"][plan_id]
    current = {k: v for k, v in live.items() if k not in {"id", "created_utc", "updated_utc"}}
    return dict(deepcopy(row), task_state=linked["state"], current_edited=current != row["initial"])
