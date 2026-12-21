"""Read a frozen A/C index once; assess the *selected* scientific evidence on demand.

The index is navigation, not publication/command authority. A frame is valid only
for its precise project, plan, entry, snapshot, formal save, marker and edit epoch.
No process-wide cache; eligibility checks for writes and exports are unmodified.
"""
from dataclasses import dataclass, fields, replace
import json
from .evidence import project_context
from .phase3_numbers import NumericView, Numbers, _extract
from .reader import QuestionReader
from ..workstation import followup_review515 as rev, followup_evidence515 as ev
from ..workstation import resume520 as resume, resume_marker5201 as marker

BAD = (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError, OverflowError)


def memory_stamp(s):
    # Nonblocking and I/O-free: also use an exact UI selection request token.
    return (id(s.project), s.project.get("id"), str(s.path), s.generation,
            str(s.draft_path), getattr(s.project, "_origin", None), bool(s.dirty),
            getattr(s, "_resume_observed", None))


def _stat_hint(path):
    try:
        st = path.lstat()
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                getattr(st, "st_file_attributes", 0))
    except FileNotFoundError:
        return None


def _hints(s):
    if not s.path or not s.project._origin:
        return ()
    _, local = marker.slot(s)
    return tuple((p, _stat_hint(p)) for p in (s.project._origin[0],local,local.with_suffix(".rev")))


def _disk_current(s, stamp):
    if stamp != memory_stamp(s):
        return False
    if not s.path or not s.project._origin:
        return True  # Unsaved context has no marker slot or durable file. Not write authority.
    _, path = marker.slot(s)
    with marker._guard(path):
        marker._formal_bytes(s)
        token, _ = marker._snapshot(path)
    return token == stamp[-1]


def resolve_position(s):
    """Read actual formal file and marker, exactly as legacy resolve, w/o scientific scan."""
    out = dict(state="none", plan_id=None, context=None,
               reason="未为这份正式工程设置本机续做位置。")
    with s._lock:
        if not s.path or not s.project._origin:
            return dict(out, reason="未保存工程或恢复草稿不能继承正式工程的位置。")
        try:
            key, path = marker.slot(s)
            token, raw = marker.read_current(s, path)
            out["marker_revision"] = token
            if raw is None:
                return out
            body = json.loads(raw)
            if (not isinstance(body, dict) or body.get("project_id") != s.project["id"] or
                    body != resume._pin_body(s, body.get("plan_id"), key)):
                raise ValueError("位置不属于这个正式工程或原问题。")
            pid = body["plan_id"]
            ctx = rev._context(s.project, pid)
            report = dict(name=ctx["plan"]["name"], question=ctx["question"], plan_id=pid,
                          experiment_id=(ctx["execution"] or {}).get("id"), state="located",
                          reason="已核对工程、研究问题及执行身份；具体证据按所选条目核验。")
            return dict(out, state="ready", plan_id=pid, context=report, reason=report["reason"])
        except BAD as exc:
            return dict(out, state="stale", reason="续做位置未通过核验："+str(exc))


@dataclass(frozen=True)
class IndexView(NumericView):
    stamp: tuple
    # tuple instead of a mutable dict leaking across the worker/GUI boundary.
    bindings: tuple
    hints: tuple


def _key(binding):
    return tuple(sorted(binding.items()))


