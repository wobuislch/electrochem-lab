"""5.8 same-execution linked-curve correction; synthetic only."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import identity_rebind58 as identity
from electrochem_lab.workstation.service57 import Workstation57
from electrochem_lab.workstation.service58 import Workstation58
import test_continuation56 as fixture56


class Rebind58Tests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = Workstation58(self.root/"state")
        self.addCleanup(self.s.release_drafts)
        self.eids, self.entry, self.plan, self.eid, self.a, self.b, self.did = self._fixture(
            self.s,self.root)

    @staticmethod
    def _fixture(s, root, independent=False):
        eids, entry, pid = fixture56.Continuation56Tests._preconditions(s,root)
        eid = s.start_continuation(s.preview_continuation(pid))["experiment_id"]
        s.confirm_conditions(eid,mode="actual",values=dict(
              parameters=[dict(name="温度",value=24,unit="°C")],conditions="合成实际温度 24 °C",protocol="i-t"),
            actor="SYN",reason="合成条件日志")
        lab=s.lab
        objects=[]
        for label in ("wrong","correct"):
            batch=lab.save("batch",dict(name="SYN batch "+label,status="已完成"))
            sample=lab.save("sample",dict(name="SYN "+label,batch_id=batch))
            probe=lab.save("electrode",dict(name="SYN probe "+label,sample_id=sample,batch_id=batch))
            objects.append((batch,sample,probe))
        lab.save("record",{"sample_ids":[t[1] for t in objects]},eid)
        ids=[]
        for i,(batch,sample,probe) in enumerate(objects,1):
            aid=lab.save("acquisition",dict(name="SYN 同名",experiment_id=eid,batch_id=batch,
                    sample_id=sample,electrode_id=probe,method="i-t",status="已确认",
                    repeat_type="独立采集",replicate_id=f"SYN-REP-{i}"))
            ids.append(aid)
        synthetic=root/"C-synth.csv"
        synthetic.write_text("Time (s),Current (uA)\n"+"".join(f"{i},{i*i/8.0}\n" for i in range(9)),
                             encoding="utf-8")
        fields={"concentration":2,"concentration_unit":"uM"}
        if independent:
            fields["acquisition_id"]=ids[0]
        did,=s.import_many([synthetic],eid,{"method":"i-t"},per_file=[fields],acquisition_refs=[ids[0]])
        return eids,entry,pid,eid,*ids,did

    def _preview(self, aid=None):
        return self.s.preview_identity_rebind(self.eid,self.did,aid or self.b,
              actor="SYN 复核者",reason="对照独立合成执行登记，原绑定对象录反")

    def _state(self):
        return deepcopy(self.s.project),self.s.generation,self.s.dirty

    def test_preview_no_confirmation_ct_and_commit_keeps_physical_rows_source_and_numbers(self):
        s=self.s
        for aid in (self.a,self.b):
            self.assertEqual(s.lab.get("acquisition",aid)["experiment_id"],self.eid)
        s.analyze([self.did],dict(start=2,end=6,closed="both",smooth="none"))
        old=self._state()
        p=self._preview()
        self.assertEqual(self._state(),old)
        self.assertNotIn("confirmed_at",p)
        self.assertEqual(p["before"]["acquisition_id"],self.a)
        self.assertEqual(p["after"]["acquisition_id"],self.b)
        self.assertEqual(p["identity_labels_before"]["replicate_id"],"SYN-REP-1")
        self.assertEqual(p["identity_labels_after"]["replicate_id"],"SYN-REP-2")
        self.assertNotEqual(p["before"]["sample_id"],p["after"]["sample_id"])
        self.assertEqual(p["impact"]["retired_active_run"],s.project["settings"]["active_run"])
        r=s.commit_identity_rebind(p)
        self.assertIn("confirmed_at",r)
        self.assertEqual(r["previous_id"],"")
        self.assertEqual(r["before"],p["before"])
        self.assertEqual(r["after"],p["after"])
        now=s.project
        before=old[0]
        self.assertEqual(now["results"],before["results"])
        self.assertEqual(now["extra53"],before["extra53"])
        self.assertEqual(now["extra531"],before["extra531"])
        self.assertEqual(now["extra55"],before["extra55"])
        self.assertEqual({k:v for k,v in now["lab52"].items() if k!="dataset_links"},
                         {k:v for k,v in before["lab52"].items() if k!="dataset_links"})
        new_curve=next(d for d in now["datasets"] if d["id"]==self.did)
        old_curve=next(d for d in before["datasets"] if d["id"]==self.did)
        self.assertEqual({k:v for k,v in new_curve.items() if k!="metadata"},
                         {k:v for k,v in old_curve.items() if k!="metadata"})
        self.assertEqual({k:v for k,v in new_curve["metadata"].items() if k not in identity.LABEL_FIELDS},
                         {k:v for k,v in old_curve["metadata"].items() if k not in identity.LABEL_FIELDS})
        self.assertEqual(new_curve["metadata"]["acquisition_id"],self.b)
        self.assertEqual(s.generation,old[1]+1)
        file=self.root/"合成更正.ecl58"
        s.save(file)
        s.open(file)
        self.assertEqual(s.identity_rebind_history(self.eid,self.did),[r])
        self.assertEqual(s.project["lab52"]["dataset_links"][self.did]["acquisition_id"],self.b)
        self.assertEqual(s.project["results"],before["results"])

    def test_repeat_correction_appends_a_chain_not_overwriting_history(self):
        a=self.s.commit_identity_rebind(self._preview())
        p=self._preview(self.a)
        self.assertEqual(p["previous_id"],a["id"])
        b=self.s.commit_identity_rebind(p)
        rows=self.s.identity_rebind_history(self.eid,self.did)
        self.assertEqual(rows,[a,b])
        self.assertEqual(b["before"],a["after"])
        self.assertNotEqual(a["id"],b["id"])
        self.assertEqual(b["after"]["acquisition_id"],self.a)
        identity.validate_identity_rebinds(self.s.project)

    def test_cross_eln_stale_preview_duplicate_and_unaudited_path_blocked(self):
        s=self.s
        foreign=next(a["id"] for a in s.lab.list("acquisition") if a["experiment_id"] in self.eids)
        options=s.identity_rebind_candidates(self.eid,self.did)
        self.assertEqual({x["acquisition_id"] for x in options["items"]},{self.a,self.b})
        self.assertNotIn(foreign,{x["acquisition_id"] for x in options["items"]})
        self.assertFalse(next(r for r in options["items"] if r["acquisition_id"]==self.a)["eligible"])
        old=self._state()
        for reason in ("猜测。","待核。",r"来源 D:\synthetic\unknown.csv"):
            with self.assertRaises(ValueError):
                s.preview_identity_rebind(self.eid,self.did,self.b,actor="SYN",reason=reason)
            self.assertEqual(self._state(),old)
        for task in (lambda:self._preview(foreign),lambda:self._preview(self.a),
                     lambda:s.lab.link_dataset(self.did,self.b),
                     lambda:s.lab.link_dataset(self.did,"")):
            with self.assertRaises(ValueError):
                task()
            self.assertEqual(self._state(),old)
        preliminary=self._preview()
        s.lab.save("record",{"observations":"SYN metadata changes after preview"},self.eid)
        latest=self._state()
        with self.assertRaises(ValueError):
            s.commit_identity_rebind(preliminary)
        self.assertEqual(self._state(),latest)
        ready=self._preview()
        s.commit_identity_rebind(ready)
        committed=self._state()
        with self.assertRaises(ValueError):
            s.commit_identity_rebind(ready)
        self.assertEqual(self._state(),committed)

    def test_target_with_an_existing_other_curve_cannot_be_merged(self):
        target=self.root/"target-native.csv"
        target.write_text("Time (s),Current (uA)\n0,20\n1,21\n2,22\n",encoding="utf-8")
        second,=self.s.import_many([target],self.eid,{"method":"i-t"},
                 per_file=[{"concentration":4,"concentration_unit":"uM"}],acquisition_refs=[self.b])
        self.assertNotEqual(second,self.did)
        before=self._state()
        row=next(x for x in self.s.identity_rebind_candidates(self.eid,self.did)["items"]
                 if x["acquisition_id"]==self.b)
        self.assertFalse(row["eligible"])
        self.assertIn("已关联其他曲线",row["blockers"][0])
        with self.assertRaisesRegex(ValueError,"已关联其他曲线"):
            self._preview()
        self.assertEqual(self._state(),before)

    def test_transaction_rolls_back_final_write_failure_and_archive_mismatch(self):
        q=self._preview()
        first=self._state()
        fn=self.s._change
        def fail(*a,**kw):
            fn(*a,**kw)
            raise ValueError("SYN final audit failure")
        with patch.object(self.s,"_change",side_effect=fail):
            with self.assertRaisesRegex(ValueError,"SYN final audit"):
                self.s.commit_identity_rebind(q)
        self.assertEqual(self._state(),first)
        ds=next(x for x in self.s.project["datasets"] if x["id"]==self.did)
        ds["source"]["archive_b64"]="YQ=="
        invalid=self._state()
        with self.assertRaisesRegex(ValueError,"内归档或映射摘要"):
            self.s.commit_identity_rebind(q)
        self.assertEqual(self._state(),invalid)

    def test_legacy_matching_labels_are_not_proven_and_cannot_be_replaced(self):
        folder=self.root/"legacy"
        folder.mkdir()
        old=Workstation57(folder/"state")
        self.addCleanup(old.release_drafts)
        _,_,_,eid,aid,new,did=self._fixture(old,folder)
        original=folder/"SYN old ambiguous.ecl57"
        old.save(original)
        byte_proof=original.read_bytes()
        self.s.open_legacy_copy(original)
        before=self._state()
        result=self.s.identity_rebind_candidates(eid,did)
        row=next(x for x in result["items"] if x["acquisition_id"]==new)
        self.assertFalse(row["eligible"])
        self.assertIn("无法区分来源",row["blockers"][0])
        with self.assertRaisesRegex(ValueError,"无法区分来源"):
            self.s.preview_identity_rebind(eid,did,new,actor="SYN",reason="明确核对")
        self.assertEqual(self._state(),before)
        self.assertEqual(original.read_bytes(),byte_proof)

    def test_manual_old_label_not_context_even_if_matches_current_bound_acquisition(self):
        folder=self.root/"manually supplied"
        folder.mkdir()
        manual=Workstation58(folder/"state")
        self.addCleanup(manual.release_drafts)
        _,_,_,eid,aid,new,did=self._fixture(manual,folder,independent=True)
        prov=manual.project["extra58"]["label_origins"][did]
        self.assertNotIn("acquisition_id",prov)
        old=deepcopy(manual.project)
        with self.assertRaisesRegex(ValueError,"acquisition_id.*独立填写"):
            manual.preview_identity_rebind(eid,did,new,actor="SYN",reason="核对准确来路")
        self.assertEqual(manual.project,old)

    def test_validator_rejects_resigned_history_terminal_edge_tampering(self):
        result=self.s.commit_identity_rebind(self._preview())
        old=deepcopy(self.s.project)
        old["lab52"]["dataset_links"][self.did]=result["before"]
        with self.assertRaisesRegex(ValueError,"最后一条"):
            identity.validate_identity_rebinds(old)
        old=deepcopy(self.s.project)
        row=old["extra58"]["identity_rebinds"][0]
        row["source_sha256"]="c"*64
        row["digest"]=identity._sha({k:v for k,v in row.items() if k!="digest"})
        with self.assertRaisesRegex(ValueError,"原曲线"):
            identity.validate_identity_rebinds(old)
