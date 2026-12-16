"""Synthetic coverage for read-only, project-scoped C Home projections."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_continuation56 as fixtures
from electrochem_lab.workstation import followup56 as h
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.service56 import Workstation56


class ProjectLocalFollowups56(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = self.store(Workstation56, "state")
        self.eids, self.entry, self.plan = fixtures.Continuation56Tests._preconditions(self.s,self.root)

    def store(self, typ, folder):
        svc = typ(self.root/folder)
        self.addCleanup(svc.release_drafts)
        return svc

    def test_exact_pending_row_and_metadata_only_refresh(self):
        n=self.s.research_notes()[0]
        old=deepcopy(self.s.project)
        before=self.s.generation
        original=h.plan_source_health
        with patch.object(h,"plan_source_health",wraps=original) as checks:
            (row,)=h.list_continuations(self.s)
            self.assertEqual(checks.call_count,1)
            self.assertEqual(checks.call_args.kwargs,{"verify":False})
        self.assertEqual((row.plan_id,row.entry_id,row.task_id,row.note_id),
                         (self.plan,self.entry,n["tasks"][0]["id"],n["id"]))
        self.assertEqual((row.state,row.target_kind,row.experiment_id),("ready","plan",""))
        self.assertEqual(h.resolve_continuation(self.s,list(row.semantic_key)),row)
        self.assertEqual(self.s.project,old)
        self.assertEqual(self.s.generation,before)

    def test_same_names_two_explicit_plans_no_hidden_link_misroute(self):
        name=self.s.lab.get("plan",self.plan)["name"]
        decoy=self.s.lab.save("plan",dict(name=name,status="已计划"))
        note=self.s.add_research_note(self.entry,tasks=["对照另一已确认差异"],author="SYN")
        second=self.s.commit_plan_draft(self.s.preview_plan_draft(note["tasks"][0]["id"],name=name,
                                         question="独立的研究问题"))["plan_id"]
        with patch.object(h,"plan_source_health",wraps=h.plan_source_health) as checks:
            rows=h.list_continuations(self.s)
            self.assertEqual(checks.call_count,1)
        self.assertEqual({r.plan_id for r in rows},{self.plan,second})
        self.assertNotIn(decoy,{r.plan_id for r in rows})
        for r in rows:
            active=h.resolve_continuation(self.s,r.semantic_key)
            self.assertEqual(active.plan_id,r.plan_id)
        with self.assertRaises(ValueError):
            h.resolve_continuation(self.s,(self.s.project["id"],"next_plan56",decoy))

    def test_expired_source_shown_and_does_not_start_or_change_a(self):
        (r,)=h.list_continuations(self.s)
        old=self.s.condition_evidence(self.eids[0])
        update=self.s.preview_condition_correction(self.eids[1], mode="actual",
                   values={"conditions":"27 °C","protocol":"i-t"},actor="SYN",reason="合成温度记录更正")
        self.s.commit_condition_correction(update)
        stamp=self.s.generation
        count=len(self.s.experiments)
        stale=h.resolve_continuation(self.s,r.semantic_key)
        self.assertEqual((stale.plan_id,stale.target_kind,stale.state),
                         (r.plan_id,"plan","needs_source_review"))
        self.assertIn("原 A/B 比较只保留为来路",stale.detail)
        self.assertEqual(self.s.generation,stamp)
        self.assertEqual(len(self.s.experiments),count)
        self.assertEqual(self.s.condition_evidence(self.eids[0]),old)
        with self.assertRaises(ValueError):
            self.s.preview_continuation(stale.plan_id)

    def test_exact_start_and_reopen_no_facts_and_completed_hidden(self):
        (planned,)=h.list_continuations(self.s)
        registration=self.s.start_continuation(self.s.preview_continuation(self.plan))
        eid=registration["experiment_id"]
        row=h.resolve_continuation(self.s,planned.semantic_key)
        self.assertEqual((row.state,row.target_kind,row.experiment_id),("started","record",eid))
        self.assertEqual(row.related_experiment_ids,(eid,))
        self.assertIsNone(self.s.condition_evidence(eid))
        self.assertIn("仍需确认",row.detail)
        dest=self.root/"SYN 已明确登记执行.ecl56"
        self.s.save(dest);self.s.open(dest)
        self.assertEqual(h.list_continuations(self.s),(row,))
        self.s.lab.save("record",{"status":"已完成"},eid)
        self.assertEqual(h.list_continuations(self.s),())
        with self.assertRaises(ValueError):
            h.resolve_continuation(self.s,planned.semantic_key)

    def test_canceled_and_foreign_project_rows_not_reused(self):
        (r,)=h.list_continuations(self.s)
        self.s.lab.save("plan",{"status":"已取消"},r.plan_id)
        self.assertFalse(h.list_continuations(self.s))
        with self.assertRaises(ValueError):
            h.resolve_continuation(self.s,r.semantic_key)
        self.s.new("别的 SYN 项目")
        with self.assertRaisesRegex(ValueError,"不属于"):
            h.resolve_continuation(self.s,r.semantic_key)

    def test_old_double_started_plan_asks_which_record_not_latest(self):
        old=self.store(Workstation55,"state55")
        wd=self.root/"old";wd.mkdir()
        _,_,plan=fixtures.Continuation56Tests._preconditions(old,wd)
        ids=[old.lab.start(plan,{"code":f"旧执行-{i}"}) for i in (1,2)]
        f=wd/"SYN working copy.ecl55"
        old.save(f)
        sha=f.read_bytes()
        self.s.open_legacy_copy(f)
        (row,)=h.list_continuations(self.s)
        self.assertEqual(row.state,"review_execution")
        self.assertEqual((row.target_kind,row.experiment_id),("plan",""))
        self.assertEqual(set(row.related_experiment_ids),set(ids))
        self.assertEqual(f.read_bytes(),sha)
