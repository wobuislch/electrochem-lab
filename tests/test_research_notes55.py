"""A task is a human intention and its immutable source address, never a fact."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from electrochem_lab.workstation import research_notes55 as r
from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service54 import Workstation54
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.source_anchor55 import capture_source, source_link_status
from test_correction54 import filled, intent, PARAMS


def bare():
    return {"id":uuid4().hex,
            "extra55":{"research_notes": [],"research_task_events": [],"plan_drafts":[] }}


class TestResearchNotes55(unittest.TestCase):
    def setUp(self):
        self.project = bare()
        self.anchor = {"project_id":self.project["id"], "entry_id":uuid4().hex}
        def valid(p, anchor):
            if p["id"]!=self.project["id"] or anchor!=self.anchor:
                raise ValueError("forged synthetic anchor")
        m = patch.object(r,"_source_valid",side_effect=valid)
        self.addCleanup(m.stop)
        self.validator=m.start()
        self.ext=self.project["extra55"]

    def make(self, **kw):
        options={"observation":"两条标曲平移（合成）",
                 "hypotheses":"可能是基线变化；没有机制证据",
                 "evidence_gaps":"缺独立制备重复\n待确认空白噪声",
                 "tasks":["复核独立电极","安排空白对照"],"author":"SYN-记录人",**kw}
        item=r.build_research_note(self.project,self.anchor,**options)
        self.ext["research_notes"].append(item)
        return item

    def test_notes_preserve_uncertainty_and_have_detached_task_views(self):
        prior=deepcopy(self.project)
        draft=r.build_research_note(self.project,self.anchor,evidence_gaps="未知、没有空白噪声数据",
                                    author="SYN")
        self.assertEqual(self.project,prior)
        self.assertEqual(draft["evidence_gaps"],"未知、没有空白噪声数据")
        self.assertEqual(draft["observation"],"")
        self.assertEqual(draft["tasks"],[])
        self.assertNotIn("actual_conditions",draft)
        n=self.make()
        ids=[t["id"] for t in n["tasks"]]
        self.assertEqual(ids,[v["task"]["id"] for v in r.list_research_tasks(self.project,state="open")])
        info=r.resolve_research_task(self.project,ids[0])
        self.assertEqual(info["state"],"open")
        self.assertEqual(info["revision_id"],ids[0])
        self.assertIsNone(info["plan_id"])
        info["note"]["source_anchor"]["entry_id"]="bad-copy"
        info["task"]["text"]="改别人的任务"
        self.assertEqual(n["source_anchor"],self.anchor)
        self.assertEqual(n["tasks"][0]["text"],"复核独立电极")
        r.validate_research_notes(self.project)

    def test_control_chars_empty_and_ambiguous_tasks_rejected(self):
        rows=({"tasks":"文本不是项目列表"},{"tasks":["待补\x00表"]},{"tasks":["A\nB"]},
              {"tasks":["重复","重复 "]},{"tasks":[42]},{"tasks":["?"]},{"author":"\u202eSYN"},
              {"author":""},{"hypotheses":"A\x01B"},
              {"observation":"","hypotheses":"","evidence_gaps":"","tasks":[]})
        for row in rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.make(**row)
        self.assertEqual(self.ext["research_notes"],[])

    def test_only_pending_tasks_may_close_with_exact_revision(self):
        n=self.make()
        a,b=(t["id"] for t in n["tasks"])
        for state,rev in (("done",b),("converted",a),("open",a),("unknown",a)):
            with self.subTest(state=state, rev=rev), self.assertRaises(ValueError):
                r.build_task_event(self.project,a,state,rev,author="SYN",reason="结束原因")
        e=r.build_task_event(self.project,a,"done",a,author="SYN",reason="人工查看合成台账")
        self.assertEqual(r.resolve_research_task(self.project,a)["state"],"open")
        self.ext["research_task_events"].append(e)
        done=r.resolve_research_task(self.project,a)
        self.assertEqual(done["state"],"done")
        self.assertEqual(done["revision_id"],e["id"])
        self.assertEqual(r.resolve_research_task(self.project,b)["state"],"open")
        with self.assertRaises(ValueError):
            r.build_task_event(self.project,a,"withdrawn",e["id"],author="SYN",reason="不重开")
        r.validate_research_notes(self.project)

    def test_one_conversion_per_exact_task_and_no_other_task_lost(self):
        n=self.make()
        a,b=(t["id"] for t in n["tasks"])
        x=dict(id=uuid4().hex,project_id=self.project["id"],task_id=a,note_id=n["id"],
               source_anchor=deepcopy(n["source_anchor"]),plan_id=uuid4().hex)
        self.ext["plan_drafts"].append(x)
        result=r.resolve_research_task(self.project,a)
        self.assertEqual((result["state"],result["plan_id"],result["revision_id"]),
                         ("converted",x["plan_id"],x["id"]))
        self.assertEqual(r.resolve_research_task(self.project,a,include_transfers=False)["state"],"open")
        self.assertEqual([q["task"]["id"] for q in r.list_research_tasks(self.project,state="open")],[b])
        r.validate_research_notes(self.project)
        self.ext["plan_drafts"].append(dict(x,id=uuid4().hex,plan_id=uuid4().hex))
        with self.assertRaisesRegex(ValueError,"重复"):
            r.validate_research_notes(self.project)
        self.ext["plan_drafts"].pop()
        self.ext["plan_drafts"][0]["source_anchor"]={"project_id":self.project["id"],"entry_id":"other"}
        with self.assertRaisesRegex(ValueError,"不同来源"):
            r.validate_research_notes(self.project)

    def test_tampering_and_closed_task_transfer_rejected(self):
        n=self.make()
        tid=n["tasks"][0]["id"]
        e=r.build_task_event(self.project,tid,"withdrawn",tid,author="SYN",reason="合成试验不做")
        self.ext["research_task_events"].append(e)
        r.validate_research_notes(self.project)
        n["hypotheses"]="原作者没有这么说"
        with self.assertRaisesRegex(ValueError,"摘要"):
            r.validate_research_notes(self.project)
        n["digest"]=r._json_digest(n)
        n["source_anchor"]["entry_id"]=uuid4().hex
        n["digest"]=r._json_digest(n)
        with self.assertRaisesRegex(ValueError,"forged"):
            r.validate_research_notes(self.project)
        n["source_anchor"]=deepcopy(self.anchor)
        n["digest"]=r._json_digest(n)
        self.ext["plan_drafts"].append(dict(id=uuid4().hex,project_id=self.project["id"],task_id=tid,
                       note_id=n["id"],plan_id=uuid4().hex,source_anchor=deepcopy(n["source_anchor"])))
        with self.assertRaisesRegex(ValueError,"已关闭"):
            r.validate_research_notes(self.project)


class ActualArchivedComparison(unittest.TestCase):
    def test_expired_54_comparison_can_anchor_inquiry_not_scientific_authority(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            s=Workstation54(folder/"state")
            self.addCleanup(s.release_drafts)
            s.new("SYN A/B 观察线索")
            a,A=filled(s,folder,"A",1)
            b,B=filled(s,folder,"B",1.5)
            fids=[]
            for ids in (A,B):
                s.analyze(ids,PARAMS)
                fids.append(s.fit(ids)["fit_id"])
            c=CompareSource(s)
            options={i["fit_id"]:i["id"] for i in list_candidates(c)}
            snap=build_comparison(c,[options[fid] for fid in fids],target_x=2)
            self.assertTrue(comparison_status(c,snap)["publishable"])
            entry_id=s.save_comparison(snap,dict(observation="显式观察",interpretation="未证",next_step="对照"))
            state=capture_source(s,entry_id)
            self.assertTrue(state["can_draft"])
            source=state["anchor"]
            s.commit_condition_correction(s.preview_condition_correction(b,**intent()))
            stale=source_link_status(s,source)
            self.assertFalse(stale["can_draft"])
            self.assertEqual(stale["anchor"],source)
            p=s.project
            p["extra55"]=bare()["extra55"]
            note=r.build_research_note(p,source,observation="当时为描述性合成线索",
                                       evidence_gaps="温度已更正，独立重复不足",tasks=["做独立重测"],
                                       author="SYN 科研人员")
            p["extra55"]["research_notes"].append(note)
            r.validate_research_notes(p)
            self.assertEqual(note["source_anchor"],source)
            self.assertFalse(comparison_status(c,snap)["publishable"])
            self.assertFalse(source_link_status(s,source)["can_draft"])
            false=deepcopy(source)
            false["entry_digest"]="7"*64
            with self.assertRaises(ValueError):
                r.build_research_note(p,false,observation="假签名",author="SYN")



class DesktopServiceResearchNotes(unittest.TestCase):
    def test_54_to_55_copy_notes_revision_and_reopen_preserve_history(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            old=Workstation54(root/"state54")
            try:
                old.new("SYN 采集准备")
                a,A=filled(old,root,"A",1)
                b,B=filled(old,root,"B",1.5)
                ids=[]
                for selected in (A,B):
                    old.analyze(selected,PARAMS)
                    ids.append(old.fit(selected)["fit_id"])
                c=CompareSource(old)
                by_fit={i["fit_id"]:i["id"] for i in list_candidates(c)}
                snapshot=build_comparison(c,[by_fit[i] for i in ids],target_x=2)
                eid=old.save_comparison(snapshot,dict(observation="SYN",interpretation="猜想未证",next_step="对照"))
                old.commit_condition_correction(old.preview_condition_correction(b,**intent()))
                source=root/"已验证 5.4 合成.ecl54"
                old.save(source)
                file_before=source.read_bytes()
                new=Workstation55(root/"state55")
                try:
                    new.open_legacy_copy(source)
                    row=new.add_research_note(eid,hypotheses="未知，需分清批次差异",tasks=["新增盲对照","确认独立电极"],author="SYN")
                    self.assertEqual(new.research_notes(entry_id=eid),[row])
                    task_a,task_b=(x["id"] for x in row["tasks"])
                    picked=new.research_task(task_a)
                    self.assertEqual(picked["revision_id"],task_a)
                    event=new.set_research_task_state(task_a,"done",task_a,author="SYN",reason="合成台账人工签记")
                    path=root/"笔记与待办.ecl55"
                    new.save(path);new.open(path)
                    self.assertEqual(source.read_bytes(),file_before)
                    self.assertEqual(new.research_notes(entry_id=eid),[row])
                    self.assertEqual(new.research_task(task_a)["revision_id"],event["id"])
                    self.assertEqual(new.research_task(task_b)["state"],"open")
                    self.assertFalse(new.capture_research_source(eid)["can_draft"])
                    self.assertEqual(new.project["extra55"]["plan_drafts"],[])
                finally:
                    new.release_drafts()
            finally:
                old.release_drafts()
