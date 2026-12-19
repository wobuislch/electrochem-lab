"""Local table preview and explicit, auditable single-channel import. No filename heuristics."""
from __future__ import annotations

import base64
import csv
import io
import math
import posixpath
import re
from collections import Counter
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from ..core import METHOD, parse_chi
from .units import SCALES, convert, dimension, normalize as _micro, normalize_method
from ..science.signal import scan_values, time_axis
from .project import _digest, _local, _now, trace_digest

SUPPORTED = (".csv", ".txt", ".tsv", ".xlsx")
MAX_SIZE = 32 * 1024 * 1024
MAX_ROWS, MAX_COLS, MAX_CELLS = 250000, 512, 2000000
EXTRA_UNITS = {"Hz", "kHz", "MHz", "mHz", "Ω", "kΩ", "ohm", "rad", "°"}


def _num(value):
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError, OverflowError):
        return None


# Match a whole molar unit before falling back to a single token; c/mmol/L
# must not lose its scale. Do not mistake compound units (e.g. mV/s) for s.
_UNIT = re.compile(r"(?:[/_(\[\s（]+|^)([munpµμ]?mol/L|[A-Za-zμµΩ°]+)[\]\)）]?\s*$")


def _compound(header):
    """A ratio, e.g. Potential slope (mV / s), is not its denominator."""
    text = str(header)
    if re.search(r"\b(?:ms|s|min|h|[munpµμ]?[AVM])(?:⁻¹|[−-]1|\^[-−]1)[\]\)）]?\s*$", text):
        return True
    match = _UNIT.search(text)
    if not match:
        return False
    prefix = text[:match.start()].strip()
    if "/" not in match[0] and not prefix.endswith(" per"):
        return False
    prior = _UNIT.search(prefix.removesuffix(" per").rstrip())
    return bool(prior and (_micro(prior[1]) in SCALES or _micro(prior[1]) in EXTRA_UNITS))


def _unit(header):
    match = _UNIT.search(str(header))
    if not match or _compound(header):
        return ""
    token = _micro(match[1])
    return token if token in SCALES or token in EXTRA_UNITS else ""


def _label(header):
    return (_UNIT.sub("", header).strip() or header) if _unit(header) else header


def _decode(blob, encoding):
    if encoding and encoding not in ("auto", "自动"):
        codecs = [encoding]
    elif blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        codecs = ["utf-16"]
    else:
        codecs = ["utf-8-sig", "gb18030"]
    for codec in codecs:
        try:
            value = blob.decode(codec)
        except (UnicodeError, LookupError):
            continue
        if "\0" not in value:
            return value, codec
    raise ValueError("无法解码文本。请指定编码；二进制 CHI、Origin 工程和旧版 XLS 不支持直接导入")


def _delimiter(lines):
    counts = []
    for sep in (",", "\t", ";", "|", " "):
        scores = Counter()
        for row in lines[:100]:
            if not row.strip():
                continue
            cells = row.split() if sep == " " else next(csv.reader([row], delimiter=sep))
            if len(cells) >= 2 and sum(_num(x) is not None for x in cells) >= 2:
                scores[len(cells)] += 1
        counts.append((max(scores.values(), default=0), sep))
    return max(counts, key=lambda x: x[0])[1]


def _workbook_directory(z):
    """Bounded local OOXML directory; listing never needs usable first-sheet data."""
    infos = z.infolist()
    if (len(infos) > 4096 or len({i.filename for i in infos}) != len(infos)
            or sum(i.file_size for i in infos) > 64 * 1024 * 1024):
        raise ValueError("工作簿结构重复或过大，请先另存为 CSV")
    def read_xml(name):
        data = z.read(name)
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper() or b"\x00" in data:
            raise ValueError("拒绝非标准 XML，请导出 UTF-8 CSV")
        return ET.fromstring(data)

    wb = read_xml("xl/workbook.xml")
    relations = read_xml("xl/_rels/workbook.xml.rels")
    relations_by_id = {node.get("Id"): node for node in relations}
    if len(relations_by_id) != len(relations) or None in relations_by_id:
        raise ValueError("工作簿关系编号缺失或重复，无法确定工作表")
    sheets, states = {}, {}
    names, linked_ids, assets = set(), set(), set()
    for item in wb.findall("./{*}sheets/{*}sheet"):
        rid = next((v for k,v in item.attrib.items() if k.endswith("}id")), None)
        name, state = item.get("name"), item.get("state","visible")
        if not name or name.casefold() in names or rid not in relations_by_id or rid in linked_ids:
            raise ValueError("页签名或页签关系重复/缺失，无法确定身份")
        if state not in ("visible","hidden","veryHidden"):
            raise ValueError("页签显示状态未知，不能猜测")
        names.add(name.casefold()); linked_ids.add(rid)
        rel=relations_by_id[rid]
        if rel.get("TargetMode")=="External" or not rel.get("Type","").endswith("/worksheet"):
            # Chart/dialog/macro/etc. tabs must not make mixed books look single-sheet.
            # Do not follow or interpret their target.
            states[name]="nonworksheet"
            continue
        dest=posixpath.normpath(posixpath.join("xl",rel.get("Target") or "")).lstrip("/")
        if not dest.startswith("xl/worksheets/") or dest not in z.NameToInfo or dest in assets:
            raise ValueError("工作表部件缺失、重复或不在普通工作表目录中")
        assets.add(dest)
        sheets[name]=dest
        states[name]=state
    if not states:
        raise ValueError("工作簿没有页签")
    return sheets, states, read_xml


