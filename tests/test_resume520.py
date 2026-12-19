"""Public-service tests with distinct synthetic scientific identities (no external project needed)."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import resume520 as m
from electrochem_lab.workstation.service5_20 import Workstation520
import test_identity_rebind58 as base
import test_identity_reanalysis59 as curves


NOTES = dict(observation="synthetic comparison", interpretation="", next_step="")
WHY = "SYN controlled comparison of the recorded different batch conditions"


class Resume520Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        src = TemporaryDirectory()
        cls.addClassCleanup(src.cleanup)
        root = Path(src.name)
        initial = Workstation520(root / "writer")
        cls.addClassCleanup(initial.release_drafts)
        register = initial.lab.save

        def technical(kind, values, *args, **kwargs):
            if kind == "acquisition" and values.get("repeat_type") == "独立采集":
                values = {**values, "repeat_type": "技术重复"}
            return register(kind, values, *args, **kwargs)

        with patch.object(initial.lab, "save", side_effect=technical):
            cls.eids, cls.origin, cls.pid, eid, aid, _, did = base.Rebind58Tests._fixture(initial,root)
        initial.update_experiment(eid, method="i-t", analyte="X", batch_id=initial.lab.get("acquisition",aid)["batch_id"])
        prep = SimpleNamespace(s=initial,a=aid,eid=eid,root=root)
        ds = [did]+[curves.IdentityReanalysis59Tests.other_curve(prep,x) for x in (1,3,4)]
        initial.analyze(ds, curves.PARAMS)
        cls.fit = initial.fit(ds)["fit_id"]
        cls.seed = root / "fixture.ecl5_17"
        initial.save(cls.seed)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = Workstation520(self.root / "prefs")
        self.addCleanup(self.s.release_drafts)
        self.doc = self.root / "正式 合成.ecl5_17"
        copyfile(self.seed, self.doc)
        self.s.open(self.doc)

    def start(self):
        c = m.context(self.s, self.pid)
        self.assertEqual(c["state"], "prepare", c["reason"])
        chosen, = [r for r in c["candidates"] if r["eligible"] and r["fit_id"] == self.fit]
        return c, chosen["id"]

    def propose(self):
        c, selection = self.start()
        return m.preview(self.s,self.pid,c["token"],selection,target_x=2.,confirmation=WHY)

    def test_bookmark_separate_from_document_and_no_form_recovery(self):
        doc = self.doc.read_bytes()
        epoch = self.s.generation
        self.assertEqual(m.resolve(self.s)["state"],"none")
        m.pin(self.s,self.pid)
        self.assertFalse(self.s.dirty)
        self.assertEqual(epoch,self.s.generation)
        self.assertEqual(self.doc.read_bytes(),doc)
        _, index = m._slot(self.s)
        with index.open("r",encoding="ascii") as f:
            bookmark = json.load(f)
        self.assertEqual(set(bookmark),{"schema","path_key","project_id","kind","plan_id","lineage_id",
                                        "lineage_digest","note_id","task_id"})
        self.s.open(self.doc)
        saved=m.resolve(self.s)
        self.assertEqual(saved["plan_id"],self.pid)
        self.assertNotIn("candidate_id",saved["context"])
        m.clear(self.s)
        self.assertEqual(m.resolve(self.s)["state"],"none")
        self.assertEqual(self.doc.read_bytes(),doc)

    def test_moved_copied_replaced_and_unsaved_have_no_authority(self):
        s=self.s
        m.pin(s,self.pid)
        newpath=self.root/"new.ecl5_17"
        s.save(newpath)
        self.assertEqual(m.resolve(s)["state"],"none")
        copy=self.root/"copied.ecl5_17"; copyfile(self.doc,copy); s.open(copy)
        self.assertEqual(m.resolve(s)["state"],"none")
        s.new("unrelated")
        with self.assertRaises(ValueError): m.pin(s,self.pid)
        other=self.root/"other.ecl5_17"; s.save(other); copyfile(other,self.doc); s.open(self.doc)
        self.assertEqual(m.resolve(s)["state"],"stale")
        self.assertIsNone(m.resolve(s)["context"])

    def test_exact_selection_cancel_stale_preview_and_wrong_target(self):
        c, selected=self.start()
        before = self.s.generation,len(self.s.project["history"])
        for bad in (None, "", c["reference"]["id"]):
            with self.assertRaises(ValueError):
                m.preview(self.s,self.pid,c["token"],bad,target_x=2.,confirmation=WHY)
        for x in (None, float("nan"), 0.75):
            with self.assertRaises(ValueError):
                m.preview(self.s,self.pid,c["token"],selected,target_x=x,confirmation=WHY)
        p=self.propose()
        self.assertEqual(before,(self.s.generation,len(self.s.project["history"])))
        self.s.open(self.doc)
        with self.assertRaises(ValueError): m.commit(self.s,p,NOTES)

    def test_pending_failed_save_then_reopen_formal_without_research_inference(self):
        s=self.s; p=self.propose()
        old=sha256(self.doc.read_bytes()).hexdigest()
        rid=m.commit(s,p,NOTES)
        pending=m.context(s,self.pid)
        self.assertEqual(pending["state"],"pending")
        self.assertEqual([r["entry_id"] for r in pending["pending_entries"]],[rid])
        with self.assertRaises(ValueError): m.commit(s,p,NOTES)
        with patch.object(s,"_prepare_file",side_effect=OSError("synthetic save failure")),self.assertRaises(OSError):
            s.save()
        self.assertEqual(m.context(s,self.pid)["state"],"pending")
        self.assertEqual(sha256(self.doc.read_bytes()).hexdigest(),old)
        s.save(); s.open(self.doc)
        now=m.context(s,self.pid)
        self.assertEqual(now["state"],"formal")
        self.assertEqual([r["entry_id"] for r in now["formal_entries"]],[rid])
        self.assertEqual(now["reviews"],[])

    def test_only_old_b_corrected_still_allows_original_a_and_exact_c(self):
        s=self.s
        a0=m.context(s,self.pid)["reference"]["fit_id"]
        form=s.preview_condition_correction(self.eids[1],mode="actual",
                values={"conditions":"SYN old B changed","protocol":"i-t"},actor="SYN",
                reason="SYN correction to old B only; no substitution for A")
        s.commit_condition_correction(form)
        p=self.propose()
        self.assertEqual(p["snapshot"]["series"][0]["fit_id"],a0)

    def test_journal_failure_after_append_rolls_back_exact_new_entry(self):
        s=self.s; p=self.propose(); old_log=list(s.project["history"])
        count=len(s.project["extra53"]["comparisons"]); epoch=s.generation
        change=s._change
        def fail(*args, **kwargs):
            change(*args, **kwargs)
            raise OSError("synthetic interrupted registration")
        with patch.object(s, "_change", side_effect=fail), self.assertRaises(OSError):
            m.commit(s,p,NOTES)
        self.assertEqual(s.project["history"],old_log)
        self.assertEqual(len(s.project["extra53"]["comparisons"]),count)
        self.assertEqual(s.generation,epoch)
        self.assertEqual(m.context(s,self.pid)["state"],"prepare")

    def test_wrong_reference_orientation_and_forged_stale_preview_rejected(self):
        s=self.s; p=self.propose(); snap=p["snapshot"]
        rev=m.comp.build_comparison(m.CompareSource(s),[r["id"] for r in reversed(snap["series"])],
                                     target_x=2.,confirmation=WHY,title=snap["title"])
        p["snapshot"]=rev
        p["token"]=m.comp._digest({k:v for k,v in p.items() if k!="token"})
        with self.assertRaises(ValueError): m.commit(s,p,NOTES)
        self.assertEqual(m.context(s,self.pid)["state"],"prepare")

