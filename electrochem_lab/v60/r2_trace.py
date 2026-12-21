"""R2 read-only point provenance for one exact, formally saved A/C comparison.

It projects existing science; it never refits, interpolates, writes, reads an
original path, or upgrades a historic/unknown result to current evidence.
"""
from collections import Counter
from dataclasses import dataclass, replace
import re
from pathlib import PureWindowsPath

from .phase3_numbers import _extract, _num, _one
from .r1_reader import R1Reader, _key as binding_key
from ..desktop import importer, project
from ..workstation.actual_conditions531 import MODES, planned_conflicts, validate_evidence
from ..workstation.compare_output53 import ordered_pair, source_facts
from ..workstation.lab_records import record_view
from ..workstation.lab_trace import LabTrace


_SHA = re.compile(r"[0-9a-f]{64}")
# Work is capped for a model with many contributors. Its complete frozen input
# list is still shown; an unconsulted archive is not described as verified.
_ARCHIVE_COUNT = 24
_ARCHIVE_BYTES_BASE64 = 48 * 1024 * 1024
_CLOSURES = {"both": "两端闭合", "left": "左闭右开", "right": "左开右闭", "neither": "两端开放"}


@dataclass(frozen=True)
class TraceKey:
    stamp: tuple
    binding: tuple
    entry_id: str
    review_id: str | None
    metric: str
    side: str
    x: float | None
    x_unit: str
    series_points: tuple  # (series_id, tuple[(stored x, tuple[exact dataset IDs])])


@dataclass(frozen=True)
class TraceChoice:
    key: TraceKey
    label: str
    metric: str
    side: str
    x: float | None
    x_unit: str
    value: float | None
    y_unit: str
    target: bool


@dataclass(frozen=True)
class TraceFrame:
    entry_id: str
    evidence_state: str
    target_x: float | None
    x_unit: str
    y_unit: str
    choices: tuple[TraceChoice, ...]
    reason: str = ""
    numeric_checked: bool = False


@dataclass(frozen=True)
class TraceColumn:
    index: int | None  # zero based
    frozen_header: str | None
    source_unit: str | None
    mapped_unit: str | None
    archive_header: str | None


@dataclass(frozen=True)
class TraceWindow:
    start: float | None
    end: float | None
    unit: str | None
    closed: str | None
    n_time: int | None
    statistic: str | None
    response_kind: str | None
    algorithm: str | None


@dataclass(frozen=True)
class TraceCurrentLinks:
    experiment_id: str | None
    sample_id: str | None
    electrode_id: str | None
    batch_id: str | None
    acquisition_id: str | None
    acquisition_confirmed: bool
    actual_conditions: str | None
    actual_protocol: str | None
    actual_parameters: tuple
    evidence_mode: str | None
    evidence_id: str | None


@dataclass(frozen=True)
class TraceRegistration:
    """Exact-ID current mapping for comparison only, never a frozen source."""
    sheet: str | None
    header_row: int | None
    columns: tuple[TraceColumn, TraceColumn]
    links: TraceCurrentLinks | None


@dataclass(frozen=True)
class TraceSource:
    side: str
    point_x: float
    x_unit: str
    dataset_id: str
    experiment_id: str | None
    experiment: str | None
    sample_id: str | None
    sample: str | None
    electrode_id: str | None
    electrode: str | None
    batch_id: str | None
    batch: str | None
    acquisition_id: str | None
    acquisition: str | None
    acquisition_confirmed: bool
    repeat_id: str | None
    repeat_kind: str | None
    filename: str | None
    sha256: str | None
    trace_sha256: str | None
    sheet: str | None
    header_row: int | None
    columns: tuple[TraceColumn, TraceColumn]
    current_state: str
    current_mapping: TraceRegistration | None
    archive_state: str
    archive_reason: str
    window: TraceWindow
    raw_mean: float | None
    raw_mean_unit: str | None
    result_sha256: str | None
    selected_sha256: str | None
    actual_conditions: str | None
    condition_state: str | None
    planned_conditions: str | None


