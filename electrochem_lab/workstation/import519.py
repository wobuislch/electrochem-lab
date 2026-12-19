"""5.19 reviewed import: revision-bound per-file choices; no new scientific algorithms.

No paths, guesses or selections are published during catalog/preview/review.
At confirm we verify *every* source and archive the same immutable bytes that
the existing parser analyzed; only one publication changes the editable project.
"""
from __future__ import annotations

from concurrent.futures import CancelledError
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

from ..desktop import importer, project, units
from .service import _experiment, _fields

VERSION = "reviewed_import_5.19/1"
MAX_BATCH = 128 * 1024 * 1024      # compressed/raw bytes; existing per-file limits still apply
MAX_BATCH_ROWS = 1_000_000        # bounded atomic pending allocation; never subsample a curve
MAX_FILES = 128
MAP = ("method","x","y","x_source_unit","y_source_unit","x_unit","y_unit","sheet","encoding",
       "delimiter","header_row")
KEY = ("x","y","x_source_unit","y_source_unit","x_unit","y_unit","method")
STRUCTURE = (KeyError, ValueError, TypeError, RuntimeError, ET.ParseError, BadZipFile, OSError, OverflowError)


def _key(path):
    return os.path.normcase(os.path.normpath(project._local(path)))


def _blob(path):
    p = project._local(path)
    if p.suffix.lower() not in importer.SUPPORTED:
        raise ValueError(f"{p}：只支持 CSV、TXT、TSV、XLSX。")
    try:
        if not p.is_file() or not 0 < p.stat().st_size <= importer.MAX_SIZE:
            raise ValueError(f"{p}：文件缺失、为空或超过 32 MiB。")
        with p.open("rb") as f:
            b = f.read(importer.MAX_SIZE+1)
    except OSError as exc:
        raise ValueError(f"{p}：无法读取，请检查文件是否仍在原位置。") from exc
    if not 0 < len(b) <= importer.MAX_SIZE:
        raise ValueError(f"{p}：文件大小已变化或为空。")
    return p, b


def _sum(b):
    return hashlib.sha256(b).hexdigest()


def catalog(path):
    p, b = _blob(path)
    sheets = []
    if p.suffix.lower() == ".xlsx":
        try:
            with ZipFile(io.BytesIO(b)) as z:
                _, states, _ = importer._workbook_directory(z)
            sheets = [{"name": name, "state": state} for name,state in states.items()]
        except STRUCTURE as exc:
            raise ValueError(f"{p}：不能读取工作表目录：{exc}") from exc
    return dict(path=str(p), size_bytes=len(b), sha256=_sum(b), sheets=sheets,
                kind="xlsx" if sheets else "text")


def _mapping(p):
    return {k:p[k] for k in MAP if p.get(k) is not None}


@dataclass(frozen=True)
class _Preview:
    path: str
    sha: str
    size: int
    options: bytes
    headers: tuple
    raw_headers: tuple
    row_count: int
    usable: int


