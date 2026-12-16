"""Scientific gate for handing off one already-recomputed fit to Compare.

No save, export, fit, option changes, inheritance of scientific assertions, or
external reads. A handoff is an unsaved comparison proposal, not publication.
"""
from __future__ import annotations

from copy import deepcopy

from .compare53 import (_PROVENANCE_SCHEMA, _digest, _indexed, _record_id,
                        _source_matches, build_comparison)
from .compare_adapter53 import CompareSource
from .identity_reanalysis59 import _event, _in_scope, _logs, _validate_entries, _was_current
from .reanalysis54 import _check_reproduced, _fit
from .source_anchor55 import _selected_entry


class _ExactPairSource:
    """Read-only detached projection of two already-resolved candidates."""
    comparison_policy = 2

    def __init__(self, project_id, records):
        self.project_id = project_id
        self._records = records

    def comparison_records(self):
        return self._records


def _scope(record):
    return record["run_id"], record["fit_id"]


def _body(report):
    # build_comparison gives every detached preview a fresh nonce. Bind the
    # scientific content instead of pretending the created_at is stable.
    return {k: v for k, v in report.items() if k not in ("id", "created_at", "digest")}


def _selected_receipt(data, incoming):
    rid = incoming["id"]
    matches = [r for r in _logs(data) if r["id"] == rid]
    if len(matches) != 1 or _digest(incoming) != _digest(matches[0]):
        raise ValueError("请选择本工程唯一、成功登记的定向重算回执，不接收未提交或跨项目回执。")
    row = matches[0]
    if (row["project_id"] != data["id"] or
            row["digest"] != _digest({k:v for k,v in row.items() if k != "digest"})):
        raise ValueError("重算回执的工程或摘要不一致。")
    event = _event(data, row["correction_id"])
    later = [e["id"] for e in data["extra58"]["identity_rebinds"] if e["dataset_id"] == row["corrected_dataset_id"]]
    if (not later or later[-1] != event["id"] or event["digest"] != row["correction_digest"]
            or event["dataset_id"] != row["corrected_dataset_id"]
            or event["experiment_id"] != row["record_id"]):
        raise ValueError("重算依据的关联更正已被后续记录更新，或确切身份已无法复核。")
    original = row["source_run_id"], row["source_fit_id"]
    if (not _in_scope(event,*original,row["dataset_ids"]) or not _was_current(event,original[0])
            or original == (row["run_id"],row["fit_id"])):
        raise ValueError("重算回执并非该次更正影响范围中的确切拟合转换。")
    return row, event


def _archived_pair(data, incoming, row, event):
    entry = _selected_entry(data, incoming["entry_id"])
    if _digest(entry) != _digest(incoming):
        raise ValueError("原比较已保存记录与选中编号不一致。")
    snap = entry["snapshot"]
    if (snap["schema"] != _PROVENANCE_SCHEMA or snap["eligibility"] != "publishable"
            or snap["publishable"] is not True
            or not all(s["current"] is True for s in snap["series"])):
        raise ValueError("仅交接保存时可发布且具冻结依据的旧比较；旧版本或诊断记录仅回看。")
    origin = row["source_run_id"], row["source_fit_id"]
    selected = [i for i, s in enumerate(snap["series"]) if _scope(s) == origin]
    if len(selected) != 1:
        raise ValueError("所选重算的原拟合必须是这份旧比较确切的一侧，不能按批名或同数值找替代。")
    index = selected[0]
    old_raw = snap["native_records"][index]
    if (old_raw["fit_hash"] != row["source_fit_sha256"] or
            [s["dataset_id"] for s in old_raw["sources"]] != row["dataset_ids"]):
        raise ValueError("旧比较这一侧的拟合摘要或输入顺序与重算回执不符。")
    # It must actually be a past comparison impacted by this very correction,
    # not one minted beside the same fit after a different correction.
    links = [e for e in event["impact"]["comparisons"] if e["id"] == entry["entry_id"]
             and e["snapshot_id"] == snap["id"] and e["fit_ids"] == [row["source_fit_id"]]]
    if len(links) != 1:
        raise ValueError("该旧比较不在所选更正冻结的确切影响范围内，或两侧均受更正波及。")
    return entry, index


