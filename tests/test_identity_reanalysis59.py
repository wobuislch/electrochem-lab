"""Native Workstation transactions for the 5.9 same-input identity replay (synthetic only)."""
from concurrent.futures import CancelledError
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import identity_reanalysis59 as ident
from electrochem_lab.workstation.identity_impact58 import identity_review_needed
from electrochem_lab.workstation.service58 import Workstation58
from electrochem_lab.workstation.service59 import Workstation59
import test_identity_rebind58 as base58

PARAMS = dict(start=2, end=6, closed="both", smooth="none")


class IdentityReanalysis59Tests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = self.store(Workstation59, "state")
        self.eids, self.saved_ab, self.plan, self.eid, self.a, self.b, self.did = (
            base58.Rebind58Tests._fixture(self.s, self.root))
        self.other_batch_target = self.b
        meta = self.s.lab.get("acquisition", self.a)
        self.b = self.s.lab.save("acquisition",
                 {k: meta[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id", "method",
                                      "status", "repeat_type")}
                 | dict(name="SYN same group corrected target", replicate_id="SYN-SAME-GROUP"))
        self.others = [self.other_curve(x) for x in (1, 3, 5)]
        self.ids = [self.did, *self.others]
        self.s.analyze(self.ids, PARAMS)
        old = self.s.fit(self.ids)
        self.rid, self.fid = old["run_id"], old["fit_id"]
        self.event = self.correct(self.b)

    def store(self, cls, name):
        obj = cls(self.root/name)
        self.addCleanup(obj.release_drafts)
        return obj

    def other_curve(self, c):
        state = self.s.lab.get("acquisition", self.a)
        target = self.s.lab.save("acquisition",
                    {k: state[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id",
                                           "method", "status", "repeat_type")}
                    | dict(name=f"SYN other {c}", replicate_id=f"SYN-other-{c}"))
        f = self.root/f"curve-SYN-{c}.csv"
        f.write_text("Time (s),Current (uA)\n" + "".join(f"{i},{c*i/8.0}\n" for i in range(9)),
                     encoding="utf-8")
        did, = self.s.import_many([f], self.eid, {"method": "i-t"},
                        per_file=[{"concentration": c, "concentration_unit": "uM"}],
                        acquisition_refs=[target])
        return did

    def correct(self, acquisition, dataset=None):
        p = self.s.preview_identity_rebind(
            self.eid, dataset or self.did, acquisition, actor="SYN investigator",
            reason="已核对合成执行日志与采集归档编号")
        return self.s.commit_identity_rebind(p)

    def get_preview(self):
        return self.s.preview_identity_reanalysis(self.event["id"], self.rid, self.fid)

    def snapshot(self):
        return deepcopy(self.s.project), self.s.dirty, self.s.generation

    def test_reopen_exact_fit_without_changing_active_or_old_outputs(self):
        s = self.s
        # An unrelated active fit is deliberately present at commit, not just a null selection.
        other_ids = [d["id"] for d in s.project["datasets"] if d["experiment_id"] == self.eids[0]]
        s.analyze(other_ids, PARAMS)
        other_fit = s.fit(other_ids)
        before, _, epoch = self.snapshot()
        self.assertEqual(s.identity_reanalysis_candidates(self.event["id"]), [self.get_preview()])
        proposal = self.get_preview()
        self.assertTrue(proposal["can_apply"], proposal["blockers"])
        self.assertEqual(before, s.project)
        self.assertEqual(s.generation, epoch)
        self.assertEqual(proposal["params"], PARAMS)
        old = before["lab52"]["run_links"][self.rid]["fits"][self.fid]
        self.assertEqual(proposal["dataset_ids"], old["dataset_ids"])
        observed = []
        entry = s.apply_identity_reanalysis(proposal, on_progress=lambda n, total: observed.append((n,total)))
        self.assertEqual(observed, [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertEqual(s.generation, epoch + 1)
        self.assertEqual(s.project["settings"], before["settings"])
        self.assertEqual(s.project["settings"]["fit"]["fit_id"], other_fit["fit_id"])
        self.assertEqual(s.project["results"][:-4], before["results"])
        self.assertEqual(s.project["history"][:len(before["history"])], before["history"])
        for key in ("datasets", "experiments", "extra53", "extra54", "extra55", "extra56", "extra58"):
            self.assertEqual(s.project[key], before[key], key)
        self.assertEqual(s.project["lab52"]["figures"], before["lab52"]["figures"])
        self.assertEqual({k: v for k, v in s.project["lab52"]["run_links"].items() if k != entry["run_id"]},
                         before["lab52"]["run_links"])
        new_run = s.project["lab52"]["run_links"][entry["run_id"]]
        new = new_run["fits"][entry["fit_id"]]
        self.assertEqual(new["dataset_ids"], old["dataset_ids"])
        self.assertNotEqual(new["run_id"], old["run_id"])
        ident._check_reproduced(old, new)
        current_aid = next(row["acquisition"]["id"] for row in new_run["inputs"] if row["dataset_id"] == self.did)
        self.assertEqual(current_aid, self.b)
        self.assertTrue(identity_review_needed(s.project, self.rid, self.ids))
        self.assertFalse(identity_review_needed(s.project, entry["run_id"], self.ids))
        p = self.root/"SYN frozen reanalysis.ecl59"
        s.save(p)
        s.open(p)
        self.assertEqual(s.identity_reanalysis_history(self.event["id"]), [entry])
        self.assertEqual(s.project["lab52"]["run_links"][entry["run_id"]], new_run)
        self.assertEqual(self.get_preview()["receipt"], entry)
        self.assertFalse(self.get_preview()["can_apply"])

    def test_cancellation_forged_stale_and_other_window_zero_append(self):
        s = self.s
        proposal = self.get_preview()
        self.assertTrue(proposal["can_apply"], proposal["blockers"])
        before = self.snapshot()
        for mutate in ({"window_key": "SYN other window"}, {"dataset_ids": proposal["dataset_ids"][:-1]},
                       {"fit_id": self.rid}, {"params": {**PARAMS, "end": 5}}):
            with self.assertRaises(ValueError):
                s.apply_identity_reanalysis({**proposal, **mutate})
            self.assertEqual(self.snapshot(), before)
        visible = []
        with self.assertRaises(CancelledError):
            s.apply_identity_reanalysis(proposal, on_progress=lambda *p: visible.append(p),
                                       should_cancel=lambda: bool(visible))
        self.assertEqual(visible, [(1, 4)])
        self.assertEqual(self.snapshot(), before)

        def change_after_read(n, total):
            if n == total:
                s.lab.save("record", {"observations":"SYN researcher simultaneous edit"}, self.eid)
        with self.assertRaisesRegex(ValueError, "变化"):
            s.apply_identity_reanalysis(proposal, on_progress=change_after_read)
        self.assertEqual(s.identity_reanalysis_history(), [])
        self.assertEqual(s.project["results"], before[0]["results"])
        self.assertEqual(s.lab.get("record", self.eid)["observations"], "SYN researcher simultaneous edit")

    def test_readback_ignores_later_live_binding_but_replay_cannot_start(self):
        s = self.s
        entry = s.apply_identity_reanalysis(self.get_preview())
        second = self.correct(self.a)
        old_choice, = s.identity_reanalysis_candidates(self.event["id"])
        self.assertFalse(old_choice["can_apply"])
        self.assertTrue(any("更新" in t for t in old_choice["blockers"]))
        later = {p["run_id"]: p for p in s.identity_reanalysis_candidates(second["id"])}
        self.assertFalse(later[self.rid]["can_apply"])
        self.assertTrue(later[entry["run_id"]]["can_apply"], later[entry["run_id"]]["blockers"])
        path = self.root/"SYN history after later correction.ecl59"
        s.save(path)
        s.open(path)
        self.assertEqual(s.identity_reanalysis_history(), [entry])
        self.assertTrue(identity_review_needed(s.project, entry["run_id"], [self.did]))
        self.assertTrue(identity_review_needed(s.project, self.rid, [self.did]))

    def test_rollback_on_final_change_and_corrupt_archive(self):
        s = self.s
        proposal = self.get_preview()
        before = self.snapshot()
        update = s._change

        def fail():
            update()
            raise RuntimeError("SYN failing audit commit")

        with patch.object(s, "_change", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "SYN failing audit"):
                s.apply_identity_reanalysis(proposal)
        self.assertEqual(self.snapshot(), before)
        d = next(d for d in s.project["datasets"] if d["id"] == self.others[-1])
        d["source"]["archive_b64"] = "YQ=="
        damaged = self.snapshot()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            s.apply_identity_reanalysis(proposal)
        self.assertEqual(self.snapshot(), damaged)

    def test_intervening_other_identity_event_even_if_reversed_blocks_old_fit(self):
        s = self.s
        other = self.others[0]
        ald = s.project["lab52"]["dataset_links"][other]["acquisition_id"]
        src = s.lab.get("acquisition", ald)
        target = s.lab.save("acquisition",
                    {k: src[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id",
                                         "method", "status", "repeat_type")}
                    | dict(name="SYN other newer", replicate_id="SYN other newer"))
        self.correct(target, other)
        self.correct(ald, other)
        p = self.get_preview()
        self.assertFalse(p["can_apply"])
        self.assertTrue(any("同行" in t for t in p["blockers"]))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            s.apply_identity_reanalysis(p)
        self.assertEqual(self.snapshot(), before)

    def test_target_in_other_batch_cannot_reuse_same_fit_even_after_verified_correction(self):
        s = self.s
        # Restore and execute an explicit fresh analysis, then correct its input to another batch.
        self.correct(self.a)
        s.analyze(self.ids, PARAMS)
        fresh = s.fit(self.ids)
        diff = self.correct(self.other_batch_target)
        p = s.preview_identity_reanalysis(diff["id"], fresh["run_id"], fresh["fit_id"])
        self.assertFalse(p["can_apply"], p)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            s.apply_identity_reanalysis(p)
        self.assertEqual(self.snapshot(), before)

    def test_receipt_tamper_fails_validation_even_if_resigned(self):
        s = self.s
        entry = s.apply_identity_reanalysis(self.get_preview())
        other = deepcopy(s.project)
        content = {k: v for k, v in entry.items() if k != "digest"}
        content["dataset_ids"] = list(reversed(content["dataset_ids"]))
        other["extra59"]["identity_reanalysis"][0] = ident._seal(content)
        with self.assertRaises(ValueError):
            ident.validate_identity_reanalyses(other)

    def test_legacy_copy_nonmutating_and_keeps_exact_old_event(self):
        legacy = self.store(Workstation58, "old_state")
        # Make a real 5.8 starter artifact as opposed to a file with only a renamed suffix.
        folder = self.root/"legacy files"
        folder.mkdir()
        _, _, _, eid, old, new, did = base58.Rebind58Tests._fixture(legacy, folder)
        pending = legacy.preview_identity_rebind(eid, did, new, actor="SYN", reason="已核对合成采集日志")
        corr = legacy.commit_identity_rebind(pending)
        p = self.root/"SYN legacy source.ecl58"
        legacy.save(p)
        original = p.read_bytes()
        self.s.open_legacy_copy(p)
        self.assertEqual(self.s.identity_rebind_history(eid, did), [corr])
        self.assertEqual(self.s.identity_reanalysis_candidates(corr["id"]), [])
        self.assertFalse(self.s.identity_reanalysis_history())
        self.assertEqual(p.read_bytes(), original)
