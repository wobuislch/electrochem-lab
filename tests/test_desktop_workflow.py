import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.desktop.workflow import apply_template, load_template, make_template, run_batch, save_template


def trace(identity, unit="mV", data=None):
    return {"id": identity, "name": identity, "method": "OCP", "x_unit": "s", "y_unit": unit,
            "x": [0, 1, 2, 3, 4, 5], "y": data or [12, 13, 14, 15, 16, 17],
            "mapping": {"x": 0, "y": 1, "header_row": 0, "path": "old_private.csv"},
            "experiment_id": f"experiment-{identity}",
            "metadata": {"synthetic": True, "concentration": 8, "electrode_id": f"electrode-{identity}"}}


class RecipeTest(unittest.TestCase):
    def setUp(self):
        self.first = trace("first")
        self.recipe = make_template("固定读窗", self.first, {"start": 1, "end": 4, "closed": "right"})

    def test_round_trip_and_no_identity_fields(self):
        previous = json.dumps(self.first, sort_keys=True)
        second = trace("second")
        with TemporaryDirectory() as d:
            output = Path(d) / "时间窗 eclab.json"
            save_template(self.recipe, output)
            installed = load_template(output)
            self.assertEqual(installed, self.recipe)
            self.assertEqual(apply_template(installed, second)["closed"], "right")
            with self.assertRaises(FileExistsError):
                save_template(self.recipe, output)
            serialized = output.read_text(encoding="utf-8")
            for forbidden in ("old_private", "concentration", "electrode", "experiment", "first", "second"):
                self.assertNotIn(forbidden, serialized)
        self.assertEqual(json.dumps(self.first, sort_keys=True), previous)
        self.assertEqual(second["experiment_id"], "experiment-second")

    def test_prefers_mean_stats_over_assumption(self):
        second = trace("second")
        from electrochem_lab.desktop.analysis import analyze
        built_from_result = make_template("实际分析参数", second,
                                          analyze(second, self.recipe["analysis"])["params"])
        report = run_batch(built_from_result, [second, trace("third", "V")])
        self.assertFalse(report["cancelled"])
        self.assertEqual(len(report["errors"]), 1)
        self.assertEqual(report["errors"][0]["dataset_id"], "third")
        self.assertEqual(report["results"][0]["dataset_id"], "second")
        self.assertAlmostEqual(report["results"][0]["mean"], 15.)
        self.assertEqual(report["results"][0]["n"], 3)
        progress = []
        stopped = run_batch(self.recipe, [second, trace("third")], should_cancel=lambda: len(progress) == 1,
                            on_progress=lambda i, n: progress.append((i, n)))
        self.assertEqual(progress, [(1, 2)])
        self.assertTrue(stopped["cancelled"])

    def test_unsafe_fields_and_mismatched_new_inputs_rejected(self):
        for mutation in ({"source": "unsafe"}, {"columns": {"asset_id": "unsafe"}},
                         {"analysis": {"start": 1, "end": 4, "electrode": "unsafe"}}):
            with self.assertRaises(ValueError):
                apply_template({**self.recipe, **mutation}, self.first)
        short = {**self.first, "x": [1, 2, 3]}
        with self.assertRaises(ValueError):
            apply_template(self.recipe, short)
        with self.assertRaises(ValueError):
            make_template("unsafe", self.first, {"start": 1, "end": float("inf")})


class DemoTest(unittest.TestCase):
    def test_portable_demo_has_missing_and_two_batches_are_distinct(self):
        from electrochem_lab.desktop.demo import create_demo
        from electrochem_lab.desktop.project import load_project

        with TemporaryDirectory() as d:
            a, pa = create_demo(Path(d), 1)
            b, pb = create_demo(Path(d), 2)
            self.assertNotEqual(pa, pb)
            self.assertNotEqual(a["id"], b["id"])
            self.assertEqual(len(a["datasets"]), 10)
            self.assertEqual({x["method"] for x in a["datasets"]}, {"OCP", "i-t"})
            self.assertTrue(a["settings"]["synthetic"])
            self.assertTrue(all(x["metadata"]["synthetic"] for x in b["datasets"]))
            self.assertTrue(any(y is None for y in a["datasets"][-1]["y"]))
            self.assertEqual(load_project(pa)["datasets"][0]["y"], a["datasets"][0]["y"])
            self.assertTrue(a["datasets"][0]["source"]["sha256"])
            self.assertNotEqual(a["datasets"][1]["source"]["sha256"], b["datasets"][1]["source"]["sha256"])