def preview(catalog_dict, mapping=None):
    cat = catalog_dict
    p, b = _blob(cat["path"])
    digest = _sum(b)
    if (digest,len(b)) != (cat["sha256"],cat["size_bytes"]):
        raise ValueError(f"{p}：目录/预览后文件已改变，请重新读取目录。")
    m = dict(mapping or {})
    if set(m)-set(MAP):
        raise ValueError(f"{p}：未知映射参数。")
    if p.suffix.lower()==".xlsx":
        # Fresh catalog metadata is trusted only for hints. Parse the directory from these
        # exact bytes before resolving a single visible-sheet default.
        try:
            with ZipFile(io.BytesIO(b)) as z:
                _, states, _ = importer._workbook_directory(z)
        except STRUCTURE as exc:
            raise ValueError(f"{p}：工作表目录不能读取：{exc}") from exc
        if m.get("sheet") in ("",None):
            if len(states)==1 and next(iter(states.values()))=="visible":
                m["sheet"]=next(iter(states))
            else:
                raise ValueError(f"{p}：请选择确切工作表（不会默认首表或隐藏表）。")
        if not isinstance(m["sheet"],str) or m["sheet"] not in states:
            raise ValueError(f"{p}：指定工作表不存在。")
        if states[m["sheet"]]=="nonworksheet":
            raise ValueError(f"{p} [{m['sheet']}]：此页签不是可读取的普通工作表。")
    elif m.get("sheet"):
        raise ValueError(f"{p}：文本文件没有工作表。")
    try:
        prep = importer._prepare(p,m,blob=b)
        info,rows = prep[2:]
        for axis in ("x","y"):
            source = importer._unit(info["columns"][info[axis]])
            if not source and not m.get(axis+"_source_unit") and m.get(axis+"_unit"):
                raise ValueError(f"{axis.upper()} 来源单位未确认，不能由目标单位推定。")
            if info[axis+"_source_unit"]!=info[axis+"_unit"]:
                units.convert(1.0,info[axis+"_source_unit"],info[axis+"_unit"])
        count=0
        first=last=None
        for i in range(info["header_row"]+1,len(rows)):
            row=rows[i]
            pair=tuple(importer._num(row[c]) if c<len(row) else None for c in (info["x"],info["y"]))
            if None in pair:
                continue
            count+=1
            if first is None:
                first=pair
            last=pair
        def converted(pair):
            if pair is None:
                return None
            return tuple(v if info[a+"_source_unit"]==info[a+"_unit"] else
                         units.convert(v, info[a+"_source_unit"], info[a+"_unit"])
                         for a,v in zip(("x","y"),pair))
        headers=tuple(info["columns"][info[a]] for a in ("x","y"))
        raw_row=rows[info["header_row"]] if info["header_row"]>=0 else ()
        raw_headers=tuple(raw_row[c] if c<len(raw_row) and raw_row[c] else None
                          for c in (info["x"],info["y"]))
        seal=_Preview(str(p),digest,len(b),project._dump(_mapping(info)),headers,raw_headers,
                      info["row_count"],count)
        return dict(**info, path=str(p), sha256=digest, size_bytes=len(b), source_headers=headers,
                    raw_headers=raw_headers,
                    usable_count=count, first_pair=converted(first), last_pair=converted(last),
                    _seal=seal)
    except STRUCTURE as exc:
        raise ValueError(f"{p} [{m.get('sheet') or '文本'}]：{exc}") from exc


@dataclass(eq=False,frozen=True)
class BatchContext:
    project_id: str
    generation: int
    eid: str
    paths: tuple | None
    issued: dict = field(default_factory=dict, repr=False)


@dataclass(frozen=True, eq=False)
class RowToken:
    preview: _Preview
    metadata: bytes
    acquisition_id: str | None
    displayed_labels: tuple = ()  # (field, exact displayed value); never mixed with manual metadata


def batch_context(service, eid, paths=None):
    scope=None if paths is None else tuple(_key(x) for x in paths)
    if scope is not None and (not 0<len(scope)<=MAX_FILES or len(set(scope))!=len(scope)):
        raise ValueError("请选择 1 至 128 个不同路径。")
    with service._lock:
        _experiment(service.project,eid)
        ctx=BatchContext(service.project["id"],service.generation,eid,scope)
        service._import519_context=ctx
        return ctx


def _check(service, ctx):
    if (getattr(service,"_import519_context",None) is not ctx or not isinstance(ctx,BatchContext)
            or service.project["id"]!=ctx.project_id):
        raise ValueError("核对批次或工程已切换。请重新选择并确认。")
    service._confirm(ctx.generation)
    return _experiment(service.project,ctx.eid)


def cancel_context(service,ctx):
    with service._lock:
        if getattr(service,"_import519_context",None) is ctx:
            service._import519_context=None


def invalidate_row(service,ctx,path):
    with service._lock:
        _check(service,ctx)
        ctx.issued.pop(_key(path),None)


