"""Independent synthetic hand checks, no access to historical projects or user files."""
from __future__ import annotations

from copy import deepcopy
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
import zipfile

from electrochem_lab.desktop.analysis import analyze, calibrate
from electrochem_lab.desktop.exporter import draw, export_plot, export_table


def curve():
    return {"id": "synthetic", "name": "合成 试验", "method": "i-t",
            "x": [0, 1, 2, 3, 4, 5], "y": [-1, -3, -5, -7, -9, -11],
            "x_unit": "s", "y_unit": "uA", "metadata": {"batch_id": "A"}}


def standards():
    return [{"dataset_id": str(i), "analyte": "Glucose", "batch_id": "NEW",
             "electrode_id": f"working-{i}", "concentration": x, "mean": y,
             "unit": "uA", "concentration_unit": "mM", "weight": 1}
            for i, (x, y) in enumerate(((1, 2), (2, 4), (3, 5), (4, 9)))]


class SignalIntegration(unittest.TestCase):
    def test_signed_hand_result_and_strict_boundaries(self):
        src = curve()
        snapshot = deepcopy(src)
        r = analyze(src, {"start": 1, "end": 4, "closed": "right", "read_time": 2})
        self.assertEqual((r["n"], r["mean"], r["sd"]), (3, -7, 2))
        self.assertAlmostEqual(r["rsd_pct"], 200/7)
        self.assertEqual((r["slope"], r["integral"], r["point"]), (-2, -14, -5))
        self.assertEqual((r["delta"], r["drift"], r["noise_sd"]), (-4, -4, 0))
        self.assertIsNone(r["stability"]["passes"])
        self.assertEqual(r["batch"], "A")
        self.assertEqual(src, snapshot)
        self.assertIsNone(analyze(src, {"read_time": 1.7})["point"])
        json.dumps(r, allow_nan=False)

    def test_no_interpolation_or_truncation(self):
        d = curve()
        d["y"][0] = None
        with self.assertRaises(ValueError):
            analyze(d)
        self.assertEqual(analyze(d, {"start": 1})["n"], 5)
        d["x"][0] = None
        with self.assertRaises(ValueError):
            analyze(d, {"start": 1})
        for params in ({"start": -1}, {"end": 6}, {"start": 4.9}, {"smooth": "mean", "width": 4}):
            with self.assertRaises(ValueError):
                analyze(curve(), params)
        with self.assertRaises(ValueError):
            analyze({**curve(), "y_unit": "mV"})
        d = curve()
        d["x"][-1] = 15
        r = analyze(d)
        self.assertIsNone(r["integral"])
        self.assertFalse(r["regular"])

    def test_processed_is_derived_never_changes_input(self):
        d = curve()
        r = analyze(d, {"smooth": "mean", "width": 3, "read_time": 0, "baseline": "initial"})
        self.assertEqual(r["raw_y"], d["y"])
        self.assertEqual(r["kind"], "derived")
        self.assertEqual((r["y"][0], r["point"]), (-1., -1.))
        self.assertEqual(r["raw_stats"]["mean"], -6)
        self.assertEqual(len(r["history"]), 3)
        self.assertEqual(r["stability_basis"], "input")
        self.assertEqual(d, curve())
        self.assertIsNone(analyze({**d, "y": [-1, 1]*3})["rsd_pct"])

    def test_transition_requires_evidence_stability_is_not_equilibrium(self):
        d = curve()
        opts = {"step_s": 0., "baseline": -1., "target": -9., "fraction": .75, "dwell_s": 1.}
        self.assertIsNone(analyze(d, {"transition": opts})["transition"]["elapsed_s"])
        opts["reference_verified"] = True
        from electrochem_lab.desktop.analysis import bind_limits
        limits=bind_limits({"max_abs_slope":.1,"max_noise_sd":.1,"min_duration_s":3},d["y_unit"],d["x_unit"])
        r = analyze(d, {"transition": opts, **limits})
        self.assertEqual(r["transition"]["elapsed_s"], 3.)
        self.assertFalse(r["stability"]["passes"])


