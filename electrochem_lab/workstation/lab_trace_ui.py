"""Phase 5.2 notebook links, search and external-file review in one window."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QThread
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QGridLayout, QLineEdit,
    QMessageBox, QPlainTextEdit, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QWidget)

from .lab_trace import LabTrace, _check_digest, _records
from .theme import action, grid, label, row, setrows, vertical


_NAMES = dict(record="实验记录", project="研究项目", plan="实验计划", batch="制备批次", sample="样品",
              electrode="电极", acquisition="采集记录", run="分析", fit="标曲", dataset="原始曲线",
              export="导出", workflow="工作流", source="采集文件", material="材料")
_CHECK = dict(ok="摘要一致", changed="内容已改变，不替代原件", missing="缺失或已移动",
              unavailable="不可读或非本地普通文件", unknown="未登记来源")
_USER = Qt.ItemDataRole.UserRole


def _identity(item):
    if not item:
        return "未登记"
    return " · ".join(str(v) for v in (item.get("code") or item.get("number"),
                                         item.get("name"), (item.get("id") or "")[:8]) if v) or "未登记"


def _pretty(data):
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


class _FileTask(QThread):
    """Hash in chunks off the event loop. Never let the dialog outlive the job."""

    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn
        self.error = None

    def run(self):
        try:
            self.value = self.fn()
        except Exception as exc:
            self.error = str(exc)


class TraceDialog(QDialog):
    navigate = Signal(str, str)

    def __init__(self, service, parent=None, *, kind="record", target_id=""):
        super().__init__(parent)
        self.setWindowTitle("科研来源 · 关联、检索与附件")
        self.setObjectName("labTraceDialog")
        self.service = service
        self.trace = LabTrace(service)
        self.trail = []
        self.checks = {}
        self.job = None
        self.kind, self.target = "", ""
        host = vertical(self, 14)
        self.title = label("研究项目", "title")
        self.title.setMinimumWidth(0)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.back = action("traceBack", "返回", self._back)
        self.close_btn = action("traceClose", "关闭", self.reject)
        host.addLayout(row(self.back, self.title, None, self.close_btn))
        self.tabs = QTabWidget()
        self.tabs.setObjectName("traceTabs")
        host.addWidget(self.tabs, 1)
        self.feedback = label("", "muted", True)
        self.feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        host.addWidget(self.feedback)
        self._build_relations()
        self._build_search()
        self._build_files()
        self._scope(kind if target_id else "project", target_id or service.project["id"])
        self.tabs.currentChanged.connect(self._refresh_tab)
        if not target_id:
            self.tabs.setCurrentIndex(1)
        screen = self.screen().availableGeometry()
        self.resize(min(1010, screen.width() - 60), min(690, screen.height() - 75))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)

    def _notice(self, text, error=False):
        self.feedback.setText(text)
        self.feedback.setStyleSheet("color:#9e393a" if error else "color:#395e66")

    def _file_job(self, fn, done):
        if self.job:
            return
        self.job = worker = _FileTask(fn, self)
        self._notice("正在读取所选本地文件并核验 SHA-256…")
        for w in (self.tabs, self.back, self.close_btn):
            w.setEnabled(False)

        def finish():
            self.job = None
            self.tabs.setEnabled(True)
            self.back.setEnabled(bool(self.trail))
            self.close_btn.setEnabled(True)
            if worker.error is not None:
                self._notice(worker.error, True)
            else:
                done(worker.value)
            worker.deleteLater()

        worker.finished.connect(finish)
        worker.start()

    def _build_relations(self):
        page = QWidget()
        body = vertical(page)
        self.tabs.addTab(page, "来源与去向")
        self.summary = label("", "muted", True)
        body.addWidget(self.summary)
        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setObjectName("traceTree")
        self.tree.setHeaderLabels(["层级 / 身份", "名称 · 编号", "状态 / 依据"])
        self.tree.setColumnWidth(0, 172)
        self.tree.setColumnWidth(1, 346)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.setStyleSheet("QTreeWidget{border:1px solid #d7e0e6;alternate-background-color:#f6f9fb}"
                                "QTreeWidget::item{height:28px}")
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setObjectName("traceDetail")
        self.detail.setPlaceholderText("选择任一层级，查看完整编号、参数及来源细节。")
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setSizes([345, 120])
        body.addWidget(split, 1)
        self.inspect_btn = action("traceFollow", "查看关联", self._follow, role="primary")
        self.jump_btn = action("traceJump", "打开当前登记", self._jump)
        self.check_src = action("traceVerify", "核验所选文件", self._check_source)
        body.addLayout(row(self.inspect_btn, self.jump_btn, None, self.check_src))
        panel = QWidget()
        self.acq = QComboBox()
        self.acq.setObjectName("traceAcquisition")
        self.acq.setMinimumWidth(95)
        self.acq.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        line = row(label("登记采集"), self.acq, action("traceSetAcquisition", "更新关联", self._bind))
        line.setStretch(1, 1)
        panel.setLayout(line)
        body.addWidget(panel)
        self.binding = panel
        self.tree.currentItemChanged.connect(self._selection)
        self.tree.itemDoubleClicked.connect(lambda *_: self._follow())

    def _item(self, parent, title, text, status="", kind="", key="", details=None, verify=None):
        it = QTreeWidgetItem(parent or self.tree, [title, str(text), str(status)])
        for i in range(3):
            it.setToolTip(i, it.text(i))
        it.setData(0, _USER, (kind, key, details, verify))
        return it

    def _chain(self, origin, frozen):
        did = origin["dataset_id"]
        unit = " / ".join(str(origin.get(k) or "未登记") for k in ("x_unit", "y_unit"))
        body = {k: origin.get(k) for k in ("dataset_id", "name", "method", "params", "conditions",
                                          "result_sha256", "trace_sha256", "mapping")}
        head = self._item(None, "原始曲线", origin["name"] + " · " + did[:8], unit, "dataset", did, body)
        src = origin["source"]
        self._item(head, "采集文件", Path(src.get("path") or "").name or "未登记",
                   "SHA-256  " + (src.get("sha256") or "未登记")[:18], details=src, verify=src)
        for kind in ("acquisition", "electrode", "sample", "batch", "record", "plan", "project"):
            obj = origin[kind]
            note = ("开始时计划" if kind == "plan" else "计算时快照" if frozen else "当前登记") if obj else ""
            self._item(head, _NAMES[kind], _identity(obj), note, kind if obj else "",
                       (obj or {}).get("id", ""), obj)
        return head

    def _draw_result(self):
        lab = self.service.project["lab52"]
        fid = self.target if self.kind == "fit" else None
        rid = (next((rid for rid, r in lab["run_links"].items() if fid in r["fits"]), "")
               if fid else self.target)
        if rid not in lab["run_links"]:
            self.summary.setText("未登记实验来源快照。旧版结果不会用今天的实验信息回填。")
            return
        run = self.trace.result(rid, fid)
        first = run["inputs"][0]
        method = run["workflow"] or {}
        fit = run.get("fit")
        # Compare the exact saved identifiers, not just equal numerical fits.
        state = "仅历史快照"
        settings = self.service.project["settings"]
        if settings.get("active_run") == rid:
            ids = [item["dataset_id"] for item in run["inputs"]]
            try:
                if fit:
                    if self.service.current_fit(ids).get("fit_id") == fid:
                        state = "保存参数下有效"
                else:
                    self.service.current_rows(ids)
                    state = "保存参数下有效"
            except ValueError:
                state = "条件或输入变化 · 仅历史"
        self.summary.setText(f"计算时快照 · {len(run['inputs'])} 条原始曲线  |  {run['at']}  |  "
                             f"{state} · 导出时重新核验。")
        model = (fit or {}).get("model")
        self._item(None, "标曲" if fit else "区间统计", "线性拟合" if model == "linear" else model or "区间分析",
                   (fid or rid)[:12], details=fit or {"run_id": rid, "at": run["at"]})
        self._item(None, "方法与参数", method.get("name") or "手动分析",
                   "各曲线实际区间见下方", details={"requested": run["params"],
                   "workflow": method, "first_curve": first["params"]})
        for idx, item in enumerate(run["inputs"]):
            self._chain(item, True).setExpanded(idx == 0)
        if not fit:
            for key, fit in run["fits"].items():
                self._item(None, "标曲", fit["model"], key[:12], "fit", key, fit)

    def _draw_forward(self):
        p = self.service.project
        lab = p["lab52"]
        scope = self.trace.forward(self.kind, self.target)
        if self.kind == "dataset":
            origin = self.trace.dataset(self.target)
            self._chain(origin, False).setExpanded(True)
            self.acq.clear()
            self.acq.addItem("未绑定 · 保留手工标签", "")
            eid = (origin["record"] or {}).get("id")
            for key, a in lab["acquisitions"].items():
                if not eid or a.get("experiment_id") in (eid, "", None):
                    self.acq.addItem(_identity(a), key)
            self.acq.setCurrentIndex(self.acq.findData((origin["acquisition"] or {}).get("id", "")))
        self.summary.setText(
            f"登记采集 {len(scope['acquisitions'])} 次（不代表独立重复） · 数据集 {len(scope['datasets'])} · "
            f"分析 {len(scope['runs'])} · 标曲 {len(scope['fits'])} · 直接后续实验 {len(scope['followups'])}")
        records = _records(p)
        if self.kind == "record":
            record = records[self.target]
            prev = records.get(record.get("followup_of"))
            if prev:
                self._item(None, "前序实验", _identity(prev), prev.get("status", ""), "record", prev["id"], prev)
            if record.get("planned_snapshot"):
                plan = record["planned_snapshot"]
                self._item(None, "开始时计划", _identity(plan), "快照", "plan", plan["id"], plan)
        repeated = {did for group in self.trace.duplicates().values() for did in group}
        ds_map = {d["id"]: d for d in p["datasets"]}
        fits = {k: f for r in lab["run_links"].values() for k, f in r["fits"].items()}
        recipes = {}
        for rid in scope["runs"]:
            record = lab["run_links"][rid]
            recipe = record.get("workflow")
            if recipe:
                recipes.setdefault(recipe["name"], []).append({
                    "workflow_id": record["workflow_id"], "run_id": rid, "workflow": recipe})
        for kind, collection, values in (
            ("record", "followups", records), ("dataset", "datasets", ds_map),
            ("run", "runs", lab["run_links"]), ("fit", "fits", fits),
            ("export", "exports", lab["figures"]), ("workflow", "workflows", {}),
            ("record", "records", records), ("acquisition", "acquisitions", lab["acquisitions"]),
            ("sample", "samples", lab["samples"]), ("electrode", "electrodes", lab["electrodes"]),
            ("batch", "batches", lab["batches"])):
            keys = [k for k in scope[collection] if k != self.target or kind != self.kind]
            if not keys:
                continue
            title = "后续实验" if collection == "followups" else _NAMES[kind]
            group = self._item(None, f"{title}  ·  {len(keys)}", "", "")
            group.setExpanded(len(keys) < 10 or kind in ("run", "fit"))
            for key in keys:
                data = values.get(key, {})
                desc, note, evidence = _identity(data), data.get("status", ""), None
                if kind == "dataset":
                    evidence = data["source"]
                    note = "同源摘要候选 · 未合并" if key in repeated else data.get("method") or "方法未登记"
                    evidence = {k: evidence.get(k) for k in ("path", "sha256", "size_bytes")}
                    data = {"source": evidence, "dataset_id": key, "name": data["name"]}
                elif kind == "run":
                    desc = data["at"]
                    note = f"{len(data['inputs'])} 条 · {key[:8]}"
                    data = {k: data[k] for k in ("id", "at", "params", "workflow")}
                elif kind == "fit":
                    desc, note = data["model"] + " · " + key[:8], data["fit_utc"]
                elif kind == "export":
                    evidence = data
                    note = data["type"].upper() + " · " + data["at"]
                elif kind == "workflow":
                    desc, note, data = key, "应用时快照", recipes.get(key, [])
                self._item(group, title, desc, note, kind, key, data, evidence)
        if not self.tree.topLevelItemCount():
            self._item(None, "暂无关联", "可先登记采集或补充附件。")

    def _scope(self, kind, key):
        if self.kind and (kind, key) == (self.kind, self.target):
            self.tabs.setCurrentIndex(0)
            return
        if self.kind:
            self.trail.append((self.kind, self.target))
        self.back.setEnabled(bool(self.trail))
        self.kind, self.target = kind, key
        self.tabs.setCurrentIndex(0)
        self.tree.clear()
        self.detail.clear()
        self.binding.setVisible(kind == "dataset")
        self._notice("双击查看关联；打开登记将转到当前版本。核验仅读取所选路径，不寻找替代原件。")
        if kind in ("run", "fit"):
            heading = key[:12]
            self._draw_result()
        else:
            obj = self.trace.dataset(key) if kind == "dataset" else self.service.lab.get(kind, key)
            heading = _identity(obj)
            self._draw_forward()
        shown = heading if len(heading) <= 34 else heading[:23] + "…" + heading[-9:]
        self.title.setText(f"{_NAMES.get(kind, '来源')}  /  {shown}")
        self.title.setToolTip(heading)
        self.tabs.setTabText(2, "本对象附件" if kind in ("record", "batch", "sample") else "工程附件")
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._selection()

    def _back(self):
        if self.trail:
            scope, self.kind = self.trail.pop(), ""
            self._scope(*scope)

    def _selected(self):
        item = self.tree.currentItem()
        return item.data(0, _USER) if item else ("", "", None, None)

    def _selection(self, *_):
        kind, key, info, evidence = self._selected()
        self.inspect_btn.setEnabled(bool(key and kind not in ("workflow", "export")
                                          and (kind, key) != (self.kind, self.target)))
        self.jump_btn.setEnabled(bool(key and kind not in ("run", "fit", "workflow", "export")))
        self.check_src.setEnabled(bool(evidence and evidence.get("path")))
        self.detail.setPlainText(_pretty(info) if info is not None else "")

    def _follow(self):
        if self.inspect_btn.isEnabled():
            self._scope(*self._selected()[:2])

    def _jump(self):
        if self.jump_btn.isEnabled():
            self.navigate.emit(*self._selected()[:2])

    def _check_source(self):
        evidence = self._selected()[3]
        if evidence:
            self._file_job(lambda: _check_digest(evidence), lambda code:
                           self._notice(f"{_CHECK[code]} · {evidence['path']}。工程快照不变。", code != "ok"))

    def _bind(self):
        try:
            if self.acq.currentIndex() < 0:
                raise ValueError("请选择采集。")
            self.service.lab.link_dataset(self.target, self.acq.currentData())
            self.kind = ""
            self._scope("dataset", self.target)
            self._notice("已更新登记关联。手工填写的标签请另行核对；已保存的分析快照不变。")
        except ValueError as exc:
            self._notice(str(exc), True)

    def _build_search(self):
        page = QWidget()
        body = vertical(page)
        self.tabs.addTab(page, "组合检索")
        fields = QGridLayout()
        self.filters = {}
        for i, (key, prompt) in enumerate((
            ("q", "名称、编号或标签"), ("code", "实验编号"), ("date", "日期"), ("status", "实验状态"),
            ("sample", "样品"), ("electrode", "电极"), ("batch", "制备批次"), ("method", "方法"),
            ("filename", "数据文件名"), ("tag", "标签"), ("acquisition", "采集编号"))):
            edit = QLineEdit()
            edit.setObjectName("traceFilter_" + key)
            edit.setPlaceholderText(prompt)
            edit.setClearButtonEnabled(True)
            edit.returnPressed.connect(self._query)
            edit.setMinimumWidth(62)
            self.filters[key] = edit
            fields.addWidget(edit, i // 4, i % 4)
        self.state = QComboBox()
        self.state.setObjectName("traceDataState")
        for title, key in (("所有数据状态", ""), ("尚未导入", "empty"), ("有曲线未分析", "pending"),
                           ("有分析历史", "analyzed")):
            self.state.addItem(title, key)
        fields.addWidget(self.state, 2, 3)
        body.addLayout(fields)
        self.found = label("", "muted")
        body.addLayout(row(self.found, None, action("traceClear", "清除", self._clear),
                           action("traceSearch", "检索", self._query, role="primary")))
        self.matches = grid("traceMatches", ["实验编号", "实验记录", "日期", "状态", "方法"])
        body.addWidget(self.matches, 1)
        self.matches.cellDoubleClicked.connect(lambda *_: self._pick_match())
        body.addLayout(row(label("按已登记的关联检索；分析历史不等于当前有效。", "muted"), None,
                           action("traceOpenMatch", "查看选中实验", self._pick_match)))

    def _pick_match(self):
        i = self.matches.currentRow()
        if i >= 0:
            self._scope("record", self.results[i]["id"])

    def _clear(self):
        for edit in self.filters.values():
            edit.clear()
        self.state.setCurrentIndex(0)
        self._query()

    def _query(self):
        args = {key: edit.text() for key, edit in self.filters.items()}
        self.results = self.trace.search(**args, data_state=self.state.currentData())
        n = len(self.results)
        self.found.setText(f"匹配 {n} 项" + (" · 前 500 项，请缩小范围" if n > 500 else ""))
        setrows(self.matches, [[r.get("code") or r.get("number") or r["id"][:8],
                                r.get("name"), r.get("date"), r.get("status"),
                                r.get("method") or r.get("protocol")] for r in self.results[:500]])
        self.matches.selectRow(0)

    def _build_files(self):
        page = QWidget()
        body = vertical(page)
        self.tabs.addTab(page, "附件")
        body.addWidget(label("外部引用 · 附件不装入工程。迁移时请另行带走原件，核验后可按相同 SHA-256 重定位。",
                             "muted", True))
        self.files = grid("traceAttachments", ["原始文件名", "对象", "类型", "位置状态", "添加时间"])
        body.addWidget(self.files, 1)
        self.file_detail = QPlainTextEdit()
        self.file_detail.setObjectName("attachmentDetail")
        self.file_detail.setReadOnly(True)
        self.file_detail.setMaximumHeight(132)
        body.addWidget(self.file_detail)
        self.add = action("attachFile", "添加附件", self._add, role="primary")
        self.verify = action("verifyFile", "核验选中", self._verify)
        self.locate = action("relinkFile", "重定位", self._locate)
        self.remove = action("detachFile", "解除关联", self._remove)
        body.addLayout(row(self.add, self.verify, self.locate, None, self.remove))
        self.files.currentCellChanged.connect(self._file_changed)

    def _refresh_tab(self, index):
        if index == 1:
            self._query()
            self._notice("多条件同时满足。按片段匹配；样品与文件、采集等筛选必须来自同一条已登记关联。")
        elif index == 2:
            self._list_files()
            self._notice("在实验记录、样品或制备批次下添加附件。只保存路径及摘要；解除关联不会删除文件。")
        else:
            self._notice("双击查看关联；打开登记将转到当前版本。")

    def _list_files(self, select=None):
        scoped = self.kind in ("record", "sample", "batch")
        self.add.setEnabled(scoped)
        self.entries = self.trace.attachments(self.kind, self.target) if scoped else self.trace.attachments()
        self.files.blockSignals(True)
        setrows(self.files, [[a["name"], _NAMES[a["kind"]] + " · " + a["target_id"][:8], a["type"],
                              _CHECK.get(self.checks.get(a["id"]), "待核验"), a["added_at"]]
                             for a in self.entries])
        index = next((i for i, a in enumerate(self.entries) if a["id"] == select), 0)
        self.files.selectRow(index)
        self.files.blockSignals(False)
        self._file_changed()

    def _entry(self):
        i = self.files.currentRow()
        return self.entries[i] if 0 <= i < len(self.entries) else None

    def _file_changed(self, *_):
        item = self._entry()
        for btn in (self.verify, self.locate, self.remove):
            btn.setEnabled(bool(item))
        if not item:
            self.file_detail.setPlainText("尚无附件。")
            return
        target = self.service.lab.get(item["kind"], item["target_id"])
        self.file_detail.setPlainText(
            f"关联：{_identity(target)}\n原始位置：{item['original_path']}\n当前位置：{item['path']}\n"
            f"SHA-256：{item['sha256']}\n大小：{item['size']} B · 重定位 {len(item['relocations'])} 次")

    def _add(self):
        path = QFileDialog.getOpenFileName(self, "添加本地附件", "", "全部文件 (*)")[0]
        if path:
            self._file_job(lambda: self.trace.attach(self.kind, self.target, path),
                           lambda key: self._checked(key, "ok"))

    def _checked(self, key, code):
        self.checks[key] = code
        self._list_files(key)
        self._notice("附件：" + _CHECK[code] + "。", code != "ok")

    def _verify(self):
        key = self._entry()["id"]
        self._file_job(lambda: self.trace.verify(key), lambda code: self._checked(key, code))

    def _locate(self):
        key = self._entry()["id"]
        path = QFileDialog.getOpenFileName(self, "选择移动后的同一附件", "", "全部文件 (*)")[0]
        if path:
            self._file_job(lambda: self.trace.relink(key, path), lambda _: self._checked(key, "ok"))

    def _remove(self):
        item = self._entry()
        if QMessageBox.question(self, "解除附件关联", "仅从工程解除所选关联。不会删除本地文件，是否继续？",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.trace.detach(item["id"])
            self._list_files()
            self._notice("已解除关联，原件保留。")
