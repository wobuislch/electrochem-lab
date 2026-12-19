"""Isolated Qt control regressions for 5.20. All examples are generated in memory."""
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class ResumeControls520(unittest.TestCase):
    def run_case(self, case):
        repo=Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl520-controls-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",PYTHONUTF8="1",
                     PYTHONPATH=os.pathsep.join((str(repo),os.environ.get("PYTHONPATH",""))))
            p=subprocess.run([sys.executable,"-B",__file__,case],cwd=tmp,env=env,
                             capture_output=True,encoding="utf-8",errors="replace",timeout=90)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)

    def test_frozen_source_not_substituted_even_when_workbook_sha_equal(self):
        self.run_case("frozen")
    def test_explicit_c_repreview_failed_input_and_no_duplicate_click(self):
        self.run_case("controls")
    def test_question_navigation_no_write_and_project_switch_stales_controls(self):
        self.run_case("navigation")


def scenario(case):
    from copy import deepcopy
    from PySide6.QtWidgets import QApplication,QWidget
    from electrochem_lab.workstation import resume_view520 as ui
    app=QApplication([])
    host=QWidget()
    frozen=dict(sheet="仪器实测",x=1,y=3,x_header="t/ms",y_header="WE/nA",
                x_source_unit="ms",y_source_unit="nA",x_unit="s",y_unit="µA")
    source=dict(dataset_id="data",sample_id="sam",acquisition_id="acq",sha256="a"*64,
                trace_sha256="b"*64,mapping=deepcopy(frozen),filename="仪器.xlsx")
    live=dict(id="data",source=dict(path="live.xlsx",sha256="a"*64),trace_sha256="b"*64,
              mapping=deepcopy(frozen))
    s=host.service=NS(project={"id":"project","datasets":[live]},path="test.ecl5_17",
                      draft_path="d",dirty=False,generation=1)
    a=dict(id="A",experiment_id="ea",run_id="ra",fit_id="fa",x_unit="µM",y_unit="µA",
           span=(1,3),window=(2,9),points=[dict(x=2,y=1,dataset_ids=["data"])],sources=[source],
           model="linear",slope=1,intercept=0,r2=.99,observed=1,predicted=1)
    c=dict(a,id="C",experiment_id="ec",run_id="rc",fit_id="fc",observed=1.375,predicted=1.25)
    snap=dict(reference_id="A",series=[c,a],compatible=True,eligibility="publishable",
              publishable=True,target_x=2,x_unit="µM",y_unit="µA",
              deltas=[dict(id="C",slope=0,intercept=0,r2=0,observed=.375,predicted=.25)])
    ctx=dict(state="prepare",reference=a,candidates=[dict(c,eligible=True)],token="k",target_x=2,
             name="合成 C 计划",question="有没有偏移？",reason="需选择",experiment_id="ec")
    if case=="frozen":
        view=ui.PointTrace520(s);view.set_snapshot(snap);assert view.pick.currentData() is None
        view.pick.setCurrentIndex(1)
        ok=view.text.toPlainText()
        assert "当前登记与冻结" in ok and "仪器实测" in ok and "采集：acq" in ok,ok
        live["mapping"].update(sheet="错误对照",y=6,y_header="wrong");view._read()
        text=view.text.toPlainText()
        assert all(v in text for v in ("不一致","仪器实测","仪器.xlsx","Y 列：D","WE/nA")),text
        assert all(v not in text for v in ("错误对照","wrong","live.xlsx")),text
        live["mapping"]=deepcopy(frozen);live["trace_sha256"]="x"*64;view._read()
        assert "不一致" in view.text.toPlainText()
        del source["mapping"];view._read()
        assert "冻结映射未记载" in view.text.toPlainText() and "WE/nA" not in view.text.toPlainText()
    elif case=="controls":
        app.setQuitOnLastWindowClosed(False)
        d=ui.ScopedCompare520(host,"P",ctx,host)
        with patch.object(ui.resume520,"preview",return_value={"snapshot":snap}) as preview, \
                patch.object(ui.resume520,"commit",return_value="registered-entry") as commit:
            assert d.c.currentData() is None and not d.record.isEnabled() and not d.build.isEnabled()
            d.target.setText("2");assert not d.build.isEnabled()
            d.c.setCurrentIndex(1);d.build.click()
            preview.assert_called_once_with(s,"P","k","C",target_x=2.,confirmation="")
            assert d.record.isEnabled() and d.table.rowCount()==5
            deltas=[float(d.table.item(i,4).text()) for i in (3,4)]
            assert deltas==[.375,.25],deltas
            d.target.setText("nan");assert not d.record.isEnabled() and d.table.rowCount()==0
            d.build.click();assert not d.record.isEnabled() and preview.call_count==1
            d.target.setText("2");d.build.click();d.record.click();d.record.click()
            assert d.saved_entry=="registered-entry" and commit.call_count==1
            assert "尚未正式保存" in d.message.text()
        d.reject()
        d=ui.ScopedCompare520(host,"P",ctx,host);d.c.setCurrentIndex(1);d.target.setText("2")
        s.generation+=1;assert not d._fresh() and not d.build.isEnabled() and not d.record.isEnabled()
        d.reject()
    elif case=="navigation":
        ctx["state"]="fit";ctx["candidates"]=[]
        with patch.object(ui.resume520,"context",return_value=ctx),patch.object(ui.resume520,"pin") as pin:
            before=deepcopy(s.project)
            d=ui.Question520(host,"PLAN",host)
            assert not d.prepare_btn.isEnabled() and not d.review_btn.isEnabled()
            d.action_btn.click()
            assert d.route==("data","ec") and not pin.called and s.project==before
            d=ui.Question520(host,"PLAN",host);s.project=deepcopy(s.project)
            assert not d.check_stale() and not d.action_btn.isEnabled()
            d.reject()
        assert "历史" in ui.stage_text(dict(state="formal",formal_entries=[dict(evidence_state="historical")]))
    else:raise AssertionError(case)


if __name__=="__main__":
    scenario(sys.argv[1])