"""R6: explicit, bounded, local-only handoff; do not execute or restore member payloads."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from html import unescape
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import unquote
from uuid import uuid4
import zipfile
import zlib

from ..desktop.project import MAX_PROJECT_BYTES
from ..workstation.attachment_archive517 import resolve_attachment_recovery
from ..workstation.attachment_copy517 import validate_attachment_bytes
from ..workstation.comparison_csv_check5121 import _read_fd, _stat_stamp, _volume
from ..workstation.lab_trace import _absolute, _ordinary, guard_output
from ..workstation.raw_export import _publish_new
from ..workstation.source_copy5_11_3 import _protect_source_locations

MAX_ITEM=4*1024*1024
MAX_PAYLOAD=16*1024*1024
MAX_ITEMS=16
MAX_CONTROL=128*1024
MAX_PACKAGE=MAX_PAYLOAD+MAX_CONTROL+16*1024
BLOCK=256*1024
SCHEMA="electrochem.local-handoff/1"
README=("ElectroChem Lab | 本机离线交接\n"
        "items 下仅含逐件人工复核确认后纳入的原字节，历史与待核状态不是正式科研资格。\n"
        "manifest.json 与整包 SHA-256 仅可用于完整性核对，不证明作者、保密合规、科学结论或原件仍在。\n"
        "不含完整工程，不应在其它电脑上作为可编辑工程打开；须另获授权才可外发。\n").encode("utf-8")
SHA=re.compile(r"[0-9a-f]{64}\Z")
SUFFIX={"attachment":{".txt",".pdf"},"output":{".csv",".svg"}}
STATE={"attachment":{"archived"},"output":{"current","historical","review"}}
URL=re.compile(r"(?:https?|ftp|file)://[^\s<>'\";,\]]+",re.I)
URI_OK={"http://www.w3.org/2000/svg","http://www.w3.org/1999/xlink",
        "http://www.w3.org/1999/02/22-rdf-syntax-ns#","http://purl.org/dc/elements/1.1/",
        "http://creativecommons.org/ns#","http://purl.org/dc/dcmitype/StillImage",
        "https://matplotlib.org/","https://matplotlib.org",
        "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd",
        "http://www.w3.org/TR/2001/REC-SVG-20010904/DTD/svg10.dtd"}
PRIVATE=re.compile(
    r"(?i)(?<![a-z0-9])[a-z]:[\\/]|\\\\[^\\\r\n]+\\|(?:^|[\s'\"(])/(?:Users|home|mnt|etc)/"
    r"|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|(?:\.aws|\.codex|\.git)[\\/]"
    r"|\b(?:private[-_ ]key|api[-_ ]key|password|access[-_ ]token)\b\s*[:=]"
    r"|(?:个人资料|身份证号|私人邮箱|真实姓名)\s*[:：]",re.M)

class HandoffError(ValueError):
    """A local, actionable error; deliberately no original filename or path in messages."""

class HandoffCancelled(HandoffError):
    pass

@dataclass(frozen=True)
class _ArchiveKey:
    attachment_id: str
    owner_id: str
    archive_id: str
    digest: str
    sha256: str
    size: int
    format: str

@dataclass(frozen=True)
class InventoryRow:
    source: str
    key: object
    title: str
    status: str
    reason: str
    format: str
    selectable: bool
    requires_file: bool

@dataclass(frozen=True)
class Inventory:
    rows: tuple[InventoryRow,...]
    token: tuple

@dataclass(frozen=True)
class HandoffChoice:
    row: InventoryRow
    path: str|Path|None=None

@dataclass(frozen=True)
class PreviewItem:
    review_key: str
    title: str
    alias: str
    format: str
    size: int
    sha256: str
    source: str
    status: str
    reason: str

@dataclass(frozen=True)
class ReviewConsent:
    review_key: str
    sha256: str
    size: int
    confirmed: bool=False

@dataclass(frozen=True)
class Preview:
    items: tuple[PreviewItem,...]
    target_zip: Path
    token: tuple

@dataclass(frozen=True)
class PackageItem:
    alias: str
    member: str
    format: str
    size: int
    sha256: str
    source: str
    status: str

@dataclass(frozen=True)
class PackageReceipt:
    sha256: str
    size: int
    items: tuple[PackageItem,...]
    path: Path
    warnings: tuple[str,...]=()

@dataclass(frozen=True)
class _Selected:
    item: PreviewItem
    choice: HandoffChoice
    raw: bytes
    locator: object

def _check(cancelled):
    if cancelled is not None and cancelled():
        raise HandoffCancelled("已取消；未提交新的交接包。")

def _size(size,maximum=MAX_ITEM):
    return type(size) is int and 0<size<=maximum

def _sha(value):
    return isinstance(value,str) and SHA.fullmatch(value) is not None

def _path(value,fmt):
    try:
        p=_absolute(value)
    except (TypeError, OSError, ValueError) as exc:
        raise HandoffError("请选择具体的本机普通文件。") from exc
    if p.suffix.lower()!=fmt:
        raise HandoffError("文件扩展名与所选确切条目不符。")
    return p

def _stable(path, max_bytes, cancelled=None, *, keep=True):
    """Bounded one-handle measurement. No traversal of an in-document locator."""
    _check(cancelled)
    volume=_volume(path)
    def current():
        if _volume(path)!=volume:
            raise HandoffError("所选文件卷已变化。")
        return _stat_stamp(_ordinary(path).lstat())
    before=current()
    if not _size(before[2],max_bytes):
        raise HandoffError("所选文件大小超过本次核验限制或为空。")
    fd=_read_fd(path)
    try:
        inner=_stat_stamp(os.fstat(fd))
        if inner[:4]!=before[:4] or current()!=before:
            raise HandoffError("读取前所选文件已变化。")
        remaining=before[2]
        content=bytearray() if keep else None
        h=sha256()
        while remaining:
            _check(cancelled)
            blob=os.read(fd,min(BLOCK,remaining))
            if not blob:
                raise HandoffError("所选文件未能完整读取。")
            h.update(blob)
            if content is not None:
                content.extend(blob)
            remaining-=len(blob)
        _check(cancelled)
        if _stat_stamp(os.fstat(fd))!=inner or current()!=before:
            raise HandoffError("读取期间所选文件发生变化。")
        return h.hexdigest(), before, bytes(content) if content is not None else None
    finally:
        os.close(fd)

def _privacy(raw,fmt):
    """Conservative rejection only. Passing never substitutes for a human review."""
    if fmt==".pdf":
        # Syntax already checked by the original attachment validator. Opaque
        # pages/metadata still need human review. Reject conspicuous active or
        # identity metadata; do not parse, launch or rewrite the document.
        if re.search(rb"/(?:Author|URI|OpenAction|Launch|JavaScript|JS|EmbeddedFiles?|Encrypt)\b",
                     raw,re.I):
            raise HandoffError("所选 PDF 有未安全核清的作者、链接、活动内容或加密。")
        text=raw.decode("latin-1")
    else:
        try:
            text=raw.decode("utf-8-sig","strict")
        except UnicodeError as exc:
            raise HandoffError("所选文字编码不能可靠确认；不建议交接原字节。") from exc
        if any(c in text for c in ("\0","\u202e","\u202d","\u2066","\u2067","\u2068","\u2069")):
            raise HandoffError("所选内容含未核清的控制字符。")
        if fmt==".svg":
            if not re.search(r"<svg(?:\s|>)",text,re.I):
                raise HandoffError("所选图件不是可判定的被动 SVG。")
            if re.search(r"<!ENTITY|<(?:script|foreignObject|iframe)\b|\bon[a-z]+\s*=|(?:javascript|data):",text,re.I):
                raise HandoffError("所选 SVG 含活动或未可核清的内容。")
    # No resource opening, external URL lookup, rendering or embedded scripts.
    # Percent/entity decoding is for a warning, not a representation of every
    # possible private value in PDF, comments or arbitrary report text.
    expanded=text
    for _ in range(2):
        expanded=unquote(unescape(expanded))
    if PRIVATE.search(expanded):
        raise HandoffError("所选原字节含疑似私密路径或身份字段；请排除，或另行生成新成果。")
    for url in URL.findall(expanded):
        if fmt!=".svg" or url not in URI_OK:
            raise HandoffError("所选原字节含未核清的外部地址。")

def _item_meta(x):
    return {"alias":x.alias,"member":x.member,"format":x.format,"bytes":x.size,
            "sha256":x.sha256,"source":x.source,"status":x.status}

def _member(i,fmt):
    return f"items/item-{i:03d}{fmt}"

def _manifest(items):
    return (json.dumps({"schema":SCHEMA,"items":[_item_meta(x) for x in items]},
                       sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode("ascii")

def _no_duplicates(pairs):
    out={}
    for k,v in pairs:
        if k in out:
            raise HandoffError("交接清单有重复字段。")
        out[k]=v
    return out

def _verify_blob(raw,cancelled=None):
    _check(cancelled)
    if len(raw)<22 or len(raw)>MAX_PACKAGE:
        raise HandoffError("不是受限大小的离线交接包。")
    sig,disk,cd_disk,this_count,count,cd_size,offset,comment=struct.unpack("<4s4H2IH",raw[-22:])
    if (sig!=b"PK\x05\x06" or disk or cd_disk or this_count!=count
            or not 3<=count<=MAX_ITEMS+2 or comment or cd_size>4096
            or offset+cd_size!=len(raw)-22):
        raise HandoffError("ZIP 中央目录格式不符合本机交接规范。")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            infos=package.infolist()
            if len(infos)!=count or len(package.namelist())!=len({n.casefold() for n in package.namelist()}):
                raise HandoffError("交接包存在重复或额外成员。")
            if package.namelist()[:2]!=["README.txt","manifest.json"]:
                raise HandoffError("缺少规范说明或清单。")
            prior=0
            for info in infos:
                _check(cancelled)
                mode=info.external_attr>>16
                if (info.flag_bits not in (0,0x800) or info.compress_type!=zipfile.ZIP_STORED
                        or info.file_size!=info.compress_size or info.extra or info.comment or info.is_dir()
                        or stat.S_IFMT(mode)!=stat.S_IFREG or not _size(info.file_size,MAX_ITEM)
                        or info.header_offset!=prior or info.orig_filename!=info.filename):
                    raise HandoffError("不允许加密、压缩、特殊、重叠或不规范的包成员。")
                # Exact sequential local records, no foreign prefixes, local
                # extras or pass-through payload. This is the layout we write.
                end=prior+30
                if end>offset:
                    raise HandoffError("ZIP 成员头超出边界。")
                header=struct.unpack("<4s5H3I2H",raw[prior:end])
                sign,_,flags,method,_,_,crc,compressed,uncompressed,ns,ex=header
                if (sign!=b"PK\x03\x04" or flags!=info.flag_bits or method!=0 or crc!=info.CRC
                        or compressed!=info.file_size or uncompressed!=info.file_size or ex
                        or raw[end:end+ns]!=info.filename.encode("ascii","strict")):
                    raise HandoffError("ZIP 局部与中央目录描述不相符。")
                prior=end+ns+info.file_size
            if prior!=offset or sum(i.file_size for i in infos[:2])>MAX_CONTROL:
                raise HandoffError("离线包控制数据或记录尾界异常。")
            if package.read("README.txt")!=README:
                raise HandoffError("不是程序生成的固定本机说明。")
            manifest=json.loads(package.read("manifest.json").decode("ascii"),
                                object_pairs_hook=_no_duplicates)
            if (not isinstance(manifest,dict) or set(manifest)!={"schema","items"}
                    or manifest["schema"]!=SCHEMA or not isinstance(manifest["items"],list)
                    or len(manifest["items"])!=count-2):
                raise HandoffError("清单类型或成员数量不符合规范。")
            items=[];total=0
            for i,obj in enumerate(manifest["items"],1):
                _check(cancelled)
                if not isinstance(obj,dict) or set(obj)!={"alias","member","format","bytes","sha256","source","status"}:
                    raise HandoffError("交接清单包含不能公示的字段。")
                if not all(isinstance(obj[k],str) for k in ("alias","member","format","sha256","source","status")):
                    raise HandoffError("清单字段类型不符合规范。")
                src= obj["source"]; fmt=obj["format"]
                if (src not in SUFFIX or fmt not in SUFFIX[src] or obj["status"] not in STATE[src]
                        or obj["alias"]!=f"item-{i:03d}" or obj["member"]!=_member(i,fmt)
                        or not _size(obj["bytes"]) or not _sha(obj["sha256"])):
                    raise HandoffError("清单不存在该匿名条目、类型或完整性字段。")
                info=infos[i+1]
                total+=obj["bytes"]
                if info.filename!=obj["member"] or info.file_size!=obj["bytes"] or total>MAX_PAYLOAD:
                    raise HandoffError("包内成员与清单不一致或超过总限制。")
                data=package.read(info)
                if sha256(data).hexdigest()!=obj["sha256"]:
                    raise HandoffError("包内成员摘要不一致。")
                items.append(PackageItem(obj["alias"],obj["member"],fmt,len(data),obj["sha256"],src,obj["status"]))
            if _manifest(items)!=package.read("manifest.json"):
                raise HandoffError("清单不是规范匿名格式。")
            return tuple(items)
    except (zipfile.BadZipFile,zlib.error,UnicodeError,json.JSONDecodeError,RuntimeError,OverflowError,RecursionError) as exc:
        raise HandoffError("交接包结构或成员完整性核验失败。") from exc

def verify_package(path, *, cancelled=None):
    """One explicit local ZIP; no extraction, source access, links or privacy assertion."""
    file=_path(path,".zip")
    h,stamp,raw=_stable(file,MAX_PACKAGE,cancelled)
    return PackageReceipt(h,stamp[2],_verify_blob(raw,cancelled),file)

def _zipinfo(name):
    zi=zipfile.ZipInfo(filename=name,date_time=(1980,1,1,0,0,0))
    zi.create_system=3
    zi.external_attr=0o100600<<16
    zi.compress_type=zipfile.ZIP_STORED
    return zi

def _write_package(stream,payload,items,cancelled):
    with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_STORED,allowZip64=False) as z:
        z.writestr(_zipinfo("README.txt"),README)
        z.writestr(_zipinfo("manifest.json"),_manifest(items))
        for selected,item in zip(payload,items,strict=True):
            _check(cancelled)
            z.writestr(_zipinfo(item.member),selected.raw)

def _parent(path):
    volume=_volume(path)
    _ordinary(path,output=True)
    s=path.parent.lstat()
    if (not stat.S_ISDIR(s.st_mode) or getattr(s,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT
            or _volume(path)!=volume):
        raise HandoffError("所选交接目标不是稳定的本机目录。")
    return volume,s.st_dev,s.st_ino

def _cleanup_owned(path,owner):
    """Never remove a competing file or follow a changed parent during rollback."""
    if not path or owner is None:
        return ()
    try:
        if _parent(path)!=owner[0]:
            return ("暂存位置已变化，未清理。",)
        try:
            now=_stat_stamp(path.lstat())[:2]
        except FileNotFoundError:
            return ()
        if now!=owner[1]:
            return ("暂存身份已变化，未清理别的文件。",)
        path.unlink()
        return ()
    except (OSError,ValueError):
        return ("完整包已发布；本次暂存未清理。",)

class OfflineHandoff:
    """A window-local selection. Only the live exact preview can authorize a write."""
    def __init__(self,service):
        self.service=service
        self._gate=RLock()
        self._pending=None

    def _stamp(self):
        s=self.service
        with s._lock:
            return (id(s.project),s.project["id"],s.path,s.project._origin,s.generation,str(s.draft_path))

    def delivery_current(self,item):
        return isinstance(item,(Inventory,Preview)) and item.token==self._stamp()

    def _assert_stamp(self,token):
        if token!=self._stamp():
            raise HandoffError("工程、正式源或选择已变化；请重新预检。")

    def _formal(self,token,cancelled):
        self._assert_stamp(token)
        path,old=token[2:4]
        if path is None or not old or old[0]!=path:
            raise HandoffError("请选择随本工程正式保存的附件或回执；恢复草稿不能交接。")
        digest,stamp,_=_stable(_absolute(path),MAX_PROJECT_BYTES,cancelled,keep=False)
        if digest!=old[1]:
            raise HandoffError("同路径正式工程已变化；请重新打开后审核。")
        self._assert_stamp(token)
        return stamp

    def inventory(self,kind="project",target_id=None,exact_entry=None):
        """No reads or hashes of external files, not even selected filenames."""
        s=self.service
        with s._lock:
            token=self._stamp()
            summary=s.attachment_handoff(kind,target_id)
            rows=[]
            active=s.project["extra517"]["attachment_archives"]
            for t in summary.rows:
                row=active.get(t.id,{})
                selectable=(t.status=="saved" and t.formal is True and t.expected is True
                            and _size(row.get("size")) and _sha(row.get("sha256"))
                            and row.get("suffix") in SUFFIX["attachment"])
                key=_ArchiveKey(t.id,t.target_id,row["id"],row["digest"],row["sha256"],row["size"],row["suffix"]) if selectable else t.id
                reason=(t.reason if t.status!="external" else "仅外链；原件状态未核，不读取或收录。")
                rows.append(InventoryRow("attachment",key,t.name,t.status,reason,
                            row.get("suffix",""),selectable,False))
        if exact_entry is not None:
            from .r6_outputs import RegisteredOutputs
            if not isinstance(exact_entry,(tuple,list)) or len(exact_entry)!=3:
                raise HandoffError("请选择确切条目和快照的绑定键。")
            for row in RegisteredOutputs(s).catalog(*exact_entry):
                f=row["format"];fmt="."+f.lower().lstrip(".")
                status=row["registration"];key=row["key"]
                valid=(status=="saved" and fmt in SUFFIX["output"]
                       and _size(row["size_bytes"]) and _sha(row["sha256"]))
                rows.append(InventoryRow("output",key,fmt[1:].upper()+" · "+row["receipt_id"][-8:],
                    status,"需要明确选择并逐件复核原文件。",fmt,valid,True))
        self._assert_stamp(token)
        return Inventory(tuple(rows),token)

    def _destination(self,value):
        s=self.service
        path=_path(value,".zip")
        stamp=_parent(path)
        # Compare old path strings, never stat an original attachment, run link
        # or dataset. Do not let a missing historical source become a new target.
        guard_output(s.project,path)
        _protect_source_locations(s,path)
        lease=getattr(s,"_recovered",None)
        if path in (s.path,s.draft_path,getattr(lease[0],"path",None) if lease else None):
            raise HandoffError("交接目标不能覆盖工程、草稿或原件。")
        try:
            path.lstat()
        except FileNotFoundError:
            return path,stamp
        raise HandoffError("目标已存在；不会覆盖或自动更名。")

    def _select(self,choice,token,cancelled):
        _check(cancelled);self._assert_stamp(token)
        if not isinstance(choice,HandoffChoice) or not isinstance(choice.row,InventoryRow):
            raise HandoffError("只接受用户明确选择的附件或回执。")
        r=choice.row;key=r.key;s=self.service
        if not r.selectable or not (r.format in SUFFIX.get(r.source,set())):
            raise HandoffError("该条目未随工程正式保存、已移除、仅外链或尚待核。")
        if r.source=="attachment":
            if choice.path is not None or not isinstance(key,_ArchiveKey):
                raise HandoffError("内档不接受外部位置替换。")
            with s._lock:
                now=s._handoff_row(key.attachment_id)
                if not (now.status=="saved" and now.formal is True and now.expected is True
                        and now.target_id==key.owner_id):
                    raise HandoffError("该正式内档记录已变化或不再具备资格。")
                request=s.prepare_attachment_recovery(key.attachment_id)
                meta,raw=resolve_attachment_recovery(s,request)
            if (meta["id"],meta["digest"],meta["record_id"],meta["attachment_id"],
                meta["size"],meta["sha256"],meta["suffix"])!=(
                    key.archive_id,key.digest,key.owner_id,key.attachment_id,key.size,key.sha256,key.format):
                raise HandoffError("归属、归档版本或附件字节身份不匹配。")
            validate_attachment_bytes(raw,suffix=key.format,size=key.size,sha256=key.sha256)
            status,locator="archived",key
        else:
            from .r6_outputs import ReceiptKey, RegisteredOutputs
            if not isinstance(key,ReceiptKey) or key.project_id!=token[1] or choice.path is None:
                raise HandoffError("请为确切已保存回执明确选择本机产物。")
            path=_path(choice.path,r.format);v=_volume(path)
            before=_stat_stamp(_ordinary(path).lstat())
            if not _size(before[2]):
                raise HandoffError("所选产物不在单件容量限制内。")
            report,raw=RegisteredOutputs(s).registered_bytes(key,path,MAX_ITEM,cancelled=cancelled)
            if _volume(path)!=v or _stat_stamp(_ordinary(path).lstat())!=before:
                raise HandoffError("所选产物位置或内容在核验期间变了。")
            if (report.get("key")!=key or report.get("registration")!="saved"
                    or report.get("bytes_state")!="match" or report.get("size_bytes")!=len(raw)
                    or report.get("sha256")!=sha256(raw).hexdigest()
                    or "."+str(report.get("format","")).lower().lstrip(".")!=r.format):
                raise HandoffError("文件不匹配该条正式回执；不使用其他同值条目。")
            state=report.get("science_state")
            status=state if state in ("current","historical") else "review"
            locator=(key,path,v,before,status)
        if type(raw) is not bytes or not _size(len(raw)):
            raise HandoffError("没有读取到有界、完整的原字节。")
        _privacy(raw,r.format)
        self._assert_stamp(token);_check(cancelled)
        return raw,status,locator

    def prepare(self,choices,target_zip,*,cancelled=None):
        """Prepare without writing anything to the destination, profile or source."""
        with self._gate:
            self._pending=None
            selected=[]
            for choice in choices:
                _check(cancelled)
                if len(selected)>=MAX_ITEMS:
                    raise HandoffError("最多明确选择 16 件材料。")
                if not isinstance(choice,HandoffChoice) or not isinstance(choice.row,InventoryRow):
                    raise HandoffError("只接受逐件明确选择。")
                selected.append(choice)
            if not selected:
                raise HandoffError("未选中任何合格材料。")
            if any(x.row.key==y.row.key and x.row.source==y.row.source for i,x in enumerate(selected) for y in selected[:i]):
                raise HandoffError("同一条证据不能重复加入。")
            token=self._stamp();formal=self._formal(token,cancelled)
            path,directory=self._destination(target_zip)
            total=0;checked=[]
            for i,choice in enumerate(selected,1):
                raw,status,locator=self._select(choice,token,cancelled)
                total+=len(raw)
                if total>MAX_PAYLOAD:
                    raise HandoffError("交接总原字节超过 16 MiB。")
                reason={"archived":"已正式保存的内档；仍须人工逐件复核原字节。",
                        "current":"当前证据可核；不代表可外发。",
                        "historical":"历史科研产物；不冒充当前结果。",
                        "review":"当前科研资格待核；只交接原始回执字节。"}[status]
                item=PreviewItem(uuid4().hex,choice.row.title,f"item-{i:03d}",choice.row.format,
                                 len(raw),sha256(raw).hexdigest(),choice.row.source,status,reason)
                checked.append(_Selected(item,choice,raw,locator))
            self._assert_stamp(token);_check(cancelled)
            preview=Preview(tuple(x.item for x in checked),path,token)
            self._pending=(preview,directory,formal,tuple(checked))
            return preview

    def review_bytes(self,preview,review_key):
        with self._gate:
            if not self._pending or self._pending[0] is not preview:
                raise HandoffError("此预览已被撤销或替换。")
            self._assert_stamp(preview.token)
            for item in self._pending[3]:
                if item.item.review_key==review_key:
                    return item.raw
            raise HandoffError("请明确选择一条预览材料。")

    def discard(self,preview):
        with self._gate:
            if self._pending and self._pending[0] is preview:
                self._pending=None

    def publish(self,preview,approved,*,cancelled=None):
        """Re-authorize exact set, verify staged ZIP, then one atomic no-clobber publication."""
        with self._gate:
            pending=self._pending
            self._pending=None  # even failure/cancel requires a new preview
            if pending is None or pending[0] is not preview:
                raise HandoffError("此预览不再有效，需重新预检和确认。")
            _,directory,formal,checked=pending
            expected={x.item.review_key:(x.item.sha256,x.item.size) for x in checked}
            decisions={}
            for ack in approved:
                _check(cancelled)
                if (not isinstance(ack,ReviewConsent) or ack.confirmed is not True
                        or not isinstance(ack.review_key,str) or ack.review_key not in expected
                        or ack.review_key in decisions or not _size(ack.size)
                        or not _sha(ack.sha256)):
                    raise HandoffError("必须对每条原字节、大小和摘要逐项确认。")
                decisions[ack.review_key]=(ack.sha256,ack.size)
            if decisions!=expected:
                raise HandoffError("逐件确认缺失或所确认的原字节已变化。")
            token=preview.token
            path,new_parent=self._destination(preview.target_zip)
            if new_parent!=directory or self._formal(token,cancelled)!=formal:
                raise HandoffError("正式工程字节或目标目录身份已变化。")
            def recheck():
                for c in checked:
                    raw,state,locator=self._select(c.choice,token,cancelled)
                    if raw!=c.raw or state!=c.item.status or locator!=c.locator:
                        raise HandoffError("至少一件材料不再匹配确认值；没有写入目标。")
            recheck()
            items=tuple(PackageItem(c.item.alias,_member(i,c.item.format),c.item.format,
                                    c.item.size,c.item.sha256,c.item.source,c.item.status)
                        for i,c in enumerate(checked,1))
            temp=None;owner=None;warnings=();success=False
            try:
                with NamedTemporaryFile(mode="w+b",dir=path.parent,prefix=".ecl-handoff-",
                                        suffix=".part",delete=False) as stream:
                    temp=Path(stream.name);owner=(directory,_stat_stamp(os.fstat(stream.fileno()))[:2])
                    _write_package(stream,checked,items,cancelled)
                    stream.flush();os.fsync(stream.fileno())
                digest,stamp,zipbytes=_stable(temp,MAX_PACKAGE,cancelled)
                if _verify_blob(zipbytes,cancelled)!=items:
                    raise HandoffError("暂存包成员未通过独立回读。")
                del zipbytes
                # Slow checks outside the final edit-lock, then fence the same
                # session and exact document/directory identity at publication.
                recheck()
                persisted=self._formal(token,cancelled)
                with self.service._lock:
                    self._assert_stamp(token);_check(cancelled)
                    now,next_directory=self._destination(path)
                    formal_path=token[2]
                    if (now!=path or next_directory!=directory or persisted!=formal
                            or _stat_stamp(_ordinary(formal_path).lstat())!=formal
                            or _parent(temp)!=directory or _stat_stamp(_ordinary(temp).lstat())!=stamp
                            or stamp[:2]!=owner[1]):
                        raise HandoffError("发布前发现位置或正式工程有变化，没有提交新包。")
                    _publish_new(temp,path)
                    success=True
            finally:
                cleanup=_cleanup_owned(temp,owner)
                if success:
                    warnings=cleanup
            return PackageReceipt(digest,stamp[2],items,path,warnings)
