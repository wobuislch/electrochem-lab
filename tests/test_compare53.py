"""Deterministic synthetic controls only; no real 5.2 project or research input."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import unittest


def synthetic_records(project_id="SYN53"):
    """Independent controls for B−A. Residuals sum to zero and are orthogonal to x."""
    records = []
    for batch, intercept in (("A", 1.0), ("B", 1.5)):
        points, sources = [], []
        for x, residual in enumerate((0.125, -0.125, -0.125, 0.125), 1):
            key = f"{batch}{x}"
            predicted = intercept - 2.0 * x
            points.append(dict(x=float(x), y=predicted + residual, predicted=predicted,
                               residual=residual, dataset_ids=[key]))
            sources.append(dict(dataset_id=key, experiment_id=f"ELN-{batch}",
                                experiment=f"合成实验 {batch}", batch=batch,
                                batch_id=f"BT-{batch}", sample_id=f"SP-{key}",
                                sample=f"SYN 样品 {key}", electrode_id=f"EL-{key}",
                                electrode=f"电极 {key}", acquisition_id=f"ACQ-{key}",
                                sha256=sha256(f"SYNTHETIC:{key}".encode()).hexdigest(),
                                conditions="合成对照 · 室温", repeat_id="R1",
                                repeat_kind="independent", acquisition_confirmed=True))
        records.append(dict(project_id=project_id, run_id=f"RUN-{batch}", fit_id=f"FIT-{batch}",
                            label=f"合成标曲 {batch}", analyte="SYN 葡萄糖", method="i–t",
                            model="linear", x_unit="µM", y_unit="µA",
                            settings={"window": [2.0, 6.0], "closed": "both", "statistic": "mean", "level": "concentration"},
                            current=True, warnings=["仅为合成数据"], slope=-2.0,
                            intercept=intercept, r2=320 / 321, points=points, sources=sources))
    return records


class SyntheticService:
    def __init__(self, records=None, project_id="SYN53"):
        self.project_id = project_id
        self.records = synthetic_records(project_id) if records is None else records

    def comparison_records(self):
        return self.records


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        from electrochem_lab.workstation import compare53
        self.engine = compare53
        self.svc = SyntheticService()
        self.a, self.b = self.svc.records
        self.ids = [r["id"] for r in self.engine.list_candidates(self.svc)]

    def comparison(self, **kwargs):
        return self.engine.build_comparison(self.svc, self.ids, **kwargs)

    def blocked(self, **kwargs):
        out = self.comparison(**kwargs)
        self.assertFalse(out["compatible"])
        self.assertFalse(out["publishable"])
        self.assertFalse(out["deltas"])
        with self.assertRaises(ValueError):
            self.engine.require_publishable(self.svc, out)
        return out

    def test_control_observed_not_fitted(self):
        out = self.comparison(target_x=2)
        a, b = out["series"]
        self.assertEqual((a["observed"], b["observed"]), (-3.125, -2.625))
        self.assertEqual((a["predicted"], b["predicted"]), (-3.0, -2.5))
        d, = out["deltas"]
        self.assertEqual((d["slope"], d["intercept"], d["observed"], d["r2"]), (0, .5, .5, 0))
        self.assertEqual([p["residual"] for p in d["points"]], [0] * 4)
        self.assertEqual(out["counts"]["acquisition"], 8)
        self.assertEqual(out["counts"]["batch"], 2)
        self.assertEqual(out["series"][0]["counts"]["sample"], 4)
        self.assertAlmostEqual(a["r2"], .9968847352024922, places=14)
        self.assertTrue(self.engine.require_publishable(self.svc, out)["current"])

    def test_direction_and_sparse_targets(self):
        rev = self.comparison(reference_id=self.ids[1], target_x=2)
        self.assertEqual(rev["deltas"][0]["observed"], -.5)
        for target in (None, 2.5, 100):
            out = self.comparison(target_x=target)
            self.assertIsNone(out["deltas"][0]["observed"])
            self.assertIsNone(out["series"][0]["predicted"])

    def test_linear_mM_nA_to_micro_datapoints(self):
        # y[nA] = -2e6 x[mM] + 1500. No input mutation; x keys decimal-aligned.
        self.b.update(x_unit="mM", y_unit="nA", slope=-2e6, intercept=1500)
        for p in self.b["points"]:
            p["x"] /= 1000
            for k in ("y", "predicted", "residual"):
                p[k] *= 1000
        before = deepcopy(self.b)
        out = self.comparison(target_x=2)
        self.assertEqual(out["series"][1]["slope"], -2)
        self.assertEqual(out["deltas"][0]["observed"], .5)
        self.assertEqual(out["native_records"][1], before)
        self.assertEqual(self.b, before)

    def test_log10_shift_with_concentration_reference(self):
        # Known log10 responses at 4 exact decades; transformation changes b, not m.
        for rec, offset in ((self.a, 0), (self.b, -3)):
            rec.update(model="log10", x_unit="mM" if offset else "µM")
            for p in rec["points"]:
                p["x"] = 10 ** (p["x"] + offset)
            rec["intercept"] -= rec["slope"] * offset
        out = self.comparison(target_x=100)
        self.assertAlmostEqual(out["series"][1]["intercept"], 1.5)
        self.assertEqual(out["deltas"][0]["observed"], .5)
        self.assertEqual(out["deltas"][0]["slope"], 0)

    def test_same_run_two_fits_identical_equations_keeps_subsets(self):
        self.b.update(run_id=self.a["run_id"], intercept=1.0)
        for p in self.b["points"]:
            p["predicted"] -= .5
            p["y"] -= .5
        self.ids = [r["id"] for r in self.engine.list_candidates(self.svc)]
        out = json.loads(json.dumps(self.comparison(target_x=2)))
        self.svc.records.reverse()
        self.assertTrue(self.engine.require_publishable(self.svc, out)["publishable"])
        self.assertEqual(out["deltas"][0]["observed"], 0)
        for batch, series in zip("AB", out["series"]):
            self.assertEqual(series["sources"][1]["experiment_id"], f"ELN-{batch}")
            self.assertEqual(series["points"][1]["dataset_ids"], [f"{batch}2"])

    def test_confirmation_applies_only_to_explicit_conditions(self):
        for row in self.b["sources"]:
            row["conditions"] = "合成对照 · 37 °C"
        pending = self.blocked()
        self.assertTrue(pending["requires_confirmation"])
        self.assertFalse(pending["blockers"])
        out = self.comparison(confirmation="计划研究不同温度")
        self.assertTrue(out["publishable"])
        self.b["sources"][0]["conditions"] = ""
        self.assertTrue(self.blocked(confirmation="无效豁免")["blockers"])

    def test_stale_references_and_failed_fit_do_not_fall_back(self):
        out = self.comparison()
        saved = deepcopy(out)
        self.b["sources"][2]["conditions"] = "试验条件已变"
        self.assertFalse(self.engine.comparison_status(self.svc, out)["current"])
        self.assertEqual(out, saved)
        self.b["current"] = False
        self.blocked(confirmation="不强制使用")
        self.svc.records.pop()
        with self.assertRaises(ValueError):
            self.engine.require_publishable(self.svc, out)
        with self.assertRaises(ValueError):
            self.comparison()

    def test_ambiguous_ids_disallowed(self):
        for keys in (self.ids[:1], [self.ids[0]] * 2, self.ids + self.ids[:1], ["x", "y"]):
            with self.assertRaises(ValueError):
                self.engine.build_comparison(self.svc, keys)
        self.b["project_id"] = "other"
        with self.assertRaises(ValueError):
            self.engine.list_candidates(self.svc)

    def test_duplicate_or_broken_attribution(self):
        for bad in (["B1"], ["A1"], [], ["B2", "B2"]):
            self.b["points"][1]["dataset_ids"] = bad
            with self.assertRaises(ValueError):
                self.comparison()
        self.b["sources"] = [None]
        with self.assertRaises(ValueError):
            self.engine.list_candidates(self.svc)

    def test_overlap_not_counted_as_independent(self):
        row = self.b["sources"][0]
        row["acquisition_id"] = self.a["sources"][3]["acquisition_id"]
        out = self.blocked()
        self.assertEqual(out["counts"]["acquisition"], 7)
        self.assertEqual(out["overlap"]["acquisition"], 1)
        row["acquisition_confirmed"] = False
        out = self.blocked()
        self.assertEqual(out["counts"]["unknown"]["acquisition"], 1)
        self.assertEqual(out["overlap"]["acquisition"], 0)

    def test_sha_equivalence_and_missing_identity(self):
        self.b["sources"][1]["sha256"] = self.a["sources"][3]["sha256"].upper()
        self.blocked()
        self.b["sources"][1].update(sha256="a"*64, sample_id="")
        self.assertEqual(self.blocked()["counts"]["unknown"]["sample"], 1)

    def test_mixed_group_or_unknown_units_blocked(self):
        for k, value in (("x_unit", "μg/L"), ("y_unit", "Na"), ("y_unit", "V"),
                         ("analyte", ""), ("method", "OCP"), ("analyte", "乳酸")):
            old = self.b[k]
            self.b[k] = value
            self.assertTrue(self.blocked(confirmation="不可用")["blockers"])
            self.b[k] = old
        self.b["sources"][1]["experiment_id"] = self.a["sources"][1]["experiment_id"]
        self.blocked()

    def test_statistics_levels_and_nonidentical_x_blocked(self):
        for k, value in (("level", "electrode"), ("window", [1, 5]), ("statistic", "last"),
                         ("closed", "left"), ("filter", "Savitzky–Golay")):
            old = deepcopy(self.b["settings"])
            self.b["settings"][k] = value
            self.blocked(confirmation="不可用")
            self.b["settings"] = old
        self.b["intercept"] += 2
        for p in self.b["points"]:
            p["x"] += 1
        self.blocked(confirmation="不可用")

    def test_weighted_unsupported(self):
        for r in self.svc.records:
            r["settings"]["weighted"] = True
        self.blocked()

    def test_invalid_regression_values(self):
        for field, value in (("r2", math.nan), ("r2", .3), ("slope", math.inf),
                             ("intercept", True), ("slope", 1.0)):
            old = self.b[field]
            self.b[field] = value
            with self.assertRaises(ValueError):
                self.comparison()
            self.b[field] = old
        self.b["points"][0]["residual"] *= -1
        with self.assertRaises(ValueError):
            self.comparison()

    def test_constant_response_or_biased_fit(self):
        self.b.update(slope=0, intercept=3, r2=1)
        for p in self.b["points"]:
            p.update(predicted=3, y=3, residual=0)
        with self.assertRaises(ValueError):
            self.comparison()
        for p in self.b["points"]:
            p["residual"] = p["x"] - 2.5
            p["y"] += p["residual"]
        self.b["r2"] = 0
        with self.assertRaisesRegex(ValueError, "正交"):
            self.comparison()

    def test_note_external_and_frozen_replay(self):
        out = self.comparison()
        self.engine.validate_snapshot(json.loads(json.dumps(out)))
        out["deltas"][0]["slope"] = .7
        with self.assertRaises(ValueError):
            self.engine.validate_snapshot(out)
        # Even recomputing the outer checksum cannot detach deltas from frozen rows.
        body = {k: v for k, v in out.items() if k != "digest"}
        out["digest"] = sha256(json.dumps(body, allow_nan=False, sort_keys=True,
                                           separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        with self.assertRaises(ValueError):
            self.engine.validate_snapshot(out)


    def test_missing_confirmation_and_placeholder_fields(self):
        row = self.b["sources"][0]
        row.pop("acquisition_confirmed")
        self.assertEqual(self.blocked()["counts"]["unknown"]["acquisition"], 1)
        row["acquisition_confirmed"] = True
        for key in ("sample_id", "electrode_id", "conditions", "repeat_kind", "repeat_id"):
            old, row[key] = row[key], "待核"
            self.blocked(confirmation="仅确认设计差异")
            row[key] = old
        for rec in self.svc.records:
            rec["analyte"] = "Na"
        self.assertTrue(self.comparison()["publishable"])

    def test_unit_weights_only_for_ols(self):
        self.b["weights"] = [1.0, 1, 1, 1]
        self.assertTrue(self.comparison()["publishable"])
        for weights in ([1, 1, 1], [1, 1, 2, 1], [1, 1, True, 1]):
            self.b["weights"] = weights
            with self.assertRaises(ValueError):
                self.comparison()