def _xlsx(blob, requested):
    """OOXML values only. No macro evaluation, links, or formula calculation."""
    warnings = []
    with ZipFile(io.BytesIO(blob)) as z:
        sheets, _, read_xml = _workbook_directory(z)
        if not sheets:
            raise ValueError("没有可读取的普通工作表")
        sheet = requested if requested not in (None, "") else next(iter(sheets))
        if isinstance(sheet, int) and 0 <= sheet < len(sheets):
            sheet = list(sheets)[sheet]
        if sheet not in sheets:
            raise ValueError("找不到指定工作表")
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = ["".join(i.itertext()).strip() for i in read_xml("xl/sharedStrings.xml")]
        table = read_xml(sheets[sheet])
        rows = []
        total = 0
        formulas = False
        for row in table.findall("./{*}sheetData/{*}row"):
            row_no = int(row.get("r", len(rows)+1))
            if not len(rows) < row_no <= MAX_ROWS:
                raise ValueError("工作表行号异常或超限")
            while len(rows) < row_no-1:
                rows.append([])
            values = []
            for cell in row.findall("{*}c"):
                ref = cell.get("r")
                col = 0
                if ref:
                    match = re.fullmatch(r"([A-Z]+)[1-9]\d*", ref)
                    if not match:
                        raise ValueError("非法单元格地址")
                    for ch in match[1]:
                        col = col * 26 + ord(ch) - 64
                else:
                    col = len(values)+1
                if not len(values) < col <= MAX_COLS:
                    raise ValueError("工作表列号异常或超限")
                values.extend([""] * (col-len(values)-1))
                kind = cell.get("t", "n")
                val = cell.findtext("{*}v", default="") or ""
                if cell.find("{*}f") is not None:
                    formulas = True
                if kind == "s":
                    pos = int(val)
                    if not 0 <= pos < len(shared):
                        raise ValueError("工作表共享字符串索引错误")
                    val = shared[pos]
                elif kind == "inlineStr":
                    val = "".join(t.text or "" for t in cell.iter("{*}t"))
                    if not val:
                        val = "".join(t.text or "" for t in cell.findall(".//{*}t"))
                elif kind in ("b", "e"):
                    val = "#ERROR" if kind == "e" else ("TRUE" if val == "1" else "FALSE")
                values.append(val.strip())
            total += len(values)
            if total > MAX_CELLS:
                raise ValueError("数据单元格过多，请按工作表或区间拆分")
            rows.append(values)
        if formulas:
            warnings.append("含公式：仅读取文件中的缓存结果，不刷新公式；无缓存按缺失处理")
        warnings.append("XLSX 只读取存储值，不套用日期、百分比等显示格式；请核对列和单位")
        return rows, sheet, list(sheets), warnings


def _columns(rows, header_row):
    if header_row is None:
        present = [i for i, row in enumerate(rows[:200]) if any(row)]
        if not present:
            raise ValueError("前 200 行无可用内容，请指定表头")
        first = present[0]
        first_numeric = next((i for i in present if sum(_num(x) is not None for x in rows[i]) >= 2), None)
        if first_numeric is None:
            header_row = first
        elif first_numeric == first:
            header_row = -1
        else:
            # Preserve malformed first observations; never silently treat them as a header.
            header_row = first if len(rows[first]) >= 2 and not any(_num(x) is not None for x in rows[first]) else -1
    if type(header_row) is not int or not -1 <= header_row < len(rows):
        raise ValueError("表头行超出数据范围")
    width = max(map(len, rows[header_row if header_row >= 0 else 0:]), default=0)
    if not 2 <= width <= MAX_COLS:
        raise ValueError(f"需要 2 至 {MAX_COLS} 列；请指定分隔符或工作表")
    header = rows[header_row] if header_row >= 0 else []
    columns = [header[i] if i < len(header) and header[i] else f"列 {i+1}" for i in range(width)]
    return columns, header_row


