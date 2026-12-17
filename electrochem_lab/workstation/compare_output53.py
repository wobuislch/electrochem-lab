"""Comparison presentation and output for the independent previews.

The view and writers project frozen observations, fitted values and deltas from
compare53. They never read instrument files, perform fits or register acquisitions.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from io import BytesIO, StringIO
import json
import math
from pathlib import Path
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

from .compare_policy531 import inspected_facts, known


NOTES = (("observation", "观察到的差异"), ("interpretation", "可能解释"),
         ("next_step", "下一次要验证什么"))
COLORS = ("#11659C", "#BE5917")
EVIDENCE_SCHEMA = "ecl.compare.2"
CONDITION_LABELS = {
    "as_planned": "已确认按计划执行",
    "actual": "已确认实际值",
    "partial": "部分确认",
    "unconfirmed": "实际未确认",
}
ELIGIBILITY_LABELS = {
    "draft": "证据待核 · 草稿",
    "publishable": "可导出 · 描述性比较",
    "diagnostic": "故障复盘限定",
    "historical": "历史／失效",
}
_XML = "http://schemas.openxmlformats.org/"
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_LITERAL = re.compile(r"_([xX][0-9a-fA-F]{4}_)")
# Text/file names may be formulas, numbers, dates or strings with leading zeros.
_RISK = re.compile(r"^[\s\ufeff\u200b]*[=+\-@＝＋－＠\t\r\n]")


def _json(obj):
    raw = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
                      sort_keys=True)
    return _LITERAL.sub(lambda m: r"\u005f" + m[1], raw)


def _text(obj):
    return _json(obj) if isinstance(obj, (list, tuple, dict)) else str(obj) if obj is not None else ""


def source_facts(source):
    """Use only explicit frozen evidence for actual values, including partial confirmation."""
    evidence_doc = source.get("condition_evidence") or {}
    if not isinstance(evidence_doc, dict):
        evidence_doc = {}
    state, actual_values = inspected_facts(evidence_doc, source.get("experiment_id"))
    frozen = source.get("run_evidence_frozen") is True
    if not frozen or state != source.get("condition_status"):
        state, actual_values = "unconfirmed", {}
    if actual_values:
        # Use the validated frozen original, not the normalized comparison key.
        actual_values = evidence_doc["values"]
    else:
        evidence_doc = {}
    protocol = source.get("actual_protocol")
    method = source.get("method_evidence")
    if not frozen or not isinstance(method, dict):
        method = {}
    protocol_confirmed = (isinstance(protocol, str) and known(protocol)
                          and bool(actual_values.get("protocol"))
                          and " ".join(protocol.split()) == " ".join(actual_values["protocol"].split())
                          and method.get("status") == "confirmed")
    return dict(
        state=state,
        condition_label=CONDITION_LABELS.get(state, "旧版或未登记 · 未核实"),
        actual=actual_values.get("conditions") or "",
        parameters=actual_values.get("parameters") or [],
        confirmed_utc=evidence_doc.get("confirmed_utc") or "",
        actor=evidence_doc.get("actor") or "",
        reason=evidence_doc.get("reason") or "",
        evidence_id=evidence_doc.get("evidence_id") or "",
        run_evidence_sha256=(source.get("run_evidence_sha256") or "") if frozen else "",
        actual_protocol=actual_values["protocol"] if protocol_confirmed else "",
        method_evidence=method,
        batch_status=source.get("batch_status") or "未登记",
        record_status=source.get("record_status") or "未登记",
        acquisition_status=source.get("acquisition_status") or "未登记",
    )


def _eligibility(snapshot, status):
    return status.get("eligibility", snapshot.get("eligibility"))


def _csv_cell(value):
    if isinstance(value, str) and (_RISK.search(value) or value.startswith("'")):
        return "'" + value
    return value


def _xlsx_cell(ref, value, header):
    if value is None:
        return ""
    if type(value) in (int, float):
        if not math.isfinite(value):
            raise ValueError("数值不是有限数，停止导出。")
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = str(value)
    if len(text.encode("utf-16-le")) > 65534 or _INVALID.search(text):
        raise ValueError("文字过长或包含 Excel 不支持的字符，请改用 CSV。")
    # Excel's literal escape syntax, not an XML entity. Never write a formula or link.
    text = _LITERAL.sub(r"_x005F_\1", text)
    content = escape(text).replace("\r", "&#13;")
    style = ' s="1"' if header else ""
    return (f'<c r="{ref}" t="inlineStr"{style}><is>'
            f'<t xml:space="preserve">{content}</t></is></c>')


def _xlsx(tables):
    """Small, self-contained .xlsx writer for this fixed set of short tables."""
    main = _XML + "spreadsheetml/2006/main"
    pkg = _XML + "package/2006/"
    rel = _XML + "officeDocument/2006/relationships"
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as z:
        z.writestr("_rels/.rels", f'<Relationships xmlns="{pkg}relationships">'
                   f'<Relationship Id="rId1" Target="xl/workbook.xml" '
                   f'Type="{rel}/officeDocument"/></Relationships>')
        z.writestr("xl/styles.xml", f'<styleSheet xmlns="{main}">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
                   '<font><b/><sz val="11"/><color rgb="FF155C85"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill>'
                   '<fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border/></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        content = [f'<Types xmlns="{pkg}content-types">',
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
                   '<Default Extension="xml" ContentType="application/xml"/>',
                   f'<Override PartName="/xl/workbook.xml" ContentType="{mime}sheet.main+xml"/>',
                   f'<Override PartName="/xl/styles.xml" ContentType="{mime}styles+xml"/>']
        workbook = [f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>']
        links = [f'<Relationships xmlns="{pkg}relationships">',
                 f'<Relationship Id="styles" Type="{rel}/styles" Target="styles.xml"/>']
        for n, (name, rows) in enumerate(tables.items(), 1):
            if len(rows) > 1048576 or max(map(len, rows)) > 26:
                raise ValueError("比较数据超出工作表输出范围，请使用 CSV。")
            target = f"worksheets/sheet{n}.xml"
            content.append(f'<Override PartName="/xl/{target}" ContentType="{mime}worksheet+xml"/>')
            links.append(f'<Relationship Id="rId{n}" Type="{rel}/worksheet" Target="{target}"/>')
            workbook.append(f'<sheet name="{escape(name)}" sheetId="{n}" r:id="rId{n}"/>')
            xml = [f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0">'
                   '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                   '</sheetView></sheetViews><cols>']
            for i, col in enumerate(zip(*rows), 1):
                width = max(16, min(64, 2 + 1.45 * max(len(str(s)) for s in col)))
                xml.append(f'<col min="{i}" max="{i}" width="{width:.1f}" customWidth="1"/>')
            xml.append("</cols><sheetData>")
            for i, row in enumerate(rows, 1):
                xml.append(f'<row r="{i}">')
                xml.extend(_xlsx_cell(chr(65 + j) + str(i), v, i == 1)
                           for j, v in enumerate(row))
                xml.append("</row>")
            z.writestr("xl/" + target, "".join(xml) + "</sheetData></worksheet>")
        z.writestr("[Content_Types].xml", "".join(content) + "</Types>")
        z.writestr("xl/workbook.xml", "".join(workbook) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "".join(links) + "</Relationships>")
    return out.getvalue()


def ordered_pair(snapshot):
    """Direction is defined by the frozen reference, never by visual sorting."""
    series = list(snapshot["series"])
    if len(series) != 2 or len({s["id"] for s in series}) != 2:
        raise ValueError("仅支持两份不同的拟合结果。")
    series.sort(key=lambda s: s["id"] != snapshot["reference_id"])
    if series[0]["id"] != snapshot["reference_id"]:
        raise ValueError("缺少参照组 A。")
    return series


def fmt(value, *, signed=False):
    if value is None:
        return "—"
    if type(value) in (float, int):
        return format(value, "+.9g" if signed and value else ".9g")
    return str(value)


def metric_rows(snapshot):
    if not snapshot["compatible"]:
        return []
    a, b = ordered_pair(snapshot)
    delta = next(d for d in snapshot["deltas"] if d["id"] == b["id"])
    xunit, yunit = snapshot["x_unit"], snapshot["y_unit"]
    slope_unit = f'{yunit}/dec' if a["model"] == "log10" else f'{yunit}/{xunit}'
    metrics = [("斜率", slope_unit, "slope"), ("截距", yunit, "intercept"), ("R²", "1", "r2")]
    if snapshot.get("target_x") is not None:
        where = f'{fmt(snapshot["target_x"])} {xunit}'
        metrics.extend([(f"观测响应 · {where}", yunit, "observed"),
                        (f"模型估计 · {where}", yunit, "predicted")])
    return [(name, unit, a[k], b[k], delta[k]) for name, unit, k in metrics]


def evidence(series, point):
    ids = set(point["dataset_ids"])
    return [src for src in series["sources"] if src["dataset_id"] in ids]


def report_tables(snapshot, notes, status, timestamp):
    """Numbers stay numbers. The checksummed calculation snapshot is never modified."""
    a, b = ordered_pair(snapshot)
    verified_evidence = snapshot.get("schema") == EVIDENCE_SCHEMA
    summary = [("指标", "单位", "A", "B", "B−A"), *metric_rows(snapshot)]
    rows = [("组", "浓度", "浓度单位", "观测响应", "模型估计", "残差（观测−模型）",
             "响应单位", "数据编号 JSON")]
    fits = [("组", "实验", "批次", "拟合编号", "运行编号", "模型", "窗口", "计算参数 JSON",
             "警告", "排除原因", "原浓度单位", "原响应单位", "拟合时间", "可逆编号 JSON")]
    keys = ("dataset_id", "sample_id", "sample", "electrode_id", "electrode", "batch_id",
            "batch", "acquisition_id", "experiment_id", "experiment", "repeat_id",
            "repeat_kind", "conditions", "sha256", "filename", "planned_conditions", "deviation",
            "plan_id", "plan_version", "row_id", "event_id", "planned_code", "replacement_reason")
    sources = [("组", "数据编号", "样品编号", "样品", "电极编号", "电极", "制备批次编号",
                "制备批次", "采集编号", "实验编号", "实验", "重复编号", "重复类型",
                "已确认的实际条件" if verified_evidence else "实验条件",
                "源 SHA-256", "原始文件", "计划条件", "偏离说明", "计划编号", "计划版本",
                "计划行编号", "登记事件编号", "计划样品编号", "替换说明", "可逆编号 JSON")]
    provenance = [("组", "数据编号", "采集编号", "实验编号", "条件证据状态",
                   "已确认条件原文", "已确认参数 JSON", "计划条件（非实际）", "条件证据编号",
                   "条件确认 UTC", "确认人", "条件确认依据", "实际实验方法原文", "方法证据 JSON",
                   "采集状态", "实验执行状态", "制备批次状态", "重复编号", "重复类型",
                   "条件证据 JSON", "分析时证据 SHA-256", "可逆编号 JSON")]
    for tag, s in zip("AB", (a, b)):
        ids = {k: s.get(k) for k in ("id", "fit_id", "run_id")}
        fits.append((tag, _text(s.get("experiment")), _text(s.get("batch")), str(s["fit_id"]),
                     str(s["run_id"]), s["model"], _text(s["window"]), _json(s["settings"]),
                     _text(s.get("warnings")), _text(s.get("excluded")),
                     s["native_x_unit"], s["native_y_unit"], s.get("fit_time") or "未登记", _json(ids)))
        for p in s["points"]:
            rows.append((tag, p["x"], s["x_unit"], p["y"], p["predicted"],
                         p["residual"], s["y_unit"], _json(p["dataset_ids"])))
        for src in s["sources"]:
            ids = {k: src.get(k) for k in keys if k.endswith("_id")}
            if verified_evidence:
                facts = source_facts(src)
                sources.append((tag, *(_text(facts["actual"] if k == "conditions" else src.get(k))
                                       for k in keys), _json(ids)))
                provenance.append((tag, *(_text(src.get(k)) for k in ("dataset_id", "acquisition_id", "experiment_id")),
                                   facts["condition_label"], _text(facts["actual"]), _json(facts["parameters"]),
                                   _text(src.get("planned_conditions")), facts["evidence_id"],
                                   facts["confirmed_utc"], facts["actor"], facts["reason"],
                                   facts["actual_protocol"], _json(facts["method_evidence"]),
                                   _text(facts["acquisition_status"]), _text(facts["record_status"]),
                                   _text(facts["batch_status"]), _text(src.get("repeat_id")),
                                   _text(src.get("repeat_kind")), _json(src.get("condition_evidence") or {}),
                                   facts["run_evidence_sha256"],
                                   _json(ids)))
            else:
                sources.append((tag, *(_text(src.get(k)) for k in keys), _json(ids)))
    for p in snapshot["deltas"][0]["points"]:
        rows.append(("B−A", p["x"], snapshot["x_unit"], p["y"], p["predicted"],
                     p["residual"], snapshot["y_unit"], None))
    info = [("字段", "内容"), ("状态", "已核对冻结来源 · 描述性比较，不代表显著性"),
            ("方向", "B−A"), ("比较名称", snapshot["title"]), ("项目编号", snapshot["project_id"]),
            ("比较编号", snapshot["id"]), ("创建时间", snapshot["created_at"]),
            ("导出时间 UTC", timestamp), ("冻结摘要", snapshot["digest"]),
            ("比较浓度", snapshot["target_x"]), ("浓度单位", snapshot["x_unit"]),
            ("响应单位", snapshot["y_unit"]), ("警告", _text(status.get("warnings"))),
            ("冻结警告", _text(snapshot.get("warnings"))),
            ("需确认事项", _text(snapshot.get("requires_confirmation"))),
            ("确认理由", _text(snapshot.get("confirmation"))),
            ("缺失值", "空白为无数据或不适用，非 0；不插值补观测值。"),
            *[("人工 · " + title, notes.get(key, "")) for key, title in NOTES]]
    if verified_evidence:
        info.append(("比较资格", ELIGIBILITY_LABELS.get(_eligibility(snapshot, status), "未核实")))
        info.append(("证据说明", "计划条件与经确认的实际值分列；重复类别不等于独立样本数。"))
    # Chunked UTF-8 JSON allows lossless reconstruction despite CSV/Excel coercion.
    # "json:" prefixes protect even a chunk starting with '=...' or a very long ID.
    raw = _json({"snapshot": snapshot, "notes": notes, "status": status, "exported_at": timestamp})
    chunks = [("序号", "完整记录 JSON（按序拼接，逐段去掉 json:）")]
    chunks.extend((i // 15000 + 1, "json:" + raw[i:i+15000]) for i in range(0, len(raw), 15000))
    counts = [("身份类型", "A", "B", "共有", "合计", "未知身份曲线数")]
    if "counts" in snapshot:
        for k, title in (("dataset","曲线"), ("acquisition","采集"), ("sample","样品"),
                         ("electrode","电极"), ("batch","制备批次"), ("experiment","实验")):
            counts.append((title, a["counts"][k], b["counts"][k], snapshot["overlap"][k],
                           snapshot["counts"][k], snapshot["counts"]["unknown"].get(k, 0)))
        info.append(("计数说明", "按身份去重，不代表独立重复数。"))
    tables = {"比较表": summary, "身份计数": counts, "拟合与参数": fits, "标曲点": rows, "来源与条件": sources,
              "比较说明": info, "冻结记录": chunks}
    if verified_evidence:
        tables["条件与方法证据"] = provenance
    return tables


def _csv(tables):
    out = StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    headers = list(dict.fromkeys(k for rows in tables.values() for k in rows[0]))
    writer.writerow(["区段", *headers])
    for sheet, rows in tables.items():
        for row in rows[1:]:
            record = dict(zip(rows[0], row, strict=True))
            writer.writerow([sheet, *(_csv_cell(record.get(k)) for k in headers)])
    return out.getvalue().encode("utf-8-sig")


def _wrap_lines(entries, width=111):
    from unicodedata import east_asian_width
    lines = []
    for entry in entries:
        line = ""
        n = 0
        for c in " ".join(entry.split()):
            inc = 2 if east_asian_width(c) in "WFA" else 1
            if n + inc > width:
                lines.append(line)
                line, n = "", 0
            line, n = line + c, n + inc
        lines.append(line)
    return lines


def _footer(snapshot, status, timestamp, *, width=111, figure_mark=None):
    info = [f'比较 {snapshot["id"]}  |  {snapshot["created_at"]}  |  导出 {timestamp}']
    if figure_mark is not None:
        info = [f'比较条目 {figure_mark["entry_id"]}',
                (f'图稿 {figure_mark["draft_id"]}' if figure_mark.get("draft_id") else "图稿版式预览"),
                f'比较快照 {snapshot["id"]} · 冻结来源',
                (f'出图时间 UTC {timestamp}' if timestamp else "仅预览，不代表已导出"),
                "描述性比较，不据此认定显著性或独立重复。"]
    for label, s in zip("AB", ordered_pair(snapshot)):
        info.append(f'{label}   拟合 {s["fit_id"]}   |   运行 {s["run_id"]}')
        info.append(f'{label}   {s["experiment"]} · 批次 {s["batch"]}   |   {s.get("fit_time") or "时间未登记"}'
                    f'   |   {s["method"]}  {s["model"]}  {s["window"]}  {_json(s["settings"])}')
        info.append(f'{label}   数据编号：{_json([src["dataset_id"] for src in s["sources"]])}'
                    f'   |   排除：{_text(s.get("excluded")) or "无"}')
        if snapshot.get("schema") == EVIDENCE_SCHEMA:
            entries = {}
            for source in s["sources"]:
                facts = source_facts(source)
                line = (f'{facts["condition_label"]} · 实际：{_text(facts["actual"]) or "仅结构化参数"}'
                        f' · 参数：{_text(facts["parameters"]) if facts["parameters"] else "无"}'
                        f' · 实际实验方法：{_text(facts["actual_protocol"]) or "未登记"}')
                entries.setdefault(line, []).append(source["dataset_id"])
            info.extend(f'{label}   {line} · 数据：{_json(ids)}' for line, ids in entries.items())
    warnings = list(dict.fromkeys([*snapshot["warnings"], *status["warnings"],
                                   *snapshot["requires_confirmation"]]))
    info.extend(["警告：" + ("；".join(warnings) or "无"),
                 "确认理由：" + (snapshot["confirmation"] or "无需确认")])
    lines = _wrap_lines(info, width=width)
    if len(lines) > (130 if figure_mark is not None else 45):
        raise ValueError("来源和警告超过单图承载范围，请导出完整对照表。")
    return lines


def _preview_footer(snapshot, status, mark, pair):
    """Compact stamps for the Studio canvas; SVG continues to carry full evidence."""
    def short(value):
        return "…" + value[-10:]
    draft = f'图稿 {short(mark["draft_id"])}' if mark.get("draft_id") else "版式尚未绑定图稿"
    warnings = dict.fromkeys([*snapshot["warnings"], *status["warnings"], *snapshot["requires_confirmation"]])
    suffix = f"警告／限制 {len(warnings)} 项" if warnings else "无附加警告"
    return [
        f'比较条目 {short(mark["entry_id"])}  ·  {draft}',
        f'A 拟合 {short(pair[0]["fit_id"])}  ·  B 拟合 {short(pair[1]["fit_id"])}',
        "仅描述性比较，不据此认定显著性或独立重复。",
        f"{suffix}  ·  完整说明见来源详情",
    ]


def render_chart(snapshot, *, status, history=False, file_type="png", timestamp=None,
                 figure_style=None, figure_mark=None, figure_preview=False):
    """A single rendering feeds both the display and exports. Hits in image pixels.

    Supplying an export timestamp enables the full evidence footer. Regression
    predictions are plotted only over their own observed ranges, with no refit.
    """
    from matplotlib import rc_context, font_manager
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    if not snapshot["compatible"]:
        raise ValueError("口径不兼容，不绘制叠加图。")
    if file_type not in ("png", "svg", "pdf"):
        raise ValueError("不支持的图格式。")
    if figure_preview and (figure_style is None or timestamp is not None or file_type != "png"):
        raise ValueError("紧凑版式只用于 Studio 预览，不用于导出。")
    pair = ordered_pair(snapshot)
    detail = _footer(snapshot, status, timestamp) if timestamp and figure_style is None else []
    height = 5.8 + .207 * len(detail) if detail else 7.2
    width = 10
    colors, linewidth, font_size = COLORS, 1.75, 11 if detail else 13
    footer_step, footer_size = .207, 8.5
    if figure_style is not None:
        if figure_mark is None:
            raise ValueError("比较图稿须有确切条目标识。")
        width = figure_style["width_mm"] / 25.4
        font_size = figure_style["font_pt"]
        footer_size = font_size - 2
        footer_step = (footer_size + 3.4) / 72
        # Footer grows to accommodate full warnings instead of clipping them.
        char_width = min(111, int((width - .24) * 72 / max(footer_size * .85, 1)))
        if figure_preview:
            detail = _preview_footer(snapshot, status, figure_mark, pair)
            footer_step = .165
            height = 5.04
        else:
            detail = _footer(snapshot, status, timestamp, width=char_width, figure_mark=figure_mark)
            height = 4.80 + footer_step * len(detail)
        linewidth = figure_style["line_pt10"] / 10
        if figure_style["palette"] == "teal_plum":
            colors = ("#197579", "#80436E")
    families = {f.name for f in font_manager.fontManager.ttflist}
    font = next((s for s in ("Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans CJK JP",
                               "SimHei", "PingFang SC") if s in families), "DejaVu Sans")
    options = {"font.family": [font, "DejaVu Sans"], "text.parse_math": False,
               "text.usetex": False, "font.size": font_size, "axes.edgecolor": "#C5D0D9",
               "axes.labelcolor": "#31455B", "text.color": "#223C53",
               "xtick.color": "#445970", "ytick.color": "#445970", "axes.unicode_minus": False}
    with rc_context(options):
        fig = Figure(figsize=(width, height), dpi=135)
        canvas = FigureCanvasAgg(fig)
        signal, residual = fig.subplots(2, 1, sharex=True, height_ratios=(2.2, 1))
        fig.subplots_adjust(left=.137, right=.965, top=1-.79 / height,
                            bottom=1-5.13 / height if detail else .111, hspace=.18)
        condition = ("历史快照" if history else "来源已改变" if not status["current"] else
                     "已核对冻结来源" if status["publishable"] else "待确认，不能导出")
        if figure_style is None:
            fig.text(.046, 1-.26/height, "标曲与残差    /    B − A", fontsize=14, weight="bold")
            fig.text(.96, 1-.26/height, condition + "   ·   描述性比较", ha="right", fontsize=10)
        else:
            fig.subplots_adjust(left=.153, right=.969, top=1-.96/height,
                                bottom=1-(4.10 if figure_preview else 4.25)/height, hspace=.24)
            fig.text(.04, 1-.24/height, "标曲与残差    /    B − A",
                     fontsize=font_size + 2, weight="bold")
            visible = ("历史图稿 · 只读 · 不可导出" if history else
                       "比较图稿 · 已核对冻结来源 · 描述性比较" if timestamp else
                       "比较图稿 · 预览 · 描述性比较")
            fig.text(.04, 1-.45/height, visible, fontsize=font_size,
                     weight="bold" if history else "normal",
                     color="#953D34" if history else "#31455B")
        if pair[0]["model"] == "log10":
            signal.set_xscale("log")
        for ax in (signal, residual):
            ax.spines[["right", "top"]].set_visible(False)
            if figure_style is None or figure_style["grid"]:
                ax.grid(True, color="#E5ECF1", linewidth=.8)
            else:
                ax.grid(False)
            ax.set_axisbelow(True)
            ax.margins(x=.055, y=.17)
        residual.axhline(0, lw=1.0, color="#718297", ls="--")
        signal.set_ylabel(f'响应 / {snapshot["y_unit"]}')
        residual.set_ylabel(f'残差 / {snapshot["y_unit"]}')
        residual.set_xlabel(f'浓度 / {snapshot["x_unit"]}' +
                            ("（对数轴）" if pair[0]["model"] == "log10" else ""))
        pixels = []
        for i, s in enumerate(pair):
            title = "A  参照" if not i else "B  对比"
            label = " ".join(str(s["batch"]).split())
            name = title + " · " + (label[:12] + "…" if len(label) > 13 else label)
            pts = sorted(s["points"], key=lambda p: p["x"])
            xx = [p["x"] for p in pts]
            signal.plot(xx, [p["predicted"] for p in pts], color=colors[i],
                        lw=linewidth, ls="--" if i else "-", label=name + "  拟合")
            for axis, key in ((signal, "y"), (residual, "residual")):
                axis.plot(xx, [p[key] for p in pts], color=colors[i], ls="None",
                          marker="s" if i else "o", markersize=5 if i else 9,
                          markeredgewidth=1.6, markerfacecolor=colors[i] if i else "none",
                          label=("B" if i else "A") + "  观测")
                for j, p in enumerate(s["points"]):
                    if p[key] is not None:
                        pixels.append((axis, p["x"], p[key], i, j))
        signal.legend(loc="lower left", ncol=4 if figure_style is None else 2,
                      bbox_to_anchor=(0, 1.02), borderaxespad=0, frameon=False,
                      fontsize=10 if figure_style is None else font_size - 1, columnspacing=1.0)
        for i, line in enumerate(detail):
            start = 5.85 if figure_style is None else 4.43 if figure_preview else 4.80
            fig.text(.046, 1 - (start + footer_step*i)/height, line, fontsize=footer_size)
        canvas.draw()
        hits = []
        for axis, x, y, idx, j in pixels:
            x0, y0 = axis.transData.transform((x, y))
            hits.append((float(x0), float(canvas.get_width_height()[1] - y0), idx, j))
        out = BytesIO()
        if file_type == "png" and not detail:
            canvas.print_png(out)
        else:
            refs = {k: {"fit_id": s["fit_id"], "run_id": s["run_id"]}
                    for k, s in zip("AB", pair)}
            if snapshot.get("schema") == EVIDENCE_SCHEMA:
                refs.update(eligibility=_eligibility(snapshot, status),
                            comparison_id=snapshot["id"], digest=snapshot["digest"],
                            confirmation=snapshot["confirmation"])
                for k, s in zip("AB", pair):
                    refs[k]["evidence"] = [
                        {"dataset_id": src["dataset_id"], "repeat_kind": src.get("repeat_kind"),
                         **source_facts(src)} for src in s["sources"]]
            if figure_mark is not None:
                refs["figure_draft"] = figure_mark
                refs["figure_style"] = figure_style
                refs["frozen_plot"] = {
                    "direction": "B−A", "x_unit": snapshot["x_unit"],
                    "y_unit": snapshot["y_unit"], "target_x": snapshot["target_x"],
                    "series": [
                        {"role": role, "model": series["model"], "points": [
                            {k: point[k] for k in ("x", "y", "predicted", "residual", "dataset_ids")}
                            for point in series["points"]]}
                        for role, series in zip("AB", pair, strict=True)],
                }
            key = "Subject" if file_type == "pdf" else "Description"
            fig.savefig(out, format=file_type, dpi=250, metadata={key: _json(refs)})
        fig.clear()
        return out.getvalue(), hits


def export_comparison(path, snapshot, *, service, notes=None, history=False, export_safe=None):
    """Check live provenance before work and just before creating a new file."""
    from .compare53 import require_publishable
    if history:
        raise ValueError("历史比较只能查看，请重新选择当前两份有效拟合。")
    path = Path(path)
    kind = path.suffix.lower().lstrip(".")
    status = require_publishable(service, snapshot)
    if (not status["current"] or not status["publishable"] or
            (snapshot.get("schema") == EVIDENCE_SCHEMA and _eligibility(snapshot, status) != "publishable")):
        raise ValueError("状态未通过，禁止导出。")
    if export_safe:
        export_safe(path)
    if path.exists():
        raise FileExistsError("为保护既有文件，请选择新文件名。")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if kind in ("csv", "xlsx"):
        tables = report_tables(snapshot, notes or {}, status, stamp)
        data = _csv(tables) if kind == "csv" else _xlsx(tables)
    elif kind in ("png", "svg", "pdf"):
        data, _ = render_chart(snapshot, status=status, file_type=kind, timestamp=stamp)
    else:
        raise ValueError("导出支持 CSV、XLSX、PNG、SVG 或 PDF。")
    if export_safe:
        export_safe(path)
    require_publishable(service, snapshot)
    with path.open("xb") as dest:
        dest.write(data)
    return path
