"""Verify local CSV bytes against formal synthetic 5.12 receipts; no data from disk archives."""
from copy import deepcopy
import hashlib
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from electrochem_lab.workstation import comparison_csv_check5121 as check
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates, comparison_status
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import export_comparison
from electrochem_lab.workstation.service5_12 import Workstation512
from test_compare_adapter53 import PARAMS, register_synthetic


class ComparisonCsvCheck5121Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        service = Workstation512(cls.root / "producer")
        cls.addClassCleanup(service.release_drafts)
        service.new("SYN exact saved receipts")
        cls.eids, fit_ids = [], []
        for group, offset in (("A", 1), ("B", 1.75)):
            eid, ids = register_synthetic(service, cls.root, group, offset)
            cls.eids.append(eid)
            batch = next(b["id"] for b in service.lab.list("batch") if b["code"] == "B-" + group)
            service.lab.save("batch", {"status": "已完成"}, batch)
            service.confirm_conditions(eid, mode="actual", values=dict(
                conditions="合成 26 °C", protocol="i-t"), actor="SYN reviewer", reason="SYN fixture only")
            service.analyze(ids, PARAMS)
            fit_ids.append(service.fit(ids)["fit_id"])
        source = CompareSource(service)
        keys = {r["fit_id"]: r["id"] for r in list_candidates(source)}
        cls.snap = build_comparison(source, [keys[f] for f in fit_ids], target_x=2.0)
        cls.notes = {"observation": "SYN exact same notes", "interpretation": "", "next_step": ""}
        cls.entry = [service.save_comparison(cls.snap, cls.notes) for _ in range(2)]
        cls.paths = [cls.root / f"SYN registered {i}.csv" for i in range(2)]
        cls.receipts = [service.write_csv_receipt(service.prepare_csv_receipt(e, cls.snap["digest"]), p)["receipt"]
                        for e, p in zip(cls.entry, cls.paths)]
        cls.ordinary = cls.root / "SYN no receipt.csv"
        export_comparison(cls.ordinary, cls.snap, service=source, notes=cls.notes)
        cls.project = cls.root / "SYN receipt snapshot.ecl5_12"
        service.save(cls.project)
        cls.project_sha = hashlib.sha256(cls.project.read_bytes()).hexdigest()
        cls.goods = cls.paths[0].read_bytes()

    def setUp(self):
        self.folder = self.root / self._testMethodName
        self.folder.mkdir()
        self.s = Workstation512(self.folder / "prefs")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.project)

    def verify(self, path, *, entry=None, receipt=None, cancelled=None):
        return check.verify_saved_csv_file(self.s, self.entry[0] if entry is None else entry,
                                          self.receipts[0]["id"] if receipt is None else receipt,
                                          path, cancelled=cancelled)

    def state(self):
        return deepcopy(self.s.project), self.s.dirty, self.s.generation, self.s._durable_receipt_ids

    def test_moved_renamed_exact_bytes_no_program_or_file_write(self):
        p = self.folder / "同字节 不同名 (SYN).CSV"
        p.write_bytes(self.goods)
        before = self.state()
        with patch.object(self.s, "_change", side_effect=AssertionError("verifier must not write")):
            got = self.verify(p)
        self.assertEqual(got["status"], "match", got)
        self.assertEqual((got["actual_size"], got["actual_sha256"]),
                         (len(self.goods), hashlib.sha256(self.goods).hexdigest()))
        self.assertEqual(got["receipt_id"], self.receipts[0]["id"])
        self.assertNotIn(p.name, str(got))
        self.assertNotIn(str(p), str(got))
        self.assertEqual(self.state(), before)
        self.assertEqual(p.read_bytes(), self.goods)
        self.assertEqual(hashlib.sha256(self.project.read_bytes()).hexdigest(), self.project_sha)

    def test_same_size_changed_byte_and_size_mismatch_without_content_read(self):
        p = self.folder / self.paths[0].name
        changed = self.goods[:64] + bytes([self.goods[64] ^ 1]) + self.goods[65:]
        self.assertEqual(len(changed), len(self.goods))
        p.write_bytes(changed)
        got = self.verify(p)
        self.assertEqual(got["status"], "mismatch", got)
        self.assertEqual(got["actual_sha256"], hashlib.sha256(changed).hexdigest())
        p.write_bytes(changed + b"\r\n")
        with patch.object(check, "_read_fd", side_effect=AssertionError("wrong size must not open")):
            got = self.verify(p)
        self.assertEqual(got["status"], "mismatch", got)
        self.assertIsNone(got["actual_sha256"])
        self.assertEqual(got["actual_size"], len(changed) + 2)

    def test_exact_distinct_entry_same_snapshot_and_old_ordinary_export(self):
        self.assertEqual(self.receipts[0]["snapshot_digest"], self.receipts[1]["snapshot_digest"])
        self.assertNotEqual(self.receipts[0]["entry_id"], self.receipts[1]["entry_id"])
        with patch.object(check, "_read_fd", side_effect=AssertionError("wrong receipt must not open")):
            got = self.verify(self.paths[1], receipt=self.receipts[1]["id"])
        self.assertEqual(got["status"], "unavailable")
        self.assertEqual(self.verify(self.paths[1])["status"], "mismatch")
        self.assertEqual(self.verify(self.ordinary)["status"], "mismatch")
        self.assertEqual(self.verify(self.paths[1], entry=self.entry[1],
                                     receipt=self.receipts[1]["id"])["status"], "match")

    def test_in_memory_receipt_draft_and_other_project_do_not_open_csv(self):
        path = self.folder / "SYN unsaved output.csv"
        result = self.s.write_csv_receipt(self.s.prepare_csv_receipt(self.entry[0], self.snap["digest"]), path)
        receipt = result["receipt"]
        self.assertFalse(result["project_saved"])
        with patch.object(check, "_read_fd", side_effect=AssertionError("not formally saved")):
            self.assertEqual(self.verify(path, receipt=receipt["id"])["status"], "unavailable")
            self.s.autosave()
            self.assertEqual(self.verify(path, receipt=receipt["id"])["status"], "unavailable")
            self.s.new("Separate project")
            self.assertEqual(self.verify(self.paths[0])["status"], "unavailable")

    def test_historical_receipt_verifies_without_reviving_current_export(self):
        self.s.update_experiment(self.eids[0], analyte="SYN changed analyte excludes historic entry")
        before = self.state()
        self.assertFalse(comparison_status(CompareSource(self.s), self.snap)["publishable"])
        self.assertEqual(self.verify(self.paths[0])["status"], "match")
        with self.assertRaises(ValueError):
            self.s.prepare_csv_receipt(self.entry[0], self.snap["digest"])
        self.assertEqual(self.state(), before)

    def test_no_file_read_when_path_invalid_missing_or_reparse_before_open(self):
        p = self.paths[0]
        original_lstat = Path.lstat

        def replaced_with_reparse(q):
            if q == p:
                return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original_lstat(q)

        with patch.object(check, "_read_fd", side_effect=AssertionError("unsafe path must not open")):
            for path in (self.folder / "missing.csv", self.folder / "other.txt", r"\\SYN-do-not-contact\share\local.csv"):
                got = self.verify(path)
                self.assertEqual(got["status"], "unavailable", got)
                self.assertIsNone(got["actual_sha256"])
            with patch.object(Path, "lstat", replaced_with_reparse):
                self.assertEqual(self.verify(p)["status"], "unavailable")
        with patch.object(check, "_read_fd", side_effect=PermissionError("SYN unavailable")):
            got = self.verify(p)
        self.assertEqual(got["status"], "unavailable")
        self.assertNotIn("SYN unavailable", str(got))

    def test_growth_during_real_read_and_project_change_return_no_fingerprint(self):
        p = self.folder / "SYN selected during check.csv"
        p.write_bytes(self.goods)
        real_read = check.os.read

        def change(fd, n):
            chunk = real_read(fd, n)
            if n > 1:
                with p.open("ab") as out:
                    out.write(b"changed during check")
            return chunk

        with patch.object(check.os, "read", side_effect=change):
            got = self.verify(p)
        self.assertEqual(got["status"], "unavailable", got)
        self.assertIsNone(got["actual_sha256"])
        measure = check._measure

        def edit(*args):
            measured = measure(*args)
            self.s.update_project(name="SYN changed edit generation")
            return measured

        with patch.object(check, "_measure", side_effect=edit):
            got = self.verify(self.paths[0])
        self.assertEqual(got["status"], "unavailable", got)
        self.assertIsNone(got["actual_sha256"])

    def test_explicit_absolute_pathlike_is_resolved_once(self):
        calls = []

        class Selection:
            def __fspath__(self):
                calls.append(True)
                return str(self_path if len(calls) == 1 else other_path)

        self_path, other_path = self.paths
        self.assertEqual(self.verify(Selection())["status"], "match")
        self.assertEqual(calls, [True])
        with patch.object(check, "_ordinary", side_effect=AssertionError("relative paths not inspected")):
            self.assertEqual(self.verify(self_path.name)["status"], "unavailable")

    @skipUnless(check.os.name == "nt", "Windows native sharing and device namespace")
    def test_alias_or_redirected_drive_is_refused_before_walking(self):
        path = self.paths[0]
        self.assertRegex(check._windows_device(path).casefold(), r"^\\device\\harddiskvolume[0-9]+$")
        with patch.object(check, "_ordinary", side_effect=AssertionError("invalid drive path walked")):
            with patch.object(check, "_windows_device", return_value=r"\??\E:\fixture-alias"):
                self.assertEqual(self.verify(path)["status"], "unavailable")
            with patch.object(check, "_windows_drive_type", return_value=4):
                self.assertEqual(self.verify(path)["status"], "unavailable")

    @skipUnless(check.os.name == "nt", "Windows native sharing")
    def test_real_open_write_handle_blocks_hash_without_claiming_mismatch(self):
        path = self.folder / "SYN same bytes being edited.csv"
        path.write_bytes(self.goods)
        with path.open("ab"), patch.object(check.os, "read", side_effect=AssertionError("writer active")):
            result = self.verify(path)
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["actual_sha256"])
        self.assertEqual(self.verify(path)["status"], "match")

    def test_cancel_before_open_and_while_hashing_returns_no_fingerprint(self):
        p = self.paths[0]
        with patch.object(check, "_read_fd", side_effect=AssertionError("cancel before opening")):
            self.assertEqual(self.verify(p, cancelled=lambda: True)["status"], "cancelled")
        events = []
        real_read = check.os.read

        def read(fd, n):
            events.append(n)
            return real_read(fd, n)

        with patch.object(check, "_BLOCK", 128), patch.object(check.os, "read", side_effect=read):
            got = self.verify(p, cancelled=lambda: len(events) > 0)
        self.assertEqual(got["status"], "cancelled", got)
        self.assertIsNone(got["actual_size"])
        self.assertIsNone(got["actual_sha256"])
        self.assertEqual(events, [128])
