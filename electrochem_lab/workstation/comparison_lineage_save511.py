"""Append a linked comparison only on an explicit verified Save."""
from __future__ import annotations

from copy import deepcopy

from .compare_adapter53 import CompareSource
from .compare_revision510 import recheck_comparison_revision_seed
from .identity_reanalysis59 import _logs
from .journal53 import append_entry
from .source_anchor55 import _selected_entry


def _relations(data):
    ext = data.get("extra511")
    if (not isinstance(ext, dict) or set(ext) != {"comparison_revisions"}
            or not isinstance(ext["comparison_revisions"], list)):
        raise ValueError("缺少独立 5.11 的比较来路登记结构。")
    return ext["comparison_revisions"]


def _require_exact_compare(seed, snapshot):
    """The ordinary Build/Save may add new explanations, never replace the approved cohort."""
    if not isinstance(snapshot, dict):
        raise ValueError("请先正常生成并核对一次新的比较。")
    try:
        if (snapshot["schema"] != "ecl.compare.2"
                or snapshot["project_id"] != seed["project_id"]
                or snapshot["reference_id"] != seed["reference_id"]
                or snapshot["target_x"] != seed["target_x"]
                or snapshot["x_unit"] != seed["x_unit"]
                or [r["id"] for r in snapshot["series"]] != seed["ids"]
                or [r["fit_id"] for r in snapshot["series"]] != seed["fit_ids"]):
            raise ValueError("新比较的两侧拟合、参照方向或目标浓度与明确交接不一致。")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("新比较缺少可核对的已选拟合和目标。") from exc


def save_linked_comparison(service, seed, snapshot, notes):
    """Append the child comparison and frozen derivation together, with ordinary science gates."""
    from .comparison_lineage511 import (
        AUDIT_EVENT, lineage_audit_fields, seal_comparison_lineage, validate_comparison_lineages)

    with service._lock:
        data = service.project
        epoch = service.generation
        if (not isinstance(seed, dict) or not isinstance(seed.get("old_entry_id"), str)
                or not isinstance(seed.get("reanalysis_id"), str)):
            raise ValueError("没有同窗已核对的原比较和重算交接。")
        parent, receipt_id = seed["old_entry_id"], seed["reanalysis_id"]
        relations = _relations(data)
        if any((line["parent_entry_id"], line["reanalysis_id"]) == (parent, receipt_id)
               for line in relations):
            raise ValueError("所选原比较和该次重算已明确保存过一条修订，不能重复保存。")
        approved = recheck_comparison_revision_seed(service, seed)
        _require_exact_compare(approved, snapshot)
        # Same path used by ordinary Compare: validates notes, scientific
        # eligibility, current evidence, and both internal archives. Do not call
        # the public save method here: it would append one half prematurely.
        updated = append_entry(CompareSource(service), data["extra53"]["comparisons"],
                               snapshot, notes)
        child = updated[-1]
        staged = dict(data, extra53={**data["extra53"], "comparisons": updated})
        link = seal_comparison_lineage(staged, parent, child, receipt_id)
        staged["extra511"] = {"comparison_revisions": [*relations, link]}
        prior = {key: data[key] for key in ("extra53", "extra511", "history")}
        counters = service.generation, service.dirty
        service._confirm(epoch)
        try:
            data["extra53"] = staged["extra53"]
            data["extra511"] = staged["extra511"]
            # _change appends to history. Keep the live previous list intact
            # so a failure afterward cannot leave a half audit record.
            data["history"] = list(prior["history"])
            service._change(AUDIT_EVENT, **lineage_audit_fields(link))
            validate_comparison_lineages(data)
        except BaseException:
            data.update(prior)
            service.generation, service.dirty = counters
            raise
        return child["entry_id"]


def comparison_lineage(service, entry_id):
    """Read the specific comparison's frozen lineage, not its current publishability."""
    from .comparison_lineage511 import validate_comparison_lineages

    with service._lock:
        p = service.project
        child = _selected_entry(p, entry_id)
        validate_comparison_lineages(p)
        records = _relations(p)
        incoming = next((r for r in records if r["child_entry_id"] == entry_id), None)
        outgoing = [r for r in records if r["parent_entry_id"] == entry_id]
        parent = reanalysis = None
        if incoming:
            parent = _selected_entry(p, incoming["parent_entry_id"])
            reanalysis = next(r for r in _logs(p) if r["id"] == incoming["reanalysis_id"])
        return deepcopy(dict(entry_id=entry_id, status="linked" if incoming else "unrecorded",
                             incoming=incoming, outgoing=outgoing, parent=parent, child=child,
                             reanalysis=reanalysis))
