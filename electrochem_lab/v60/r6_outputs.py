"""R6: precise audit of registered comparison CSV and Studio SVG outputs.

Physical files are inspected only when explicitly supplied. Receipt identity,
archived science, file bytes and journal order are independent observations.
No operation in this module writes either a project or a selected file.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path

from .r1_reader import memory_stamp
from .r3_impact import _condition_ordinal
from ..desktop import project as core
from ..workstation import comparison_export_receipt512 as csv
from ..workstation import comparison_figure_output513 as svg
from ..workstation import correction54 as conditions
from ..workstation import identity_rebind58 as identity
from ..workstation import followup_review515, persistence, publication_trace514 as trace
from ..workstation.compare_adapter53 import CompareSource
from ..workstation.comparison_csv_check5121 import _read_fd, _stat_stamp, _volume
from ..workstation.lab_trace import _absolute, _ordinary
from ..workstation.source_anchor55 import _selected_entry

MAX_FILE_BYTES = 64 << 20
MAX_HANDOFF_ITEM = 4 << 20
_BLOCK = 1 << 20
_BAD = (AttributeError, IndexError, KeyError, OverflowError, RecursionError, TypeError, ValueError, OSError)
_FORMATS = ("csv", "svg")
_CORRECTIONS = {"identity": ("extra58", "identity_rebinds", "experiment_id", "confirmed_at"),
                "conditions": ("extra54", "corrections", "record_id", "at")}


class _Cancelled(Exception):
    pass


def _check(cancelled):
    if cancelled is not None and cancelled():
        raise _Cancelled()


@dataclass(frozen=True)
class ReceiptKey:
    project_id: str
    entry_id: str
    entry_digest: str
    snapshot_id: str
    snapshot_digest: str
    format: str
    receipt_id: str
    receipt_digest: str
    draft_id: str | None = None
    draft_digest: str | None = None


@dataclass(frozen=True)
class CorrectionKey:
    kind: str
    event_id: str
    digest: str


@dataclass(frozen=True)
class _Bytes:
    state: str
    reason: str
    size: int | None = None
    digest: str | None = None
    raw: bytes | None = None
    proof: tuple | None = None


def _path(target, format):
    name = os.fspath(target)
    if type(name) is not str or not name.strip():
        raise ValueError("请选择本机普通文件。")
    path = Path(name)
    if (not path.is_absolute() or ".." in path.parts or path.suffix.lower() != "."+format
            or any(any(ord(ch)<32 or ch in ':<>|?*"' for ch in p) for p in path.parts[1:])):
        raise ValueError("请选择与回执格式一致的本机绝对文件位置。")
    return _absolute(path)


def _file_stamp(path, volume):
    if _volume(path) != volume:
        raise ValueError("所选卷已改变。")
    return _stat_stamp(_ordinary(path).lstat())


def _payload(target, format, sizes, cancelled, *, capture=False, limit=MAX_FILE_BYTES):
    """One stable, explicitly picked handle. No second open to get output bytes."""
    if not sizes:
        return _Bytes("unavailable", "本工程没有可核对该格式的正式回执，未读取所选文件。")
    try:
        _check(cancelled)
        path = _path(target,format)
        volume = _volume(path)  # before any filesystem traversal
        before = _file_stamp(path,volume)
        size = before[2]
        if size > limit:
            return _Bytes("unavailable","文件超出本次核验大小限制，未读取内容。",size)
        if size not in sizes:
            if _file_stamp(path,volume) != before:
                raise ValueError("文件在核验时发生变化。")
            return _Bytes("mismatch","文件大小和所选正式回执不同，未读取内容。",size)
        _check(cancelled)
        fd = _read_fd(path)
        try:
            opened = _stat_stamp(os.fstat(fd))
            if opened[:4]!=before[:4] or _file_stamp(path,volume)!=before:
                raise ValueError("打开的文件不是所选文件。")
            h = sha256()
            raw = bytearray() if capture else None
            left = size
            while left:
                _check(cancelled)
                chunk = os.read(fd,min(left,_BLOCK))
                if not chunk:
                    raise ValueError("读取长度不稳定。")
                h.update(chunk)
                if raw is not None:
                    raw.extend(chunk)
                left -= len(chunk)
            _check(cancelled)
            if _stat_stamp(os.fstat(fd)) != opened or _file_stamp(path,volume) != before:
                raise ValueError("文件在核验时发生变化。")
            return _Bytes("measured","已核对所选本机文件的字节长度和摘要。",size,h.hexdigest(),
                          bytes(raw) if raw is not None else None,(path,volume,before))
        finally:
            os.close(fd)
    except FileNotFoundError:
        return _Bytes("missing","所选本机文件或所在目录不存在；未查找其它位置。")
    except _BAD:
        return _Bytes("unavailable","所选位置不可读、不稳定或不是本机普通文件。")


def _key(row, format):
    return ReceiptKey(row["project_id"],row["entry_id"],row["entry_digest"],row["snapshot_id"],
                      row["snapshot_digest"],format,row["id"],row["digest"],
                      row.get("draft_id"),row.get("draft_digest"))


def _matches(entry, key):
    return (entry["entry_id"],entry["digest"],entry["snapshot"]["id"],entry["snapshot"]["digest"]) == (
        key.entry_id,key.entry_digest,key.snapshot_id,key.snapshot_digest)


def _ledger(project, format):
    if format=="csv":
        return project["extra512"]["comparison_csv_receipts"]
    if format=="svg":
        return project["extra513"]["figure_exports"]
    raise ValueError("只支持有独立回执的比较 CSV 和 Studio SVG。")


def _validated(project, format):
    rows = _ledger(project,format)
    if rows:
        (csv.validate_receipts if format=="csv" else svg.validate_figure_exports)(project)
    return rows


def _find(project, key):
    if type(key) is not ReceiptKey or key.project_id!=project["id"]:
        raise ValueError("回执不属于当前工程。")
    rows = [r for r in _ledger(project,key.format) if r["id"]==key.receipt_id]
    if len(rows)!=1 or _key(rows[0],key.format)!=key:
        raise ValueError("缺少所选的确切回执或其摘要。")
    return rows[0]


def _saved(service, key):
    if (key.entry_id,key.entry_digest) not in service._durable_comparison_ids:
        return False
    if key.format=="csv":
        return key.receipt_id in service._durable_receipt_ids
    return ((key.receipt_id,key.receipt_digest) in service._durable_figure_export_ids
            and (key.draft_id,key.draft_digest) in service._durable_figure_draft_ids)


def _label(key, row, state):
    return dict(key=key,format=key.format,receipt_id=key.receipt_id,sha256=row["sha256"],size_bytes=row["size_bytes"],
                exported_at=row["exported_at"],registration=state,project_saved={"saved":True,"session":False}.get(state),
                bytes_state="not_checked",science_state="not_checked")


def _report(row=None, *, b=None, anchor=None, registration=None, science=None, order=None, related=(), related_state="not_checked"):
    out = dict(row or {})
    if registration is not None:
        out.update(registration=registration,project_saved={"saved":True,"session":False}.get(registration))
    out.setdefault("registration","unknown")
    out.setdefault("project_saved",None)
    out.setdefault("key",None)
    b = b or _Bytes("not_checked","未明确选择文件；不从原登记路径查找。")
    science = science or {"state":"not_checked","reason":"未核对冻结科学依据。","warnings":[]}
    o, why, affected = order or ("not_selected","尚未明确选择要对照的更正事件。",None)
    return dict(out,bytes_state=b.state,bytes_reason=b.reason,actual_size=b.size,actual_sha256=b.digest,
                science_state=science["state"],science_reason=science["reason"],
                science_warnings=tuple(science["warnings"]),order_state=o,order_reason=why,
                correction_affects=affected, anchor=anchor,related_corrections=related,related_state=related_state)


def _formal(origin, path, cancelled):
    """Verify only the already-open formal file, not paths stored in its records."""
    _check(cancelled)
    if origin is None or origin[0]!=path:
        raise ValueError("当前没有绑定的正式工程。")
    volume = _volume(path)
    before = _file_stamp(path,volume)
    data = persistence.load(path)
    _check(cancelled)
    if data._origin!=origin or _file_stamp(path,volume)!=before:
        raise ValueError("正式工程已更换。")
    return data,(path,volume,before)


def _anchor(entry):
    v=entry["snapshot"]
    return dict(project_id=v["project_id"],entry_id=entry["entry_id"],entry_digest=entry["digest"],
                snapshot_id=v["id"],snapshot_digest=v["digest"],reference_id=v["reference_id"],
                sides=tuple(dict(id=side["id"],run_id=side["run_id"],fit_id=side["fit_id"],
                                 role="reference" if side["id"]==v["reference_id"] else "candidate")
                            for side in v["series"]))


def _with_review_anchor(service, entry):
    """Only explicitly bound human reviews can attest an exact plan backlink."""
    out=_anchor(entry)
    out.update(plan_id=None,review_ids=())
    p=service.project
    try:
        saved=getattr(service,"_durable_followup_review_ids",())
        chosen=[r for r in p["extra515"]["followup_reviews"] if r["binding"]["entry_id"]==entry["entry_id"]
                and (r["id"],r["digest"]) in saved]
        if not chosen:
            return out
        followup_review515.validate_followup_reviews(p)
        exact=tuple(r for r in chosen if all(r["binding"][k]==out[k] for k in (
            "project_id","entry_id","entry_digest","snapshot_id","snapshot_digest")))
        plans={r["plan_id"] for r in exact}
        if len(exact)==len(chosen) and len(plans)==1:
            out.update(plan_id=next(iter(plans)),review_ids=tuple(r["id"] for r in exact))
    except _BAD:
        pass  # No guessing: an uncertain history is not a backlink.
    return out



def _correction(project, key):
    if type(key) is not CorrectionKey or key.kind not in _CORRECTIONS:
        raise ValueError("请选择确切的更正事件。")
    extra, field, _, _ = _CORRECTIONS[key.kind]
    ledger = project[extra][field]
    rows = [r for r in ledger if r["id"]==key.event_id]
    if len(rows)!=1 or rows[0]["digest"]!=key.digest:
        raise ValueError("确切更正或摘要不一致。")
    return rows[0]


def _description(project, key):
    r=_correction(project,key)
    _,_,record,t=_CORRECTIONS[key.kind]
    return dict(key=key,kind=key.kind,event_id=key.event_id,record_id=r[record],at=r[t])


def _related(project, output):
    keys=[]
    for kind,(extra,field,_,_) in _CORRECTIONS.items():
        for row in project[extra][field]:
            if any(r["id"]==output.entry_id and r["snapshot_id"]==output.snapshot_id
                   for r in row["impact"]["comparisons"]):
                keys.append(_description(project,CorrectionKey(kind,row["id"],row["digest"])))
    return tuple(keys)


def _receipt_order(project, key, row):
    if key.format=="svg":
        return trace._svg_marker(project,row)
    i, m=trace._marker(project,"csv_receipt_id",key.receipt_id,csv._EVENT)
    if m.get("csv_receipt_digest")!=key.receipt_digest:
        raise ValueError("CSV 回执独立审计摘要不一致。")
    return i


def _order(formal, live, key, row, correction_key):
    if correction_key is None:
        return None
    unknown=("unknown","不能核对该正式更正和回执的唯一审计顺序。",None)
    try:
        archived=_correction(formal,correction_key)
        current=_correction(live,correction_key)
        if archived!=current:
            return unknown
        if correction_key.kind=="conditions":
            conditions.validate_correction_journal(formal)
            pos=_condition_ordinal(formal,archived)
        else:
            identity.validate_identity_rebinds(formal)
            pos=trace._identity_marker(formal,archived)
        before=_receipt_order(formal,key,row)
        if before==pos:
            return unknown
        affected=any(r["id"]==key.entry_id and r["snapshot_id"]==key.snapshot_id
                     for r in archived["impact"]["comparisons"])
        return ("before" if before<pos else "after","依据正式工程中的唯一审计位次，不使用文件时间。",affected)
    except _BAD:
        return unknown


def _proof_current(proof):
    if proof is not None:
        path,volume,hint=proof
        if _file_stamp(path,volume)!=hint:
            raise ValueError("文件或目录在核验期间发生变化。")


class RegisteredOutputs:
    def __init__(self, service):
        self.service=service

    def catalog(self, entry_id, snapshot_id, snapshot_digest):
        """Only registered metadata on a definite comparison; no file checks."""
        s=self.service
        with s._lock:
            p=s.project
            entry=_selected_entry(p,entry_id)
            snap=entry["snapshot"]
            if (snapshot_id,snapshot_digest)!=(snap["id"],snap["digest"]):
                raise ValueError("选择的比较和冻结快照不匹配。")
            result=[]
            for format in _FORMATS:
                for raw in _validated(p,format):
                    if raw["entry_id"]!=entry_id:
                        continue
                    k=_key(raw,format)
                    if not _matches(entry,k):
                        raise ValueError("记录的回执来自另一份快照。")
                    result.append(_label(k,raw,"saved" if _saved(s,k) else "session"))
            return tuple(result)

    def corrections(self):
        """Only correction identities for an explicit comparison of orders."""
        s=self.service
        with s._lock:
            p=s.project
            conditions.validate_correction_journal(p)
            identity.validate_identity_rebinds(p)
            return tuple(_description(p,CorrectionKey(kind,r["id"],r["digest"]))
                         for kind,(extra,field,_,_) in _CORRECTIONS.items() for r in p[extra][field])

    def _select(self,key):
        s=self.service
        with s._lock:
            if type(key) is not ReceiptKey:
                raise ValueError("请选择确切回执。")
            p=s.project
            _validated(p,key.format)
            raw=_find(p,key)
            entry=_selected_entry(p,key.entry_id)
            if not _matches(entry,key):
                raise ValueError("回执和比较来源不相同。")
            return (memory_stamp(s),s.path,p._origin,
                    _label(key,raw,"saved" if _saved(s,key) else "session"),_anchor(entry))

    def _finish(self, selected, formal, doc_proof, measured, correction_key, cancelled):
        s=self.service
        stamp,_,_,row,anchor=selected
        key=row["key"]
        _check(cancelled)
        wanted=_find(formal,key)
        if wanted["size_bytes"]!=row["size_bytes"] or wanted["sha256"]!=row["sha256"]:
            raise ValueError("回执的正式字节证明与当前行不一致。")
        old=_selected_entry(formal,key.entry_id)
        if not _matches(old,key):
            raise ValueError("不是原正式工程的冻结证据。")
        with s._lock:
            if stamp!=memory_stamp(s) or not _saved(s,key):
                raise ValueError("工程或保存状态变化，请重新核对。")
            live=s.project
            if _find(live,key)!=wanted:
                raise ValueError("回执在核验过程中发生变化。")
            entry=_selected_entry(live,key.entry_id)
            if not _matches(entry,key):
                raise ValueError("比较在核验过程中发生变化。")
            science=trace._check_scientific_state(CompareSource(s),entry)
            anchor=_with_review_anchor(s,entry)
            try:
                related=_related(live,key)
                related_state="known"
            except _BAD:
                related,related_state=(),"unknown"
            order=_order(formal,live,key,wanted,correction_key)
        _check(cancelled)
        _proof_current(doc_proof)
        if measured:
            _proof_current(measured.proof)
            if measured.state=="measured":
                ok=measured.size==row["size_bytes"] and measured.digest==row["sha256"]
                measured=_Bytes("match" if ok else "mismatch",
                    "所选文件与此回执的登记字节一致；这不等于科研仍有效。" if ok
                    else "所选文件的 SHA-256 与回执不一致。",
                    measured.size,measured.digest)
        with s._lock:
            if stamp!=memory_stamp(s):
                raise ValueError("核验已过期。")
        return _report(row,b=measured,anchor=anchor,science=science,order=order,related=related,related_state=related_state)

    def _inspect(self,key,target,correction_key,cancelled,*,capture=False,limit=MAX_FILE_BYTES):
        row,anchor=None,None
        try:
            _check(cancelled)
            selected=self._select(key)
            _,path,origin,row,anchor=selected
            if row["registration"]!="saved":
                b=_Bytes("unavailable","回执尚未随工程正式保存，未读取所选文件。") if target is not None else None
                return _report(row,b=b,anchor=anchor),None
            formal,proof=_formal(origin,path,cancelled)
            if (not _matches(_selected_entry(formal,key.entry_id),key)
                    or _find(formal,key)["sha256"]!=row["sha256"]):
                raise ValueError("所选回执不属于这份正式工程。")
            b=(_payload(target,key.format,{row["size_bytes"]},cancelled,capture=capture,limit=limit)
               if target is not None else None)
            report=self._finish(selected,formal,proof,b,correction_key,cancelled)
            return report,b.raw if b is not None and report["bytes_state"]=="match" else None
        except _Cancelled:
            return _report(row,b=_Bytes("cancelled","已取消；未将外部文件或结果登记到工程。"),
                           anchor=anchor,registration="unknown"),None
        except _BAD:
            return _report(row,b=_Bytes("unavailable","无法核对确切回执、正式工程或文件；请重新选择。"),
                           registration="unknown",science={"state":"unknown","reason":"未核对确切科研依据。","warnings":[]}),None

    def inspect(self, row_key, target=None, correction_key=None, *, cancelled=None):
        return self._inspect(row_key,target,correction_key,cancelled)[0]

    def registered_bytes(self,row_key,explicit_path,size_limit,*,cancelled=None):
        """Return only exact saved original output bytes from the verified handle."""
        if type(size_limit) is not int or not 0<size_limit<=MAX_HANDOFF_ITEM or explicit_path is None:
            raise ValueError("请明确选择本机输出文件，且单件上限不超过 4 MiB。")
        report,raw=self._inspect(row_key,explicit_path,None,cancelled,capture=True,limit=size_limit)
        if report["bytes_state"]!="match" or report["registration"]!="saved" or raw is None:
            raise ValueError(report["bytes_reason"])
        return report,raw

    def reverse(self, format, target, *, cancelled=None):
        """Locate uniquely by bytes in this editor's verified formal receipts."""
        s=self.service
        try:
            _check(cancelled)
            with s._lock:
                p=s.project
                stamp,path,origin=memory_stamp(s),s.path,p._origin
                candidates=[]
                for r in _validated(p,format):
                    k=_key(r,format)
                    if _saved(s,k):
                        candidates.append(_label(k,r,"saved"))
            if not candidates:
                return _report(b=_Bytes("unavailable","本工程没有此格式的正式回执；未读取文件。"))
            formal,proof=_formal(origin,path,cancelled)
            for row in candidates:
                k=row["key"]
                _find(formal,k)
            b=_payload(target,format,{row["size_bytes"] for row in candidates},cancelled)
            _check(cancelled)
            with s._lock:
                if stamp!=memory_stamp(s):
                    raise ValueError("回执目录已变化。")
            _proof_current(proof)
            if b.state!="measured":
                return _report(b=b)
            _proof_current(b.proof)
            matches=[r for r in candidates if (r["size_bytes"],r["sha256"])==(b.size,b.digest)]
            if len(matches)!=1:
                msg=("所选字节对应多条正式回执；请明确选择一条登记，不按最新匹配。"
                     if matches else "本工程没有和此文件长度及 SHA-256 同时一致的正式回执。")
                return _report(b=_Bytes("ambiguous" if matches else "mismatch",msg,b.size,b.digest))
            row=matches[0]
            anchor=_anchor(_selected_entry(formal,row["key"].entry_id))
            return self._finish((stamp,path,origin,row,anchor),formal,proof,b,None,cancelled)
        except _Cancelled:
            return _report(b=_Bytes("cancelled","已取消核验。"))
        except _BAD:
            return _report(b=_Bytes("unavailable","正式工程、回执或选择已经变化，反查未定位。"))

