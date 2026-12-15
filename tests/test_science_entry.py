import importlib.util
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from electrochem_lab.science.__main__ import digest, read_trace, run, verify


class TestScienceEntry(unittest.TestCase):
    def test_canonical_csv_requires_type_order_and_finite_values(self):
        for data in (b"t,y\n0,1\n1,2\n2,3\n", b"time_s,value\n0,1\n0,2\n2,3\n",
                     b"time_s,value\n0,1\n1,nan\n2,3\n"):
            with self.assertRaises(ValueError):
                read_trace(data)
        self.assertEqual(read_trace(b"time_s,value\r\n0,-1\r\n1,-2\r\n2,-3\r\n"),
                         ([0., 1., 2.], [-1., -2., -3.]))

    def test_run_provenance_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'observed.csv'
            data = b"time_s,value\n0,-1\n1,-2\n2,-3\n3,-4\n4,-5\n"
            path.write_bytes(data)
            cfgfile = root / 'config.json'
            cfg = {"source": "observed.csv", "source_sha256": digest(data), "project": "SYNTHETIC",
                   "acquisition_id": "unit-test", "unit": "mV", "method": "OCP",
                   "analysis": {"initial": [0, 1], "reference": [2, 4], "read_times": [1, 4],
                                "input_kind": "raw"},
                   "smooth": {"method": "mean", "width": 3}}
            cfgfile.write_text(json.dumps(cfg), encoding='utf-8')
            one = run(cfgfile, root)
            two = run(cfgfile, root)
            self.assertNotEqual(one, two)
            self.assertEqual(path.read_bytes(), data)
            self.assertTrue(verify(one)["hashes_ok"])
            metrics = json.loads((one / 'metrics.json').read_bytes())
            self.assertEqual(metrics["input_series"]["reference"]["mean"], -4.)
            self.assertIn("not_declared_raw", metrics["derived_smooth"]["warnings"])
            self.assertIn("offline", metrics["derived_smooth"]["usage"])
            (one / 'metrics.json').write_bytes(b"{}")
            with self.assertRaises(ValueError):
                verify(one)
            path.write_bytes(b"different")
            with self.assertRaises(ValueError):
                verify(two)
            with self.assertRaises(ValueError):
                run(cfgfile, root)


@unittest.skipIf(importlib.util.find_spec("matplotlib") is None, "optional Matplotlib not installed")
class TestPlot(unittest.TestCase):
    def test_export_three_formats_and_forbid_overwrite(self):
        from electrochem_lab.science.plot import export_plot
        with tempfile.TemporaryDirectory() as d:
            stem = Path(d) / 'signal'
            lines = [{"x":[0, 1, 2], "y":[-1, 1, 4], "label":"observed", "kind":"points"}]
            bands = [{"x":[0, 1, 2], "low":[-2, 0, 2], "high":[0, 2, 5], "label":"95% mean CI"}]
            details = export_plot(stem, xlabel="Time (s)", ylabel="Signal (uA)", series=lines, bands=bands)
            self.assertEqual(details["formats"], ["svg", "pdf", "png"])
            self.assertTrue(ET.parse(stem.with_suffix(".svg")).getroot().tag.endswith("svg"))
            self.assertTrue(stem.with_suffix(".pdf").read_bytes().startswith(b"%PDF"))
            self.assertTrue(stem.with_suffix(".png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with self.assertRaises(FileExistsError):
                export_plot(stem, xlabel="Time (s)", ylabel="Signal (uA)", series=lines)
            with self.assertRaises(ValueError):
                export_plot(stem.with_name("log"), xlabel="Time (s)", ylabel="Signal (uA)", series=lines, ylog=True)

    def test_calibration_plot_non_inferential_case(self):
        from electrochem_lab.science.plot import calibration_plots
        from electrochem_lab.science.quant import fit_linear
        with tempfile.TemporaryDirectory() as d:
            x, y = [0, 1, 2, 3], [2, 3.2, 3.7, 5]
            report = calibration_plots(d, x, y, fit_linear(x, y), xlabel="Concentration (mM)",
                                       ylabel="Current (uA)", grid=[0, 1.5, 3], formats=("svg",))
            self.assertEqual(report["calibration"]["bands"], [])
            self.assertTrue((Path(d) / "residuals.svg").is_file())
