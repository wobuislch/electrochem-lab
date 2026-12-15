"""Desktop table and drawing adapters. No output path is ever overwritten."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
from xml.sax.saxutils import escape
import zipfile

COLORS = ("#285e78", "#b86a51", "#4c8472", "#7d6ba3", "#9d854a", "#575f6c")
_KINDS = {"line", "scatter", "bar", "errorbar", "fit", "residual", "dashed"}


def _publish(path, data):
    with Path(path).open("xb") as fp:
        fp.write(data)
    return {"filename": Path(path).name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _cell(v):
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (list, dict, tuple)):
        return json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if isinstance(v, (float, int)):
        if not math.isfinite(v):
            raise ValueError("表格存在非有限数值。")
        # Do not allow long numeric identifiers to lose digits in Excel.
        if isinstance(v, int) and len(str(abs(v))) > 15:
            return str(v)
        return v
    return str(v)


def _csv_cell(v):
    if isinstance(v, str) and (v.lstrip().startswith(("=", "+", "-", "@")) or v.startswith(("\t", "\r", "\n"))):
        return "'" + v
    return v


def _column(i):
    col = ""
    while i:
        i, digit = divmod(i-1, 26)
        col = chr(65+digit) + col
    return col


def _xml_text(v):
    if len(v.encode("utf-16-le")) // 2 > 32767:
        raise ValueError("单元格超过 XLSX 字符上限；请将长曲线以每点一行的方式导出。")
    if re.search(r"[\0-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]", v):
        raise ValueError("单元格含 XLSX 不支持的控制字符。")
    return escape(v).replace("\r", "&#13;")


def _xlsx(rows, stream):
    """A single-sheet OOXML workbook: typed cells, no formulas or external links."""
    ns = "http://schemas.openxmlformats.org/"
    rel = ns + "officeDocument/2006/relationships"
    pkg = ns + "package/2006/relationships"
    ss = ns + "spreadsheetml/2006/main"
    types = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    content = (f'<Types xmlns="{ns}package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               f'<Override PartName="/xl/workbook.xml" ContentType="{types}sheet.main+xml"/>'
               f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{types}worksheet+xml"/></Types>')
    def relationship(kind, target):
        return (f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/{kind}"'
                f' Target="{target}"/></Relationships>')
    with zipfile.ZipFile(stream, mode="w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content)
        z.writestr("_rels/.rels", relationship("officeDocument", "xl/workbook.xml"))
        z.writestr("xl/workbook.xml",
                   f'<workbook xmlns="{ss}" xmlns:r="{rel}"><sheets><sheet name="Data" '
                   'sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", relationship("worksheet", "worksheets/sheet1.xml"))
        with z.open("xl/worksheets/sheet1.xml", "w") as out:
            out.write(f'<worksheet xmlns="{ss}"><sheetData>'.encode())
            for i, row in enumerate(rows, 1):
                if i > 1_048_576 or len(row) > 16_384:
                    raise ValueError("超出 Excel 行数或列数上限。")
                cells = [f'<row r="{i}">']
                for j, v in enumerate(row, 1):
                    ref = f"{_column(j)}{i}"
                    if v is None:
                        continue
                    if isinstance(v, bool):
                        cells.append(f'<c r="{ref}" t="b"><v>{int(v)}</v></c>')
                    elif isinstance(v, str):
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">'
                                     f'{_xml_text(v)}</t></is></c>')
                    else:
                        cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                cells.append("</row>")
                out.write("".join(cells).encode())
            out.write(b"</sheetData></worksheet>")


def export_table(path, rows):
    """Write records as tabular CSV or XLSX without silently truncating nested data."""
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"文件已存在，未覆盖：{path.name}")
    suffix = path.suffix.lower()
    rows = list(rows)
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError("请提供至少一条字段记录。")
    labels = list(dict.fromkeys(k for r in rows for k in r))
    if not labels or not all(isinstance(k, str) and k.strip() for k in labels):
        raise ValueError("列名必须为非空文本。")
    def matrix():
        yield labels
        for row in rows:
            yield [_cell(row.get(k)) for k in labels]
    if suffix == ".csv":
        text = io.StringIO(newline="")
        writer = csv.writer(text)
        for row in matrix():
            writer.writerow([_csv_cell(v) for v in row])
        data = text.getvalue().encode("utf-8-sig")
    elif suffix == ".xlsx":
        stream = io.BytesIO()
        _xlsx(matrix(), stream)
        data = stream.getvalue()
    else:
        raise ValueError("仅支持 .csv 和 .xlsx。")
    return {**_publish(path, data), "rows": len(rows), "columns": labels}


def _bounded(v, name, minimum, maximum):
    f = float(v)
    if not (minimum <= f <= maximum):
        raise ValueError(f"{name} 需要在 {minimum} 和 {maximum} 之间。")
    return f


def _num(z):
    if z is None:
        return math.nan  # deliberate line break at missing coordinates
    f = float(z)
    if not math.isfinite(f):
        raise ValueError("绘图数据存在非有限数字。")
    return f


def _caption(series, xy):
    text = series.get(xy+"_label", "") or xy.upper()
    unit = series.get(xy+"_unit") or (series.get("unit") if xy == "y" else None)
    return f"{text} ({unit})" if unit else text


def draw(ax, series, style=None, *, clear=True):
    """The same axes renderer drives interactive preview and all publication formats."""
    style = dict(style or {})
    visible = [s for s in series if s.get("visible", True)]
    if clear:
        ax.clear()
    if not visible:
        return ax
    font = style.get("font") or "Microsoft YaHei"
    size = _bounded(style.get("fontsize", 10), "字号", 5, 72)
    # A Latin face alone loses CJK; YaHei alone lacks superscript + and subscript digits.
    fonts = list(dict.fromkeys((font, "Microsoft YaHei", "DejaVu Sans")))
    bg = style.get("background") or "white"
    ax.figure.set_facecolor(bg)
    ax.set_facecolor(bg)
    for i, s in enumerate(visible):
        x, y = list(map(_num, s["x"])), list(map(_num, s["y"]))
        if not x or len(x) != len(y):
            raise ValueError("坐标数组长度不一致或没有可用点。")
        if not any(math.isfinite(a) and math.isfinite(b) for a, b in zip(x, y)):
            raise ValueError("没有成对有效的数据点。")
        label = s.get("label") or s.get("name") or f"Series {i+1}"
        if s.get("kind") == "derived":
            label += " (processed)"
        color = s.get("color") or style.get("color") or COLORS[i % len(COLORS)]
        width = _bounded(s.get("linewidth") or style.get("linewidth", 1.4), "线宽", .1, 20)
        kind = s.get("kind", "line")
        if kind in ("input", "derived", "raw"):
            kind = "line"
        kind = {"points": "scatter", "bars": "bar", "residuals": "residual"}.get(kind, kind)
        if kind not in _KINDS:
            raise ValueError(f"不支持的图形类型：{kind}")
        marker = s.get("marker") or style.get("marker") or ""
        if marker in ("none", "None", "无"):
            marker = ""
        ls = s.get("linestyle") or style.get("linestyle") or ("--" if kind == "dashed" else "-")
        common = dict(color=color, label=label)
        if kind in ("scatter", "residual"):
            ax.scatter(x, y, marker=marker or "o", s=16, **common)
            if kind == "residual":
                ax.axhline(0, linestyle="--", linewidth=.7, color="#647080")
        elif kind == "bar":
            ax.bar(x, y, **common)
        elif kind == "errorbar":
            err = [_num(v) for v in s.get("yerr", [])]
            if len(err) != len(y) or any(not math.isfinite(v) or v < 0 for v in err):
                raise ValueError("误差棒需要逐点给出非负误差值。")
            ax.errorbar(x, y, yerr=err, marker=marker or "o", linewidth=width,
                        capsize=3, linestyle=ls, **common)
        else:
            ax.plot(x, y, linewidth=width, marker=marker, markersize=4, linestyle=ls, **common)
    for xy in ("x", "y"):
        label = style.get(xy+"label") or _caption(visible[0], xy)
        getattr(ax, f"set_{xy}label")(label, fontsize=size, fontfamily=fonts)
        lim = style.get(xy+"lim")
        if lim:
            a, b = map(float, lim)
            if not math.isfinite(a) or not math.isfinite(b) or a == b:
                raise ValueError("坐标范围须为两个不相等的有限值。")
            getattr(ax, f"set_{xy}lim")(a, b)
        step = style.get(xy+"tick")
        if step:
            from matplotlib.ticker import MultipleLocator
            delta = float(step)
            u, v = getattr(ax, f"get_{xy}lim")()
            if not math.isfinite(delta) or delta <= 0 or abs(v-u)/delta > 200:
                raise ValueError("刻度步长无效或过密。")
            getattr(ax, xy+"axis").set_major_locator(MultipleLocator(delta))
    ax.tick_params(labelsize=size*.92, length=3, color="#617079")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.set_title(style.get("title") or "", fontsize=size*1.12, fontfamily=fonts)
    ax.grid(bool(style.get("grid", False)))
    if style.get("legend", True):
        ax.legend(frameon=False, prop={"size": size*.9, "family": fonts})
    return ax


def export_plot(path, series, style=None):
    """Write a fresh high-resolution file; return the exact style and series provenance."""
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    path, series, style = Path(path), list(series), dict(style or {})
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"文件已存在，未覆盖：{path.name}")
    fmt = path.suffix.lower().lstrip(".")
    if fmt not in {"svg", "pdf", "png", "tif", "tiff"}:
        raise ValueError("图形导出支持 PNG、SVG、PDF 或 TIFF。")
    if not any(s.get("visible", True) for s in series):
        raise ValueError("没有可见序列，未导出空图。")
    width = _bounded(style.get("width", 6), "宽度 (in)", 1, 30)
    height = _bounded(style.get("height", 4), "高度 (in)", 1, 30)
    dpi = _bounded(style.get("dpi", 300), "分辨率", 72, 1200)
    if width*height*dpi*dpi > 30_000_000:
        raise ValueError("画布过大，请降低尺寸或分辨率。")
    with mpl.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42, "text.usetex": False}):
        fig = Figure(figsize=(width, height), layout="constrained")
        FigureCanvasAgg(fig)
        draw(fig.subplots(), series, style)
        stream = io.BytesIO()
        fig.savefig(stream, format=fmt, dpi=dpi)
        fig.clear()
    metadata = {"style": style, "width": width, "height": height, "dpi": dpi,
                "matplotlib": mpl.__version__, "series": [
                    {k: s[k] for k in ("id", "dataset_id", "name", "label", "kind",
                                       "source_sha256", "result_sha256") if k in s}
                    for s in series if s.get("visible", True)]}
    return {**_publish(path, stream.getvalue()), **metadata}