def _confirm_fit_pair(data, row, old_raw, fresh):
    _, old_fit = _fit(data, row["source_run_id"], row["source_fit_id"])
    _, new_fit = _fit(data, row["run_id"], row["fit_id"])
    if (_digest(old_fit) != row["source_fit_sha256"] or _digest(new_fit) != row["fit_sha256"]
            or old_fit["dataset_ids"] != row["dataset_ids"] or new_fit["dataset_ids"] != row["dataset_ids"]
            or fresh["fit_hash"] != row["fit_sha256"]
            or [s["dataset_id"] for s in fresh["sources"]] != row["dataset_ids"]
            or old_fit["model"] != row["model"] or new_fit["model"] != row["model"]):
        raise ValueError("新旧拟合的模型、确切输入序列或不可变摘要与重算回执不符。")
    try:
        _check_reproduced(old_fit,new_fit)
    except ValueError as exc:
        raise ValueError("重算结果的数值、模型、单位或算法未按原拟合复现。") from exc
    if any(_digest(old_raw[k]) != _digest(fresh[k]) for k in
           ("project_id", "analyte", "method", "model", "x_unit", "y_unit",
            "settings", "requested", "weights", "algorithm")):
        raise ValueError("新拟合的分析方法、浓度或响应单位、原窗口和拟合设置不一致。")
    if (row["corrected_dataset_id"] not in row["dataset_ids"]
            or any(s["experiment_id"] != row["record_id"] for s in fresh["sources"])
            or fresh.get("current") is not True):
        raise ValueError("重算的新拟合已不是当前可用结果，或当前实验和更正对象无法确切核对。")


def build_revision_candidate(service, entry, receipt, *, verify=False):
    """Validate a selected pair under the same project lock; detached output.

    report['spec'] is stable across repeated previews. The snapshot id/time
    are only for the transient Compare result. Old warnings are contextual
    historical evidence, not substituted for today's re-evaluated warnings.
    """
    report = dict(usable=False, snapshot=None, series_index=None, historical_warnings=[],
                  blockers=[], spec=None, verified=False)
    with service._lock:
        try:
            data = service.project
            row, event = _selected_receipt(data, receipt)
            old, allowed = _archived_pair(data, entry, row, event)
            snap = old["snapshot"]
            report.update(series_index=allowed, historical_warnings=list(snap["warnings"]))
            opposite = 1 - allowed
            provider = CompareSource(service)
            candidates = _indexed(provider)
            unchanged = snap["series"][opposite]
            counterpart = candidates.get(unchanged["id"])
            if (not counterpart or _scope(counterpart) != _scope(unchanged)
                    or counterpart.get("current") is not True
                    or not _source_matches(provider, unchanged, counterpart, snap["native_records"][opposite])):
                raise ValueError("原比较另一侧不再是确切且有效的原拟合：当前科研来源变化或无法复核，不会自动替换。")
            key = _record_id(dict(project_id=data["id"],run_id=row["run_id"],fit_id=row["fit_id"]))
            fitted = candidates.get(key)
            if not fitted or fitted.get("current") is not True:
                raise ValueError("这条重算回执的新拟合不可作为当前比较对象；不替换为其它拟合。")
            _confirm_fit_pair(data, row, snap["native_records"][allowed], fitted)
            ordered = [counterpart, fitted] if allowed == 1 else [fitted, counterpart]
            keys = [_record_id(item) for item in ordered]
            candidate = build_comparison(_ExactPairSource(data["id"],ordered), keys, reference_id=keys[0],
                                         target_x=snap["target_x"], confirmation="")
            if (candidate["schema"] != _PROVENANCE_SCHEMA or candidate["reference_id"] != keys[0]
                    or [s["id"] for s in candidate["series"]] != keys
                    or candidate["target_x"] != snap["target_x"] or candidate["x_unit"] != snap["x_unit"]
                    or candidate["y_unit"] != snap["y_unit"]):
                raise ValueError("A/B 顺序、参照浓度和响应单位必须保留，不能反转 B−A 或换单位。")
            report["snapshot"] = candidate
            if candidate["blockers"] or candidate["eligibility"] not in ("publishable","draft"):
                report["blockers"] = list(candidate["blockers"]) or ["新配对未通过正常比较资格校验。"]
                return report
            if verify:
                # This path rechecks the receipt's entire frozen proof (including
                # window vectors) plus the current exact two archival fit subsets.
                _validate_entries(data,[row])
                provider.verify_comparison(candidate)
            spec = dict(
                project_id=data["id"], original_entry_id=old["entry_id"], original_entry_digest=old["digest"],
                original_snapshot_id=snap["id"], original_snapshot_digest=snap["digest"],
                receipt_id=row["id"], receipt_digest=row["digest"], correction_id=event["id"],
                series_index=allowed, ids=keys, reference_id=keys[0], target_x=snap["target_x"],
                payload_digest=_digest(_body(candidate)), historical_warnings=list(snap["warnings"]),
            )
            report.update(usable=True, spec=spec, verified=verify is True)
        except (ValueError, OSError) as exc:
            report["snapshot"] = None
            report["blockers"].append(str(exc))
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError):
            report["snapshot"] = None
            report["blockers"].append("旧比较、重算回执或确切拟合的冻结结构缺失，不能交接。")
    return deepcopy(report)
