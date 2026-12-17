"""Legacy Studio writes an unregistered file and reports that distinction."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    from electrochem_lab.workstation import workspace_pages as sut
except ImportError:
    sut = None


@unittest.skipIf(sut is None, "desktop widgets unavailable")
class LegacyStudioTruth(unittest.TestCase):
    def test_checks_origin_before_and_after_scientific_series(self):
        with tempfile.TemporaryDirectory() as folder:
            output = str(Path(folder)/"synthetic output.svg")
            order = []
            project = {}
            service = SimpleNamespace(project=project, series=Mock(
                side_effect=lambda *args, **kwargs: order.append("verify") or []))
            with patch("electrochem_lab.workstation.lab_trace.guard_output",
                       side_effect=lambda *args: order.append("guard")) as guard, patch(
                           "electrochem_lab.desktop.exporter.export_plot",
                           side_effect=lambda *args: order.append("write") or {"done":True}):
                self.assertEqual(sut._publish_studio(service,output,["synthetic"],{"kind":"curves"},{}),
                                 {"done":True})
                self.assertEqual(order, ["guard","verify","guard","write"])
                self.assertTrue(all(args.args[0] is project for args in guard.call_args_list))
                self.assertTrue(service.series.call_args.kwargs["verify"])

    def test_asynchronous_success_callback_no_longer_claims_registration(self):
        finished = Mock()
        status = Mock()
        def run(label, work, result):
            result(work())
        page = SimpleNamespace(
            _request=lambda: (["synthetic"], {"kind":"curves"}, {}),
            host=SimpleNamespace(run=run, service=object(), status=status, export_finished=finished))
        with patch.object(sut.QFileDialog,"getSaveFileName",return_value=("synthetic.svg","SVG (*.svg)")), patch(
                "electrochem_lab.workstation.workspace_pages._publish_studio",return_value={"file":True}):
            sut.StudioPage.export(page)
        finished.assert_not_called()
        self.assertIn("未登记",status.call_args.args[0])