class CalibrationIntegration(unittest.TestCase):
    def test_descriptive_fit_no_inference_by_default(self):
        for model in ("linear", "weighted"):
            r = calibrate(standards(), model)
            self.assertAlmostEqual(r["slope"], 2.2)
            self.assertAlmostEqual(r["intercept"], -.5)
            self.assertAlmostEqual(r["r2"], 1-1.8/26)
            self.assertIsNone(r["slope_ci"])
            self.assertIsNone(r["limits"])
        rows = standards()
        for i, row in enumerate(rows):
            row.update(concentration=10**i, mean=2*i+1)
        fit = calibrate(rows, "log10")
        self.assertEqual(fit["slope"], 2)
        self.assertEqual(fit["x"], [0, 1, 2, 3])

    def test_reject_bad_levels_duplicate_origins_or_different_batches(self):
        for patch in ({"dataset_id": "1"}, {"concentration_unit": "uM"}, {"unit": "V"},
                      {"batch_id": "different"}, {"batch": "conflict"}, {"concentration": None},
                      {"analyte": "other"}, {"start": 5}):
            rows = standards()
            rows[0].update(patch)
            with self.assertRaises(ValueError, msg=repr(patch)):
                calibrate(rows)
        rows = standards()
        rows[0]["source_sha256"] = rows[1]["source_sha256"] = "A"*64
        with self.assertRaises(ValueError):
            calibrate(rows)
        rows = standards()
        rows[0]["electrode_id"] = rows[1]["electrode_id"]
        with self.assertRaises(ValueError):
            calibrate(rows, independent=True)
        rows[0]["weight"] = -1
        with self.assertRaises(ValueError):
            calibrate(rows, "weighted")


class DesktopExports(unittest.TestCase):
    def test_csv_xlsx_safe_text_and_typed_negative_values(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [{"x": 0, "y": -5.2, "note": "=1+2"}, {"x": 1, "y": None, "note": "中文"}]
            path = Path(d) / "测试 表.csv"
            data = export_table(path, rows)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), data["sha256"])
            with path.open(encoding="utf-8-sig", newline="") as f:
                table = list(csv.reader(f))
            self.assertEqual(table[1], ["0", "-5.2", "'=1+2"])
            with self.assertRaises(FileExistsError):
                export_table(path, rows)
            xlsx = path.with_suffix(".xlsx")
            export_table(xlsx, rows)
            with zipfile.ZipFile(xlsx) as archive:
                self.assertIsNone(archive.testzip())
                sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                self.assertFalse(sheet.findall(".//{*}f"))
                self.assertEqual(sheet.find(".//{*}c[@r='B2']/{*}v").text, "-5.2")
                self.assertEqual(sheet.find(".//{*}c[@r='C2']/{*}is/{*}t").text, "=1+2")
            if importlib.util.find_spec("openpyxl"):
                import openpyxl
                book = openpyxl.load_workbook(xlsx)
                try:
                    self.assertEqual(book.active["C2"].data_type, "s")
                    self.assertEqual(book.active["B2"].value, -5.2)
                finally:
                    book.close()

    @unittest.skipUnless(importlib.util.find_spec("matplotlib"), "optional desktop plotting")
    def test_graph_types_no_mutation_and_no_overwrite(self):
        from matplotlib.figure import Figure
        with tempfile.TemporaryDirectory() as d:
            item = {"x": [1, 2, 3], "y": [-1, 2, 5], "label": "test"}
            snapshot = deepcopy(item)
            style = {"font": "DejaVu Sans", "xlabel": "Time (s)", "ylabel": "I (uA)",
                     "width": 4, "height": 3, "dpi": 100}
            ax = Figure().subplots()
            draw(ax, [dict(item, kind=k, yerr=[.1]*3) for k in
                      ("scatter", "line", "bar", "errorbar", "fit", "residual")], style)
            self.assertEqual(ax.get_xlabel(), "Time (s)")
            with self.assertRaises(ValueError):
                draw(ax, [dict(item, kind="errorbar", yerr=[-1]*3)], style)
            for fmt in ("png", "tiff", "svg", "pdf"):
                path = Path(d) / f"synthetic.{fmt}"
                r = export_plot(path, [item], style)
                self.assertGreater(r["bytes"], 100)
                with self.assertRaises(FileExistsError):
                    export_plot(path, [item], style)
            self.assertEqual(snapshot, item)