@dataclass(frozen=True)
class TraceFit:
    side: str
    series_id: str
    run_id: str
    fit_id: str
    model: str | None
    method: str | None
    fit_algorithm: str | None
    slope: float | None
    intercept: float | None
    r2: float | None
    native_x_unit: str | None
    native_y_unit: str | None
    x_unit: str | None
    y_unit: str | None
    span: tuple[float, float] | None
    excluded: tuple
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class TracePoint:
    choice: TraceChoice
    evidence_state: str
    review_id: str | None
    fits: tuple[TraceFit, ...]
    sources: tuple[TraceSource, ...]
    notes: tuple[str, ...]

    @property
    def key(self):
        return self.choice.key


def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _hash(value):
    return value if isinstance(value, str) and _SHA.fullmatch(value) else None


def _finite_text(value):
    return "未记录" if value is None else str(value)


def _ids(point):
    ids = point.get("dataset_ids")
    if not isinstance(ids, list) or not ids or any(_text(i) is None for i in ids):
        raise ValueError("所选观测点缺少明确的冻结输入 ID。")
    if len(set(ids)) != len(ids):
        raise ValueError("同一条输入在冻结观测点中重复登记。")
    return tuple(sorted(ids))


def _points(series):
    result = {}
    for p in series["points"]:
        x = _num(p.get("x"))
        if x is None or x in result:
            raise ValueError("同一侧浓度缺失或不能唯一定位，不替换为相近浓度。")
        result[x] = p
    return result


def _signature(series, which):
    return (series["id"], tuple((x, _ids(point)) for x, point in which))


def _contributors(series, which):
    """Require exact 1:1 membership for selected inputs, not merely a filter."""
    found = {}
    wanted = [item for _, p in which for item in _ids(p)]
    if len(set(wanted)) != len(wanted):
        raise ValueError("同一数据被重复用在不同标曲点；不能确认拟合输入。")
    needed = set(wanted)
    for row in series["sources"]:
        ident = row.get("dataset_id")
        if ident in needed:
            if ident in found:
                raise ValueError("相同数据 ID 有多个冻结来源；不根据文件名猜测。")
            found[ident] = row
    if set(found) != needed:
        raise ValueError("所选输入缺少对应的冻结来源。")
    return tuple((x, found[ident]) for x, point in which for ident in _ids(point))


def _choices(view, row, payload, numbers, review_id):
    snap = payload["entry"]["snapshot"]
    sides = dict(zip(("A", "C"), ordered_pair(snap), strict=True))
    points = {name: _points(series) for name, series in sides.items()}
    target, xu, yu = row.selected_target, snap["x_unit"], snap["y_unit"]
    checked = row.whole_fit_state in ("current", "historical") and not numbers.reason
    keys = binding_key(payload["binding"])

    def choice(metric, side, x, value, at_target):
        side_names = ("A", "C") if side == "C-A" else (side,)
        if metric == "model":
            selected = tuple((name, tuple(sorted(points[name].items()))) for name in side_names)
        else:
            selected = tuple((name, ((x, points[name][x]),) if x in points[name] else ())
                             for name in side_names)
        key = TraceKey(view.stamp, keys, row.entry_id, review_id, metric, side, x, xu,
                       tuple(_signature(sides[name], inputs) for name, inputs in selected))
        data_type = "实测" if metric == "observed" else "模型"
        name = "C − A" if side == "C-A" else side
        label = (f"{name} · {data_type} · {_finite_text(x)} {xu}  |  "
                 f"{_finite_text(value)} {yu}")
        return TraceChoice(key, label, metric, side, x, xu, value, yu, at_target), selected

    options = []
    if target is not None:
        for metric, values in (("observed", numbers.measured), ("model", numbers.model)):
            for side, value in zip(("A", "C", "C-A"), values, strict=True):
                options.append(choice(metric, side, target, value, True))
    # Other measured calibration observations in this exact frozen entry are
    # not evidence for its chosen target. Distinguish these in the UI.
    for name in ("A", "C"):
        for x, p in sorted(points[name].items()):
            if x != target:
                options.append(choice("observed", name, x, _num(p["y"]) if checked else None, False))
    return sides, options


