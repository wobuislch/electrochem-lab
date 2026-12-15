"""0.5.3.1 candidate. No conversion without an explicit, read-only copy."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256

from ..desktop import project
from .actual_conditions531 import build_evidence, validate_evidence
from .lab_records import record_view
from .profile531 import SUFFIX, settings_dir
from .service53 import Workstation53, _empty


def _empty531():
    return {"facts": {}, "run": {}}


def _claims(project_id, run_id, dataset_id, facts, matrix):
    return {"facts": deepcopy(facts), "matrix": deepcopy(matrix), "digest": sha256(
        project._dump([project_id, run_id, dataset_id, facts, matrix])
    ).hexdigest()}


def _validate_531(data):
    extra = data.get("extra531")
    if not isinstance(extra, dict) or set(extra) != set(_empty531()) or not all(
            isinstance(v, dict) for v in extra.values()):
        raise ValueError("5.3.1 科研依据缺失或格式不明。")
    for record_id, evidence in extra["facts"].items():
        if not isinstance(evidence, dict) or evidence.get("record_id") != record_id:
            raise ValueError("条件确认没有绑定到该执行记录。")
        validate_evidence(evidence, record_view(data, record_id))

    events = {row["event_id"]: row for row in data["extra53"]["matrix"].get("history", ())
              if row.get("confirmed_at")}
    runs = data["lab52"]["run_links"]
    for rid, sources in extra["run"].items():
        try:
            origins = {row["dataset_id"]: row for row in runs[rid]["inputs"]}
            if not isinstance(sources, dict) or set(sources) != set(origins):
                raise ValueError("运行确认依据与采集集合不一致。")
            for did, capsule in sources.items():
                evidence, event = capsule["facts"], capsule["matrix"]
                origin = origins[did]
                eid = (origin["record"] or {}).get("id")
                if capsule != _claims(data["id"], rid, did, evidence, event):
                    raise ValueError("运行确认依据摘要不一致。")
                if evidence is not None:
                    validate_evidence(evidence)
                    if evidence["record_id"] != eid or (evidence.get("plan_id") or "") != (
                            (origin.get("plan") or {}).get("id") or ""):
                        raise ValueError("运行的条件确认与冻结执行或计划不一致。")
                if event is not None:
                    stored = events.get(event["event_id"])
                    if (event != stored or event["experiment_id"] != eid
                            or event["sample_id"] != (origin.get("sample") or {}).get("id")
                            or event["batch_id"] != (origin.get("batch") or {}).get("id")
                            or event["plan_id"] != (origin.get("plan") or {}).get("id")):
                        raise ValueError("运行的样品登记与冻结关联不一致。")
        except (AttributeError, KeyError, TypeError) as exc:
            raise ValueError("运行确认记录结构无效。") from exc


class Workstation531(Workstation53):
    """A new format, retaining 5.3 journal/algorithm implementations as input."""
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.3.1-preview/1"
    comparison_policy = 2

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        data = super()._make_project(name, purpose, plan)
        data["extra531"] = _empty531()
        return data

    def _validate(self, data):
        super()._validate(data)
        _validate_531(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("新工程或恢复副本须先另存为 .ecl531。")
        # Workstation53.save only adds its legacy suffix-specific initial hint.
        return super().save(path)

    def open_legacy_copy(self, path):
        """Open the old 5.3 or 5.2 under its own validator; no upgrading in place."""
        from .lab_trace import _ordinary
        from .service52 import Workstation52
        path = _ordinary(path)
        if path.suffix.lower() not in {".ecl52", ".ecl53"}:
            raise ValueError("仅支持从选定的 .ecl52/.ecl53 工程创建副本。")
        with self._lock:
            epoch = self.generation
        is_53 = path.suffix.lower() == ".ecl53"
        reader = (Workstation53 if is_53 else Workstation52)(state_dir=self.state_dir)
        try:
            data = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if "extra531" in data or (not is_53 and "extra53" in data):
            raise ValueError("旧工程已含新版本对象，未创建副本。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data.setdefault("extra53", _empty())
        data["extra531"] = _empty531()
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧预览创建独立副本", source_name=path.name, previous_version="0.5.3" if is_53 else "0.5.2")
        return data

    def condition_evidence(self, record_id):
        with self._lock:
            record_view(self.project, record_id)
            return deepcopy(self.project["extra531"]["facts"].get(record_id))

    def confirm_conditions(self, record_id, *, mode, values, actor, reason):
        """Explicit deliberate write. Keep past evidence in the event log."""
        with self._lock:
            facts = self.project["extra531"]["facts"]
            previous = deepcopy(facts.get(record_id))
            evidence = build_evidence(self.project, record_id, mode, values, actor=actor, reason=reason)
            validate_evidence(evidence, record_view(self.project, record_id))
            facts[record_id] = deepcopy(evidence)
            self._change("确认实际实验条件", experiment_id=record_id,
                         previous_evidence=previous, condition_evidence=deepcopy(evidence))
            return deepcopy(evidence)

    def _freeze_run(self, data, run_id):
        """Freeze the immutable dispatch view; no time-based event lookup later."""
        keys = super()._freeze_run(data, run_id)
        extra = data["extra531"]
        if run_id in extra["run"]:
            raise ValueError("不能覆盖已冻结的科研依据。")
        confirmed = {}
        for event in data["extra53"]["matrix"].get("history", ()):
            if event.get("confirmed_at") and event.get("sample_id"):
                key = (event["experiment_id"], event["sample_id"], event["batch_id"], event["plan_id"])
                confirmed[key] = event
        records = {}
        evidence_by_id = {}
        capture = {}
        for origin in data["lab52"]["run_links"][run_id]["inputs"]:
            did = origin["dataset_id"]
            eid = (origin["record"] or {}).get("id")
            pid = (origin["plan"] or {}).get("id")
            sid = (origin["sample"] or {}).get("id")
            bid = (origin["batch"] or {}).get("id")
            if eid not in evidence_by_id:
                evidence = extra["facts"].get(eid)
                if evidence is not None:
                    # Live editable rows are the retained dispatch snapshot, not
                    # looked up outside this transaction at fit/export time.
                    if eid not in records:
                        records[eid] = record_view(data, eid)
                    validate_evidence(evidence, records[eid])
                evidence_by_id[eid] = evidence
            capture[did] = _claims(data["id"], run_id, did, evidence_by_id[eid], confirmed.get((eid, sid, bid, pid)))
        extra["run"][run_id] = capture
        return (*keys, "extra531")

