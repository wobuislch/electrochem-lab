"""Synthetic stable identities, source scope and present-day authority for C follow-up."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from electrochem_lab.workstation import compare53 as compare, followup_evidence515 as ev
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import metric_rows, ordered_pair
from electrochem_lab.workstation.journal53 import _digest as entry_digest
from electrochem_lab.workstation.service5_13 import Workstation513
import test_identity_reanalysis59 as replay
import test_identity_rebind58 as register


_NOTES = dict(observation="SYN explicitly saved result", interpretation="", next_step="")
_REASON = "SYN descriptive comparison with deliberately recorded different experimental conditions."


class FollowupEvidence515Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        storage = TemporaryDirectory()
        cls.addClassCleanup(storage.cleanup)
        cls.root = Path(storage.name)
        svc = Workstation513(cls.root / "origin state")
        cls.addClassCleanup(svc.release_drafts)
        saved = svc.lab.save

        def technical_samples(kind, val, *a, **kw):
            if kind == "acquisition" and val.get("repeat_type") == "独立采集":
                val = dict(val, repeat_type="技术重复")
            return saved(kind, val, *a, **kw)

        with patch.object(svc.lab, "save", side_effect=technical_samples):
            cls.eids, cls.origin, cls.plan, cls.c, aid, _, cls.did = (
                register.Rebind58Tests._fixture(svc, cls.root))
        origin = svc.read_figure_source(cls.origin)["entry"]
        cls.a_fit, cls.b_fit = [s["fit_id"] for s in ordered_pair(origin["snapshot"])]
        cls.a_dids = [source["dataset_id"] for source in ordered_pair(origin["snapshot"])[0]["sources"]]
        registered = svc.lab.get("acquisition", aid)
        svc.update_experiment(cls.c, method="i-t", analyte="X", batch_id=registered["batch_id"])
        cls.replacement = svc.lab.save("acquisition",
            {k: registered[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id",
                                       "method", "status", "repeat_type")}
            | dict(name="SYN exact same-batch alternate identity", replicate_id="SYN ALT"))
        fixture = SimpleNamespace(s=svc, a=aid, eid=cls.c, root=cls.root)
        cls.c_ids = [cls.did, *[replay.IdentityReanalysis59Tests.other_curve(fixture, x) for x in (1, 3, 4)]]
        svc.analyze(cls.c_ids, replay.PARAMS)
        cls.c_fit = svc.fit(cls.c_ids)["fit_id"]
        cls.snap = cls._compare(svc, cls.a_fit, cls.c_fit)
        cls.entries = [svc.save_comparison(cls.snap, _NOTES) for _ in range(2)]
        cls.reversed = svc.save_comparison(cls._compare(svc, cls.c_fit, cls.a_fit), _NOTES)
        cls.file = cls.root / "SYN formal comparison source.ecl5_13"
        svc.save(cls.file)

    @staticmethod
    def _compare(service, a_fit, b_fit):
        source = CompareSource(service)
        ids = {r["fit_id"]: r["id"] for r in compare.list_candidates(source)}
        return compare.build_comparison(source, [ids[a_fit], ids[b_fit]], target_x=2.0,
                                        confirmation=_REASON)

    def setUp(self):
        self.work = self.root / self._testMethodName
        self.work.mkdir()
        self.s = Workstation513(self.work / "state")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.file)

    def bind(self, entry=None, *, plan=None, execution=None, project=None):
        return ev.bind_followup_result(
            self.s.project if project is None else project, self.origin, execution or self.c,
            plan or self.plan, entry or self.entries[0])

    def test_twins_keep_distinct_entry_identity_and_frozen_observed_model_values(self):
        a, c, first = self.bind()
        prior = deepcopy(self.s.project)
        epoch, dirty = self.s.generation, self.s.dirty
        _, twin, second = self.bind(self.entries[1])
        self.assertEqual(first["origin_entry_id"], a["entry_id"])
        self.assertEqual((first["a_fit_id"], first["c_fit_id"]), (self.a_fit, self.c_fit))
        self.assertEqual(c["snapshot"], twin["snapshot"])
        self.assertEqual(first["snapshot_digest"], second["snapshot_digest"])
        self.assertNotEqual(first["entry_id"], second["entry_id"])
        self.assertNotEqual(first["entry_digest"], second["entry_digest"])
        metric = metric_rows(c["snapshot"])
        self.assertAlmostEqual(metric[-2][-1], 5.375, places=11)
        self.assertAlmostEqual(metric[-1][-1], 4.375, places=11)
        self.assertEqual(metric[-2][1], "uA")
        self.assertEqual(ev.followup_evidence_status(self.s, c)["state"], "current")
        c["notes"]["observation"] = "SYN detached local change"
        self.assertEqual((self.s.project, self.s.generation, self.s.dirty), (prior, epoch, dirty))

    def test_reverse_self_foreign_and_wrong_plan_never_bind_by_numbers(self):
        for entry in (self.reversed, self.origin, uuid4().hex):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                self.bind(entry)
        for kwargs in ({"execution":self.eids[1]}, {"plan":uuid4().hex},
                       {"project":dict(self.s.project, id=uuid4().hex)}):
            with self.assertRaises(ValueError):
                self.bind(**kwargs)

    def test_numeric_twin_refit_is_not_the_original_A_fit(self):
        self.s.analyze(self.a_dids, replay.PARAMS)
        b = self.s.fit(self.a_dids)
        other = self._compare(self.s, b["fit_id"], self.c_fit)
        self.assertNotEqual(b["fit_id"], self.a_fit)
        self.assertEqual(metric_rows(other), metric_rows(self.snap))
        new = self.s.save_comparison(other, _NOTES)
        with self.assertRaisesRegex(ValueError, "原 A"):
            self.bind(new)

    def test_resealed_mixed_C_snapshot_and_pre_execution_marker_rejected(self):
        p = deepcopy(self.s.project)
        rows = p["extra53"]["comparisons"]
        entry = next(e for e in rows if e["entry_id"] == self.entries[0])
        raw = deepcopy(entry["snapshot"]["native_records"])
        raw[1]["sources"][0]["experiment_id"] = self.eids[1]
        old = entry["snapshot"]
        mark = compare._evaluate(raw, title=old["title"], target_x=old["target_x"],
                                 confirmation=old["confirmation"], schema=old["schema"])
        mark.update(id=old["id"], created_at=old["created_at"], native_records=raw)
        mark["digest"] = compare._digest(mark)
        entry["snapshot"] = mark
        entry["digest"] = entry_digest(entry)
        with self.assertRaises(ValueError):
            self.bind(project=p)

        p = deepcopy(self.s.project)
        h = p["history"]
        compare_at = next(i for i, x in enumerate(h) if x.get("comparison_entry_id") == self.entries[0])
        start_at = next(i for i, x in enumerate(h) if x.get("continuation_id"))
        assert start_at < compare_at
        h[start_at], h[compare_at] = h[compare_at], h[start_at]
        with self.assertRaisesRegex(ValueError, "晚于"):
            self.bind(project=p)

    def test_retiring_only_original_B_does_not_revoke_exact_A_and_C(self):
        origin, ac, frozen = self.bind()
        self.s.update_experiment(self.eids[1], analyte="SYN corrected meaning only in original B")
        self.assertEqual(ev.followup_evidence_status(self.s, origin)["state"], "historical")
        self.assertEqual(ev.followup_evidence_status(self.s, ac)["state"], "current")
        self.assertEqual(self.bind()[2], frozen)

    def test_real_C_association_correction_keeps_frozen_binding_historical(self):
        _, ac, frozen = self.bind()
        before = sha256(self.file.read_bytes()).hexdigest()
        proposal = self.s.preview_identity_rebind(self.c, self.did, self.replacement,
            actor="SYN reviewer", reason="Confirm exact isolated synthetic acquisition in the same execution")
        self.s.commit_identity_rebind(proposal)
        review = ev.followup_evidence_status(self.s, ac)
        self.assertEqual(review["state"], "historical", review)
        self.assertFalse(review["publishable"])
        self.assertEqual(self.bind()[2], frozen)
        self.assertEqual(sha256(self.file.read_bytes()).hexdigest(), before)

    def test_archive_or_mapped_data_breaks_current_authority_without_rewriting_binding(self):
        _, ac, frozen = self.bind()
        ds = next(x for x in self.s.project["datasets"] if x["id"] == self.did)
        old_source = deepcopy(ds["source"])
        ds["source"]["archive_b64"] = "U1lOIG5vdCBvcmlnaW5hbA=="
        self.assertEqual(ev.followup_evidence_status(self.s, ac)["state"], "unknown")
        self.assertEqual(self.bind()[2], frozen)
        ds["source"] = old_source
        ds["x"][0] += 0.1
        self.assertEqual(ev.followup_evidence_status(self.s, ac)["state"], "unknown")
        self.assertEqual(self.bind()[2], frozen)

    def test_status_reads_no_external_csv_and_ignores_unselected_archive_damage(self):
        origin, ac, _ = self.bind()
        record = next(row for row in ordered_pair(origin["snapshot"])[1]["sources"])
        other = next(x for x in self.s.project["datasets"] if x["id"] == record["dataset_id"])
        other["source"]["archive_b64"] = "U1lOIG5vdCBvcmlnaW5hbA=="
        original_open = Path.open
        def guarded_open(path, *args, **kwargs):
            if path.suffix.lower() == ".csv":
                raise AssertionError("No external instrument file may be read")
            return original_open(path, *args, **kwargs)
        with patch.object(Path, "open", guarded_open):
            self.assertEqual(ev.followup_evidence_status(self.s, origin)["state"], "unknown")
            self.assertEqual(ev.followup_evidence_status(self.s, ac)["state"], "current")

