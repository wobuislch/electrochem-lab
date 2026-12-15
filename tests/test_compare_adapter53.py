"""Exercise the existing Phase 5.2 service, CSV parser, fits, persistence and trace."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.workstation.service52 import Workstation52
from electrochem_lab.workstation import compare53 as engine


def register_synthetic(service, folder, batch, offset, *, units="uA", xunit="uM", scale=1.0):
    """Same basenames but separate preparations and controlled per-row identities."""
    lab = service.lab
    bid = lab.save("batch", dict(name=f"制备 {batch}", code="B-"+batch, method="合成演示",
                                 parameters=[dict(name="温度", value="25", unit="°C")]))
    plan = lab.save("plan", dict(name="原设计", code="P-"+batch, method="i-t", conditions="25 °C"))
    samples, electrodes, paths, refs, metadata = [], [], [], [], []
    root = Path(folder) / batch
    root.mkdir()
    for n, error in enumerate((.125, -.125, -.125, .125), 1):
        key = f"{batch}-{n}"
        sample = lab.save("sample", dict(name="合成样品 "+key, code="S-"+key, batch_id=bid))
        samples.append(sample)
        electrodes.append(lab.save("electrode", dict(name="合成电极 "+key, code="E-"+key,
                                                      sample_id=sample, batch_id=bid)))
        path = root / f"曲线 {n}.csv"
        with path.open("x", encoding="utf8", newline="") as f:
            f.write(f"Time (s),Current ({units})\n")
            for t in range(9):
                y = -2 * n + offset + error + (t-4)/8
                # Distinct acquisitions may give equal means, not equal source bytes.
                if t == 0 and batch == "B":
                    y += .03125
                f.write(f"{t},{y * scale}\n")
        paths.append(path)
        metadata.append(dict(concentration=n if xunit == "uM" else n / 1000,
                             concentration_unit=xunit))
    eid = lab.start(plan, dict(name="合成实验 "+batch, code="REC-"+batch, status="已完成",
                               sample_ids=samples, conditions="26 °C", change_reason="模拟偏离 +1°C"))
    service.update_experiment(eid, method="i-t", analyte="X", batch_id="B-"+batch,
                              concentration_unit=xunit)
    for n, (sid, el) in enumerate(zip(samples, electrodes), 1):
        key = f"{batch}-{n}"
        refs.append(lab.save("acquisition", dict(code="Q-"+key, experiment_id=eid,
                        sample_id=sid, electrode_id=el, batch_id=bid, method="i-t",
                        repeat_type="技术重复", status="已确认", replicate_id="TECH-"+key)))
    ids = service.import_many(paths, eid, {"method": "i-t"}, per_file=metadata, acquisition_refs=refs)
    return eid, ids


PARAMS = dict(start=2, end=6, closed="both", smooth="none")


def make_pair(svc, root, *, same_run=False, model="linear", **opts):
    a, ida = register_synthetic(svc, root, "A", 1)
    b, idb = register_synthetic(svc, root, "B", 1 if same_run else 1.5, **opts)
    svc.analyze(ida + idb if same_run else ida, PARAMS)
    first = svc.fit(ida, model=model)
    if not same_run:
        svc.analyze(idb, dict(PARAMS, width=11, degree=2, baseline="none"))
    second = svc.fit(idb, model=model)
    return (a, b), (ida, idb), (first, second)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        from electrochem_lab.workstation.compare_adapter53 import CompareSource
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = Workstation52(self.root / "state")
        self.addCleanup(self.service.release_drafts)
        self.source = CompareSource(self.service)

    def pair(self, **options):
        self.eids, self.ids, self.fits = make_pair(self.service, self.root, **options)
        self.choices = engine.list_candidates(self.source)
        self.keys = [r["id"] for r in self.choices]
        return engine.build_comparison(self.source, self.keys, target_x=2)

    def test_engine_roundtrip_and_immutable_sources(self):
        out = self.pair()
        self.assertTrue(self.choices[0]["historical"])
        self.assertFalse(self.choices[1]["historical"])
        self.assertTrue(self.choices[0]["current"])
        self.assertEqual(self.eids[0], self.choices[0]["experiment_id"])
        self.assertNotIn("width", out["series"][1]["settings"]["parameters"])
        self.assertIn("width", out["series"][1]["sources"][1]["parameters"])
        self.assertEqual(out["deltas"][0]["observed"], .5)
        self.assertEqual(out["counts"]["acquisition"], 8)
        self.assertEqual(out["series"][1]["sources"][1]["repeat_kind"], "技术重复")
        self.assertEqual(out["series"][1]["sources"][1]["repeat_id"], "TECH-B-2")
        self.assertEqual(out["series"][1]["sources"][1]["planned_conditions"], "25 °C")
        self.assertIn("26 °C", out["series"][1]["sources"][1]["conditions"])
        path = self.root / "双批次.ecl52"
        self.service.save(path)
        self.service.open(path)
        self.assertTrue(engine.require_publishable(self.source, out)["current"])
        self.service.lab.save("record", {"conditions": "37 °C"}, self.eids[0])
        self.assertFalse(engine.comparison_status(self.source, out)["current"])
        engine.validate_snapshot(out)
        with self.assertRaises(ValueError):
            engine.require_publishable(self.source, out)
        self.assertIn("26 °C", out["series"][0]["sources"][1]["conditions"])

    def test_one_run_two_fit_ids_and_same_numbers(self):
        out = self.pair(same_run=True)
        self.assertTrue(engine.require_publishable(self.source, out)["current"])
        self.assertEqual(out["deltas"][0]["intercept"], 0)
        self.assertEqual(out["series"][0]["run_id"], out["series"][1]["run_id"])
        path = self.root / "双拟合.ecl52"
        self.service.save(path)
        self.service.open(path)
        other = engine.build_comparison(self.source, self.keys, target_x=2)
        for i, s in enumerate(other["series"]):
            self.assertEqual(self.fits[i]["fit_id"], s["fit_id"])
            self.assertEqual({self.eids[i]}, {src["experiment_id"] for src in s["sources"]})
            self.assertEqual(set(self.ids[i]), {src["dataset_id"] for src in s["sources"]})
            self.assertEqual(set(self.ids[1-i]), {e["dataset_id"] for e in s["excluded"]})
        self.assertTrue(engine.require_publishable(self.source, out)["current"])

    def test_failed_refit_remains_blocked_even_after_reopen(self):
        out = self.pair()
        with self.assertRaises(ValueError):
            self.service.fit(self.ids[1][:1])
        path = self.root / "异常后.ecl52"
        self.service.save(path)
        self.service.open(path)
        self.assertFalse(engine.comparison_status(self.source, out)["publishable"])
        damaged = engine.build_comparison(self.source, self.keys, target_x=2)
        self.assertFalse(damaged["compatible"])
        self.service.fit(self.ids[1])
        with self.assertRaises(ValueError):
            engine.require_publishable(self.source, out)

    def test_existing_archive_never_external_file(self):
        out = self.pair()
        (self.root / "A" / "曲线 2.csv").write_bytes(b"different test data")
        # Comparison is based on the archived bytes, not a claim about an external file.
        self.assertTrue(engine.require_publishable(self.source, out)["current"])
        self.service.project["datasets"][1]["source"]["archive_b64"] = "Qg=="
        with self.assertRaises(ValueError):
            engine.require_publishable(self.source, out)

    def test_reject_dataset_and_result_array_mutations(self):
        out = self.pair()
        data = self.service.project
        for vector in (data["datasets"][1]["y"], data["results"][1]["y"],
                       data["results"][1]["raw_y"]):
            orig = vector[0]
            vector[0] += 1
            with self.assertRaises(ValueError):
                engine.require_publishable(self.source, out)
            vector[0] = orig

    def test_historical_status_without_changing_active_slot(self):
        self.pair()
        before = deepcopy(self.service.project)
        engine.list_candidates(self.source)
        self.assertEqual(before, self.service.project)
        self.service.update_dataset(self.ids[0][2], concentration=42)
        self.assertFalse(engine.build_comparison(self.source, self.keys)["publishable"])

    def test_log_axis_and_equivalent_units(self):
        out = self.pair(model="log10", units="nA", xunit="mM", scale=1000.0)
        self.assertTrue(engine.require_publishable(self.source, out)["current"])
        self.assertAlmostEqual(out["deltas"][0]["slope"], 0, delta=2e-12)
        self.assertAlmostEqual(out["deltas"][0]["intercept"], .5, delta=2e-12)
        self.assertAlmostEqual(out["deltas"][0]["observed"], .5, delta=2e-12)

    def test_correct_subsets_and_reversed_fit_order(self):
        self.pair()
        rev = self.service.fit(self.ids[1][::-1])
        choices = engine.list_candidates(self.source)
        new_key = next(item["id"] for item in choices if item["fit_id"] == rev["fit_id"])
        out = engine.build_comparison(self.source, [self.keys[0], new_key], target_x=2)
        self.assertTrue(engine.require_publishable(self.source, out)["current"])
        self.assertEqual(out["series"][1]["points"][1]["dataset_ids"], [self.ids[1][1]])

    def test_stale_electrode_and_identity_evidence(self):
        out = self.pair()
        electrode = out["series"][0]["sources"][2]["electrode_id"]
        self.service.lab.save("electrode", {"area": "0.1", "area_unit": "cm²"}, electrode)
        self.assertFalse(engine.comparison_status(self.source, out)["publishable"])
        self.assertFalse(engine.build_comparison(self.source, self.keys)["publishable"])

    def test_reject_weights_and_incorrect_provenance(self):
        self.pair()
        fit = self.fits[1]
        registered = self.service.project["lab52"]["run_links"][fit["run_id"]]["fits"][fit["fit_id"]]
        registered["weights"][1] = 2
        with self.assertRaises(ValueError):
            engine.list_candidates(self.source)
        registered["weights"][1] = 1
        registered["row_snapshot"][0]["batch_id"] = "B-A"
        with self.assertRaises(ValueError):
            engine.list_candidates(self.source)

