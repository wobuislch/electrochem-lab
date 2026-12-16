"""Synthetic controls for the Phase 5.7 read-only actual-evidence inspection."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation.actual_evidence57 import inspect_actual_evidence
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.service56 import Workstation56
import test_continuation56 as fixtures


class TestActualEvidence57(TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)
        self.s=self.store(Workstation56, "state")
        self.old, self.entry, self.plan=fixtures.Continuation56Tests._preconditions(self.s,self.folder)
        self.c=self.s.start_continuation(self.s.preview_continuation(self.plan))["experiment_id"]

    def store(self, kind, name):
        svc=kind(self.folder/name)
        self.addCleanup(svc.release_drafts)
        return svc

    def report(self):
        return inspect_actual_evidence(self.s,self.c)

    def confirm(self,mode,values):
        return self.s.confirm_conditions(self.c,mode=mode,values=values,actor="SYN 复核员",reason="明确核对合成原记录")

    def complete_values(self):
        return dict(conditions="实测依合成剧本 31 °C",protocol="i-t SYN 核实方法",
                    parameters=[dict(name="温度",value=31,unit="°C")])

    def test_empty_route_exact_frozen_old_and_current_never_actual(self):
        self.s.lab.save("plan",{"conditions":"后改拟定 71 °C","method":"新方法文本"}, self.plan)
        before=deepcopy(self.s.project)
        epoch=self.s.generation
        with patch.object(Path,"read_bytes",side_effect=AssertionError("no file bytes in review")):
            health=self.report()
        self.assertEqual(health["state"],"unrecorded")
        self.assertEqual(health["plan_id"],self.plan)
        self.assertEqual(health["entry_id"],self.entry)
        self.assertEqual(health["experiment_id"],self.c)
        self.assertEqual(health["planned"]["conditions"],"计划 23 °C")
        self.assertEqual(health["planned"]["parameters"][0]["value"],23)
        self.assertNotIn("71",health["planned"]["conditions"])
        self.assertFalse(health["confirmed"])
        self.assertFalse(health["legacy"])
        self.assertIsNone(health["evidence"])
        self.assertTrue(health["needs_confirmation"])
        self.assertEqual(health["missing_fields"],["conditions","parameters","protocol"])
        self.assertEqual(health["action"],"first_confirmation")
        self.assertTrue(health["no_old_values_as_facts"])
        self.assertEqual(self.s.generation,epoch)
        self.assertEqual(self.s.project,before)
        health["source_anchor"]["entry_id"]="mutated view only"
        self.assertEqual(self.report()["source_anchor"]["entry_id"],self.entry)

    def test_legacy_text_and_legacy_parameter_are_not_evidence(self):
        self.s.lab.save("record",{"conditions":"旧 ELN 27 °C","protocol":"旧 i-t",
                    "parameters":[dict(name="温度",value=27,unit="°C")]},self.c)
        health=self.report()
        self.assertEqual(health["state"],"legacy_text")
        self.assertEqual(health["legacy"]["conditions"],"旧 ELN 27 °C")
        self.assertEqual(health["legacy"]["parameters"][0]["value"],27)
        self.assertEqual(health["confirmed"],{})
        self.assertEqual(health["focus_field"],"conditions")
        self.assertTrue(health["needs_confirmation"])

    def test_confirmed_as_planned_must_be_explicit_and_later_conflict(self):
        proof=self.confirm("as_planned",None)
        health=self.report()
        self.assertEqual(health["state"],"as_planned")
        self.assertEqual(health["evidence"],proof)
        self.assertEqual(health["confirmed"]["conditions"],"计划 23 °C")
        self.assertFalse(health["needs_confirmation"])
        self.s.lab.save("record",{"conditions":"已写旧值 27 °C","protocol":"i-t + pH 变化"},self.c)
        changed=self.report()
        self.assertEqual(changed["state"],"conflict")
        self.assertEqual(changed["action"],"correction")
        self.assertEqual(changed["evidence"],proof)
        self.assertEqual(changed["confirmed"],{})
        self.assertEqual({x["field"] for x in changed["conflicts"]},{"conditions","protocol"})
        self.assertTrue(changed["needs_confirmation"])

    def test_partial_confirmation_then_corrected_actual_and_reopen(self):
        first=self.confirm("partial",{"conditions":"合成凭证 31 °C"})
        x=self.report()
        self.assertEqual(x["state"],"partial")
        self.assertEqual(x["confirmed"],first["values"])
        self.assertEqual(x["missing_fields"],["parameters","protocol"])
        self.assertTrue(x["needs_confirmation"])
        e=self.s.commit_condition_correction(self.s.preview_condition_correction(self.c,mode="actual",
                values=self.complete_values(),actor="SYN",reason="补齐合成依据与方法"))
        final=self.report()
        self.assertEqual(final["state"],"actual")
        self.assertEqual(final["confirmed"],e["new"]["values"])
        self.assertFalse(final["needs_confirmation"])
        self.assertEqual(final["planned"]["parameters"][0]["value"],23)
        self.assertEqual(final["confirmed"]["parameters"][0]["value"],"31")
        file=self.folder/"SYN 已确认实际并保存.ecl56"
        self.s.save(file);self.s.open(file)
        self.assertEqual(self.report(),final)

    def test_confirmed_actual_missing_protocol_remains_locatable(self):
        values=self.complete_values()
        values.pop("protocol")
        proof=self.confirm("actual",values)
        findings=self.report()
        self.assertEqual(findings["state"],"actual")
        self.assertEqual(findings["confirmed"],proof["values"])
        self.assertEqual(findings["missing_fields"],["protocol"])
        self.assertEqual(findings["focus_field"],"protocol")
        self.assertEqual(findings["action"],"correction")
        self.assertTrue(findings["needs_confirmation"])

    def test_third_method_conflict_and_stale_old_temperature_no_promotion(self):
        self.s.lab.save("record",{"conditions":"旧笔记 29 °C","protocol":"i-t 初始文本","parameters":[
             dict(name="温度",value=29,unit="°C")]},self.c)
        proof=self.confirm("actual",self.complete_values())
        x=self.report()
        self.assertEqual(x["state"],"conflict")
        self.assertEqual(x["focus_field"],"protocol")
        self.assertEqual(x["evidence"],proof)
        self.assertFalse(x["confirmed"])
        self.assertTrue(x["warnings"])
        self.s.lab.save("record",{"protocol":"i-t"},self.c)  # matches frozen plan, permitted legacy prose
        y=self.report()
        self.assertEqual(y["state"],"actual")
        self.assertFalse(y["needs_confirmation"])
        self.assertEqual(y["confirmed"]["conditions"],proof["values"]["conditions"])
        self.assertTrue(y["warnings"])  # old temp kept; not a status demotion of valid correction

    def test_corrupt_proof_never_becomes_valid_and_source_group_not_c(self):
        for record in self.old:
            with self.assertRaises(ValueError):
                inspect_actual_evidence(self.s,record)
        with self.assertRaises(ValueError):
            inspect_actual_evidence(self.s,self.plan)
        given=self.confirm("actual",self.complete_values())
        self.s.project["extra531"]["facts"][self.c]=dict(given,record_id=self.old[0])
        report=self.report()
        self.assertEqual(report["state"],"conflict")
        self.assertEqual(report["action"],"none")
        self.assertFalse(report["confirmed"])
        self.assertIsNone(report["evidence"])

    def test_multiple_legacy_c_executions_are_distinct_and_not_guessed(self):
        f=self.folder/"old55";f.mkdir()
        prior=self.store(Workstation55,"state-old")
        _,entry,plan=fixtures.Continuation56Tests._preconditions(prior,f)
        c1=prior.lab.start(plan,{"name":"同名 C","conditions":"文字 32 °C"})
        c2=prior.lab.start(plan,{"name":"同名 C"})
        values={"conditions":"另一合成执行 34 °C","protocol":"i-t", "parameters":[dict(name="温度",value=34,unit="°C")]}
        good=prior.confirm_conditions(c2,mode="actual",values=values,actor="SYN",reason="另一条确实已证")
        path=f/"SYN 同名两执行.ecl55"
        prior.save(path)
        original=path.read_bytes()
        self.s.open_legacy_copy(path)
        one=inspect_actual_evidence(self.s,c1)
        other=inspect_actual_evidence(self.s,c2)
        self.assertEqual(one["entry_id"],entry)
        self.assertEqual(one["state"],"legacy_text")
        self.assertFalse(one["confirmed"])
        self.assertEqual(other["experiment_id"],c2)
        self.assertEqual(other["state"],"actual")
        self.assertEqual(other["evidence"],good)
        self.assertEqual(path.read_bytes(),original)
