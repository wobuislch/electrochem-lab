"""Use real frozen comparison journals to test receipt-impact projection only."""
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from electrochem_lab.desktop import project as core
from electrochem_lab.workstation.compare53 import comparison_status
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_export_impact512 import affected_csv_receipts
from electrochem_lab.workstation.identity_impact58 import identity_binding_impact
import test_compare_revision_policy510 as source_fixture


def registered(project, entry, at):
    """Fixture receipt for a synthetic persisted event; no external file is created."""
    snap=entry["snapshot"]
    digest=sha256(("SYN CSV fixture " + entry["entry_id"]).encode()).hexdigest()
    raw=dict(id=uuid4().hex,project_id=project["id"],entry_id=entry["entry_id"],
             entry_digest=entry["digest"],snapshot_id=snap["id"],snapshot_digest=snap["digest"],
             format="csv",sha256=digest,size_bytes=123,exported_at=at)
    return {**raw,"digest":sha256(core._dump(raw)).hexdigest()}


def resign(record):
    record["digest"]=sha256(core._dump({k:v for k,v in record.items() if k!="digest"})).hexdigest()


class CsvImpact512(TestCase):
    setUp = source_fixture.RevisionScience510.setUp
    make_curve = source_fixture.RevisionScience510.make_curve
    fit = source_fixture.RevisionScience510.fit
    save_old = source_fixture.RevisionScience510.save_old
    rerun = source_fixture.RevisionScience510.rerun

    def test_same_numbers_and_snapshot_not_same_saved_entry_force_exact_pair(self):
        p=self.s.project
        one=self.save_old("DC",target=2)
        self.s.save_comparison(one["snapshot"],one["notes"])
        two=p["extra53"]["comparisons"][-1]
        self.assertEqual(one["snapshot"],two["snapshot"])
        self.assertEqual(one["notes"],two["notes"])
        self.assertNotEqual(one["entry_id"],two["entry_id"])
        a=registered(p,one,"2026-12-18T08:00:00+08:00")
        b=registered(p,two,"2026-12-18T08:00:00+08:00")
        p["extra512"]={"comparison_csv_receipts":[a,b]}
        impact={"comparisons":[{"id":one["entry_id"],"snapshot_id":one["snapshot"]["id"]}]}
        self.assertEqual(affected_csv_receipts(p,impact,{b["id"]}),[])
        self.assertEqual([r["id"] for r in affected_csv_receipts(p,impact,{a["id"],b["id"]})],[a["id"]])
        false=deepcopy(impact)
        false["comparisons"][0]["snapshot_id"]=p["extra53"]["comparisons"][0]["snapshot"]["id"]
        self.assertEqual(affected_csv_receipts(p,false,{a["id"],b["id"]}),[])

    def test_actual_c_correction_only_durable_exact_receipts_and_historical_at_cutoff(self):
        self.save_old("DC",target=2)
        s=self.s
        exact=s.project["extra53"]["comparisons"][-1]
        unrelated=s.project["extra53"]["comparisons"][0]
        change=s.commit_identity_rebind(s.preview_identity_rebind(
            self.c_eid,self.did,self.target,actor="SYN",reason="按原合成台账复核身份"))
        p=s.project
        epoch=s.generation
        date=datetime.fromisoformat(change["confirmed_at"])
        after=(date+timedelta(seconds=1)).isoformat()
        earlier=(date-timedelta(seconds=1)).isoformat()
        receipts=[
            registered(p,exact,after),                  # current durable, after event
            registered(p,unrelated,earlier),             # not used by correction
            registered(p,exact,earlier),                 # durable, at-time eligible for read
            registered(p,exact,earlier),                 # even before cutoff, not saved
            registered(p,exact,change["confirmed_at"]),  # equal timestamp included
        ]
        p["extra512"]={"comparison_csv_receipts":receipts}
        durable={r["id"] for i,r in enumerate(receipts) if i!=3}
        before=deepcopy(p)
        self.assertFalse(comparison_status(CompareSource(s),exact["snapshot"])["publishable"])
        with (patch.object(core,"archived_bytes",side_effect=AssertionError("can't open")),
              patch.object(CompareSource,"comparison_records",side_effect=AssertionError("can't access live fit"))):
            hist=affected_csv_receipts(p,change["impact"],durable,event_at=change["confirmed_at"])
            now=affected_csv_receipts(p,identity_binding_impact(p,self.did),durable)
        self.assertEqual([item["id"] for item in hist],[receipts[j]["id"] for j in (2,4)])
        self.assertEqual([item["id"] for item in now],[receipts[j]["id"] for j in (2,4,0)])
        self.assertTrue(all(set(r)=={"id","entry_id","snapshot_id","sha256","size_bytes","exported_at"} for r in now))
        self.assertEqual(s.generation,epoch)
        self.assertEqual(p,before)
        self.assertFalse(comparison_status(CompareSource(s),exact["snapshot"])["publishable"])

    def test_corrupted_or_wrong_frozen_evidence_cannot_count_as_affected_csv(self):
        p=self.s.project
        exact=self.save_old("DC",target=2)
        at="2026-12-18T08:00:00+08:00"
        row=registered(p,exact,at)
        impacted=identity_binding_impact(p,self.did)
        p["extra512"]={"comparison_csv_receipts":[row]}
        self.assertEqual(affected_csv_receipts(p,impacted,set()),[])
        for edit,clue in ((lambda a:a.update(entry_digest="0"*64),"冻结比较"),
                          (lambda a:a.update(project_id="SYN other project"),"工程身份"),
                          (lambda a:a.update(size_bytes=True),"格式"),
                          (lambda a:a.update(exported_at="2026-12-17T00:00:00"),"时区")):
            with self.subTest(clue=clue):
                broken=deepcopy(p)
                r=broken["extra512"]["comparison_csv_receipts"][0]
                edit(r)
                resign(r)
                with self.assertRaisesRegex(ValueError,clue):
                    affected_csv_receipts(broken,impacted,{row["id"]})
        with self.assertRaisesRegex(ValueError,"时区"):
            affected_csv_receipts(p,impacted,{row["id"]},event_at="2026-12-17T00:00:00")
        p["extra512"]["comparison_csv_receipts"].append(deepcopy(row))
        with self.assertRaisesRegex(ValueError,"重复"):
            affected_csv_receipts(p,impacted,{row["id"]})
