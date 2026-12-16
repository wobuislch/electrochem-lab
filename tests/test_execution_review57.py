"""5.7 reading/route negatives: all data come from newly generated synthetic fixtures."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation.service57 import Workstation57
import test_continuation56 as fixture56


class ExecutionReview57Tests(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.s = Workstation57(self.root / "state")
        self.addCleanup(self.s.release_drafts)
        self.eids, self.entry, self.plan = fixture56.Continuation56Tests._preconditions(self.s, self.root)
        self.eid = self.s.start_continuation(self.s.preview_continuation(self.plan))["experiment_id"]

    def _read(self):
        return self.s.inspect_execution_review(self.eid)

    def _actual(self):
        self.s.confirm_conditions(
            self.eid, mode="actual",
            values={"conditions": "合成实际 24 °C", "protocol": "i-t",
                    "parameters": [{"name": "温度", "value": 24, "unit": "°C"}]},
            actor="SYN actual operator", reason="合成日志")

    def _curve(self, key, *, bind=True, repeat="技术重复", offset=0, status="已确认"):
        lab = self.s.lab
        branch = self.root / key
        branch.mkdir()
        path = branch / "same.csv"
        path.write_text("Time (s),Current (uA)\n"
                        + "".join(f"{i},{offset-i}\n" for i in range(8)), encoding="utf-8")
        acquisition = ""
        if bind:
            bid = lab.save("batch", dict(name="SYN prep "+key, status="已完成"))
            sid = lab.save("sample", dict(name="SYN sample "+key, batch_id=bid))
            pole = lab.save("electrode", dict(name="SYN electrode "+key, batch_id=bid, sample_id=sid))
            old = lab.get("record", self.eid).get("sample_ids", [])
            lab.save("record", {"sample_ids": [*old,sid]}, self.eid)
            acquisition = lab.save("acquisition", dict(name="SYN 名称相同", status=status,
                experiment_id=self.eid, sample_id=sid, electrode_id=pole, batch_id=bid,
                method="i-t", repeat_type=repeat, replicate_id=f"REP-{key}"))
        did, = self.s.import_many([path], self.eid, {"method": "i-t"},
                                  acquisition_refs=[acquisition] if acquisition else None)
        return acquisition, did, path

    def test_blank_record_and_legacy_text_are_not_actual_conditions(self):
        before = deepcopy(self.s.project)
        epoch, dirty = self.s.generation, self.s.dirty
        with patch("electrochem_lab.desktop.project.archived_bytes",
                   side_effect=AssertionError("metadata route must not read archive")):
            report = self._read()
            self.assertEqual(report["status"], "needs_registration")
            self.assertFalse(report["minimum_ready"])
            self.assertEqual(report["actual"]["state"], "unrecorded")
            self.assertFalse(report["actual"]["confirmed"])
            self.assertEqual(report["actual"]["planned"]["conditions"], "计划 23 °C")
            self.assertTrue(report["orig"]["readonly"])
            self.assertEqual(report["orig_id"], self.entry)
            self.assertIn("缓冲", report["research_question"])
            self.assertIn("对照", report["source_task"]["text"])
            self.assertEqual({m["kind"] for m in report["actions"]}, {"actual", "orig"})
            report["actual"]["planned"]["conditions"] = "not a mutation"
        self.assertEqual(self.s.project, before)
        self.assertEqual((self.s.generation,self.s.dirty),(epoch,dirty))
        # The researcher may have old ELN text, but it is not a typed claim.
        self.s.lab.save("record", {"conditions": "旧文字 40 °C"}, self.eid)
        report = self._read()
        self.assertEqual(report["actual"]["state"], "legacy_text")
        self.assertFalse(report["actual"]["confirmed"])
        self.assertIn("40 °C", report["actual"]["legacy"]["conditions"])

    def test_ready_minimum_not_verified_or_published_and_reopens_cleanly(self):
        self._actual()
        aid, did, path = self._curve("good")
        with patch("electrochem_lab.desktop.project.archived_bytes",
                   side_effect=AssertionError("metadata and resolution must not verify")):
            report = self._read()
            self.assertEqual(report["status"], "minimum_ready", report["blockers"])
            self.assertIn("不是可比较、可发布或统计", report["status_message"])
            self.assertEqual(report["acquisition"]["items"][0]["datasets"][0]["archive_state"], "unverified")
            self.assertEqual(report["acquisition"]["counts"]["independent_n"], None)
            self.assertEqual(report["actual"]["confirmed"]["conditions"], "合成实际 24 °C")
            self.assertEqual(report["actual"]["planned"]["conditions"], "计划 23 °C")
            by_type = {m["kind"]: m for m in report["actions"]}
            self.assertEqual(by_type["acquisition"]["object_id"], aid)
            self.assertEqual(by_type["verify"]["object_id"], did)
            self.assertEqual(self.s.resolve_review_action(by_type["verify"]["key"]), by_type["verify"])
        # The explicit internal verification reads the archived copy + mapped
        # trace, not the external file and not the previous comparison.
        path.write_text("changed synthetic outside file", encoding="utf-8")
        before = deepcopy(self.s.project)
        verified = self.s.verify_execution_archive(self.eid, did, key=by_type["verify"]["key"])
        self.assertTrue(verified["verified"],verified)
        self.assertFalse(verified["external_access"])
        self.assertEqual(verified["dataset_id"],did)
        self.assertEqual(before,self.s.project)
        file = self.root / "合成核对后另存.ecl57"
        self.s.save(file)
        self.s.open(file)
        reopened = self._read()
        self.assertTrue(reopened["minimum_ready"])
        self.assertEqual(reopened["acquisition"]["items"][0]["datasets"][0]["archive_state"], "unverified")
        self.assertIsNone(self.s.resolve_review_action(by_type["verify"]["key"]))
        fresh = next(a for a in reopened["actions"] if a["kind"]=="verify")
        self.assertEqual(self.s.resolve_review_action(fresh["key"])["object_id"],did)

    def test_exact_scope_same_names_two_acquisitions_and_old_foreign_keys(self):
        self._actual()
        a1,d1,_ = self._curve("one",offset=1)
        a2,d2,_ = self._curve("two",offset=2)
        report = self._read()
        by_key = {(v["kind"],v["object_id"]):v for v in report["actions"]}
        for aid in (a1,a2):
            exact = by_key["acquisition",aid]
            self.assertEqual(self.s.resolve_review_action(exact["key"])["object_id"],aid)
        for aid,did in ((a1,d1),(a2,d2)):
            exact = by_key["dataset",did]
            self.assertEqual(exact["acquisition_id"],aid)
            self.assertEqual(self.s.resolve_review_action(exact["key"])["object_id"],did)
        other = self.s.project["datasets"][0]["id"]
        this = self.s.project["id"]
        for key in [
            [this,self.eid,"dataset",other],
            [this,self.eids[0],"verify",d1],
            ["d"*32,self.eid,"verify",d1],
            [this,self.eid,"verify","not a current dataset"],
            [this,self.eid,"export",d1],
        ]:
            self.assertIsNone(self.s.resolve_review_action(key))
        with self.assertRaises(ValueError):
            self.s.verify_execution_archive(self.eid,other,key=by_key["verify",d1]["key"])
        with self.assertRaises(ValueError):
            self.s.inspect_execution_review(self.eids[0])

    def test_extra_pending_acquisition_does_not_make_whole_execution_ready(self):
        self._actual()
        self._curve("first")
        self._curve("unfinished", offset=1, status="待确认")
        report = self._read()
        self.assertFalse(report["minimum_ready"])
        self.assertTrue(any("1 条已登记采集" in msg for msg in report["blockers"]))
        self.assertEqual(len([a for a in report["actions"] if a["kind"]=="acquisition"]),2)

    def test_same_dataset_id_new_binding_invalidates_old_action(self):
        self._actual()
        a1,d1,_ = self._curve("one",offset=1)
        values = self.s.lab.get("acquisition",a1)
        a2 = self.s.lab.save("acquisition",{
            k: values[k] for k in ("name","status","experiment_id","sample_id","electrode_id",
                                   "batch_id","method","repeat_type","replicate_id")})
        first = self._read()
        old = next(a for a in first["actions"] if a["kind"]=="dataset" and a["object_id"]==d1)
        self.assertEqual(old["acquisition_id"],a1)
        # Model a new explicit edge to a second unambiguous acquisition of the
        # same C sample. Keep the stable curve and generation to isolate seal.
        e1 = self.s.project["lab52"]["dataset_links"][d1]
        saved = deepcopy(e1)
        dataset = next(d for d in self.s.project["datasets"] if d["id"]==d1)
        labels = dataset["metadata"]
        saved_label = labels.get("acquisition_id")
        e1["acquisition_id"]=a2
        labels["acquisition_id"]=a2
        self.assertIsNone(self.s.resolve_review_action(old["key"]))
        fresh = next(a for a in self._read()["actions"] if a["kind"]=="dataset" and a["object_id"]==d1)
        self.assertEqual(fresh["acquisition_id"],a2)
        self.s.project["lab52"]["dataset_links"][d1]=saved
        if saved_label is None:
            labels.pop("acquisition_id",None)
        else:
            labels["acquisition_id"]=saved_label
        self.s.lab.save("record",{"observations":"SYN change after viewing"},self.eid)
        self.assertIsNone(self.s.resolve_review_action(old["key"]))
        fresh = next(a for a in self._read()["actions"] if a["kind"]=="dataset" and a["object_id"]==d1)
        self.assertEqual(fresh["acquisition_id"],a1)

    def test_unbound_and_conflicted_lines_do_not_inherit_acquisition_actions(self):
        self._actual()
        _, did, _ = self._curve("unbound",bind=False)
        report = self._read()
        self.assertFalse(report["minimum_ready"])
        self.assertIn(did,report["acquisition"]["unbound_dataset_ids"])
        self.assertFalse(any(x["kind"]=="acquisition" for x in report["actions"]))
        key = next(a["key"] for a in report["actions"] if a["kind"]=="dataset")
        vkey = next(a["key"] for a in report["actions"] if a["kind"]=="verify")
        self.assertEqual(self.s.resolve_review_action(key)["acquisition_id"],"")
        # Simulate a damaged association in a detached synthetic project. A
        # dataset still titled like C now contains an explicit foreign pointer.
        original = self.s.project["lab52"]["dataset_links"].get(did,{})
        p=self.s.project
        p["lab52"]["dataset_links"][did]=dict(
            original,dataset_id=did,experiment_id=self.eids[0],
            acquisition_id=next(iter(p["lab52"]["acquisitions"])))
        conflict = self._read()
        self.assertFalse(conflict["minimum_ready"])
        self.assertIn(did,conflict["acquisition"]["conflicted_dataset_ids"])
        self.assertIsNone(self.s.resolve_review_action(key))
        with self.assertRaises(ValueError):
            self.s.verify_execution_archive(self.eid,did,key=vkey)

    def test_historical_ab_never_blocks_current_c_or_rewrites_its_facts(self):
        self._actual()
        self._curve("good")
        change = self.s.preview_condition_correction(self.eids[1],mode="actual",
                values={"conditions":"合成旧 B 已更正为 30 °C","protocol":"i-t"},
                actor="SYN", reason="检验历史隔离")
        self.s.commit_condition_correction(change)
        info=self._read()
        self.assertTrue(info["minimum_ready"],info["blockers"])
        self.assertEqual(info["orig"]["status"],"historical")
        self.assertEqual(info["orig_id"],self.entry)
        self.assertTrue(info["orig"]["readonly"])
        self.assertEqual(info["actual"]["confirmed"]["conditions"],"合成实际 24 °C")
        self.assertNotIn("30 °C",str(info["actual"]["confirmed"]))
        self.s.lab.save("record",{"status":"失败"},self.eid)
        self.assertFalse(self._read()["minimum_ready"])