_DISPLAYED_IDENTITY = frozenset(("acquisition_id","sample_id","electrode_id"))


def _verify_displayed(dataset, expected):
    # Validate an explicit UI observation against the service result; string
    # equality alone never grants ownership to a manually supplied field.
    for key, displayed in expected:
        if dataset["metadata"].get(key) != displayed:
            raise ValueError(f"{key} 的自动填写值与当前采集登记不一致，请重新选择采集并核对。")


def review(service, context, preview_dict, metadata=None, acquisition_id=None, *, displayed_labels=None):
    s=preview_dict.get("_seal")
    if not isinstance(s,_Preview):
        raise ValueError("必须使用本次文件的映射预览。")
    if (preview_dict.get("path")!=s.path or preview_dict.get("sha256")!=s.sha or
            project._dump(_mapping(preview_dict))!=s.options or
            tuple(preview_dict.get("source_headers",()))!=s.headers or
            tuple(preview_dict.get("raw_headers",()))!=s.raw_headers):
        raise ValueError("预览后列、单位或来源发生变化，请重新预览。")
    with service._lock:
        exp=_check(service,context)
        key=_key(s.path)
        context.issued.pop(key,None)
        if context.paths is not None and key not in context.paths:
            raise ValueError("该文件不属于所选批次。")
        try:
            if not s.usable:
                raise ValueError("所选列没有有效数值对；请重新选择表、表头或列。")
            fields=_fields({k:v for k,v in (metadata or {}).items() if v is not None})
            supplied=units.normalize_method(fields.get("method"))
            registered=units.normalize_method(exp.get("method"))
            if supplied and registered and supplied!=registered:
                raise ValueError("手填方法与实验登记方法冲突。")
            method=supplied or registered
            opts=json.loads(s.options)
            mapped=opts.get("method","")
            if method and mapped and method!=mapped:
                raise ValueError("选列映射与实验/登记的测试方法冲突。")
            if method and not mapped:
                raise ValueError("请用当前实验方法重新预览并核对单位。")
            for a,d in (("x","time"),("y","current" if mapped=="i-t" else "voltage")):
                unit=opts.get(a+"_unit")
                if mapped in ("i-t","OCP") and unit and units.dimension(unit)!=d:
                    raise ValueError(f"{a.upper()} 轴单位不适用于 {mapped}。")
            if acquisition_id is not None and not isinstance(acquisition_id,str):
                raise ValueError("请选择已登记的采集 ID。")
            displayed = {} if displayed_labels is None else displayed_labels
            if (not isinstance(displayed, dict) or displayed.keys() - _DISPLAYED_IDENTITY
                    or displayed.keys() & fields.keys() or (displayed and not acquisition_id)
                    or any(not isinstance(v,str) or not v for v in displayed.values())):
                raise ValueError("自动填写字段必须来自所选采集，不能同时作为手填字段。")
            expected = tuple(sorted(displayed.items()))
            d={"id":uuid4().hex,"experiment_id":context.eid,"method":mapped,"metadata":dict(fields)}
            # Reuse the real lab validator; staging only mutates this disposable draft.
            service._stage_import_link([d],[acquisition_id or None])
            _verify_displayed(d, expected)
            t=RowToken(s,project._dump(fields),acquisition_id or None,expected)
            context.issued[key]=t
            return t
        except (ValueError,KeyError,TypeError) as exc:
            raise ValueError(f"{s.path}：{exc}") from exc


