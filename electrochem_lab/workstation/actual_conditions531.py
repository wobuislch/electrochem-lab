"""Explicit local attestations of experimental conditions. No 5.2/5.3 promotion."""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
import math
import re
from unicodedata import category, normalize
from uuid import uuid4

from ..desktop import project as core
from .lab_records import record_view

MODES = {"as_planned": "明确按计划执行", "actual": "确认实际条件", "partial": "部分确认"}
FIELDS = frozenset({"conditions", "parameters", "protocol"})
_EVIDENCE = frozenset({"schema", "evidence_id", "record_id", "mode", "values", "actor",
                      "reason", "confirmed_utc", "plan_id", "plan_fingerprint"})
_UNKNOWN = re.compile(
    r"未知|待核|待确认|未确认|不详|待补|待录|待定|待测|未测得|缺失"
    r"|未(?:录入|记录|填写|测量|测定|测试|登记|提供|知晓)"
    r"|\b(?:unknown|unconfirmed|pending|missing|tbd|todo|null|none|undefined|nan|inf|infinity)\b"
    r"|(?<!\w)n\s*/\s*a(?!\w)|[?？]",
    re.IGNORECASE,
)
_PLAN_FACTS = ("id", "updated_utc", "conditions", "parameters", "method")
_MAX_PARAMETERS = 100


def _known_text(value, label, limit=4000, *, multiline=False):
    clean = _plain(value, label, limit, multiline=multiline)
    checked = normalize("NFKC", clean)
    if not checked or not any(ch.isalnum() for ch in checked) or _UNKNOWN.search(checked):
        raise ValueError(f"{label}不是明确事实。请移除占位词或只登记已确认部分。")
    return clean


def _plain(value, label, limit, *, multiline=False):
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f"{label}须为不超过 {limit} 字符的文本。")
    # Retain scientific notation, ordinary Unicode and line breaks in prose,
    # reject NUL, bidi overrides, zero-width format controls and lone surrogates.
    allowed = "\r\n\t" if multiline else ""
    if any(category(ch) in {"Cc", "Cf", "Cs"} and ch not in allowed for ch in value):
        raise ValueError(f"{label}包含不可见控制字符。")
    return value.strip()


def _named_facts(values):
    if not isinstance(values, dict) or values.keys() - FIELDS:
        raise ValueError("实际证据仅支持条件、实际方法及明确的参数项。")
    result = {}
    for key, label in (("conditions", "条件记录"), ("protocol", "实际方法")):
        if key in values:
            result[key] = _known_text(values[key], label, multiline=True)
    parameters = values.get("parameters", [])
    if not isinstance(parameters, list) or len(parameters) > _MAX_PARAMETERS:
        raise ValueError(f"参数须为结构化列表，最多 {_MAX_PARAMETERS} 项。")
    names, entries = set(), []
    for entry in parameters:
        if not isinstance(entry, dict) or entry.keys() - {"name", "value", "unit"}:
            raise ValueError("参数须分别填写名称、值和单位（如适用）。")
        name = _known_text(entry.get("name"), "参数名称", 80)
        # Keep T and t distinct. Do not treat Na or nA as missing-value tokens.
        key = normalize("NFKC", name)
        if key in names:
            raise ValueError(f"参数 {name} 重复，请逐项核对。")
        names.add(key)
        value = entry.get("value")
        if type(value) is int or type(value) is float and math.isfinite(value):
            value = str(value)
        val = _known_text(value, f"{name} 的值", 160)
        unit = entry.get("unit", "")
        if unit != "":
            unit = _known_text(unit, f"{name} 的单位", 24)
        entries.append(dict(name=name, value=val, unit=unit))
    if entries:
        result["parameters"] = entries
    if "conditions" not in result and "parameters" not in result:
        raise ValueError("实际条件或至少一个可核参数为必填项。只填实验方法不够。")
    return result


def _plan_binding(record):
    pid = record.get("plan_id") or ""
    snap = record.get("planned_snapshot")
    if not pid and snap is None:
        return ("", "", {})
    if not isinstance(pid, str) or not pid or not isinstance(snap, dict) or snap.get("id") != pid:
        raise ValueError("启动时的计划与实验关联不一致。不能确认。")
    fingerprint = sha256(core._dump({k: snap.get(k) for k in _PLAN_FACTS})).hexdigest()
    return pid, fingerprint, snap


def _planned_values(plan):
    values = {k: plan[k] for k in ("conditions", "parameters") if plan.get(k) not in ("", None, [])}
    if plan.get("method") not in ("", None):
        values["protocol"] = plan["method"]
    if isinstance(values.get("parameters"), list):
        values["parameters"] = [
            {k: row[k] for k in ("name", "value", "unit") if k in row}
            if isinstance(row, dict) else row for row in values["parameters"]
        ]
    return _named_facts(values)


def planned_conflicts(record, plan):
    """Known divergence in the *written* execution metadata needs adjudication.

    Old text is not confirmed actual evidence. It can nevertheless contradict an
    attestation of following the plan. Normalize only harmless whitespace and
    Unicode, not case, units or scientific meaning. A conservative difference
    needs the explicit actual/partial path, not automatic replacement.
    """
    conflicts = []
    def lexical(value):
        return normalize("NFKC", " ".join(str(value).split()))

    for actual, planned, label in (("conditions", "conditions", "原执行条件"),
                                   ("protocol", "method", "原执行方法")):
        existing = record.get(actual)
        if existing not in (None, "") and lexical(existing) != lexical(plan.get(planned) or ""):
            conflicts.append(label)
    params = record.get("parameters") or []
    baseline = plan.get("parameters") or []
    if params and params != baseline:
        try:
            def param_key(rows):
                exact = _named_facts({"parameters": rows})["parameters"] if rows else ()
                return sorted((lexical(r["name"]), lexical(r["value"]), lexical(r["unit"])) for r in exact)
            if param_key(params) != param_key(baseline):
                conflicts.append("原执行参数")
        except (KeyError, TypeError, ValueError):
            conflicts.append("原执行参数")
    return tuple(conflicts)