class R1Reader(QuestionReader):
    def is_current(self, view):
        return isinstance(view, IndexView) and view.stamp == memory_stamp(self.source)

    def delivery_current(self, view):
        """Cheap post-worker observation; not a scientific or write authorization."""
        if not self.is_current(view):
            return False
        try:
            return all(_stat_hint(path)==saved for path,saved in view.hints)
        except OSError:
            return False

    def validate_current(self, view):
        try:
            with self.source._lock:
                return self.delivery_current(view) and _disk_current(self.source, view.stamp)
        except BAD:
            return False

    def read(self, project_id, plan_id):
        s = self.source
        with s._lock:
            stamp = memory_stamp(s)
            hints = _hints(s)
            if not project_id or not plan_id or project_id != s.project["id"] or not _disk_current(s, stamp):
                raise ValueError("工程或本机标记已变化，请重新打开并确认。")
            p = s.project
            ctx = rev._context(p, plan_id)
            rev.validate_followup_reviews(p)
            origin, xp = ctx["origin"], (ctx["execution"] or {}).get("id")
            original_a = ev._frozen(origin)[0][0]
            src = dict(project_id=project_id, plan_id=plan_id, question=ctx["question"],
                       note_id=ctx["note_id"], task_id=ctx["task"]["id"],
                       reference=resume._side(original_a, ev._experiment(original_a)),
                       origin_entry_id=origin["entry_id"], origin_entry_digest=origin["digest"],
                       target_x=origin["snapshot"]["target_x"], experiment_id=xp,
                       execution_name=(ctx["execution"] or {}).get("name", ""),
                       state="located", reason="已核对计划和冻结条目；选择条目后核验当下资格。",
                       formal_entries=[], pending_entries=[],
                       reviews=[rev._record_view(s,r) for r in rev._reviews(p,ctx)])
            bindings = {}
            if xp:
                index = ev._BindingIndex(p, origin["entry_id"], xp, plan_id)
                for e in p["extra53"]["comparisons"]:
                    if e["entry_id"] == origin["entry_id"]:
                        continue
                    try:
                        entry, binding = index.row(e["entry_id"])
                    except BAD:
                        # Not an A/C result of this question. Never substitute another fit/entry.
                        continue
                    saved = rev._formal(s, entry)
                    row = resume._entry_row(entry, saved)
                    row["target_scope"] = ev.target_scope(origin, entry)
                    src["formal_entries" if saved else "pending_entries"].append(row)
                    if saved:
                        bindings[e["entry_id"]] = _key(binding)
            if not src["formal_entries"] and not src["pending_entries"]:
                # Retain phase 3's exact absence/preparation diagnostics without inventing a state.
                src = s.resume_context(plan_id)
            view = project_context(src)
            links = tuple((r["id"], r["binding"]["entry_id"]) for r in src["reviews"]
                          if isinstance(r.get("binding"), dict) and
                          bindings.get(r["binding"].get("entry_id")) == _key(r["binding"]))
            if not _disk_current(s, stamp) or _hints(s) != hints:
                raise ValueError("工程或标记在读取过程中已变化。")
            return IndexView(**{f.name:getattr(view,f.name) for f in fields(view)},
                             numbers=(), review_links=links, stamp=stamp, bindings=tuple(bindings.items()), hints=hints)

    read_summary = read

    def read_detail(self, view, entry_id):
        s = self.source
        with s._lock:
            if not self.validate_current(view):
                raise ValueError("旧问题、保存状态或本机标记已变化。")
            rows = [r for r in view.comparisons if r.entry_id == entry_id]
            if len(rows)!=1:
                raise ValueError("所选确切比较不在本问题中。")
            row = rows[0]
            if not row.project_saved:
                return replace(view, numbers=(Numbers(entry_id, "尚未正式保存。"),))
            payload = s.read_followup_result(view.plan_id, entry_id)
            if dict(view.bindings).get(entry_id) != _key(payload["binding"]):
                raise ValueError("所选条目冻结身份已变化。")
            state = payload["evidence"]["state"]
            row = replace(row, whole_fit_state=(state if state in ("current","historical") else "unknown"))
            frame = _extract(view, row, payload)
            if not self.validate_current(view):
                raise ValueError("证据读取后工程或标记已变化。")
            return replace(view, comparisons=tuple(row if r.entry_id==entry_id else r for r in view.comparisons),
                           numbers=(frame,),
                           judgements=tuple(replace(j,evidence_state=row.whole_fit_state)
                                if (j.review_id,entry_id) in view.review_links else j for j in view.judgements))
