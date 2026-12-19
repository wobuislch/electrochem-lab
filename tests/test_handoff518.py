"""Synthetic, independent expectations for the 5.18 metadata-only attachment list."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import attachment_archive517 as a
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.service5_16 import Workstation516
from electrochem_lab.workstation.service5_18 import Workstation518


class Handoff518Tests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = self.svc("one")
        self.e = self.s.add_experiment("synthetic only")
        self.other = self.s.add_experiment("synthetic other")
        self.ref = self.register("A")
        self.alt = self.register("B")
        self.c = self.register("C", self.other)
        self.path = self.root / "old.ecl5_17"

    def svc(self, folder, cls=Workstation518):
        s = cls(self.root / folder)
        self.addCleanup(s.release_drafts)
        return s

    def register(self, code, target=None):
        p = self.root / code / "note.txt"
        p.parent.mkdir()
        p.write_bytes(f"synthetic {code}\r\n".encode("ascii"))
        return LabTrace(self.s).attach("record",target or self.e,p),p

    def add(self, ref):
        aid,p=ref
        self.s.confirm_attachment_archive(self.s.prepare_attachment_archive(aid,p))

    def remove(self, ref):
        self.s.confirm_attachment_archive_removal(self.s.preview_attachment_archive_removal(ref[0]))

    def stats(self,s=None,kind="project",target=None):
        view=(s or self.s).attachment_handoff(kind,target)
        return (view.registered,view.formal,view.expected,view.added,view.removed)

    def by(self, ref, s=None):
        return {r.id:r for r in (s or self.s).attachment_handoff().rows}[ref[0]]

    def test_same_count_swap_checks_exact_ids_origins_and_unrelated_dirty_edit(self):
        self.add(self.ref); self.add(self.c); self.s.save(self.path)
        self.s.update_project(purpose="updated")
        self.assertEqual(self.by(self.ref).status,"saved")
        self.remove(self.ref); self.add(self.alt)
        self.assertEqual(self.stats(),(3,2,2,1,1))
        self.assertEqual(self.stats(kind="record",target=self.e),(2,1,1,1,1))
        self.assertEqual(self.stats(kind="record",target=self.other),(1,1,1,0,0))
        self.assertEqual([self.by(x).status for x in (self.ref,self.alt,self.c)],["remove","add","saved"])
        with self.assertRaises(ValueError): self.s.prepare_attachment_recovery(self.ref[0])
        before=self.path.read_bytes()
        with patch.object(self.s,"_prepare_file",side_effect=OSError("fixture")):
            with self.assertRaises(OSError): self.s.save()
        self.assertEqual(self.stats(),(3,2,2,1,1))
        self.s.save(self.root/"new.ecl5_17")
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.stats(),(3,2,2,0,0))
        self.assertEqual(self.by(self.ref).status,"external")
        self.assertEqual(self.by(self.alt).status,"saved")
        reader=self.svc("reader")
        reader.open(self.path)
        self.assertEqual(self.by(self.ref,reader).status,"saved")
        self.assertEqual(self.by(self.alt,reader).status,"external")

    def test_new_legacy_copy_and_real_restore_unknown_until_own_formal_save(self):
        self.add(self.ref)
        self.assertEqual(self.s.attachment_handoff().baseline,"new")
        self.assertEqual(self.stats(),(3,None,1,None,None))
        self.assertEqual(self.by(self.ref).status,"save_as")
        self.s.save(self.path)
        self.add(self.alt)
        self.s.autosave()
        peer=self.svc("recover")
        peer.restore(self.s.draft_path)
        self.assertEqual(peer.attachment_handoff().baseline,"recovered")
        self.assertEqual(self.stats(peer),(3,None,2,None,None))
        self.assertEqual(self.by(self.ref,peer).status,"draft")
        with self.assertRaises(ValueError): peer.prepare_attachment_recovery(self.ref[0])
        peer.save(self.root/"recovered.ecl5_17")
        self.assertEqual(self.by(self.ref,peer).status,"saved")
        old=self.svc("old",Workstation516)
        old.save(self.root/"legacy.ecl5_15")
        peer.open_legacy_copy(self.root/"legacy.ecl5_15")
        self.assertEqual(peer.attachment_handoff().baseline,"legacy")
        self.assertEqual(self.stats(peer),(0,None,0,None,None))

    def test_pending_cancel_add_remove_and_draft_never_count_as_publication(self):
        self.s.save(self.path)
        token=self.s.prepare_attachment_archive(*self.ref)
        self.assertIsNotNone(token)
        self.assertEqual(self.stats(),(3,0,0,0,0))
        self.add(self.ref); self.remove(self.ref)
        self.assertEqual(self.stats(),(3,0,0,0,0))
        self.add(self.ref); self.s.save(); self.remove(self.ref); self.s.autosave()
        self.assertEqual(self.stats(),(3,1,0,0,1))
        self.assertFalse(self.s.attachment_archive_state(self.ref[0])["project_saved"])

    def test_projection_never_reads_paths_payload_or_history(self):
        self.add(self.ref); self.s.save(self.path)
        self.ref[1].unlink()
        h = self.s.project["history"]
        class Forbidden:
            def __iter__(self): raise AssertionError("history scanned")
            def __reversed__(self): raise AssertionError("history reversed")
        self.s.project["history"] = Forbidden()
        try:
            with patch.object(Path,"stat",side_effect=AssertionError("file stat")), \
                 patch.object(a,"_verified_bytes",side_effect=AssertionError("decoded")), \
                 patch.object(a,"_pending_removal",side_effect=AssertionError("history")), \
                 patch.object(Path,"open",side_effect=AssertionError("file opened")):
                v = self.s.attachment_handoff()
                row=self.by(self.ref)
                self.assertEqual((row.status, v.formal, v.added),("saved",1,0))
                self.assertFalse(hasattr(row,"archive_b64"))
                self.assertTrue(self.s.attachment_archive_state(row.id)["project_saved"])
                with self.assertRaises(FrozenInstanceError): row.status="external"
                self.assertEqual(self.s.attachment_handoff_token(),v.token)
        finally:
            self.s.project["history"]=h
        self.assertFalse(self.s.dirty)

    def test_conflicting_current_identity_preserves_known_side_and_blocks_bytes(self):
        self.add(self.ref); self.s.save(self.path)
        aid=self.ref[0]
        token=self.s.prepare_attachment_recovery(aid)
        r=self.s.project["extra517"]["attachment_archives"][aid]
        r["digest"]="f"*64
        self.assertEqual(self.by(self.ref).status,"verify")
        self.assertEqual(self.stats(),(3,1,None,None,None))
        self.assertFalse(self.s.attachment_archive_state(aid)["eligible"])
        with self.assertRaises(ValueError): self.s.preview_attachment_archive_removal(aid)
        with self.assertRaises(ValueError): self.s.write_attachment_copy(token,self.root/"copy.txt")
        self.assertFalse((self.root/"copy.txt").exists())

    def test_conflicting_owner_does_not_lose_formal_entry_in_old_scope(self):
        self.add(self.ref); self.s.save(self.path)
        self.s.project["lab52"]["attachments"][self.ref[0]]["target_id"] = self.other
        for scope, key in (("project",None), ("record",self.e), ("record",self.other)):
            summary=self.s.attachment_handoff(scope,key)
            self.assertIsNone(summary.formal)
            self.assertIsNone(summary.expected)
            self.assertIsNone(summary.added)
            self.assertIsNone(summary.removed)
        self.assertEqual(self.by(self.ref).status,"verify")

    def test_old_authorization_does_not_survive_reopen(self):
        self.s.save(self.path)
        token=self.s.prepare_attachment_archive(*self.ref)
        oldtoken=self.s.attachment_handoff_token()
        self.s.open(self.path)
        self.assertNotEqual(self.s.attachment_handoff_token(),oldtoken)
        with self.assertRaises(ValueError): self.s.confirm_attachment_archive(token)
        self.assertEqual(self.stats(),(3,0,0,0,0))

    def test_late_commit_failure_rolls_back_auxiliary_index(self):
        self.s.save(self.path)
        token=self.s.prepare_attachment_archive(*self.ref)
        before=self.s.attachment_handoff()
        with patch.object(a, "validate_attachment_archives", side_effect=ValueError("test")):
            with self.assertRaises(ValueError): self.s.confirm_attachment_archive(token)
        self.assertEqual(self.s.attachment_handoff(),before)
        self.s.confirm_attachment_archive(token)
        self.assertEqual(self.by(self.ref).status,"add")

    def test_id_prefixes_expand_until_unique_within_scope(self):
        d=self.s.project["lab52"]["attachments"]
        p="0123456789a"
        ids=[p+"1"*21,p+"2"*21,"f"*32]
        rows=[dict(d.pop(ref[0]),id=key) for ref,key in zip((self.ref,self.alt,self.c),ids)]
        d.update(zip(ids,rows))
        view=self.s.attachment_handoff()
        self.assertEqual([r.short_id for r in view.rows],[ids[0][:12],ids[1][:12],ids[2][:8]])