def _archive(source, current, budget):
    """Return selected cells only after exact byte/mapping checks. Never open a source path."""
    empty = (None, None)
    if current is None:
        return "missing", "没有同一数据 ID 的工程内存档。", empty
    m = source.get("mapping")
    if not isinstance(m, dict):
        return "ambiguous", "没有冻结映射。", empty
    raw, trace = _hash(source.get("sha256")), _hash(source.get("trace_sha256"))
    ds_src = current.get("source")
    if (raw is None or trace is None or not isinstance(ds_src, dict)
            or ds_src.get("sha256") != raw or current.get("trace_sha256") != trace
            or current.get("mapping") != m):
        return "mismatch", "当前来源或列映射与冻结记录不一致；未借用当前映射。", empty
    suffix = PureWindowsPath(source.get("filename") or "").suffix.lower()
    x, y, head = m.get("x"), m.get("y"), m.get("header_row")
    if (suffix not in importer.SUPPORTED or any(type(i) is not int for i in (x, y, head))
            or x < 0 or y < 0 or x == y or head < -1 or
            (suffix == ".xlsx" and not _text(m.get("sheet"))) or
            (suffix != ".xlsx" and (m.get("sheet") is not None
             or not _text(m.get("encoding")) or m.get("encoding") in ("auto", "自动")
             or m.get("delimiter") not in (",", "\t", ";", "|", " ")))):
        return "ambiguous", "原格式、显式工作表、列、表头行或文本读法不足；不自动推断。", empty
    encoded = ds_src.get("archive_b64")
    if not isinstance(encoded, str) or not encoded:
        return "missing", "未保存可用的工程内字节。", empty
    if (budget[0] == 0 or len(encoded) > budget[1]
            or len(encoded) > 4 * ((importer.MAX_SIZE + 2)//3)):
        return "limit", "本次按需归档核验已达到安全读取上限；仅列出冻结来源。", empty
    budget[0] -= 1
    budget[1] -= len(encoded)
    try:
        # archived_bytes verifies against the matching frozen file digest above.
        blob = project.archived_bytes(current)
        if project.trace_digest(current) != trace:
            return "mismatch", "当前曲线值与所记摘要不符。", empty
        # Dummy path deliberately avoids opening / resolving any original sample path.
        _, _, parsed, rows = importer._prepare("frozen"+suffix, m, blob=blob)
        if any(parsed[key] != m.get(key) for key in ("sheet", "x", "y", "header_row",
                                                     "encoding", "delimiter")):
            return "mismatch", "归档中核对到的工作表或列位置与冻结映射不匹配。", empty
        cells = rows[head] if head >= 0 else []
        # Raw cells, never importer-generated placeholders (e.g. '列 1').
        headers = tuple(_text(cells[col]) if col < len(cells) else None for col in (x, y))
        if any(_text(m.get(k+"_header")) not in (None, val)
               for k, val in zip(("x", "y"), headers, strict=True)):
            return "mismatch", "归档单元格与冻结表头不一致。", headers
        if None in headers:
            return "read_missing_header", "有原始列位置；归档没有两列完整的原始表头。", headers
        return "read", "工程内归档校验通过；下列为本次读回，不补写冻结字段。", headers
    except (ValueError, AttributeError, TypeError, KeyError, OSError, IndexError, OverflowError, MemoryError):
        return "unavailable", "工程内归档缺损或不支持按冻结映射读回。", empty


def _fit(side, series, points, *, numeric_checked=True):
    settings = series.get("settings") or {}
    return TraceFit(side, series["id"], series["run_id"], series["fit_id"],
        _text(series.get("model")), _text(series.get("method")), _text(settings.get("fit_algorithm")),
        *(_num(series.get(k)) if numeric_checked else None for k in ("slope", "intercept", "r2")),
        *(_text(series.get(k)) for k in ("native_x_unit", "native_y_unit", "x_unit", "y_unit")),
        (min(points), max(points)) if points else None,
        tuple((r.get("dataset_id"), r.get("reason")) for r in series.get("excluded", ())),
        tuple(series.get("warnings", ())))


def _current_links(service, lab, did):
    """Exact live links, with no fallback to names, analysis input or plan fields."""
    try:
        origin = lab.dataset(did)
        links = service.project["lab52"]["dataset_links"].get(did, {})
        eid = _text((origin.get("record") or {}).get("id"))
        if origin["dataset_id"] != did or not eid or eid != links.get("experiment_id"):
            return None
        ids = {}
        for kind in ("sample", "electrode", "batch", "acquisition"):
            live_id = _text((origin.get(kind) or {}).get("id"))
            ids[kind] = live_id if live_id == links.get(kind+"_id") else None
        acquisition = origin.get("acquisition") or {}
        if ids["acquisition"] and any(acquisition.get(k+"_id") != oid
                for k, oid in (("experiment",eid),("sample",ids["sample"]),
                                ("electrode",ids["electrode"]),("batch",ids["batch"]))):
            ids["acquisition"] = None
        try:
            fact = service.condition_evidence(eid)
            # Validate the confirmation against this actual record's immutable
            # start snapshot, not just the evidence's JSON shape.
            if fact is not None:
                record = record_view(service.project,eid)
                validate_evidence(fact,record)
                if fact["mode"] == "as_planned" and planned_conflicts(record,origin.get("plan") or {}):
                    fact = None
        except (AttributeError, KeyError, TypeError, ValueError):
            fact = None
        values = fact["values"] if fact else {}
        return TraceCurrentLinks(eid, ids["sample"], ids["electrode"], ids["batch"], ids["acquisition"],
                bool(ids["acquisition"]) and acquisition.get("status")=="已确认",
                _text(values.get("conditions")), _text(values.get("protocol")),
                tuple((r["name"],r["value"],r.get("unit","")) for r in values.get("parameters",[])),
                fact["mode"] if fact else None, fact["evidence_id"] if fact else None)
    except (AttributeError, TypeError, ValueError, KeyError, IndexError, OSError):
        return None


def _source(side, x, series, frozen, current, current_count, budget, current_links=None):
    mapping = frozen.get("mapping")
    settings = series.get("settings") or {}
    params = frozen.get("parameters")
    mapped = mapping if isinstance(mapping, dict) else {}
    params = params if isinstance(params, dict) else {}
    record_sha, trace_sha = (_hash(frozen.get(k)) for k in ("sha256", "trace_sha256"))
    source = (current or {}).get("source")
    if current_count > 1:
        current_state = "ambiguous"
    elif current is None:
        current_state = "missing"
    elif (record_sha and trace_sha and mapped and isinstance(source, dict)
            and source.get("sha256") == record_sha and current.get("trace_sha256") == trace_sha
            and current.get("mapping") == mapped):
        current_state = "mapped_digest_match"  # no current acquisition/condition inference
    else:
        current_state = "mismatch"
    if current_count > 1:
        a_state, a_reason, headers = ("ambiguous", "同一数据 ID 在当前工程不唯一；不选择归档。", (None, None))
    else:
        a_state, a_reason, headers = _archive(frozen, current, budget)
    window = TraceWindow(
        _num(params.get("start")), _num(params.get("end")), _text(settings.get("window_unit")),
        _text(params.get("closed")), _count(frozen.get("n")), _text(settings.get("statistic")),
        _text(settings.get("response_kind")), _text(frozen.get("algorithm")))
    facts = source_facts(frozen)

    def recorded_columns(m, readback=(None, None)):
        return tuple(TraceColumn(_count(m.get(k)), _text(m.get(k+"_header")), _text(m.get(k+"_source_unit")),
                                 _text(m.get(k+"_unit")), val)
                     for k, val in zip(("x", "y"), readback, strict=True))

    current_map = (current or {}).get("mapping") if current_count == 1 else None
    registration = (TraceRegistration(_text(current_map.get("sheet")),
        current_map["header_row"] if type(current_map.get("header_row")) is int else None,
        recorded_columns(current_map),current_links) if isinstance(current_map, dict) and current_map else
        (TraceRegistration(None,None,recorded_columns({}),current_links) if current_links else None))
    return TraceSource(side, x, series["x_unit"], frozen["dataset_id"],
        *(_text(frozen.get(k)) for k in ("experiment_id", "experiment", "sample_id", "sample",
             "electrode_id", "electrode", "batch_id", "batch", "acquisition_id", "acquisition")),
        frozen.get("acquisition_confirmed") is True,
        _text(frozen.get("repeat_id")), _text(frozen.get("repeat_kind")),
        PureWindowsPath(frozen.get("filename") or "").name or None, record_sha, trace_sha,
        _text(mapped.get("sheet")), mapped.get("header_row") if type(mapped.get("header_row")) is int else None,
        recorded_columns(mapped,headers),
        current_state, registration, a_state, a_reason, window, _num(frozen.get("raw_mean")), _text(mapped.get("y_unit")),
        _hash(frozen.get("result_sha256")), _hash(frozen.get("selected_sha256")), _text(facts["actual"]),
        _text(facts["condition_label"]), _text(frozen.get("planned_conditions")))


class R2TraceReader(R1Reader):
    """Build one immutable list of choices; drill down only on explicit selection."""

    def _frame(self, view, entry_id, review_id):
        if not self.validate_current(view):
            raise ValueError("工程、问题、正式保存状态或本机标记已变化，请重新选择。")
        rows = tuple(r for r in view.comparisons if r.entry_id == entry_id)
        if len(rows) != 1 or rows[0].project_saved is not True:
            raise ValueError("只能回查本问题下明确选中的正式比较。")
        row = rows[0]
        if review_id is None:
            p = self.source.read_followup_result(view.plan_id, entry_id)
        else:
            j = _one(j for j in view.judgements if j.review_id == review_id)
            if (j.entry_id != entry_id or not j.project_saved
                    or (review_id, entry_id) not in view.review_links):
                raise ValueError("所选人工判断不是这条已保存的确切比较。")
            p = self.source.read_followup_review(view.plan_id, review_id)
            if (p["review"]["id"] != review_id or p["review"]["project_saved"] is not True
                    or p["review"]["binding"] != p["binding"]):
                raise ValueError("人工判断身份或冻结绑定已变化。")
        if (dict(view.bindings).get(entry_id) != binding_key(p["binding"])
                or p["origin_project_saved"] is not True):
            raise ValueError("冻结比较的完整绑定或原参照正式保存状态不匹配。")
        state = p["evidence"]["state"]
        row = replace(row, whole_fit_state=state if state in ("current","historical") else "unknown")
        nums = _extract(view, row, p)
        snap = p["entry"]["snapshot"]
        sides, pairs = _choices(view, row, p, nums, review_id)
        frame = TraceFrame(entry_id, row.whole_fit_state, row.selected_target, snap["x_unit"], snap["y_unit"],
                           tuple(choice for choice, _ in pairs), nums.reason or p["evidence"].get("reason", ""),
                           numeric_checked=not nums.reason and row.whole_fit_state in ("current","historical"))
        return frame, sides, pairs

    def _delivery(self, view):
        if not self.validate_current(view):
            raise ValueError("回查期间工程、问题或本机标记已变化；请重新选择。")

    def read_trace(self, view, entry_id, *, review_id=None):
        with self.source._lock:
            frame, _, _ = self._frame(view, entry_id, review_id)
            self._delivery(view)
            return frame

    def read_point(self, view, key):
        if not isinstance(key, TraceKey) or key.stamp != getattr(view, "stamp", None):
            raise ValueError("旧工程或来源选择；请重新选择。")
        with self.source._lock:
            frame, sides, pairs = self._frame(view, key.entry_id, key.review_id)
            choice, selected = _one((choice, chosen) for choice, chosen in pairs if choice.key == key)
            notes = [frame.reason] if frame.reason else []
            if not choice.target:
                notes.append("这是所选标曲的另一个观测浓度，不是本次研究问题的对照目标。")
            if key.metric == "model":
                notes.append("模型回查列出冻结拟合的全部输入，不代表目标浓度的单次采集；不重新计算预测。")
            if choice.value is None:
                notes.append("此指标没有可核的已保存数值。不插值、外推或重算。")
            records, fits = [], []
            for name, chosen in selected:
                series = sides[name]
                fits.append(_fit(name, series, _points(series), numeric_checked=frame.numeric_checked))
                if not chosen:
                    notes.append(f"{name} 侧无这一级浓度的确切冻结实测输入。")
                    continue
                try:
                    records.extend((name, x, src) for x, src in _contributors(series, chosen))
                except ValueError as exc:
                    notes.append(f"{name} 侧待核：{exc}")
            ids = {src["dataset_id"] for _, _, src in records}
            datasets, counts = {}, Counter()
            if ids:
                for ds in self.source.project["datasets"]:
                    if ds.get("id") in ids:
                        counts[ds["id"]] += 1
                        datasets[ds["id"]] = ds
            budget = [_ARCHIVE_COUNT, _ARCHIVE_BYTES_BASE64]
            lab = LabTrace(self.source)
            links = {did: _current_links(self.source,lab,did) for did in ids if counts[did]==1}
            sources = tuple(_source(name, x, sides[name], src, datasets.get(src["dataset_id"]),
                                    counts[src["dataset_id"]], budget, links.get(src["dataset_id"]))
                            for name, x, src in records)
            if any(src.archive_state != "read" for src in sources):
                notes.append("部分原始归档或表头待核，以每条来源状态为准。")
            self._delivery(view)
            return TracePoint(choice, frame.evidence_state, key.review_id, tuple(fits), sources, tuple(notes))


def _col(i):
    if i is None:
        return "未记录"
    s = ""
    while i >= 0:
        i, r = divmod(i, 26)
        s = chr(65+r)+s
        i -= 1
    return s


def _show(v):
    return _finite_text(v) if v is not None else "未记录"


def format_trace(result):
    """Round-trippable display; frozen and re-read archive values never share a label."""
    choice = result.choice
    state = {"current": "当前", "historical": "历史", "unknown": "待核"}[result.evidence_state]
    lines = [choice.label, f"证据状态：{state} · 只读回查，不作为导出或发表资格",
             f"比较 ID：{choice.key.entry_id}"]
    if result.review_id:
        lines.append("人工判断 ID："+result.review_id)
    lines.extend(result.notes)
    for side in ("A", "C"):
        inputs = tuple(s for s in result.sources if s.side == side)
        if inputs:
            q = {s.acquisition_id for s in inputs if s.acquisition_confirmed and s.acquisition_id}
            missing = sum(not s.acquisition_confirmed or not s.acquisition_id for s in inputs)
            lines.append(f"{side} 侧：{len(inputs)} 条数据输入；{len(q)} 个可确认采集 ID；"
                         f"{missing} 条未确认采集。不能据此推断独立重复数。")
    for f in result.fits:
        lines.extend(("", f"{f.side} 侧 · 分析运行 {f.run_id} · 拟合 {f.fit_id}",
                      f"拟合模型：{_show(f.model)}；方法：{_show(f.method)}；算法：{_show(f.fit_algorithm)}",
                      f"适用浓度：{_show(f.span)} {_show(f.x_unit)}；R²：{_show(f.r2) if f.r2 is not None else '无定义或未记录'}",
                      f"冻结（比较单位）斜率 {_show(f.slope)}；截距 {_show(f.intercept)} {_show(f.y_unit)}；"
                      f"拟合原单位 {_show(f.native_x_unit)} / {_show(f.native_y_unit)}"))
        lines.extend("排除："+str(ident)+" · "+str(reason) for ident, reason in f.excluded)
        lines.extend("科研警告："+w for w in f.warnings)
    for s in result.sources:
        w = s.window
        lines.extend(("", f"{s.side} · {_show(s.point_x)} {s.x_unit} · 冻结来源 {_show(s.filename)}",
                      f"数据 ID：{s.dataset_id}",
                      f"实验：{_show(s.experiment)} · {_show(s.experiment_id)}",
                      f"样品：{_show(s.sample)} · {_show(s.sample_id)}；电极：{_show(s.electrode)} · {_show(s.electrode_id)}",
                      f"批次：{_show(s.batch)} · {_show(s.batch_id)}；采集：{_show(s.acquisition)} · "
                      f"{_show(s.acquisition_id)}（{'已确认' if s.acquisition_confirmed else '待核'}）",
                      f"重复：{_show(s.repeat_kind)} · {_show(s.repeat_id)}；本条窗口时间点 n = {_show(w.n_time)}，不是独立重复数",
                      f"统计窗口：{_show(w.start)} 至 {_show(w.end)} {_show(w.unit)}（{_CLOSURES.get(w.closed, '闭合规则未记录')}） · "
                      f"{_show(w.statistic)} / {_show(w.response_kind)} · {_show(w.algorithm)}",
                      f"冻结原始窗口均值：{_show(s.raw_mean)} {_show(s.raw_mean_unit)}（不等同处理后标曲响应）",
                      f"实际条件：{_show(s.actual_conditions)}（{_show(s.condition_state)}）；计划（非实测）：{_show(s.planned_conditions)}",
                      f"原文件 SHA-256：{_show(s.sha256)}；曲线 SHA-256：{_show(s.trace_sha256)}",
                      f"分析结果 SHA-256：{_show(s.result_sha256)}；原窗口 SHA-256：{_show(s.selected_sha256)}",
                      f"冻结工作表：{_show(s.sheet) if s.sheet else '不适用（文本）' if PureWindowsPath(s.filename or '').suffix.lower() in ('.csv','.txt','.tsv') else '未记录'}；"
                      f"表头行：{'无表头' if s.header_row == -1 else _show(s.header_row+1 if s.header_row is not None else None)}",
                      "当前登记（仅文件/曲线摘要及映射）："+{
                          "mapped_digest_match":"与冻结一致；不表示当前实验关联未更正。",
                          "missing":"同一数据 ID 不存在。",
                          "ambiguous":"同一数据 ID 不唯一。",
                          "mismatch":"与冻结不一致或信息不足。"}[s.current_state],
                      "归档读回状态："+s.archive_reason))
        for k, col in zip("XY", s.columns, strict=True):
            lines.append(f"{k} · 列 {_col(col.index)} · 冻结表头 {_show(col.frozen_header)} · "
                         f"归档读回 {_show(col.archive_header)} · 单位 {_show(col.source_unit)} → {_show(col.mapped_unit)}")
        cur = s.current_mapping
        if cur is not None and s.current_state != "mapped_digest_match":
            lines.append(f"仅当前可见（不是当时映射）：工作表 {_show(cur.sheet)} · "
                         f"表头行 {'无表头' if cur.header_row == -1 else _show(cur.header_row+1 if cur.header_row is not None else None)}")
            for k, col in zip("XY", cur.columns, strict=True):
                lines.append(f"{k} · 当前列 {_col(col.index)} · 当前表头 {_show(col.frozen_header)} · "
                             f"当前单位 {_show(col.source_unit)} → {_show(col.mapped_unit)}")
        live = cur.links if cur else None
        if live is None:
            lines.append("当前实验关联及实际条件：未核；不沿用冻结身份。")
        else:
            lines.append(f"当前实验关联（不是冻结记录）：实验 {_show(live.experiment_id)}；"
                         f"样品 {_show(live.sample_id)}；电极 {_show(live.electrode_id)}；"
                         f"批次 {_show(live.batch_id)}；采集 {_show(live.acquisition_id)}"
                         f"（{'已确认' if live.acquisition_confirmed else '待核'}）")
            lines.append(f"当前实际条件：{_show(live.actual_conditions)} · "
                         f"{MODES.get(live.evidence_mode,'未核')}；方法 {_show(live.actual_protocol)}；"
                         f"依据编号 {_show(live.evidence_id)}")
            lines.extend(f"当前实际参数：{name} = {val} {unit}".rstrip()
                         for name,val,unit in live.actual_parameters)
    return "\n".join(lines)

