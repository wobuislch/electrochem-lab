"""Read-only 5.10 handoff: a selected saved comparison and exact repaired fit."""
from __future__ import annotations

from copy import deepcopy
import re

from .identity_reanalysis59 import _logs, _seal, validate_identity_reanalyses
from .source_anchor55 import _selected_entry


_ID = re.compile(r"[0-9a-f]{32}")
_SCHEMA = "ecl.compare.2"
_FIELDS = (
    "id", "run_id", "fit_id", "label", "experiment", "batch", "model", "native_x_unit",
    "native_y_unit", "current", "source_digest",
)
_NOTICE = ("只向普通比较传递精确拟合、参照顺序和原目标浓度。"
           "不会沿用旧确认、备注或标题；不会保存、发布或导出。")


def _receipt(data, reanalysis_id):
    if not isinstance(reanalysis_id, str) or not _ID.fullmatch(reanalysis_id):
        raise ValueError("请明确选择本工程一份已登记的关联更正重算。")
    hits = [r for r in _logs(data) if r["id"] == reanalysis_id]
    if len(hits) != 1 or hits[0]["project_id"] != data["id"]:
        raise ValueError("这份重算登记不属于当前工程，不能换用最近拟合。")
    validate_identity_reanalyses(data)
    return hits[0]


def _old_roles(snapshot, receipt):
    if snapshot.get("schema") != _SCHEMA:
        return []
    return [i for i, series in enumerate(snapshot["series"])
            if (series["run_id"], series["fit_id"]) ==
               (receipt["source_run_id"], receipt["source_fit_id"])]


def _series(snapshot):
    return [] if snapshot is None else [
        dict(role=role, **{k: side[k] for k in _FIELDS})
        for role, side in zip("AB", snapshot["series"], strict=True)
    ]


def _proposal(service, receipt, entry, *, verify=False):
    from .compare_revision_policy510 import build_revision_candidate

    old = entry["snapshot"]
    roles = _old_roles(old, receipt)
    if len(roles) != 1:
        raise ValueError("请选择冻结的一条 v2 比较，且其中恰有一侧是这次重算的原拟合。")
    if old["project_id"] != service.project["id"] or old["reference_id"] != old["series"][0]["id"]:
        raise ValueError("原比较项目或参照组身份不一致。")
    index, = roles
    report = build_revision_candidate(service, entry, receipt, verify=verify)
    if verify and report["usable"] is True and report.get("verified") is not True:
        raise ValueError("两侧已有拟合的工程内归档没有完成复核。")
    new = report["snapshot"]
    blockers = list(dict.fromkeys(report["blockers"]))
    can_open = report["usable"] is True and not blockers and new is not None
    new_side = _series(new) if new is not None else []
    if new is not None:
        # The handoff cannot retarget stale group IDs, swap A/B, normalize again,
        # import notes, or infer a different target from the new overlap.
        if (report["series_index"] != index or len(new_side) != 2
                or new["project_id"] != service.project["id"]
                or new["reference_id"] != new_side[0]["id"]
                or (new["target_x"], new["x_unit"]) != (old["target_x"], old["x_unit"])
                or new["confirmation"]
                or (new_side[index]["run_id"], new_side[index]["fit_id"]) !=
                   (receipt["run_id"], receipt["fit_id"])
                or (new_side[1-index]["run_id"], new_side[1-index]["fit_id"], new_side[1-index]["id"]) !=
                   (old["series"][1-index]["run_id"], old["series"][1-index]["fit_id"], old["series"][1-index]["id"])):
            raise ValueError("新比较候选与指定替换侧、另一侧或原比较口径不一致。")
    return _seal(dict(
        schema=1, project_id=service.project["id"], reanalysis_id=receipt["id"],
        reanalysis_digest=receipt["digest"], old_entry_id=entry["entry_id"], old_entry_digest=entry["digest"],
        old_snapshot_id=old["id"], old_snapshot_digest=old["digest"], old_title=old["title"],
        old_recorded_at=entry["recorded_at"], replaced_role="AB"[index], old_series=_series(old), new_series=new_side,
        verification_scope_digest=(report.get("spec") or {}).get("payload_digest"),
        target_x=old["target_x"], x_unit=old["x_unit"], blockers=blockers,
        warnings=list(dict.fromkeys((new["warnings"] if new else []) + [_NOTICE])),
        historical_warnings=list(dict.fromkeys(report["historical_warnings"])),
        requires_confirmation=bool(new and new["requires_confirmation"]),
        can_open=can_open, generation=service.generation, window_key=service.draft_path.name,
    ))


