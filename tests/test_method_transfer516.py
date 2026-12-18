"""Synthetic 5.16 same-project versus blank-project method transfer regressions."""
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import method_transfer516 as move
from electrochem_lab.workstation.method_card516 import encode_method_card, project_recipe
from electrochem_lab.workstation.service5_15 import Workstation515
from electrochem_lab.workstation.service5_16 import Workstation516
from test_compare_adapter53 import register_synthetic


OPTIONS = {"start":2,"end":6,"closed":"right","smooth":"none"}


class MethodTransfer516Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        root = TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.root = Path(root.name)
        s = Workstation515(cls.root/"producer state")
        cls.addClassCleanup(s.release_drafts)
        s.new("SYN private producer metadata")
        cls.a, cls.ad = register_synthetic(s,cls.root,"A",1.0)
        cls.source_name = s.save_workflow("SYN private producer recipe",cls.ad,OPTIONS)
        cls.source = cls.root/"SYN approved old source.ecl5_15"
        s.save(cls.source)
        cls.source_sha = sha256(cls.source.read_bytes()).hexdigest()

    def setUp(self):
        self.folder = self.root/self._testMethodName
        self.folder.mkdir()
        self.s = self.service("source state")
        self.s.open(self.source)
        self.t = self.service("target state")
        self.t.new("SYN fresh separate target")

    def service(self, label, cls=Workstation516):
        # Test against real service, not a stand-in. The same operation must
        # remain native .ecl5_15-compatible after version 5.16 is installed.
        s = cls(self.folder/label)
        self.addCleanup(s.release_drafts)
        return s

    @staticmethod
    def state(s):
        return deepcopy(s.project),s.generation,s.dirty

    def card(self, name="SYN portable method.ecmethod"):
        path=self.folder/name
        token=move.preview_method_export(self.s,self.source_name)
        out=move.write_method_export(self.s,token,path)
        return path,token,out

    def test_natively_compatible_blank_target_and_distinct_grid_no_identity_copy(self):
        source_before = self.state(self.s)
        path, _, receipt = self.card()
        self.assertEqual(self.state(self.s),source_before)
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),receipt["file_sha256"])
        self.assertEqual(len(path.read_bytes()),receipt["size_bytes"])
        event = json.loads(path.read_bytes())
        self.assertEqual(set(event), {"format","version","recipe","recipe_sha256"})
        self.assertEqual(set(event["recipe"]), {"fields","columns","analysis"})
        encoded = path.read_text("utf-8")
        for private in (self.s.project["id"],self.a,self.ad[0],self.source_name,str(self.source)):
            self.assertNotIn(private,encoded)
        self.assertFalse(self.t.project["datasets"])
        target_before=self.state(self.t)
        preview = move.preview_method_import(self.t,path)
        self.assertNotIn(str(path),str(preview))
        self.assertEqual(self.state(self.t),target_before)
        added = move.commit_method_import(self.t,preview,"SYN target local method")
        self.assertEqual(added["recipe_sha256"],receipt["recipe_sha256"])
        self.assertFalse(added["project_saved"])
        self.assertNotEqual(added["workflow_id"],self.s.project["lab52"]["workflow_ids"][self.source_name])
        target_state = self.t.project
        for key in ("settings","results","datasets","experiments","extra515","extra53","extra55"):
            self.assertEqual(target_state[key],target_before[0][key],key)
        self.assertEqual(target_state["lab52"]["run_links"],{})
        self.assertEqual(target_state["history"][-1]["method_card_sha256"],receipt["recipe_sha256"])
        self.assertNotIn(str(path),str(target_state["history"][-1]))
        target_path=self.folder/"SYN approved new recipient.ecl5_15"
        self.t.save(target_path)
        old = self.service("old 5.15 compatibility reopening new method", Workstation515)
        old.open(target_path)
        self.assertEqual(project_recipe(old.workflows[added["name"]]),preview["recipe"])
        other = self.service("cold target reopen")
        other.open(target_path)
        self.assertEqual(other.project["lab52"]["workflow_ids"][added["name"]],added["workflow_id"])
        self.assertEqual(project_recipe(other.workflows[added["name"]]),preview["recipe"])
        self.assertFalse(other.project["datasets"])

        # New independent instrument bytes, 0.5 s not the producer's 1 s,
        # first fair-use cohort defined solely by the target's Lab identities.
        imp = other.import_many
        errors=(Fraction(1,8),-Fraction(1,8),-Fraction(1,8),Fraction(1,8))
        def finer_grid(paths,*args,**kwargs):
            for c,path in enumerate(paths,1):
                lines=["Time (s),Current (uA)"]
                for index in range(17):
                    time=Fraction(index,2)
                    v=-2*c+Fraction(3,2)+errors[c-1]+(time-4)/8
                    lines.append(f"{float(time)},{float(v)}")
                path.write_text("\n".join(lines)+"\n",encoding="utf-8")
            return imp(paths,*args,**kwargs)

        with patch.object(other,"import_many",side_effect=finer_grid):
            _, ids=register_synthetic(other,self.folder,"B",1.5)
        outcome=other.apply_workflow(added["name"],ids)
        self.assertEqual([r["dataset_id"] for r in outcome],list(ids))
        self.assertEqual([r["n"] for r in outcome],[8]*4)
        self.assertEqual([Fraction(r["mean"]) for r in outcome],[
                         -Fraction(11,32),-Fraction(83,32),-Fraction(147,32),-Fraction(203,32)])
        active=other.project["settings"]["active_run"]
        self.assertEqual(other.project["lab52"]["run_links"][active]["workflow_id"],added["workflow_id"])
        self.assertTrue(set(ids).isdisjoint(self.ad))
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(),self.source_sha)

    def test_import_confirmation_uses_frozen_bytes_and_is_not_a_durable_save(self):
        path, _, _ = self.card()
        target=self.folder/"SYN old target control.ecl5_15"
        self.t.save(target)
        initial = target.read_bytes()
        token = move.preview_method_import(self.t,path)
        path.write_bytes(b"not the same selected document")
        with patch.object(move,"read_method_card",side_effect=AssertionError("do not reopen at confirmation")):
            imported=move.commit_method_import(self.t,token,"SYN target")
        self.assertEqual(imported["recipe_sha256"],token["recipe_sha256"])
        self.assertFalse(imported["project_saved"])
        self.assertEqual(target.read_bytes(),initial)
        self.assertIsNone(self.t.project["settings"].get("active_run"))
        cold=self.service("cold before save")
        cold.open(target)
        self.assertFalse(cold.workflows)

    def test_dirty_or_unsaved_source_and_formal_reload_do_not_publish(self):
        s=self.s
        token=move.preview_method_export(s,self.source_name)
        s.update_project(name="SYN source has pending edits")
        where=self.folder/"never publish.ecmethod"
        with self.assertRaises(ValueError):
            move.preview_method_export(s,self.source_name)
        with self.assertRaises(ValueError):
            move.write_method_export(s,token,where)
        s.open(self.source)
        with self.assertRaises(ValueError):
            move.write_method_export(s,token,where)
        self.assertFalse(where.exists())

    def test_duplicate_contents_and_name_normalization_never_overwrite(self):
        path, token, _=self.card()
        t=self.t
        first=move.preview_method_import(t,path)
        move.commit_method_import(t,first,"Alpha")
        before=self.state(t)

        variant=self.folder/"SYN another method window.ecmethod"
        variant.write_bytes(encode_method_card({**token["recipe"],
                            "analysis":{**token["recipe"]["analysis"],"end":7}}))
        with self.assertRaisesRegex(ValueError,"同名"):
            move.commit_method_import(t, move.preview_method_import(t,variant),"ＡLPHA")
        with self.assertRaisesRegex(ValueError,"相同"):
            move.commit_method_import(t, move.preview_method_import(t,path),"Other")
        self.assertEqual(self.state(t),before)

    def test_cannot_confirm_after_target_received_curves_or_in_another_window(self):
        path,_,_=self.card()
        token=move.preview_method_import(self.t,path)
        other=self.service("different target window")
        other.new("SYN foreign")
        with self.assertRaises(ValueError):
            move.commit_method_import(other,token,"SYN impossible")
        register_synthetic(self.t,self.folder,"B",1.75)
        before=self.state(self.t)
        with self.assertRaises(ValueError):
            move.commit_method_import(self.t,token,"SYN stale created")
        with self.assertRaisesRegex(ValueError,"没有曲线"):
            move.preview_method_import(self.t,path)
        self.assertEqual(self.state(self.t),before)

    def test_import_tamper_and_final_audit_failure_leave_both_maps_unchanged(self):
        path, _, _=self.card()
        token=move.preview_method_import(self.t,path)
        before=self.state(self.t)
        wrong={**token,"recipe":{**token["recipe"],"analysis":{}}}
        with self.assertRaises(ValueError):
            move.commit_method_import(self.t,wrong,"SYN tampered")
        real=self.t._change
        def fail(*args,**kwargs):
            real(*args,**kwargs)
            raise OSError("SYN register failed")
        with patch.object(self.t,"_change",side_effect=fail),self.assertRaises(OSError):
            move.commit_method_import(self.t,token,"SYN valid but unregistered")
        self.assertEqual(self.state(self.t),before)

    def test_publication_collision_safe_retry_and_consumed_intent(self):
        token=move.preview_method_export(self.s,self.source_name)
        target=self.folder/"SYN competing new file.ecmethod"
        original=move._publish_new
        def race(temp,path):
            path.write_bytes(b"SYN competitor's contents")
            return original(temp,path)
        with patch.object(move,"_publish_new",side_effect=race),self.assertRaises(FileExistsError):
            move.write_method_export(self.s,token,target)
        self.assertEqual(target.read_bytes(),b"SYN competitor's contents")
        self.assertFalse(list(self.folder.glob(".ecl-method-card-*.part")))
        other=self.folder/"SYN explicit retry.ecmethod"
        move.write_method_export(self.s,token,other)
        with self.assertRaisesRegex(ValueError,"已使用"):
            move.write_method_export(self.s,token,self.folder/"SYN duplicate intent.ecmethod")
        self.assertFalse((self.folder/"SYN duplicate intent.ecmethod").exists())

    def test_external_source_replacement_or_disappearance_rejects_current_disk_claim(self):
        scratch=self.folder/"SYN independently mutable source copy.ecl5_15"
        s=self.s
        s.save(scratch)
        payload=scratch.read_bytes()
        before=self.state(s)
        scratch.write_bytes(b"X"+payload[1:])  # equal size is not equal saved content
        self.assertFalse(s.dirty)
        with self.assertRaisesRegex(ValueError,"正式源工程"):
            move.preview_method_export(s,self.source_name)
        self.assertEqual(self.state(s),before)
        scratch.write_bytes(payload)
        real=move._measure_sizes
        def not_locked(*args, **kwargs):
            self.assertFalse(s._lock._is_owned())
            return real(*args, **kwargs)
        with patch.object(move,"_measure_sizes",side_effect=not_locked):
            token=move.preview_method_export(s,self.source_name)
            scratch.rename(self.folder/"SYN moved aside.ecl5_15")
            target=self.folder/"SYN do not create for missing source.ecmethod"
            with self.assertRaisesRegex(ValueError,"正式源工程"):
                move.write_method_export(s,token,target)
            self.assertFalse(target.exists())
        self.assertFalse(list(self.folder.glob(".ecl-method-card-*.part")))
        self.assertEqual(self.state(s),before)

    def test_midwrite_source_change_rejects_before_publish(self):
        token=move.preview_method_export(self.s,self.source_name)
        path=self.folder/"SYN stale in fsync.ecmethod"
        call=move.os.fsync
        def fsync(fd):
            call(fd)
            self.s.update_project(name="SYN changed while preparing output")
        with patch.object(move.os,"fsync",side_effect=fsync),self.assertRaises(ValueError):
            move.write_method_export(self.s,token,path)
        self.assertFalse(path.exists())
        self.assertFalse(list(self.folder.glob(".ecl-method-card-*.part")))
