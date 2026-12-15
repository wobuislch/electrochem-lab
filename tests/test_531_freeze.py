"""0.5.3.1 independent persistence and as-of transaction boundaries."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.workstation.matrix_adapter53 import commit_samples, prepare_context
from electrochem_lab.workstation.service53 import Workstation53
from electrochem_lab.workstation.service531 import Workstation531
from electrochem_lab.workstation.workflow521 import preview

try:
    from test_compare_adapter53 import make_pair, register_synthetic
except ImportError:
    from tests.test_compare_adapter53 import make_pair, register_synthetic

P=dict(start=2,end=6,closed="both",smooth="none")

class CandidatePersistence(unittest.TestCase):
    def setUp(self):
        f=TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.base=Path(f.name)
        self.s=self.make(Workstation531,"candidate")
    def make(self,cls,where):
        s=cls(self.base/where)
        self.addCleanup(s.release_drafts)
        return s
    def confirm(self,e, text="合成 25 °C"):
        return self.s.confirm_conditions(e, mode="actual", values=dict(conditions=text,protocol="SYN i-t"),
                                         actor="SYN",reason="受控输入核对")
    def setup_group(self):
        e, ids=register_synthetic(self.s,self.base,"A",1)
        return e, ids
    def test_legacy_copy_facts_are_not_recreated(self):
        original=self.make(Workstation53,"origin")
        original.new("SYN legacy")
        make_pair(original,self.base)
        source=original.save(self.base/"SYN 原件.ecl53")
        expect=sha256(source.read_bytes()).digest()
        with self.assertRaises(ValueError): self.s.open(source)
        self.s.open_legacy_copy(source)
        self.assertIsNone(self.s.path)
        self.assertEqual(self.s.project["extra531"], {"facts":{},"run":{}})
        dest=self.base/"SYN 副本.ecl531"
        self.s.save(dest)
        self.s.open(dest)
        self.assertEqual(self.s.project["extra531"], {"facts":{},"run":{}})
        self.assertEqual(sha256(source.read_bytes()).digest(),expect)

    def test_post_analysis_confirmation_not_backfilled(self):
        e,ids=self.setup_group()
        self.s.analyze(ids,P)
        rid=self.s.project["settings"]["active_run"]
        before=deepcopy(self.s.project["extra531"]["run"][rid])
        fact=self.confirm(e)
        self.assertEqual(self.s.project["extra531"]["run"][rid],before)
        self.assertTrue(all(v["facts"] is None for v in before.values()))
        self.s.analyze(ids,P)
        fresh=self.s.project["settings"]["active_run"]
        already=deepcopy(self.s.project["extra531"]["run"][fresh])
        for value in already.values(): self.assertEqual(value["facts"],fact)
        updated=self.confirm(e,"合成 26 °C")
        self.assertNotEqual(fact["evidence_id"],updated["evidence_id"])
        self.assertEqual(already,self.s.project["extra531"]["run"][fresh])
        path=self.s.save(self.base/"SYN 二次确认.ecl531")
        self.s.open(path)
        self.assertEqual(self.s.condition_evidence(e),updated)
        self.assertEqual(self.s.project["extra531"]["run"][fresh],already)

    def test_conditions_edit_during_computation_disallows_late_commit(self):
        e,ids=self.setup_group()
        initial=self.confirm(e)
        def midway(n,total):
            if n==1: self.confirm(e,"合成 26 °C")
        with self.assertRaisesRegex(ValueError,"发生变化"):
            self.s.analyze(ids,P,on_progress=midway)
        self.assertFalse(self.s.project["extra531"]["run"])
        self.assertFalse(self.s.project["results"])
        self.assertNotEqual(self.s.condition_evidence(e),initial)

    def test_matrix_event_known_at_snapshot_only(self):
        save=self.s.lab.save
        def plan_with_line(kind, vals,*args):
            if kind=="plan": vals=dict(vals,matrix=[dict(sample_code="S-A-1",status="已计划")])
            return save(kind,vals,*args)
        self.s.lab.save=plan_with_line
        try:e,ids=self.setup_group()
        finally:self.s.lab.save=save
        sid=next(r["id"] for r in self.s.lab.list("sample") if r["code"]=="S-A-1")
        bid=next(r["id"] for r in self.s.lab.list("batch") if r["code"]=="B-A")
        ctx=prepare_context(self.s,e,bid)
        pending=preview(ctx,[dict(row_id=ctx.rows[0]["row_id"],action="replace",sample_id=sid,reason="SYN")])
        self.confirm(e)
        self.s.analyze(ids,P)
        first=self.s.project["settings"]["active_run"]
        event=commit_samples(self.s,e,bid,pending).history[-1]
        self.assertTrue(event["confirmed_at"])
        self.assertIsNone(self.s.project["extra531"]["run"][first][ids[0]]["matrix"])
        self.s.analyze(ids,P)
        second=self.s.project["settings"]["active_run"]
        self.assertEqual(self.s.project["extra531"]["run"][second][ids[0]]["matrix"]["event_id"],event["event_id"])
        self.assertIsNone(self.s.project["extra531"]["run"][first][ids[0]]["matrix"])

    def test_frozen_evidence_moved_or_tampered_is_rejected(self):
        e,ids=self.setup_group()
        self.confirm(e)
        self.s.analyze(ids,P)
        rid=self.s.project["settings"]["active_run"]
        claims=deepcopy(self.s.project["extra531"]["run"][rid])
        self.s.project["extra531"]["run"][rid][ids[0]]=claims[ids[1]]
        path=self.base/"SYN 非法.ecl531"
        with self.assertRaisesRegex(ValueError,"摘要"):
            self.s.save(path)
        self.assertFalse(path.exists())