def comparison_revision_candidates(service, reanalysis_id):
    """Exact compatible historical parents only; this does not select or open one."""
    with service._lock:
        p = service.project
        receipt = _receipt(p, reanalysis_id)
        return [_proposal(service, receipt, _selected_entry(p, row["entry_id"]))
                for row in p["extra53"]["comparisons"]
                if len(_old_roles(row.get("snapshot", {}), receipt)) == 1]


def preview_comparison_revision(service, reanalysis_id, old_entry_id):
    """Lightweight intent preview; source archive bytes are checked at handoff only."""
    with service._lock:
        p = service.project
        receipt = _receipt(p, reanalysis_id)
        return _proposal(service, receipt, _selected_entry(p, old_entry_id))


def _seed(proposal):
    a, b = proposal["new_series"]
    return _seal(dict(ids=[a["id"], b["id"]], reference_id=a["id"], target_x=proposal["target_x"],
                      x_unit=proposal["x_unit"], source_entry_id=proposal["old_entry_id"],
                      old_entry_id=proposal["old_entry_id"], reanalysis_id=proposal["reanalysis_id"],
                      fit_ids=[a["fit_id"], b["fit_id"]], project_id=proposal["project_id"],
                      generation=proposal["generation"], window_key=proposal["window_key"],
                      proposal_digest=proposal["digest"],
                      requires_confirmation=proposal["requires_confirmation"], verified=True))


def resolve_comparison_revision(service, proposal):
    """Return a verified seed for normal Compare, without building a saved comparison."""
    if not isinstance(proposal, dict) or not all(isinstance(proposal.get(k), str)
                                                 for k in ("reanalysis_id", "old_entry_id")):
        raise ValueError("请选择合法的比较交接预览。")
    with service._lock:
        p = service.project
        receipt = _receipt(p, proposal["reanalysis_id"])
        entry = _selected_entry(p, proposal["old_entry_id"])
        expected = _proposal(service, receipt, entry)
        if proposal != expected:
            raise ValueError("比较交接预览已修改、已过期或来自另一窗口，请重新核对。")
        if expected["can_open"] is not True:
            raise ValueError("；".join(expected["blockers"]) or "请选择两侧证据都符合的确切旧比较。")
        verified = _proposal(service, receipt, entry, verify=True)
        if verified["can_open"] is not True:
            raise ValueError("；".join(verified["blockers"]) or "工程内证据未核实，未进入新比较。")
        if expected != verified:
            raise ValueError("比较的输入或科研状态已变化，请重新预览。")
        return _seed(expected)


def recheck_comparison_revision_seed(service, seed):
    """Recheck exact identity after modal handoff, without re-reading archives.

    This metadata-only guard does not authorize publication. Normal Compare
    still rechecks its full science and archive for any save or export.
    """
    if not isinstance(seed, dict) or not all(isinstance(seed.get(k), str)
                                             for k in ("reanalysis_id", "old_entry_id")):
        raise ValueError("需要同一窗口刚核对的比较交接。")
    with service._lock:
        current = preview_comparison_revision(service, seed["reanalysis_id"], seed["old_entry_id"])
        if not current["can_open"] or seed != _seed(current):
            raise ValueError("已核对的目标或窗口状态已变化，请从原回执重新核对。")
        return deepcopy(seed)
