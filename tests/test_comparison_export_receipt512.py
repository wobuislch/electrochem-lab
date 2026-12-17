"""5.12 saved comparison CSV receipt tests. No historical projects or real data."""
from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import comparison_export_receipt512 as reg
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates, require_publishable
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import _csv, report_tables
from electrochem_lab.workstation.service5_12 import Workstation512
from test_compare_adapter53 import PARAMS, register_synthetic
from test_compare_policy531 import NOTES


class ComparisonExportReceipt512Tests(TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.s=self._store("prefs")
        self.s.new("SYN compare CSV receipts")
        self.eids=[]
        fit_ids=[]
        for group, offset in (("A",1),("B",1.75)):
            eid,ids=register_synthetic(self.s,self.root,group,offset)
            self.eids.append(eid)
            batch=next(b["id"] for b in self.s.lab.list("batch") if b["code"]=="B-"+group)
            self.s.lab.save("batch",{"status":"已完成"},batch)
            self.s.confirm_conditions(eid,mode="actual",
                     values=dict(conditions="合成 26 °C",protocol="i-t"),actor="SYN reviewer",
                     reason="明确记录只用于合成验收")
            self.s.analyze(ids,PARAMS)
            fit_ids.append(self.s.fit(ids)["fit_id"])
        source=CompareSource(self.s)
        keys={r["fit_id"]:r["id"] for r in list_candidates(source)}
        self.snap=build_comparison(source,[keys[f] for f in fit_ids],target_x=2.0)
        # Byte-identical snapshot and notes; a title/hash/time match cannot pick one saved entry.
        self.entry=[self.s.save_comparison(self.snap,NOTES),self.s.save_comparison(self.snap,NOTES)]

    def _store(self, name):
        s=Workstation512(self.root/name)
        self.addCleanup(s.release_drafts)
        return s

    def _state(self):
        return deepcopy(self.s.project),self.s.generation,self.s.dirty

    def _prepare(self, index=0):
        return reg.prepare_csv_receipt(self.s,self.entry[index],self.snap["digest"])

    @staticmethod
    def _rows(path):
        return list(csv.DictReader(StringIO(path.read_text(encoding="utf-8-sig"))))

    def test_same_snapshot_select_exact_entry_and_normal_csv_rows_unchanged(self):
        s=self.s
        before=self._state()
        proposal=self._prepare()
        self.assertEqual(self._state(),before)
        out=self.root/"SYN private output basename.csv"
        got=reg.write_csv_receipt(s,proposal,out)
        self.assertEqual(got["status"],"registered")
        self.assertFalse(got["project_saved"])
        receipt=got["receipt"]
        self.assertEqual(set(receipt),reg._FIELDS)
        self.assertEqual(sha256(out.read_bytes()).hexdigest(),receipt["sha256"])
        self.assertEqual(out.stat().st_size,receipt["size_bytes"])
        self.assertEqual(receipt["entry_id"],self.entry[0])
        self.assertNotEqual(receipt["entry_id"],self.entry[1])
        self.assertEqual(reg.receipts_for(s.project,self.entry[0]),[receipt])
        self.assertEqual(reg.receipts_for(s.project,self.entry[1]),[])
        self.assertEqual(s.project["extra53"],before[0]["extra53"])
        self.assertEqual(s.project["lab52"]["figures"],before[0]["lab52"]["figures"])
        binding=self._rows(out)[-1]
        self.assertEqual((binding["区段"],binding["字段"]),("比较导出回执","export_receipt_v1"))
        self.assertEqual(json.loads(binding["内容"]),{k:receipt[k] for k in reg._BINDING})
        identical_first_rows=self._rows(out)[:-1]
        unchanged_status=require_publishable(CompareSource(s),self.snap)
        baseline=_csv(report_tables(self.snap,NOTES,unchanged_status,receipt["exported_at"]))
        self.assertEqual(identical_first_rows,
                         list(csv.DictReader(StringIO(baseline.decode("utf-8-sig")))))
        data=str(s.project["extra512"])+str(s.project["history"][-1])
        self.assertNotIn(out.name,data)
        self.assertNotIn(str(out.parent),data)
        self.assertEqual(s.generation,before[1]+1)

    def test_durable_reopen_and_external_missing_do_not_erase_receipt(self):
        s=self.s
        target=self.root/"SYN moved away.csv"
        receipt=reg.write_csv_receipt(s,self._prepare(1),target)["receipt"]
        file=self.root/"SYN ordinary save then reopen.ecl5_12"
        s.save(file)
        s.open(file)
        target.unlink()
        self.assertEqual(reg.receipts_for(s.project,self.entry[1]),[receipt])
        s.update_experiment(self.eids[0],analyte="Different analyte eligible neither now nor later")
        with self.assertRaises(ValueError):
            self._prepare(1)
        self.assertEqual(reg.receipts_for(s.project,self.entry[1]),[receipt])
        self.assertFalse(target.exists())

    def test_normal_export_unchanged_no_receipt(self):
        from electrochem_lab.workstation.compare_output53 import export_comparison
        p=self.root/"SYN old output.csv"
        old=self._state()
        export_comparison(p,self.snap,service=CompareSource(self.s),notes=NOTES)
        self.assertEqual(self._state(),old)
        self.assertFalse(any(r["区段"]=="比较导出回执" for r in self._rows(p)))
        self.assertEqual(reg.receipts_for(self.s.project,self.entry[0]),[])

    def test_wrong_entry_window_target_old_archive_and_stale_fail_without_file(self):
        s=self.s
        t=self._prepare()
        path=self.root/"SYN must not appear.csv"
        for p in ({**t,"entry_id":self.entry[1]}, {**t,"snapshot_digest":"a"*64},
                  {**t,"window":"SYN different window"}):
            with self.assertRaises(ValueError):
                reg.write_csv_receipt(s,p,path)
            self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            reg.write_csv_receipt(s,t,self.root/"not a CSV.txt")
        d=s.project["datasets"][0]
        backup=d["source"]["archive_b64"]
        d["source"]["archive_b64"]="YQ=="
        bad=self._state()
        with self.assertRaises(ValueError):
            reg.write_csv_receipt(s,t,path)
        self.assertEqual(self._state(),bad)
        d["source"]["archive_b64"]=backup
        with patch.object(reg.os,"fsync",side_effect=lambda _:s.update_project(name="Changed now")):
            with self.assertRaisesRegex(ValueError,"过期"):
                reg.write_csv_receipt(s,t,path)
        self.assertFalse(path.exists())
        self.assertFalse(list(self.root.glob(".ecl-compare-receipt-*.part")))
        self.assertFalse(s.project["extra512"]["comparison_csv_receipts"])

    def test_file_publish_error_and_last_second_collision_no_overwrite(self):
        p=self.root/"SYN no overwrite.csv"
        s=self.s
        before=self._state()
        with patch.object(reg,"_publish_new",side_effect=OSError("SYN simulated disk failure")):
            with self.assertRaisesRegex(OSError,"SYN simulated"):
                reg.write_csv_receipt(s,self._prepare(),p)
        self.assertFalse(p.exists())
        actual=reg._publish_new

        def competitor(tmp,dest):
            dest.write_bytes(b"foreign")
            actual(tmp,dest)

        with patch.object(reg,"_publish_new",side_effect=competitor):
            with self.assertRaises(FileExistsError):
                reg.write_csv_receipt(s,self._prepare(),p)
        self.assertEqual(p.read_bytes(),b"foreign")
        self.assertEqual(self._state(),before)
        self.assertFalse(list(self.root.glob(".ecl-compare-receipt-*.part")))

    def test_post_publish_transaction_failure_is_explained_and_never_deletes_file(self):
        p=self.root/"SYN orphan exists.csv"
        before=self._state()
        previous=self.s._change
        intent=self._prepare()

        def fail(*args,**kwargs):
            previous(*args,**kwargs)
            raise OSError("SYN failed receipt commit")

        with patch.object(self.s,"_change",side_effect=fail):
            out=reg.write_csv_receipt(self.s,intent,p)
        self.assertEqual(out["status"],"exported_unregistered")
        self.assertFalse(out["project_saved"])
        self.assertIsNone(out["receipt"])
        self.assertIn("未登记",out["error"])
        self.assertEqual(out["sha256"],sha256(p.read_bytes()).hexdigest())
        self.assertEqual(self._state(),before)
        second=self.root/"SYN new intent only.csv"
        with self.assertRaisesRegex(ValueError,"已用过"):
            reg.write_csv_receipt(self.s,intent,second)
        self.assertFalse(second.exists())
        new_intent=self._prepare()
        self.assertNotEqual(intent["id"],new_intent["id"])
        registered=reg.write_csv_receipt(self.s,new_intent,second)
        self.assertEqual(registered["receipt"]["id"],new_intent["id"])

    def test_resealed_receipt_to_equivalent_but_wrong_entry_and_orphan_markers_rejected(self):
        p=self.root/"SYN relevant receipt.csv"
        rec=reg.write_csv_receipt(self.s,self._prepare(),p)["receipt"]
        data=deepcopy(self.s.project)
        valid_alt=next(r for r in data["extra53"]["comparisons"] if r["entry_id"]==self.entry[1])
        rewrite={**rec,"entry_id":valid_alt["entry_id"],"entry_digest":valid_alt["digest"]}
        rewrite["digest"]=reg._digest({k:v for k,v in rewrite.items() if k!="digest"})
        data["extra512"]["comparison_csv_receipts"]=[rewrite]
        with self.assertRaises(ValueError):
            reg.validate_receipts(data)
        data["extra512"]["comparison_csv_receipts"]=[]
        with self.assertRaises(ValueError):
            reg.validate_receipts(data)
