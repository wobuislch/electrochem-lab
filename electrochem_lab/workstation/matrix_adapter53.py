"""5.3 adapter for a 5.2 frozen ELN matrix.

A row address is valid ONLY under the hash of an immutable execution snapshot.
The plan editor's live order, current label and acquisition sequence are never
used. No edges appear in history before explicit confirmation.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace

from ..desktop import project as core
from . import lab_records as lab
from .workflow521 import MatrixContext, commit, current, is_cancelled


def _digest(value):
    return sha256(core._dump(value)).hexdigest()


def _text(v):
    return "" if v is None else str(v)


def _caption(row):
    return " · ".join(x for x in (row.get("code"), row.get("name")) if x)


def _matrix_rows(project, experiment_id):
    record = project["lab52"]["records"].get(experiment_id, {})
    plan = record.get("planned_snapshot")
    if not isinstance(plan, dict) or not plan.get("id") or plan.get("id") != record.get("plan_id"):
        raise ValueError("请先从计划开始实验，再按启动时的矩阵登记样品。")
    lab._matrix(plan)
    if not plan.get("matrix"):
        raise ValueError("本次执行的计划快照没有矩阵行；不引用后来修改的计划。")
    version = _digest(plan)
    units = {v["name"]: v.get("unit", "") for v in plan.get("variables", [])}
    rows = []
    for slot, src in enumerate(plan["matrix"]):
        # A path inside versioned, immutable JSON disambiguates even identical
        # rows. Reordering the live plan cannot affect this key. If someone
        # edits the frozen JSON itself, stored references fail validation.
        row_id = _digest([project["id"], plan["id"], version, "matrix", slot])
        parts = [f"{k}={_text(v) or '待填'} {units.get(k, '')}".strip()
                 for k, v in sorted(src.get("levels", {}).items())]
        if src.get("replicate") not in ("", None):
            parts.append("计划重复 " + str(src["replicate"]))
        rows.append(dict(row_id=row_id, planned_code=_text(src.get("sample_code")),
                         group=_text(src.get("group")), detail=" · ".join(parts),
                         status=_text(src.get("status"))))
    return plan, version, rows


def _history(project):
    matrix = project.get("extra53", {}).get("matrix", {})
    if not isinstance(matrix, dict) or set(matrix) - {"history"}:
        raise ValueError("矩阵执行记录格式无效。")
    events = matrix.get("history", [])
    if not isinstance(events, list):
        raise ValueError("矩阵执行履历须为列表。")
    return events


def _context(project, experiment_id, batch_id):
    extension = project["lab52"]
    batch = extension["batches"].get(batch_id)
    if not batch:
        raise ValueError("请选择工程中明确登记的实际制备批次。")
    record = lab.record_view(project, experiment_id)
    plan, version, rows = _matrix_rows(project, experiment_id)
    items = [dict(sample_id=s["id"], code=s.get("code", ""), name=s["name"],
                  batch_id=s.get("batch_id") or "") for s in extension["samples"].values()]
    identity = [record.get("updated_utc"), record.get("sample_ids"), batch.get("updated_utc"),
                sorted((s["sample_id"], s["name"]) for s in items)]
    return MatrixContext(project["id"], plan["id"], version, experiment_id,
                         batch_id, rows, items, deepcopy(_history(project)),
                         _caption(batch), _caption(record), _caption(plan), _digest(identity))


def prepare_context(service, experiment_id, batch_id):
    """Detached view, including for older notebooks with no sample-row edges."""
    with service._lock:
        return _context(service.project, experiment_id, batch_id)


def validate_matrix(project):
    """Validate explicit links without filling any gaps from a live plan."""
    try:
        history = _history(project)
        if not history:
            return
        first = history[0]
        # One context validates all events, IDs, membership in the actual
        # preparation batches and same-experiment reuse across plan versions.
        current(_context(project, first["experiment_id"], first["batch_id"]))
        extension = project["lab52"]
        by_experiment = {}
        for event in history:
            eid = event["experiment_id"]
            if eid not in by_experiment:
                plan, version, rows = _matrix_rows(project, eid)
                by_experiment[eid] = (plan["id"], version, {r["row_id"]: r for r in rows},
                                      set(extension["records"][eid].get("sample_ids", ())))
            pid, digest, rows, bound = by_experiment[eid]
            if (event["plan_id"] != pid or event["plan_version"] != digest
                    or event["row_id"] not in rows
                    or event["planned_code"] != rows[event["row_id"]]["planned_code"]):
                raise ValueError("计划版本或执行行与启动时的快照不一致。")
            if "confirmed_at" in event and is_cancelled(rows[event["row_id"]]):
                raise ValueError("冻结的计划行已取消，不能登记新事件。")
            if event["batch_id"] not in extension["batches"]:
                raise ValueError("登记记录引用了不存在的制备批次。")
            if event["sample_id"] and event["sample_id"] not in bound:
                raise ValueError("矩阵实际样品不属于对应实验。")
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("矩阵执行记录缺失或损坏。") from exc


class MatrixLabRecords(lab.LabRecords):
    """Guard edits to parents of execution edges before dirtying a project."""

    def _save(self, kind, values, oid):
        if oid and kind in ("sample", "record") and isinstance(values, dict):
            for event in _history(self.project):
                sid = event["sample_id"]
                if kind == "sample" and sid == oid and values.get("batch_id", event["batch_id"]) != event["batch_id"]:
                    raise ValueError("该样品已通过计划矩阵登记，不能改换制备批次。")
                if (kind == "record" and event["experiment_id"] == oid and sid
                        and "sample_ids" in values and sid not in (values["sample_ids"] or ())):
                    raise ValueError("不能从本实验移除已确认的矩阵样品。")
        return super()._save(kind, values, oid)


def commit_samples(service, experiment_id, batch_id, proposal):
    """Atomically publish samples, ELN associations, audit history and retirement.

    Only touched tables are detached. The store's own ELN writer validates
    linked acquisitions and retires dependent analyses when necessary.
    """
    with service._lock:
        data = service.project
        if "extra53" not in data:
            raise ValueError("请先打开独立 5.3 工程，不直接改写旧版工程。")
        ctx = _context(data, experiment_id, batch_id)
        result = commit(ctx, proposal)
        extension = data["lab52"]
        samples = dict(extension["samples"])
        notebook = dict(extension, samples=samples, records=dict(extension["records"]))
        # Time of successful confirmation, not the earlier time when the
        # proposal was generated. Old ledger rows are preserved verbatim.
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        committed = [dict(e, confirmed_at=now) for e in result.history[len(ctx.history):]]
        extra = dict(data["extra53"], matrix={"history": [*ctx.history, *committed]})
        staged = dict(data, lab52=notebook, extra53=extra, settings=dict(data["settings"]),
                      history=list(data["history"]))
        for sample in proposal.created:
            sid = sample["sample_id"]
            # Batch equivalent of LabRecords._save: the full native validator
            # below performs normalized project-wide uniqueness in one pass.
            if sid in samples:
                raise ValueError("样品 ID 重复，未登记。")
            samples[sid] = dict(id=sid, name=sample["code"], code=sample["code"],
                                batch_id=batch_id, created_utc=now, updated_utc=now)
        old = notebook["records"][experiment_id].get("sample_ids", [])
        new = list(dict.fromkeys([*old, *(e["sample_id"] for e in proposal.events if e["sample_id"])]))
        if old != new:
            def log(event, **fields):
                staged["history"].append(dict(event=event, at=now, **fields))
            proxy = SimpleNamespace(project=staged, _lock=service._lock, _change=log)
            lab.LabRecords(proxy).save("record", {"sample_ids": new}, experiment_id)
        lab.validate(staged)
        validate_matrix(staged)
        staged["history"].append(dict(event="确认计划矩阵样品登记", at=now,
                                      experiment_id=experiment_id, batch_id=batch_id,
                                      event_ids=[e["event_id"] for e in proposal.events]))
        updated = _context(staged, experiment_id, batch_id)
        # Native readers hold the same RLock. There is no per-row publication.
        data.update({key: staged[key] for key in ("lab52", "extra53", "settings", "history", "experiments")})
        service._change()
        return updated

