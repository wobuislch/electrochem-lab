"""Phase 3 read-only Qt presenter; a judgement link only selects a tab in this dialog."""
from html import escape
from PySide6.QtCore import QUrl
from ..workstation.question_panel60 import (QuestionPanel60, FIT, POINT, DECISION, CSS,
                                            _row, _level, _stage, _tri)
from .phase3_numbers import NumericView


def _amount(n, *, signed=False):
    if n is None:
        return "缺失"
    return format(n, "+.9g" if signed else ".9g")


def numeric_table(frame):
    if frame.reason:
        return "<p>数值待核：" + escape(frame.reason) + "</p>"
    unit = escape({"uA":"µA", "uV":"µV"}.get(frame.y_unit, frame.y_unit))
    rows = [f"<table cellspacing='0' cellpadding='3'><tr><th>响应（{unit}）</th><th>实测值</th><th>模型值</th></tr>"]
    for i, side in enumerate(("原 A", "本次 C", "差值 C−A")):
        rows.append("<tr><td>"+side+"</td><td>"+_amount(frame.measured[i], signed=i==2)+
                    "</td><td>"+_amount(frame.model[i], signed=i==2)+"</td></tr>")
    rows.append("</table>")
    if frame.measured[2] is None:
        rows.append("<p>没有可核的共同实测差值；不以模型补齐。</p>")
    if frame.model[2] is None:
        rows.append("<p>没有可核的冻结模型差值；不重新拟合。</p>")
    return "".join(rows)


class Phase3QuestionPanel(QuestionPanel60):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._pages[2].anchorClicked.connect(self._visit_evidence)

    def _visit_evidence(self, url):
        v = self._view
        if not isinstance(v, NumericView) or url.scheme() != "ecl-evidence":
            return
        parts = url.path().split("/")
        if len(parts)!=3 or tuple(parts[:2]) != (v.project_id, v.plan_id):
            return
        entry_id = parts[2]
        if not any(eid==entry_id for _,eid in v.review_links):
            return
        if any(r.entry_id == entry_id for r in v.comparisons):
            self.tabs.setCurrentIndex(1)
            self._pages[1].scrollToAnchor("entry-" + entry_id)

    def _render(self, *_):
        super()._render()
        v = self._view
        if not isinstance(v, NumericView) or not v.comparisons:
            return
        show_ids = self.show_ids.isChecked()
        frames = {n.entry_id:n for n in v.numbers}
        index = {item.entry_id:idx for idx,item in enumerate(v.comparisons,1)}
        blocks = ["<p>已保存快照中的描述性数值。实测与拟合分列，不代表显著性或机理结论。</p>"]
        for i,item in enumerate(v.comparisons,1):
            anchor = escape("entry-"+item.entry_id,quote=True)
            blocks += [f"<h3><a name='{anchor}'>比较记录 {i}</a></h3>",
                       _row("工程保存",_tri(item.project_saved,"已正式保存","尚未正式保存")),
                       _row("整条标曲",_stage(FIT,item.whole_fit_state)),
                       _row("本条对照浓度","待核" if item.target_state=="unknown" else
                            _level(item.selected_target,v.concentration_unit)),
                       _row("所选浓度双方共同实测（冻结时）",_tri(item.common_observed,"有","无")
                            if item.target_state!="unknown" else "待核"),
                       _row("原计划目标点（冻结时）",_stage(POINT,item.target_state))]
            if item.selected_target!=v.planned_target and v.planned_target is not None:
                blocks.append(_row("原计划目标",_level(v.planned_target,v.concentration_unit))+
                              "<p>下列数值仅对应本条对照浓度，不代表原目标。</p>")
            if item.whole_fit_state=="historical":
                blocks.append("<p>以下为冻结时的历史值，不作为当前有效依据。</p>")
            if item.entry_id in frames:
                blocks.append(numeric_table(frames[item.entry_id]))
            if show_ids:
                blocks.extend(_row(k,val) for k,val in (("比较 ID",item.entry_id),("比较摘要",item.entry_digest),
                              ("快照 ID",item.snapshot_id),("快照摘要",item.snapshot_digest)))
        self._pages[1].setHtml(CSS+"".join(blocks))
        if v.judgements:
            links = dict(v.review_links)
            human = ["<p>人工判断保留当时原文，不因后续更正自动改写。</p>"]
            for i,j in enumerate(v.judgements,1):
                human += [f"<h3>人工记录 {i}</h3>",_row("当时的判断",_stage(DECISION,j.decision)),
                          _row("判断依据",j.basis),_row("仍缺的证据",j.gap),
                          _row("证据状态",_stage(FIT,j.evidence_state)),
                          _row("工程保存",_tri(j.project_saved,"已正式保存","尚未正式保存"))]
                eid=links.get(j.review_id)
                if eid in index:
                    url=escape("ecl-evidence:"+"/".join((v.project_id,v.plan_id,eid)),quote=True)
                    human.append(f'<p><a href="{url}">查看依据：比较记录 {index[eid]}</a></p>')
                else:
                    human.append("<p>无法核对依据的比较条目。</p>")
                if show_ids:
                    human += [_row("人工复核 ID",j.review_id),_row("依据的比较 ID",j.entry_id)]
            self._pages[2].setHtml(CSS+"".join(human))