def _membership(service,context,tokens):
    _check(service,context)
    if not 0<len(tokens)<=MAX_FILES or not all(isinstance(t,RowToken) for t in tokens):
        raise ValueError("请先完成每一行核对。")
    keys=[_key(t.preview.path) for t in tokens]
    if len(keys)!=len(set(keys)) or (context.paths is not None and set(keys)!=set(context.paths)):
        raise ValueError("文件选择重复或有未确认的文件，请核对整批。")
    if set(keys)!=set(context.issued) or any(context.issued[k] is not t for k,t in zip(keys,tokens)):
        raise ValueError("存在遗漏或已失效的核对行，请重新确认。")
    if sum(t.preview.size for t in tokens)>MAX_BATCH or sum(t.preview.row_count for t in tokens)>MAX_BATCH_ROWS:
        raise ValueError("本批原始文件超过 128 MiB 或超过一百万行，请分批导入。")
    first=None
    for t in tokens:
        opts=json.loads(t.preview.options)
        signature=t.preview.raw_headers+t.preview.headers+tuple(opts.get(k) for k in KEY)
        if first is not None and signature!=first:
            raise ValueError(f"{t.preview.path}：X/Y 列位置、表头、单位或方法与同批不一致，请分批。")
        first=signature


def validate_batch(service,context,tokens):
    """Read-only summary gate; confirm still rechecks paths, values and identities."""
    with service._lock:
        _membership(service,context,tuple(tokens))
    return True


def confirm(service,context,tokens,*,should_cancel=None):
    tokens=tuple(tokens)
    def cancel():
        if should_cancel and should_cancel():
            raise CancelledError("已取消，全部文件均未导入。")
    with service._lock:
        _membership(service,context,tokens)
    pending=[]
    for t in tokens:
        cancel()
        s=t.preview
        try:
            p,b=_blob(s.path)
            if _sum(b)!=s.sha or len(b)!=s.size:
                raise ValueError("预览后文件已改变，请重新核对这一行。")
            opts=json.loads(s.options)
            prep=importer._prepare(p,opts,blob=b)
            info=prep[2]
            if (project._dump(_mapping(info))!=s.options or
                    tuple(info["columns"][info[a]] for a in ("x","y"))!=s.headers):
                raise ValueError("重读的工作表、列或单位与已确认映射不同。")
            d=importer._dataset_from_prepared(prep,opts)
            d["mapping"].update(mapping_version=VERSION,x_header=s.raw_headers[0],y_header=s.raw_headers[1])
            d["trace_sha256"]=project.trace_digest(d)
            d["experiment_id"]=context.eid
            d["metadata"].update(json.loads(t.metadata))
            pending.append(d)
            del prep,b
        except STRUCTURE as exc:
            raise ValueError(f"{s.path}：{exc}") from exc
    # Earlier paths can change while later files are parsed. Recheck their bytes;
    # the archive and observations always come from the original verified snapshot,
    # never from this later read. External files may of course change after import.
    for t in tokens:
        cancel()
        _,b=_blob(t.preview.path)
        if len(b)!=t.preview.size or _sum(b)!=t.preview.sha:
            raise ValueError(f"{t.preview.path}：提交期间来源改变，整批未导入。")
        del b
    with service._lock:
        cancel()
        _membership(service,context,tokens)
        links=service._stage_import_link(pending,[t.acquisition_id for t in tokens])
        for ds, token in zip(pending, tokens):
            _verify_displayed(ds, token.displayed_labels)
        cancel()
        ids=[d["id"] for d in pending]
        # Guard the very short publication, including an exception raised by a
        # later projection hook. No snapshots or copies of prior long arrays.
        hist=service.project["history"]
        counts=(len(service.datasets),len(hist),service.generation,service.dirty)
        ledgers=(service.project["lab52"]["dataset_links"], service.project["extra58"]["label_origins"])
        if any(i in store for i in ids for store in ledgers):
            raise ValueError("新数据标识与已有记录冲突，未提交。")
        try:
            service.datasets.extend(pending)
            service._publish_import_link(links)
            service._change("逐份核对后导入并关联数据",dataset_ids=ids,experiment_id=context.eid)
        except Exception:
            del service.datasets[counts[0]:]
            del hist[counts[1]:]
            for store in ledgers:
                for i in ids:
                    store.pop(i,None)
            service.generation,service.dirty=counts[2:]
            raise
        service._import519_context=None
    return ids
