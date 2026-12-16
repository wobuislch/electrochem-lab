"""5.10 read-only exact old→new dialogue seed; all data made in the test."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project
from electrochem_lab.workstation import compare_revision510 as revision
from electrochem_lab.workstation.compare53 import (
    build_comparison, comparison_status, list_candidates, require_publishable)
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service510 import Workstation510
from test_compare_adapter53 import PARAMS
from test_compare_policy531 import NOTES
import test_continuation56 as prior56


class CompareRevision510Tests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = self.store("prefs")
        self.eids, self.unrelated, plan = prior56.Continuation56Tests._preconditions(self.s,self.root)
        self.c = self.s.start_continuation(self.s.preview_continuation(plan))["experiment_id"]
        self.s.update_experiment(self.c, method="i-t", analyte="X", concentration_unit="uM")
        self.s.confirm_conditions(self.c,mode="actual",values=dict(
             conditions="合成 24 °C",protocol="i-t", parameters=[dict(name="温度",value=24,unit="°C")]),
             actor="SYN",reason="依据合成台账核实实际温度与方法")
        prep=self.s.lab.save("batch",dict(name="SYN pooled C prep",status="已完成"))
        sample=self.s.lab.save("sample",dict(name="SYN one sample",batch_id=prep))
        electrode=self.s.lab.save("electrode",dict(name="SYN one electrode",sample_id=sample,batch_id=prep))
        self.s.lab.save("record",dict(sample_ids=[sample]),self.c)
        self.acq=dict(experiment_id=self.c,batch_id=prep,sample_id=sample,electrode_id=electrode,
                      repeat_type="技术重复",status="已确认",method="i-t")
        self.bad=self.acquire("SYN-C-wrong")
        self.did=self.extra_row(2,self.bad)
        self.new = self.acquire("SYN-C-new")
        blob = [self.did, *(self.extra_row(n) for n in (1,3,4))]
        self.s.analyze(blob, PARAMS)
        self.cf = self.s.fit(blob)
        source = CompareSource(self.s)
        cands = list_candidates(source)
        a = next(row for row in cands if row["experiment_id"]==self.eids[0])
        c = next(row for row in cands if row["fit_id"]==self.cf["fit_id"])
        self.a = a
        self.old = {}
        for i, (x,y) in enumerate(((a,c),(c,a))):
            snap = build_comparison(source,[x["id"],y["id"]],target_x=2,title=f"SYN private old title {i}",
                        confirmation=f"SYN historical conditions rationale {i}")
            eid = self.s.save_comparison(snap,{**NOTES, "interpretation": f"SYN old note {i}"})
            self.old[eid] = snap
        p = self.s.preview_identity_rebind(self.c,self.did,self.new,actor="SYN",reason="已核对采集日志和合成记录")
        self.event=self.s.commit_identity_rebind(p)
        draft=self.s.preview_identity_reanalysis(self.event["id"],self.cf["run_id"],self.cf["fit_id"])
        self.receipt=self.s.apply_identity_reanalysis(draft)
        self.key=self.receipt["id"]
        self.first=list(self.old)[0]

    def store(self, sub):
        svc=Workstation510(self.root/sub)
        self.addCleanup(svc.release_drafts)
        return svc

    def acquire(self,name):
        return self.s.lab.save("acquisition",{**self.acq,"name":name,"replicate_id":name})

    def extra_row(self,n,aid=None):
        f=self.root/f"SYN-C-{n}.csv"
        f.write_text("Time (s),Current (uA)\n"+"".join(f"{t},{-2*n+2+(t-4)/8}\n" for t in range(9)),
                     encoding="utf8")
        a=aid or self.acquire(f"SYN-C-extra-{n}")
        did,=self.s.import_many([f],self.c,{"method":"i-t"},
                          per_file=[{"concentration":n,"concentration_unit":"uM"}],acquisition_refs=[a])
        return did

    def preview(self, old_id=None):
        return self.s.preview_comparison_revision(self.key,old_id or self.first)

    def state(self):
        return deepcopy(self.s.project),self.s.generation,self.s.dirty

    def test_both_reference_orders_read_only_keeps_target_and_ab_without_notes(self):
        s=self.s
        before=self.state()
        collection=s.comparison_revision_candidates(self.key)
        self.assertEqual({r["old_entry_id"] for r in collection}, set(self.old))
        self.assertEqual({r["replaced_role"] for r in collection},{"A","B"})
        for p in collection:
            old=self.old[p["old_entry_id"]]
            self.assertTrue(p["can_open"], p["blockers"])
            self.assertEqual(p["target_x"],old["target_x"])
            self.assertEqual(p["x_unit"],old["x_unit"])
            self.assertNotIn("confirmation",p)
            self.assertNotIn("notes",p)
            seed=s.resolve_comparison_revision(p)
            self.assertTrue(seed["verified"])
            self.assertEqual(seed["reference_id"],seed["ids"][0])
            self.assertEqual(seed["target_x"],p["target_x"])
            hold=1 if p["replaced_role"]=="A" else 0
            self.assertEqual(seed["fit_ids"][hold],old["series"][hold]["fit_id"])
            self.assertEqual(seed["fit_ids"][1-hold],self.receipt["fit_id"])
            self.assertEqual(seed["ids"][hold],old["series"][hold]["id"])
            self.assertEqual(seed["old_entry_id"],seed["source_entry_id"])
            self.assertFalse({"title","notes","confirmation","interpretation"} & seed.keys())
            self.assertEqual(revision.recheck_comparison_revision_seed(s,seed),seed)
        self.assertEqual(self.state(),before)

    def test_sealed_proposal_cross_window_stale_and_unrelated_parent_rejected(self):
        s=self.s
        p=self.preview()
        self.assertTrue(p["can_open"],p["blockers"])
        seed=s.resolve_comparison_revision(p)
        before=self.state()
        for bogus in (None,{**p,"target_x":4},
                      revision._seal({**{k:v for k,v in p.items() if k!="digest"}, "replaced_role":"A"})):
            with self.assertRaises(ValueError):
                s.resolve_comparison_revision(bogus)
        with self.assertRaises(ValueError):
            s.preview_comparison_revision(self.key,self.unrelated)
        self.assertEqual(self.state(),before)
        f=self.root/"SYN cross-window.ecl510"
        s.save(f)
        two=self.store("other-prefs")
        two.open(f)
        with self.assertRaises(ValueError):
            two.resolve_comparison_revision(p)
        with self.assertRaises(ValueError):
            revision.recheck_comparison_revision_seed(two,seed)
        s.lab.save("record",dict(observations="SYN intervening normal edit"),self.c)
        with self.assertRaises(ValueError):
            s.resolve_comparison_revision(p)
        with self.assertRaises(ValueError):
            revision.recheck_comparison_revision_seed(s,seed)
        self.assertEqual(s.resolve_comparison_revision(self.preview())["ids"],seed["ids"])

    def test_archive_read_only_on_handoff_and_six_byte_tamper_blocks(self):
        s=self.s
        p=self.preview()
        candidate=next(x for x in s.project["datasets"] if x["experiment_id"]==self.eids[0])
        candidate["source"]["archive_b64"]="U1lOIQ=="
        before=self.state()
        with patch.object(project,"archived_bytes",wraps=project.archived_bytes) as read:
            self.assertEqual(p,self.preview())
            read.assert_not_called()
            with self.assertRaises(ValueError):
                s.resolve_comparison_revision(p)
            self.assertGreater(read.call_count,0)
        self.assertEqual(self.state(),before)

    def test_fresh_ordinary_compare_requires_new_confirmation_and_keeps_old_history(self):
        s=self.s
        p=self.preview()
        seed=s.resolve_comparison_revision(p)
        old=self.old[self.first]
        source=CompareSource(s)
        self.assertFalse(comparison_status(source,old)["publishable"])
        fresh=build_comparison(source,seed["ids"],reference_id=seed["reference_id"],target_x=seed["target_x"])
        self.assertNotEqual(fresh["id"],old["id"])
        self.assertNotEqual(fresh["title"],old["title"])
        self.assertEqual(fresh["confirmation"],"")
        self.assertTrue(seed["requires_confirmation"])
        with self.assertRaises(ValueError):
            require_publishable(source,fresh)
        ready=build_comparison(source,seed["ids"],reference_id=seed["reference_id"],
                               target_x=seed["target_x"],confirmation="SYN current protocol interpretation")
        self.assertTrue(require_publishable(source,ready)["publishable"])
        self.assertEqual(len(s.project["extra53"]["comparisons"]),3)
        file=self.root/"SYN still no new compare.ecl510"
        s.save(file)
        s.open(file)
        self.assertEqual({x["entry_id"] for x in s.project["extra53"]["comparisons"]},
                         {self.unrelated,*self.old})
        on_reopen=s.resolve_comparison_revision(self.preview())
        self.assertEqual(on_reopen["fit_ids"],seed["fit_ids"])
        self.assertEqual(on_reopen["reference_id"],seed["reference_id"])

    def test_opposite_side_change_blocks_old_and_fresh_attempts(self):
        s=self.s
        p=self.preview()
        s.update_experiment(self.eids[0],analyte="SYN other analyte")
        with self.assertRaises(ValueError):
            s.resolve_comparison_revision(p)
        cand=self.preview()
        self.assertFalse(cand["can_open"])
        self.assertTrue(cand["blockers"])
        before=self.state()
        with self.assertRaises(ValueError):
            s.resolve_comparison_revision(cand)
        self.assertEqual(self.state(),before)