def _complete(values, plan):
    # An actual confirmation cannot omit a condition or the name of a factor
    # listed in the frozen plan. Free prose cannot establish semantic coverage:
    # the user, rather than this validator, confirms what the text means.
    if plan.get("conditions") and "conditions" not in values:
        raise ValueError("原计划有文字条件。请确认对应实际内容，或选择「部分确认」。")
    planned = plan.get("parameters", [])
    if not isinstance(planned, list):
        raise ValueError("计划参数格式不明，请核对。")
    need = set()
    for row in planned:
        if isinstance(row, dict):
            name = row.get("name")
            if isinstance(name, str) and name.strip():
                need.add(normalize("NFKC", name.strip()))
    have = {normalize("NFKC", row["name"]) for row in values.get("parameters", ())}
    if need - have:
        raise ValueError("以下计划参数仍未给出实际记录：" + "、".join(sorted(need - have))
                         + "。可选择「部分确认」。")


def validate_evidence(evidence, record=None):
    """Validate an attestation, or return None for explicitly absent evidence.

    With a record, confirm binding to its immutable start-plan snapshot. Historic
    runs without the live record can validate shape; their caller separately
    validates provenance and the frozen run envelope. No repairs or coercion.
    """
    if evidence is None:
        return None
    if not isinstance(evidence, dict) or evidence.keys() != _EVIDENCE:
        raise ValueError("实际条件证据字段缺失或不支持。")
    item = evidence
    if type(item["schema"]) is not int or item["schema"] != 1:
        raise ValueError("实际条件证据版本不支持。")
    mode = item["mode"]
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("未选择明确的确认方式。")
    if not re.fullmatch(r"[0-9a-f]{32}", _plain(item["evidence_id"], "证据编号", 32)) or len(item["evidence_id"]) != 32:
        raise ValueError("实际条件证据编号失效。")
    if not item["record_id"] or _plain(item["record_id"], "实验编号", 120) != item["record_id"]:
        raise ValueError("实际条件未绑定明确实验。")
    stamp = _plain(item["confirmed_utc"], "确认时间", 64)
    try:
        dt = datetime.fromisoformat(stamp)
    except ValueError as exc:
        raise ValueError("实际条件确认时间不可解析。") from exc
    if (dt.utcoffset() != timedelta(0) or stamp != item["confirmed_utc"]
            or dt.isoformat(timespec="microseconds") != stamp):
        raise ValueError("实际条件确认时间必须为带 UTC 偏移的时间。")
    for key, label, size in (("actor", "确认人", 80), ("reason", "依据与说明", 2000)):
        raw = item[key]
        cleaned = (_known_text(raw, label, size) if key == "actor" else _plain(raw, label, size, multiline=True))
        if (not any(ch.isalnum() for ch in cleaned) or cleaned != raw
                or _UNKNOWN.fullmatch(normalize("NFKC", cleaned))):
            raise ValueError(f"{label}须明确填写。")
    pid = _plain(item["plan_id"], "计划编号", 120)
    fingerprint = _plain(item["plan_fingerprint"], "计划摘要", 64)
    if (pid != item["plan_id"] or fingerprint != item["plan_fingerprint"]
            or bool(pid) != bool(fingerprint)
            or fingerprint and not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
            or mode == "as_planned" and not pid):
        raise ValueError("计划编号与冻结摘要不匹配。")
    values = _named_facts(item["values"])
    if values != item["values"]:
        raise ValueError("实际条件证据的表示不是规范格式。")
    if record is not None:
        current = _plan_binding(record)
        if item["record_id"] != record.get("id") or (pid, fingerprint) != current[:2]:
            raise ValueError("实际条件证据不属于该实验和启动计划版本。")
        if mode == "as_planned" and values != _planned_values(current[2]):
            raise ValueError("按计划确认的值必须来自该实验的冻结计划。")
        if mode == "actual":
            _complete(values, current[2])
    return evidence


def build_evidence(project, record_id, mode, values, *, actor, reason):
    """Callable only for an explicit user action, never from start/open/import."""
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("请选择确认方式。")
    record = record_view(project, record_id)
    pid, fingerprint, plan = _plan_binding(record)
    if mode == "as_planned":
        if not pid:
            raise ValueError("该实验没有冻结计划，不能按计划确认。")
        if values is not None and (not isinstance(values, dict) or values):
            raise ValueError("按计划确认不接收另填的值。若执行有变，请确认实际条件。")
        conflicts = planned_conflicts(record, plan)
        if conflicts:
            raise ValueError("原执行记录和启动计划的文字有差异：" + "、".join(conflicts)
                             + "。不能确认按计划执行，请核对后登记实际或部分条件。")
        facts = _planned_values(plan)
    else:
        facts = _named_facts(values)
    evidence = dict(schema=1, evidence_id=uuid4().hex, record_id=record["id"], mode=mode,
                    values=facts, actor=_known_text(actor, "确认人", 80),
                    reason=_plain(reason, "依据与说明", 2000, multiline=True), confirmed_utc=core._now(),
                    plan_id=pid, plan_fingerprint=fingerprint)
    return validate_evidence(evidence, record)
