"""Bound research trail anchors; portable analysis settings are not experiment facts."""
from __future__ import annotations

from copy import deepcopy
import re

from ..desktop import project as project_io, state, units, workflow
from .compare53 import comparison_status, require_publishable
from .compare_adapter53 import CompareSource
from .journal53 import validate_history


def _selected_entry(project, entry_id):
    if not isinstance(entry_id, str) or not entry_id.strip():
        raise ValueError("请明确选中一条已保存的 A / B 比较记录。")
    try:
        rows = [r for r in project["extra53"]["comparisons"] if r.get("entry_id") == entry_id]
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("无法读取本工程已保存的比较记录。") from exc
    if len(rows) != 1:
        raise ValueError("不能由尚未保存或不唯一的比较生成来源链接。")
    validate_history(project["id"], rows)
    return rows[0]


def _version(label, name):
    return label if isinstance(label, str) and re.fullmatch(rf"desktop\.{name}/[1-9][0-9]*", label) else None


def _method(series, native):
    """Freeze only settings with existing schema, stable units and named versions.

    Dataset column maps, workflow labels, evidence text, sample/formulation
    values, source paths, observed/modelled results and IDs never become inputs
    to a new experiment. The workflow ID is a backlink only.
    """
    settings = series.get("settings") or {}
    technique = units.normalize_method(series.get("method"))
    tv = units.normalize(settings.get("window_unit"))
    cx = units.normalize(series.get("native_x_unit"))
    ry = units.normalize(series.get("native_y_unit"))
    analysis_version = _version(settings.get("analysis_algorithm"), "window")
    fit_version = _version(settings.get("fit_algorithm"), "calibration")
    model = series.get("model")
    wid = native.get("workflow_id") or None
    if (tv != "s" or units.dimension(cx) != "concentration" or
            units.dimension(ry) != ({"i-t":"current", "OCP":"voltage"}.get(technique) or "<unknown>")
            or model not in {"linear", "log10"} or settings.get("fit_method") != "ols"
            or settings.get("weighted") is not False
            or not analysis_version or not fit_version
            or (wid is not None and (not isinstance(wid, str) or not re.fullmatch(r"[0-9a-f]{32}", wid)))):
        return None
    try:
        fields = dict(x_unit=tv,y_unit=ry,method=technique)
        # Validator applies the same finite-window, bound-unit and SG rules.
        # Canonicalize away dormant mean/median/SG fields, not effective values.
        options = state._params(workflow._recipe_options(settings["parameters"], fields))
        if (settings.get("window") != [options["start"],options["end"]]
                or settings.get("closed") != options["closed"]):
            return None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return dict(technique=technique, model=model, analysis_version=analysis_version,
                fit_version=fit_version, options=options, time_unit=tv, x_unit=cx, y_unit=ry,
                workflow_id=wid, experiment_method_version=None)


def _anchor(project, entry):
    snapshot = entry["snapshot"]
    series = [dict(role=label, run_id=point["run_id"], fit_id=point["fit_id"],
                   fit_time=point["fit_time"], frozen_method=_method(point, native))
              for label,point,native in zip("AB",snapshot["series"],snapshot["native_records"],strict=True)]
    return dict(schema=1, project_id=project["id"], entry_id=entry["entry_id"],
                entry_digest=entry["digest"], snapshot_id=snapshot["id"],
                snapshot_digest=snapshot["digest"], recorded_at=entry["recorded_at"], series=series)


def validate_source_anchor(project, anchor):
    """Match the immutable historical backlink, even if current use is barred."""
    if not isinstance(anchor, dict) or anchor.get("project_id") != project.get("id"):
        raise ValueError("比较来源链接不属于当前工程。")
    expected = _anchor(project, _selected_entry(project, anchor.get("entry_id")))
    try:
        matches = project_io._dump(anchor) == project_io._dump(expected)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("比较来源链接含不支持的字段或值。") from exc
    if not matches:
        raise ValueError("比较来源、原方法或谱系编号与保存记录不一致。")
    return deepcopy(expected)


def _current_methods(project, anchor):
    """A named recipe's live revision is listed independently of the frozen one."""
    ids = project.get("lab52", {}).get("workflow_ids", {})
    templates = project.get("workflows", {})
    out = []
    for item in anchor["series"]:
        frozen = item["frozen_method"]
        wid = frozen.get("workflow_id") if frozen else None
        line = dict(role=item["role"], workflow_id=wid,
                    status="not_linked" if frozen else "unknown", recipe=None)
        if wid:
            look = [k for k,v in ids.items() if v == wid]
            line["status"] = "unavailable"
            if len(look) == 1 and look[0] in templates:
                try:
                    t = workflow._validated_recipe(templates[look[0]])
                    base = t["fields"]
                    fresh = dict(technique=units.normalize_method(base["method"]), time_unit=base["x_unit"],
                                 y_unit=base["y_unit"], options=state._params(t["analysis"]))
                    if (fresh["technique"] not in {"i-t","OCP"} or fresh["time_unit"] != "s" or
                            units.dimension(fresh["y_unit"]) != {"i-t":"current","OCP":"voltage"}[fresh["technique"]]):
                        out.append(line)
                        continue
                    line.update(status=("same_settings" if all(fresh[k] == frozen[k] for k in fresh)
                                        else "changed_settings"),recipe=fresh)
                except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                    pass
        out.append(line)
    return out


def capture_source(service, entry_id, *, verify=False):
    """Read the selected comparison and optionally recheck its archived input bytes.

    Lightweight preview is not an approval to draft. An actual write path
    calls with verify=True while holding its transaction lock and compares the
    returned anchor; no files outside this project are opened.
    """
    with service._lock:
        project = service.project
        item = _selected_entry(project, entry_id)
        anchor = _anchor(project, item)
        snapshot = item["snapshot"]
        stream = CompareSource(service)
        live = comparison_status(stream,snapshot)
        reasons = []
        status = "current"
        current = live["current"] is True and live["publishable"] is True
        if not current:
            status = "historical"
            reasons = ["比较只保留为历史或研究线索；请先重核并保存新的可发布比较。", *live["warnings"]]
        if any(r["frozen_method"] is None for r in anchor["series"]):
            reasons.append("至少一份冻结拟合缺少可核对的方法、窗口、单位或版本；不猜测或继承。")
            if current:
                status = "method_unavailable"
        verified = False
        if verify and not reasons:
            try:
                require_publishable(stream,snapshot)
            except (ValueError, OSError) as exc:
                reasons.append("无法权威核验原比较的冻结来源：" + str(exc))
                status = "verification_failed"
            else:
                verified = True
        return dict(anchor=anchor, status=status, current=current, can_draft=not reasons,
                    verified=verified, reasons=list(dict.fromkeys(reasons)),
                    current_methods=_current_methods(project, anchor))


def source_link_status(service, anchor, *, verify=False):
    """Recompute eligibility using the selected anchor, not whichever fit is newest."""
    with service._lock:
        validate_source_anchor(service.project, anchor)
        report = capture_source(service,anchor["entry_id"],verify=verify)
        if report["anchor"] != anchor:
            raise ValueError("已保存比较的来源版本发生变化，不能替代旧记录。")
        return report

