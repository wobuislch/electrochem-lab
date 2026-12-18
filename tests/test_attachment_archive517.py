"""Native 5.17 exact record attachment archive coverage; synthetic bytes only."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.workstation import attachment_archive517 as archive
from electrochem_lab.workstation import attachment_copy517 as copying
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.service5_16 import Workstation516
from electrochem_lab.workstation.service5_17 import Workstation517


_ONE = b"\xef\xbb\xbfSYN lab context: A\r\nsecond line\r\n"
_TWO = _ONE.replace(b"context: A", b"context: B")


class AttachmentArchive517Tests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.s = self.service("primary")
        self.s.new("SYN test, no research")
        self.record = self.s.add_experiment("SYN record")
        self.elsewhere = self.s.add_experiment("Another synthetic record")
        self.original = self.file("A", "同名.txt", _ONE)
        self.other = self.file("B", "同名.txt", _TWO)
        self.a = LabTrace(self.s).attach("record", self.record, self.original)
        self.b = LabTrace(self.s).attach("record", self.record, self.other)
        self.formal = self.base / "formal.ecl5_17"
        self.s.save(self.formal)

    def service(self, name, cls=Workstation517):
        svc = cls(self.base / name)
        self.addCleanup(svc.release_drafts)
        return svc

    def file(self, folder, name, data):
        directory = self.base / folder
        directory.mkdir(exist_ok=True)
        result = directory / name
        result.write_bytes(data)
        return result

    def snapshots(self, s=None):
        s = s or self.s
        return deepcopy(s.project), s.generation, s.dirty, s._durable_attachment_archives

    def capture(self):
        return self.s.confirm_attachment_archive(self.s.prepare_attachment_archive(self.a, self.original))

    def test_exact_archive_moves_and_reads_only_the_selected_archived_payload(self):
        before = deepcopy(self.s.project)
        form_sha = sha256(self.formal.read_bytes()).hexdigest()
        self.assertEqual(self.s.attachment_archive_state(self.a)["state"], "external_only")
        same_size = len(_ONE) == len(_TWO)
        self.assertTrue(same_size)
        with self.assertRaises(ValueError):
            self.s.prepare_attachment_archive(self.a, self.other)
        self.assertEqual(before, self.s.project)
        token = self.s.prepare_attachment_archive(self.a, self.original)
        self.assertEqual(self.s.project, before)
        self.assertEqual(token["sha256"], sha256(_ONE).hexdigest())
        self.assertEqual(token["record_id"], self.record)
        receipt = self.s.confirm_attachment_archive(token)
        self.assertEqual(receipt["state"], "pending")
        self.assertFalse(receipt["project_saved"])
        self.assertEqual(receipt["archive"]["attachment_id"], self.a)
        self.assertNotIn("archive_b64", receipt["archive"])
        self.assertEqual(self.s.project["lab52"], before["lab52"])
        for key in ("datasets", "results", "workflows", "experiments"):
            self.assertEqual(self.s.project[key], before[key])
        self.assertEqual(form_sha, sha256(self.formal.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            self.s.prepare_attachment_recovery(self.a)
        self.s.save()
        saved = self.formal.read_bytes()
        other_folder = self.file("移动后的新工程目录", "新 工程.ecl5_17", saved)
        original_moved = self.original.with_name("已隔离.txt")
        self.original.rename(original_moved)
        self.other.rename(self.other.with_name("已隔离另件.txt"))
        moved = self.service("cold")
        moved.open(other_folder)
        self.assertEqual(LabTrace(moved).verify(self.a), "missing")
        self.assertEqual(moved.attachment_archive_state(self.b)["state"], "external_only")
        with self.assertRaises(ValueError):
            moved.prepare_attachment_recovery(self.b)
        before = self.snapshots(moved)
        dst = other_folder.with_suffix(".txt")
        auth = moved.prepare_attachment_recovery(self.a)
        with patch.object(copying, "read_attachment_candidate", side_effect=AssertionError("external IO")):
            moved.write_attachment_copy(auth, dst)
        self.assertEqual(dst.read_bytes(), _ONE)
        self.assertEqual(original_moved.read_bytes(), _ONE)
        self.assertEqual(self.snapshots(moved), before)
        self.assertEqual(other_folder.read_bytes(), saved)

    def test_cancel_and_same_project_reopen_and_cross_window_do_not_write(self):
        before = self.snapshots()
        token = self.s.prepare_attachment_archive(self.a, self.original)
        self.assertEqual(before, self.snapshots())
        peer = self.service("peer")
        peer.open(self.formal)
        peer_before = self.snapshots(peer)
        with self.assertRaises(ValueError):
            peer.confirm_attachment_archive(token)
        self.assertEqual(peer_before, self.snapshots(peer))
        self.s.open(self.formal)
        after = self.snapshots()
        with self.assertRaises(ValueError):
            self.s.confirm_attachment_archive(token)
        self.assertEqual(after, self.snapshots())

    def test_confirm_uses_validated_frozen_bytes_and_refuses_token_or_payload_change(self):
        token = self.s.prepare_attachment_archive(self.a, self.original)
        before = self.snapshots()
        with self.assertRaises(ValueError):
            self.s.confirm_attachment_archive(dict(token, attachment_id=self.b, sha256=sha256(_TWO).hexdigest()))
        with self.assertRaises(ValueError):
            self.s.confirm_attachment_archive(dict(token, payload=_TWO))
        self.assertEqual(before, self.snapshots())
        self.original.write_bytes(_TWO)
        with patch.object(copying, "read_attachment_candidate", side_effect=AssertionError("unexpected reread")):
            self.s.confirm_attachment_archive(token)
        self.assertEqual(self.original.read_bytes(), _TWO)
        with self.assertRaises(ValueError):
            self.s.prepare_attachment_archive(self.a, self.original)
        self.s.save()
        self.assertEqual(LabTrace(self.s).verify(self.a), "changed")
        self.s.write_attachment_copy(self.s.prepare_attachment_recovery(self.a), self.base / "retrieved.txt")
        self.assertEqual((self.base / "retrieved.txt").read_bytes(), _ONE)

    def test_removal_is_explicit_and_old_formal_copy_is_not_deleted(self):
        self.capture()
        self.s.save()
        old = self.file("old", "independent.ecl5_17", self.formal.read_bytes())
        archive_auth = self.s.prepare_attachment_recovery(self.a)
        before = self.snapshots()
        remove = self.s.preview_attachment_archive_removal(self.a)
        self.assertEqual(before, self.snapshots())
        with self.assertRaises(ValueError):
            self.s.confirm_attachment_archive_removal(dict(remove, attachment_id=self.b))
        state = self.s.confirm_attachment_archive_removal(remove)
        self.assertTrue(state["removal_pending"])
        self.assertFalse(state["project_saved"])
        self.assertEqual(state["state"], "external_only")
        self.assertEqual(before[0]["lab52"], self.s.project["lab52"])
        with self.assertRaises(ValueError):
            self.s.write_attachment_copy(archive_auth, self.base / "not-created.txt")
        self.assertFalse((self.base / "not-created.txt").exists())
        self.s.save()
        self.assertFalse(self.s.attachment_archive_state(self.a)["removal_pending"])
        self.s.open(self.formal)
        with self.assertRaises(ValueError):
            self.s.prepare_attachment_recovery(self.a)
        peer = self.service("older")
        peer.open(old)
        self.assertTrue(peer.attachment_archive_state(self.a)["project_saved"])
        self.capture()  # a new event after formal remove, not the old archive ID
        self.assertNotEqual(peer.attachment_archive_state(self.a)["archive"]["id"],
                            self.s.attachment_archive_state(self.a)["archive"]["id"])
        self.assertEqual(self.original.read_bytes(), _ONE)

    def test_mutation_rollback_and_stage_capacity_do_not_save_or_alter_state(self):
        token = self.s.prepare_attachment_archive(self.a, self.original)
        before = self.snapshots()
        with patch.object(core, "MAX_PROJECT_BYTES", 32):
            with self.assertRaisesRegex(ValueError, "256 MiB"):
                self.s.confirm_attachment_archive(token)
        self.assertEqual(before, self.snapshots())
        old_change = self.s._change
        def broken_change(*args, **kwargs):
            old_change(*args, **kwargs)
            raise RuntimeError("synthetic late mutation failure")
        with patch.object(self.s, "_change", side_effect=broken_change):
            with self.assertRaises(RuntimeError):
                self.s.confirm_attachment_archive(token)
        self.assertEqual(before, self.snapshots())
        self.s.confirm_attachment_archive(token)
        self.assertTrue(self.s.dirty)
        self.assertEqual(self.s.generation, before[1]+1)

    def test_broken_formal_save_and_autosave_stay_distinct(self):
        self.capture()
        with patch.object(self.s, "_prepare_file", side_effect=OSError("synthetic disk write failure")):
            with self.assertRaises(OSError):
                self.s.save()
        self.assertFalse(self.s.attachment_archive_state(self.a)["project_saved"])
        self.s.autosave()
        self.assertTrue(self.s.draft_path.is_file())
        self.assertEqual(self.s.attachment_archive_state(self.a)["state"], "pending")
        with self.assertRaises(ValueError):
            self.s.prepare_attachment_recovery(self.a)
        recovered = self.s._read_checked(self.s.draft_path, True)
        self.assertEqual(recovered["extra517"]["attachment_archives"][self.a]["sha256"], sha256(_ONE).hexdigest())
        self.s.save()
        self.assertTrue(self.s.attachment_archive_state(self.a)["project_saved"])

    def test_tamper_bytes_target_marker_and_unmatched_marker_fail(self):
        self.capture()
        archive.validate_attachment_archives(self.s.project)
        for alteration in ("bad_b64", "equal_sized_payload", "wrong_owner", "missing_marker", "missing_row"):
            forged = deepcopy(self.s.project)
            item = forged["extra517"]["attachment_archives"][self.a]
            if alteration == "bad_b64":
                item["archive_b64"] = "!" * len(item["archive_b64"])
            elif alteration == "equal_sized_payload":
                from base64 import b64encode
                item["archive_b64"] = b64encode(_TWO).decode("ascii")
            elif alteration == "wrong_owner":
                # A legit different record is not the original external attachment owner.
                item["record_id"] = self.elsewhere
                item["digest"] = archive._archive_digest(item)
                forged["history"][-1].update(archive._marker_fields(item))
            elif alteration == "missing_marker":
                forged["history"].pop()
            elif alteration == "missing_row":
                forged["extra517"]["attachment_archives"].clear()
            with self.subTest(alteration=alteration), self.assertRaises(ValueError):
                archive.validate_attachment_archives(forged)

    def test_limits_and_nonrecord_data_refuse_before_any_candidate_read(self):
        sample = self.s.lab.save("sample", {"code":"SYN01", "name":"SYN sample"})
        attachment_sample = LabTrace(self.s).attach("sample", sample, self.original)
        with patch.object(copying, "read_attachment_candidate", side_effect=AssertionError("read despite rejection")):
            with self.assertRaises(ValueError):
                self.s.prepare_attachment_archive(attachment_sample, self.original)
            with patch.object(archive, "MAX_ATTACHMENT_BYTES", len(_ONE)-1):
                with self.assertRaises(ValueError):
                    self.s.prepare_attachment_archive(self.a, self.original)
            with patch.object(archive, "MAX_ARCHIVE_COUNT", 0):
                with self.assertRaises(ValueError):
                    self.s.prepare_attachment_archive(self.a, self.original)
            with patch.object(archive, "MAX_ARCHIVE_BYTES", len(_ONE)-1):
                with self.assertRaises(ValueError):
                    self.s.prepare_attachment_archive(self.a, self.original)

    def test_legacy_project_is_readonly_and_receives_no_automatic_archive(self):
        old = self.service("legacy", Workstation516)
        old_id = old.add_experiment("SYN legacy record")
        old_aid = LabTrace(old).attach("record", old_id, self.original)
        old_file = self.base / "legacy.ecl5_15"
        old.save(old_file)
        signature = sha256(old_file.read_bytes()).hexdigest()
        self.s.open_legacy_copy(old_file)
        self.assertEqual(self.s.attachment_archive_state(old_aid)["state"], "external_only")
        self.assertEqual(self.s.project["extra517"]["attachment_archives"], {})
        self.assertIsNone(self.s.path)
        self.s.save(self.base / "copied.ecl5_17")
        self.assertEqual(sha256(old_file.read_bytes()).hexdigest(), signature)
        self.assertEqual(core.load_project(old_file)["lab52"]["attachments"][old_aid]["target_id"], old_id)