def _prepare(path, mapping, *, blob=None):
    opts = {k:v for k, v in (mapping or {}).items() if v is not None}
    file = _local(path)
    if file.suffix.lower() not in SUPPORTED:
        raise ValueError("仅支持 CSV、TXT、TSV 和 XLSX。CHI 二进制、Origin 工程与旧版 XLS 请先导出文本")
    if blob is None:
        if not file.is_file() or not 0 < file.stat().st_size <= MAX_SIZE:
            raise ValueError("文件缺失、为空或超过 32 MiB，请拆分后重试")
        with file.open("rb") as stream:
            blob = stream.read(MAX_SIZE + 1)
    if type(blob) is not bytes or not 0 < len(blob) <= MAX_SIZE:
        raise ValueError("文件缺失、为空或超过 32 MiB，请拆分后重试")
    chi = None
    header_row = opts.get("header_row")
    warnings = []
    if file.suffix.lower() == ".xlsx":
        try:
            rows, sheet, sheets, warnings = _xlsx(blob, opts.get("sheet"))
        except (BadZipFile, ET.ParseError, KeyError, TypeError, RuntimeError) as exc:
            raise ValueError("工作簿结构不受支持，请检查文件或另存为 CSV") from exc
        encoding = delim = None
    else:
        sheet, sheets = None, []
        value, encoding = _decode(blob, opts.get("encoding"))
        lines = value.splitlines()
        if len(lines) > MAX_ROWS:
            raise ValueError("文本超过 250000 行，请先拆分")
        if len(lines) >= 2:
            chi = next((method for method, (decl, *_) in METHOD.items() if lines[1].strip() == decl), None)
        delim = opts.get("delimiter")
        if delim in ("auto", "", "自动", None):
            delim = "," if chi else _delimiter(lines)
        delim = {"tab":"\t", "\\t":"\t", "space":" ", "空格":" "}.get(delim, delim)
        if delim not in (",", "\t", ";", "|", " "):
            raise ValueError("分隔符应为逗号、Tab、分号、竖线或空格")
        if chi:
            r = next((i for i, text in enumerate(lines) if text.strip().startswith("Time/")), None)
            if r is None:
                raise ValueError("工作站导出缺少 Time/ 表头")
            header_row = r
        try:
            rows = [s.split() for s in lines] if delim == " " else [
                [s.strip() for s in row] for row in csv.reader(io.StringIO(value, newline=""),
                                                               delimiter=delim, strict=True)]
        except csv.Error as exc:
            raise ValueError("CSV 引号/分隔符异常，请检查文本或重新指定分隔符") from exc
        if sum(map(len, rows)) > MAX_CELLS:
            raise ValueError("数据单元格过多，请拆分后重试")
    columns, hr = _columns(rows, header_row)
    sample = rows[hr+1:hr+101]
    numeric_cols = [i for i in range(len(columns))
                    if any(i < len(row) and _num(row[i]) is not None for row in sample)]
    ix = opts.get("x", numeric_cols[0] if numeric_cols else 0)
    iy = opts.get("y", next((i for i in numeric_cols if i != ix), 1 if ix != 1 else 0))
    if ix == iy or any(type(i) is not int or not 0 <= i < len(columns) for i in (ix, iy)):
        raise ValueError("请选择不同且存在的 X、Y 数据列")
    if (len(numeric_cols) > 2 and "y" not in opts) or (len(columns) > 2 and "x" not in opts):
        warnings.append(f"多列数据默认预览 {columns[ix]} 与 {columns[iy]}，请确认通道")
    parsed = {
        "columns":columns, "rows":sample[:12], "encoding":encoding, "delimiter":delim,
        "sheet":sheet, "sheets":sheets, "header_row":hr, "x":ix, "y":iy,
        "method":chi or normalize_method(opts.get("method")), "warnings":warnings,
        "row_count":len(rows)-hr-1, "chi":bool(chi),
    }
    for key, col in (("x", ix), ("y", iy)):
        inferred = _unit(columns[col])
        source = _micro(opts.get(key+"_source_unit") or inferred or opts.get(key+"_unit") or "")
        if source and _compound(columns[col]):
            raise ValueError("复合单位不能改标为基础单位；请核对列或保留未指定单位的原始数值。")
        if inferred and source != inferred:
            raise ValueError("表头已声明来源单位；不能直接替换，请用目标单位转换或核查文件")
        default = ("s" if key == "x" else METHOD[chi][2]) if chi else source
        if (key == "x" and parsed["method"] in ("i-t", "i–t", "OCP")
                and dimension(source) == "time"):
            default = "s"
        parsed[key+"_source_unit"] = source
        parsed[key+"_unit"] = _micro(opts.get(key+"_unit") or default)
        parsed[key+"_label"] = _label(columns[col])
        if not source:
            warnings.append(f"{key.upper()} 轴单位未确认；只能按文件数值显示")
    return file, blob, parsed, rows


