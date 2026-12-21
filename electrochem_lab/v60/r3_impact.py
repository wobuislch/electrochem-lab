"""6.0 R3 correction review: exact, read-only projection and an explicit command.

Project schema, scientific gates and journal writes belong to the workstation.
Inspection never opens external outputs, recomputes results or writes drafts.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from stat import S_ISREG as is_regular_mode
from uuid import uuid4

from .r1_reader import _stat_hint, memory_stamp
from ..desktop import project as project_io
from ..desktop.project import _dump
from ..workstation import persistence
from ..workstation import correction54 as conditions
from ..workstation import followup_review515 as reviews, research_notes55 as notes
from ..workstation import identity_rebind58 as identity
from ..workstation import comparison_export_receipt512 as csv
from ..workstation import publication_trace514 as publication
from ..workstation import resume_marker5201 as marker
from ..workstation.source_anchor55 import _selected_entry

_BAD = (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError)
_CONDITION_EVENT = "登记已确认条件更正"
_COVERAGE = (
    "外部副本、未登记输出与外部文件路径不在影响登记覆盖范围；是否存在及当前字节均未知。",
    "源文件、工作表或列映射更换不是身份或条件更正；本工具不修改映射、重导出或重写历史。",
    "与此次更正无涉不等于当前科研资格已核验。请在证据页另行核对。",
)


def _binding(entry):
    return (entry["entry_id"], entry["digest"], entry["snapshot"]["id"], entry["snapshot"]["digest"])


def _matched(row, by_id):
    return by_id.get(row.get("entry_id")) == (
        row.get("entry_id"), row.get("entry_digest"), row.get("snapshot_id"), row.get("snapshot_digest")
    )


def _unique_event(project, key, ident, event_type, fields):
    index, row = publication._marker(project, key, ident, event_type)
    if any(row.get(k) != v for k, v in fields.items()):
        raise ValueError("审计登记没有绑定确切的对象或摘要。")
    return index


def _condition_ordinal(p, event):
    """Unique native condition event; only validated later replay references are allowed."""
    parents, descendants = [], []
    for i, row in enumerate(p["history"]):
        if row.get("correction_id") != event["id"]:
            continue
        if row.get("event") == _CONDITION_EVENT:
            parents.append((i, row))
        elif row.get("event") == "按更正定向重算":
            descendants.append((i, row))
        else:
            raise ValueError("同一更正编号有未知审计登记，不能证明顺序。")
    if len(parents) != 1 or parents[0][1].get("experiment_id") != event["record_id"]:
        raise ValueError("没有唯一且对应同一执行的实际条件更正登记。")
    parent = parents[0][0]
    ledger = [r for r in p["extra54"]["reanalysis"] if r["correction_id"] == event["id"]]
    if descendants or ledger:
        from ..workstation.reanalysis54 import validate_reanalysis
        validate_reanalysis(p)
        roots = {r["id"]: r for r in ledger}
        seen = set()
        for i, row in descendants:
            rid = row.get("reanalysis_id")
            child = roots.get(rid)
            if (i <= parent or child is None or rid in seen
                    or set(row) != {"event", "at", "reanalysis_id", "correction_id", "run_id", "fit_id"}
                    or any(row[k] != child[k] for k in ("at", "run_id", "fit_id"))):
                raise ValueError("不能核对定向重算的确切子事件或登记顺序。")
            seen.add(rid)
        if seen != roots.keys():
            raise ValueError("定向重算缺少与正式更正绑定的独立登记。")
    return parent


def _condition_other_fits(p, impact):
    # Only show negative membership in the frozen scope when the underlying
    # run and declared input list still agree. Never infer global eligibility.
    out = []
    hits = {(f["run_id"], f["id"]) for f in impact["fits"]}
    for captured in impact["runs"]:
        rid = captured["id"]
        run = p["lab52"]["run_links"].get(rid)
        if run is None or len(run["inputs"]) != captured["total_inputs"]:
            raise ValueError("缺少对应分析运行的确切冻结输入。")
        for fid, fit in run["fits"].items():
            ids = list(fit["dataset_ids"])
            if (rid, fid) not in hits and not set(ids).intersection(captured["dataset_ids"]):
                out.append(dict(id=fid, run_id=rid, dataset_ids=ids, model=fit.get("model", ""),
                                total_inputs=len(ids), status="not_affected_by_this_change"))
    return out


def _compare_rows(service, impact, unknown):
    p = service.project
    pairs = {(f["run_id"], f["id"]) for f in impact["fits"]}
    by_run = {r["id"]: set(r["dataset_ids"]) for r in impact["runs"]}
    affected, keys = [], {}
    # Use frozen candidates from the event. Match their sides by full run/fit
    # membership or frozen per-run inputs, not by fit ID, title, y or filename.
    for item in impact["comparisons"]:
        try:
            entry = _selected_entry(p, item["id"])
            snap = entry["snapshot"]
            if snap["id"] != item["snapshot_id"] or entry["entry_id"] in keys:
                raise ValueError("错配或重复的比较条目。")
            roles = []
            for side in snap["series"]:
                rid = side.get("run_id")
                if (rid, side.get("fit_id")) in pairs or any(
                    proof.get("dataset_id") in by_run.get(rid, ()) for proof in side.get("sources", ())
                ):
                    roles.append("reference" if side["id"] == snap["reference_id"] else "candidate")
            if not roles:
                raise ValueError("缺少可核对的比较侧依赖。")
            exact = _binding(entry)
            keys[entry["entry_id"]] = exact
            affected.append(dict(id=entry["entry_id"], snapshot_id=snap["id"], entry_digest=entry["digest"],
                                 snapshot_digest=snap["digest"], roles=roles, title=snap["title"],
                                 recorded_at=entry["recorded_at"], status="affected_by_this_change",
                                 project_saved=exact[:2] in service._durable_comparison_ids))
        except _BAD:
            unknown.append("一条既有比较的冻结关系无法核对；不能视为未受影响。")
    return affected, keys


def _judgment_rows(service, keys, unknown):
    p = service.project
    result = []
    if not keys:
        return result
    try:
        review_rows = p["extra515"]["followup_reviews"]
        chosen = [r for r in review_rows if r["binding"]["entry_id"] in keys
                  or r["binding"]["origin_entry_id"] in keys]
        if chosen:
            reviews.validate_followup_reviews(p)
        for row in chosen:
            bind = row["binding"]
            selected = bind["entry_id"] in keys
            origin = bind["origin_entry_id"] in keys
            if selected and not _matched(bind, keys):
                raise ValueError("人工判断和比较不匹配。")
            if origin:
                ref = {k: bind["origin_" + k] for k in ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")}
                if not _matched(ref, keys):
                    raise ValueError("原问题比较不匹配。")
            # In particular, original B is *not* evidence for the A/C result.
            # Show origin association without tainting unrelated selected A/C.
            result.append(dict(id=row["id"], kind="followup_review", entry_id=bind["entry_id"],
                               origin_entry_id=bind["origin_entry_id"], plan_id=row["plan_id"],
                               created_at=row["created_at"], previous_id=row["previous_id"],
                               author=row["author"], decision=row["decision"], basis=row["basis"], gap=row["gap"],
                               status="affected_by_this_change" if selected else "origin_only",
                               project_saved=(row["id"], row["digest"]) in service._durable_followup_review_ids))
    except _BAD:
        unknown.append("人工复核登记的精确版本或原比较无法核对。")
    try:
        chosen = [r for r in p["extra55"]["research_notes"] if r["source_anchor"]["entry_id"] in keys]
        if chosen:
            notes.validate_research_notes(p)
        for row in chosen:
            anchor = row["source_anchor"]
            if not _matched(anchor, keys):
                raise ValueError("研究记录与冻结比较不匹配。")
            result.append(dict(id=row["id"], kind="research_note", entry_id=anchor["entry_id"],
                               created_at=row["created_at"], author=row["author"],
                               basis=row["observation"], hypotheses=row["hypotheses"], gap=row["evidence_gaps"],
                               status="affected_by_this_change", project_saved=None))
    except _BAD:
        unknown.append("研究笔记登记的精确来源无法核对。")
    return result


def _receipt_rows(service, format_name, keys):
    p = service.project
    if format_name == "csv":
        chosen = [r for r in p["extra512"]["comparison_csv_receipts"]
                  if r["entry_id"] in keys and r["id"] in service._durable_receipt_ids]
        if chosen:
            csv.validate_receipts(p)
        ordinal = lambda r: _unique_event(p, "csv_receipt_id", r["id"], csv._EVENT,
                                          {"csv_receipt_digest": r["digest"]})
    else:
        chosen = [r for r in p["extra513"]["figure_exports"]
                  if r["entry_id"] in keys and (r["id"], r["digest"]) in service._durable_figure_export_ids]
        if chosen:
            exact = {r["id"] for r in publication._catalog(p, publication._durability(service))}
            if any(r["id"] not in exact for r in chosen):
                raise ValueError("SVG 正式来源不完整。")
        ordinal = lambda r: publication._svg_marker(p, r)
    found = []
    for r in chosen:
        if not _matched(r, keys) or (r["entry_id"], r["entry_digest"]) not in service._durable_comparison_ids:
            raise ValueError("回执与正式保存的确切比较不一致。")
        order = ordinal(r)
        found.append((order, dict(id=r["id"], format=format_name, sha256=r["sha256"],
                                  size_bytes=r["size_bytes"], exported_at=r["exported_at"],
                                  entry_id=r["entry_id"], snapshot_id=r["snapshot_id"],
                                  file_status="not_checked", scientific_status="not_checked",
                                  project_saved=True)))
    return found


def _output_rows(service, impact, keys, *, preview, cutoff, unknown):
    receipts, old, after = [], [], []
    for name in ("csv", "svg"):
        try:
            receipts.extend(_receipt_rows(service, name, keys))
        except _BAD:
            unknown.append(f"{name.upper()} 回执登记、确切快照或登记顺序无法核对；不能当作没有。")
    for index, row in sorted(receipts):
        if preview:
            old.append(dict(row, registered_order="as_of_preview"))
        elif cutoff is None:
            old.append(dict(row, registered_order="unknown"))
        elif index < cutoff:
            old.append(dict(row, registered_order="before"))
        elif index > cutoff:
            after.append(dict(row, registered_order="after"))
        else:
            unknown.append("同一审计位置不能同时证明更正与导出。")
    for row in impact["tracked_exports"]:
        # The 5.2 figure registry does not attest an independent receipt's
        # order, or that the output exists at any current path.
        old.append({**row, "format": "legacy", "registered_order": "unknown",
                    "file_status": "not_checked", "scientific_status": "not_checked", "project_saved": None})
    return old, after


def _report(service, kind, native, *, saved_event=False):
    p = service.project
    impact, unknown = native["impact"], []
    if kind == "identity":
        before, after = native["before_identity"], native["after_identity"]
        record_id = native["experiment_id"]
        dids = [native["dataset_id"]]
        other = [dict(r, status="not_affected_by_this_change") for r in impact["unaffected_fits"]]
    else:
        before, after = native["previous"], native["new"]
        record_id = native["record_id"]
        dids = impact["dataset_ids"]
        other = []
        # Old event schema never captured unaffected fits. Do not reconstruct
        # a retrospective negative set from today's fit catalog.
        if not saved_event:
            try:
                other = _condition_other_fits(p, impact)
            except _BAD:
                unknown.append("同运行中未受影响的拟合范围无法核实。")
    cutoff = None
    if saved_event:
        try:
            cutoff = (publication._identity_marker(p, native) if kind == "identity"
                      else _condition_ordinal(p, native))
        except _BAD:
            unknown.append("该更正没有唯一的独立审计位置；无法证明输出登记先后。")
    comparisons, keys = _compare_rows(service, impact, unknown)
    judgments = _judgment_rows(service, keys, unknown)
    outputs, late = _output_rows(service, impact, keys, preview=not saved_event, cutoff=cutoff, unknown=unknown)
    return dict(kind=kind, event_id=native["id"] if saved_event else None,
                event_saved=None if saved_event else False, event_save_status="unknown" if saved_event else "preview",
                event_save_reason="" if saved_event else "预览不是登记，也不写文件。", record_id=record_id,
                dataset_ids=dids, before=before, after=after, actor=native.get("actor") or after.get("actor",""),
                reason=native.get("reason") or after.get("reason",""),
                runs=impact["runs"], fits=impact["fits"], unaffected_fits=other, results=impact.get("results", []),
                comparisons=comparisons, judgments=judgments, outputs=outputs, later_outputs=late,
                unknown=unknown, not_covered=list(_COVERAGE))


def _formal_stamp(s):
    return tuple(tuple(sorted(group)) for group in (*publication._durability(s),
                 s._durable_followup_review_ids))


def _file_hint(s):
    origin = getattr(s.project, "_origin", None)
    return _stat_hint(origin[0]) if origin else None


def _verify_document(s):
    origin = getattr(s.project, "_origin", None)
    if origin and s.path:
        marker._formal_bytes(s)
    elif s.path or origin or getattr(s, "_recovered", None):
        raise ValueError("请先正式保存并重新打开确切工程，不能用替换或恢复中的工程确认。")


def _event_persistence(service, kind, event, stamp):
    """Prove session/official status independently of scientific eligibility.

    Read only the formal file that this editor already opened (or saved), no
    search or recovery-file access; compare the actual loaded bytes' origin,
    stable on-disk identity around the read, and exact event body.
    """
    unknown = (None, "unknown", "未能核对当前窗口对应的正式工程，不能确认该更正已落盘。")
    with service._lock:
        if stamp != memory_stamp(service):
            return unknown
        origin, path = getattr(service.project, "_origin", None), service.path
        if not path and not origin:
            if getattr(service, "_recovered", None) or getattr(service, "_draft_source", None):
                return (None, "unknown", "这是未绑定正式工程的恢复或分离副本，事件落盘状态未核对。")
            return (False, "session_only", "新建工程尚未另存，本事件仅登记在当前会话。")
        if not origin or path != origin[0]:
            return unknown
    try:
        project_io._local(path)
        marker._check_links(path)
        hint = _stat_hint(path)
        if hint is None or not is_regular_mode(hint[2]) or hint[3] > project_io.MAX_PROJECT_BYTES:
            return unknown
        # Native parser checks the bounded project document and its internal
        # integrity. It neither dereferences experiment sources nor opens a
        # new workspace. Reading off the edit lock prevents blocking it.
        formal = persistence.load(path)
        if formal._origin != origin or formal["id"] != event["project_id"]:
            return unknown
        if kind == "identity":
            identity.validate_identity_rebinds(formal)
            ledger = formal["extra58"]["identity_rebinds"]
        else:
            conditions.validate_correction_journal(formal)
            ledger = formal["extra54"]["corrections"]
        rows = [r for r in ledger if r["id"] == event["id"]]
        with service._lock:
            if stamp != memory_stamp(service) or hint != _stat_hint(path):
                return unknown
        if not rows:
            return (False, "session_only", "已核对本窗口的正式工程，其中尚无此事件；目前仅会话登记。")
        if len(rows) == 1 and _dump(rows[0]) == _dump(event):
            return (True, "saved", "已在本窗口的正式工程字节中核对到同一事件和完整记录。")
    except (*_BAD, OSError, RecursionError):
        return unknown
    return unknown



@dataclass(frozen=True)
class CorrectionPreview:
    kind: str
    _stamp: tuple
    _formal: tuple
    _file: tuple | None
    _native: bytes
    _report: bytes
    _seal: str

    @property
    def report(self):
        return json.loads(self._report)


class CorrectionReader:
    """One session, one continuous UI reader; old previews are never write authority."""
    def __init__(self, service):
        self.service = service
        self._session = uuid4().hex.encode("ascii")

    def _seal(self, kind, stamp, formal, hint, native, report):
        binding = repr((kind, stamp, formal, hint)).encode("utf-8")
        return sha256(self._session + _dump([binding.hex(), native.hex(), report.hex()])).hexdigest()

    def _preview(self, kind, fn, *args, **kwargs):
        s = self.service
        with s._lock:
            stamp, formal, hint = memory_stamp(s), _formal_stamp(s), _file_hint(s)
            _verify_document(s)
            native = _dump(fn(*args, **kwargs))
            report = _dump(_report(s, kind, json.loads(native)))
            _verify_document(s)
            if stamp != memory_stamp(s) or formal != _formal_stamp(s) or hint != _file_hint(s):
                raise ValueError("工程在预览期间已变化，请重新预览。")
            return CorrectionPreview(kind, stamp, formal, hint, native, report, self._seal(kind, stamp, formal, hint, native, report))

    def preview_identity(self, experiment_id, dataset_id, new_acquisition_id, *, actor, reason):
        return self._preview("identity", self.service.preview_identity_rebind,
                             experiment_id, dataset_id, new_acquisition_id, actor=actor, reason=reason)

    def preview_conditions(self, record_id, *, mode, values, actor, reason):
        return self._preview("conditions", self.service.preview_condition_correction, record_id,
                             mode=mode, values=values, actor=actor, reason=reason)

    def is_current(self, preview):
        s = self.service
        try:
            return (isinstance(preview, CorrectionPreview) and preview.kind in {"conditions", "identity"}
                    and preview._stamp == memory_stamp(s) and preview._formal == _formal_stamp(s)
                    and preview._file == _file_hint(s)
                    and preview._seal == self._seal(preview.kind, preview._stamp, preview._formal,
                                                    preview._file, preview._native, preview._report))
        except (*_BAD, OSError):
            return False

    def commit(self, preview):
        """Register exactly one event in the session, not a project save/export."""
        s = self.service
        with s._lock:
            if not self.is_current(preview):
                raise ValueError("预览已过期、被修改或属于其他窗口；未登记更正。")
            _verify_document(s)
            native = json.loads(preview._native)
            if _dump(_report(s, preview.kind, native)) != preview._report:
                raise ValueError("影响范围或回执已变化，请重新预览。")
            p = s.project
            stored = {k: p[k] for k in ("history", "datasets", "settings", "lab52", "extra58", "extra54", "extra531")}
            generation, dirty = s.generation, s.dirty
            # 5.4 originally publishes before _change. Isolate its append and
            # restore whole changed slots on failure. The underlying service
            # remains responsible for all scheduling and authoritative checks.
            p["history"] = list(stored["history"])
            try:
                if preview.kind == "identity":
                    event = s.commit_identity_rebind(native)
                    publication._identity_marker(p, event)
                else:
                    event = s.commit_condition_correction(native)
                    _condition_ordinal(p, event)
                _verify_document(s)
                if preview._file != _file_hint(s):
                    raise ValueError("正式工程在确认期间已变化；未登记更正。")
            except BaseException:
                p.update(stored)
                s.generation, s.dirty = generation, dirty
                raise
            return event

    def read_history(self, kind, event_id):
        s = self.service
        with s._lock:
            p = s.project
            if kind == "identity":
                event = publication._selected_identity_event(p, event_id)
            elif kind == "conditions":
                conditions.validate_correction_journal(p)
                matches = [r for r in p["extra54"]["corrections"] if r["id"] == event_id]
                if len(matches) != 1:
                    raise ValueError("没有找到所选的确切实际条件更正。")
                event = matches[0]
            else:
                raise ValueError("只支持采集关联与实际条件两种更正。")
            report = json.loads(_dump(_report(s, kind, event, saved_event=True)))
            pinned_event, stamp = json.loads(_dump(event)), memory_stamp(s)
        saved, status, reason = _event_persistence(s, kind, pinned_event, stamp)
        return dict(report, event_saved=saved, event_save_status=status, event_save_reason=reason)

