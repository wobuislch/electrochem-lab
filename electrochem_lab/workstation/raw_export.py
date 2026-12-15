"""Bounded, provenance-preserving raw table export for the 5.1 preview."""
from __future__ import annotations

import csv
import hashlib
import io
import os
from pathlib import Path
import tempfile

from ..desktop.exporter import _cell, _csv_cell, _xlsx


_FIELDS=("dataset_id","name","record_id","x_unit","y_unit","method","project_id",
         "sample_id","electrode_id","batch_id","acquisition_id","trace_sha256","source_sha256")
_COLUMNS=(*_FIELDS,"x","y")


def _metadata(d, links, project_id):
    m=d["metadata"]
    return (d["id"],d["name"],links[d["id"]],d.get("x_unit"),d.get("y_unit"),d.get("method"),
        project_id,m.get("sample_id"),m.get("electrode_id"),m.get("batch_id"),
        m.get("acquisition_id"),d["trace_sha256"],d["source"]["sha256"])


def _matrix(datasets,links,project_id,*,cells,exact=False):
    from .calibration_report import exact_identities
    yield [*_COLUMNS,"identity_utf8_json"] if exact else list(_COLUMNS)
    for d in datasets:
        values=_metadata(d,links,project_id)
        metadata=tuple(cells(v) for v in values)
        identity=(cells(exact_identities({**dict(zip(_FIELDS,values)), "replicate_id":d["metadata"].get("replicate_id")})),) if exact else ()
        for x,y in zip(d["x"],d["y"],strict=True):
            yield (*metadata,cells(x),cells(y),*identity)


def _publish_new(temporary,target):
    """Atomic publication to a new name. Never use replace on user export paths."""
    if os.name=="nt":
        # Python's Windows rename fails if destination already exists.
        os.rename(temporary,target)
    else:
        # POSIX rename would silently replace. Hard-link first, then unlink the temp.
        os.link(temporary,target)


def export_raw(path,datasets,links,project_id,*,exact=False):
    """Stream data from validated immutable vectors; no per-point retained dictionary."""
    target=Path(path)
    fmt=target.suffix.lower()
    if fmt not in (".csv",".xlsx"):
        raise ValueError("仅支持 .csv 和 .xlsx。")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"文件已存在，未覆盖：{target.name}")
    chosen=tuple(datasets)
    rows=sum(len(d["x"]) for d in chosen)
    if not rows:
        raise ValueError("请提供至少一条字段记录。")
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode="wb",dir=target.parent,
                                         prefix=".ecl-raw-",suffix=".part",delete=False) as file:
            temp=Path(file.name)
            if fmt==".csv":
                # Same BOM, dialect, header order and escaping as the existing exporter.
                text=io.TextIOWrapper(file,encoding="utf-8-sig",newline="")
                try:
                    csv.writer(text).writerows(_matrix(chosen,links,project_id,
                        cells=lambda v:_csv_cell(_cell(v)),exact=exact))
                    text.flush()
                finally:
                    text.detach()
            else:
                _xlsx(_matrix(chosen,links,project_id,cells=_cell,exact=exact),file)
            file.flush()
            os.fsync(file.fileno())
        size=temp.stat().st_size
        with temp.open("rb") as inp:
            sha=hashlib.file_digest(inp,"sha256").hexdigest()
        _publish_new(temp,target)
        return dict(filename=target.name,bytes=size,sha256=sha,rows=rows,columns=[*_COLUMNS,"identity_utf8_json"] if exact else list(_COLUMNS))
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
