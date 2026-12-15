"""Scientific eligibility for 5.3.1. No timestamps inferred and no refitting."""
from __future__ import annotations

from .actual_conditions531 import _known_text, validate_evidence

_REPEATS = frozenset({
    "技术重复", "独立样品", "独立制备批次", "独立电极", "独立采集", "同一电极多次测试",
})
_EXPORT_COPIES = frozenset({"同一采集不同导出", "同一曲线不同分析区间"})
_FAILURES = frozenset({"失败", "作废", "已作废", "无效", "已取消", "failed", "invalid"})

def known(value):
    """Use the same localized placeholder rule as explicit condition entry."""
    try:
        _known_text(value, "比较依据")
    except ValueError:
        return False
    return True


def inspected_facts(item, record_id):
    """Return only structured frozen evidence, never copy plan defaults here."""
    if not item or not isinstance(item, dict) or item.get("record_id") != record_id:
        return "unconfirmed", {}
    try:
        validate_evidence(item)
    except ValueError:
        return "unconfirmed", {}
    science = dict(item["values"])
    for field in ("conditions", "protocol"):
        if field in science:
            science[field] = " ".join(science[field].split())
    if "parameters" in science:
        # Row order is not an experimental difference. Keep original evidence
        # separately; do not normalize units, numbers, or name capitalization.
        science["parameters"] = sorted(science["parameters"], key=lambda p: p["name"])
    return item["mode"], science


def _id(row, key):
    return str(row.get(key) or "").strip()


def qualify(a, b):
    """Extra publication gates. Reports and overlays consume this one verdict.

    Diagnostic-only views can load points separately, but there is no unsafe
    export mode. Confirming a design difference is not a waiver of missing
    facts, repeated sources or trackable identities.
    """
    details, review, warnings = [], [], []
    diagnostic = False
    for tag, group in zip("AB", (a, b), strict=True):
        protocols = set()
        for row in group["sources"]:
            dataset = _id(row, "dataset_id")
            where = " / ".join(filter(None, (_id(row, "experiment"), _id(row, "batch"),
                                             _id(row, "acquisition")))) or dataset

            def issue(code, message, *, failure=False):
                nonlocal diagnostic
                diagnostic |= failure
                details.append(dict(code=code, series=tag, dataset_id=dataset,
                                    location=where, message=message))

            if row.get("run_evidence_frozen") is not True:
                issue("historical_evidence", "本次分析未冻结 5.3.1 的实际条件证据；不得事后补作当时事实。")
            for conflict in row.get("planned_conflicts") or []:
                code = "method_conflict" if conflict == "原执行方法" else "condition_conflict"
                issue(code, f"「{conflict}」与启动时计划不同；不能视作已按计划执行，请核对后重算。")
            mode, facts = inspected_facts(row.get("condition_evidence"), _id(row, "experiment_id"))
            if mode not in {"as_planned", "actual"} or mode != row.get("condition_status"):
                issue("condition_pending", "实际条件尚未完整确认，请核对实验记录并重算。")
            method = row.get("actual_protocol")
            method_source = row.get("method_evidence") or {}
            if (not isinstance(method, str) or not known(method) or not facts.get("protocol")
                    or method_source.get("status") != "confirmed"):
                issue("method_pending", "实际采用的实验方法原文缺失或含未确认项。")
            else:
                effective = " ".join(method.split())
                protocols.add(effective)
                recorded = method_source.get("protocol_recorded")
                planned = method_source.get("protocol_planned")
                if facts["protocol"] != effective:
                    issue("method_conflict", "方法确认值与分析采用的方法不一致，请核对后重算。")
                elif known(recorded) and " ".join(recorded.split()) not in {
                        effective, " ".join(planned.split()) if known(planned) else ""}:
                    # A known ELN method different from the startup prefill
                    # contradicts this attestation. Do not let 'as planned'
                    # erase the user's separately recorded pH or protocol.
                    issue("method_conflict", "冻结执行记录的另记方法与已确认方法矛盾，请核对后重算。")
            state = _id(row, "batch_status")
            if state.casefold() in _FAILURES:
                issue("batch_failed", f"制备批次状态为「{state}」；仅供故障复盘。", failure=True)
            elif state != "已完成":
                issue("batch_pending", "制备批次尚未登记为已完成，请核对状态。")
            state = _id(row, "record_status")
            if state.casefold() in _FAILURES:
                issue("experiment_failed", f"实验执行状态为「{state}」；仅供故障复盘。", failure=True)
            elif state not in {"进行中", "已完成", "已归档"}:
                issue("experiment_pending", "执行记录状态待核，不能作普通结果。")
            state = _id(row, "acquisition_status")
            if state.casefold() in _FAILURES:
                issue("acquisition_failed", f"采集状态为「{state}」；仅供故障复盘。", failure=True)
            elif state != "已确认" or row.get("acquisition_confirmed") is not True:
                issue("acquisition_pending", "采集状态未确认。")
            repeat = _id(row, "repeat_kind")
            if repeat in _EXPORT_COPIES:
                issue("repeat_copy", "重复导出或不同选窗不是新采集；请选择可追溯的原代表。")
            elif repeat not in _REPEATS or not known(_id(row, "repeat_id")):
                issue("repeat_pending", f"重复类型或编号未明确（{repeat or '未登记'}）。")
        if len(protocols) > 1:
            review.append(f"{tag} 组的实际方法原文不一致。")
    methods = [{" ".join(r["actual_protocol"].split()) for r in g["sources"]
                if isinstance(r.get("actual_protocol"), str) and known(r["actual_protocol"])}
               for g in (a, b)]
    if methods[0] and methods[1] and methods[0] != methods[1]:
        review.append("两组的实际方法原文不同；仅可在说明有意改变的条件后作描述性对照。")
    if {r["batch_id"] for r in a["sources"] if r["batch_id"]} & {
            r["batch_id"] for r in b["sources"] if r["batch_id"]}:
        warnings.append("同一制备批次内的对照，不计作跨批独立证据。")

    # Keep a clickable result per source, but bound general banner/figure text.
    summary = [f'{d["series"]}：{d["message"]}' for d in details]
    return list(dict.fromkeys(summary)), review, warnings, details, diagnostic