def preview_file(path, mapping=None):
    """Header and sample rows as read; source_unit and target unit may differ."""
    return _prepare(path, mapping)[2]


def read_dataset(path, mapping=None):
    """No value imputation, no dropping bad interior rows, no sample identity guessing."""
    return _dataset_from_prepared(_prepare(path, mapping), mapping)


def _dataset_from_prepared(prepared, mapping):
    """A single parse of the caller's exact immutable source bytes."""
    file, blob, p, rows = prepared
    errors = []
    warnings = p["warnings"]
    metadata = {}
    method = p["method"]
    if method in ("i-t", "OCP"):
        if p["x_unit"] and dimension(p["x_unit"]) != "time":
            raise ValueError("i–t / OCP 需要时间轴，请检查来源列与单位。")
        if p["y_unit"] and dimension(p["y_unit"]) != ("current" if method == "i-t" else "voltage"):
            raise ValueError("i–t 需要电流，OCP 需要电位，不能混用。")
        if p["x_unit"] and p["x_unit"] != "s":
            warnings.append("保留所选时间单位。i–t / OCP 稳定性与窗口分析请映射到 s 后使用。")
    if p["chi"]:
        if ((p["x"],p["y"]) != (0,1) or p["delimiter"] != ","
                or normalize_method((mapping or {}).get("method")) not in ("", p["method"])):
            raise ValueError("工作站方法、表头或通道与指定映射冲突")
        try:
            x, y, acq, flags = parse_chi(blob, p["encoding"], p["method"])
        except (ValueError, csv.Error) as exc:
            raise ValueError(f"工作站数据核验未通过；不回退到宽松解析：{exc}") from exc
        warnings.extend(flags)
        metadata["instrument_record"] = acq
        ux, uy = "s", METHOD[p["method"]][2]
    else:
        x, y = [], []
        ux, uy = p["x_source_unit"], p["y_source_unit"]
        ix, iy = p["x"], p["y"]
        for row_no, row in enumerate(rows[p["header_row"]+1:], p["header_row"]+2):
            a, b = (_num(row[c]) if c < len(row) else None for c in (ix, iy))
            if a is None or b is None:
                errors.append(row_no)
            x.append(a)
            y.append(b)
        if errors:
            warnings.append(f"{len(errors)} 行缺失、非数或无穷值；保留缺口，未插值或剔除。首批行号：{errors[:8]}")
    if not any(a is not None and b is not None for a,b in zip(x, y)):
        raise ValueError("所选列缺少有效数值对，请重新选择通道、表头或编码")
    for key, values, source in (("x", x, ux), ("y", y, uy)):
        target = p[key+"_unit"]
        if target != source:
            try:
                values[:] = [None if a is None else convert(a, source, target) for a in values]
            except ValueError as exc:
                raise ValueError(f"无法转换单位：{source} → {target}。请检查量纲") from exc
    if any(b <= a for a, b in zip(x, x[1:]) if a is not None and b is not None):
        warnings.append("X 轴存在重复值或回扫；保留原顺序，勿直接按时间轴计算")
    elif len(x) >= 3 and None not in x and p["x_unit"] == "s":
        try:
            if not time_axis(x)["regular"]:
                warnings.append("采样间隔不一致，请检查时间轴；未补样或重排")
        except ValueError:
            warnings.append("时间轴超出可核验范围，请先检查数值")
    suspect = scan_values(y, width=7)["suspect"] if len(y) >= 7 else []
    if suspect:
        warnings.append(f"局部 MAD 初筛 {len(suspect)} 个可疑点，可能为真实阶跃，仅标记不删除；从 0 计序号：{suspect[:8]}")
    if len(y) < 2:
        warnings.append("仅有一个数据点，不能估算标准差或漂移")
    elif len(set(y)) == 1:
        warnings.append("所选 Y 通道恒定，请核查信号或映射")
    keys = ("encoding", "delimiter", "sheet", "header_row", "x", "y", "x_unit", "y_unit",
            "x_source_unit", "y_source_unit", "method")
    source = {"kind":"file", "path":str(file), "sha256":_digest(blob), "size_bytes":len(blob),
              "archive_b64":base64.b64encode(blob).decode("ascii"), "relative_path":None}
    dataset = {"id":uuid4().hex, "name":file.name, "experiment_id":None, "metadata":metadata,
               "x":x, "y":y, "x_unit":p["x_unit"], "y_unit":p["y_unit"],
               "x_label":p["x_label"], "y_label":p["y_label"], "method":p["method"],
               "mapping":{k:p[k] for k in keys}, "source":source, "warnings":warnings,
               "suspect_indices":suspect, "invalid_rows":errors, "history":[{"action":"import","utc":_now(),
                                                   "parser":"phase1_chi" if p["chi"] else "table_v1"}]}
    dataset["trace_sha256"] = trace_digest(dataset)
    return dataset
