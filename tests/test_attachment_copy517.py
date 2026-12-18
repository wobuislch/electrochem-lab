"""Synthetic physical I/O tests. Scientific/formal authority is tested in its own module."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from threading import RLock
from types import ModuleType, SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from electrochem_lab.workstation import attachment_copy517 as copy


def _minimal_pdf():
    """Small synthetic PDF with correct byte offsets; opaque for production."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 10 10] >>",
    ]
    out = b"%PDF-1.4\r\n"
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\r\n".encode() + obj + b"\r\nendobj\r\n"
    xref = len(out)
    out += b"xref\r\n0 4\r\n0000000000 65535 f\r\n"
    out += b"".join(f"{n:010d} 00000 n\r\n".encode() for n in offsets)
    out += b"trailer\r\n<< /Size 4 /Root 1 0 R >>\r\nstartxref\r\n"
    return out + str(xref).encode() + b"\r\n%%EOF\r\n"


def _evidence(blob, suffix):
    return dict(suffix=suffix,size=len(blob),sha256=sha256(blob).hexdigest())


class AttachmentCopyTests(TestCase):
    def setUp(self):
        super().setUp()
        t = TemporaryDirectory(prefix="SYN-attachment-copy517-")
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.txt = b"\xef\xbb\xbfSYN first\r\nSYN second\r\n"
        self.pdf = _minimal_pdf()
        self.old_place = self.folder / "SYN removed original.txt"
        self.relinked = self.folder / "SYN no longer attached.txt"
        self.detached = self.folder / "SYN detached older.txt"
        expected = _evidence(self.txt,".txt")
        self.service = SimpleNamespace(
            _lock=RLock(), path=self.folder/"SYN formal.ecl5_17",
            draft_path=self.folder/"SYN only draft.recovery", _recovered=None,
            project={"datasets":[],"lab52":{"figures":{},"run_links":{},"attachments":{
                "selected":{"path":str(self.relinked),"original_path":str(self.old_place),
                            "relocations":[{"path":str(self.relinked)}], **expected}}},
                "history":[{"event":"解除附件关联","protected_paths":[str(self.detached)]}]},
        )
        self.token = {"selection":"SYN expected opaque formal token"}
        self.record = {"id":"SYN frozen record","attachment_id":"selected",**expected}
        self.resolve = Mock(return_value=(self.record,self.txt))
        module_name = "electrochem_lab.workstation.attachment_archive517"
        module = ModuleType(module_name)
        module.resolve_attachment_recovery = self.resolve
        # These tests isolate disk behavior. They do not manufacture or test
        # the real service's formal archive/selection authority.
        swapped = patch.dict(sys.modules,{module_name:module})
        swapped.start()
        self.addCleanup(swapped.stop)

    def _owned_temp_files(self):
        return sorted(self.folder.glob(".ecl-attachment-copy-*.part"))

    def test_txt_pdf_roundtrip_selected_once_preserves_bytes_not_names(self):
        for filename, payload in [("SYN trial \u4e2d\u6587 (native).TXT",self.txt),
                                  ("SYN trial.PDF",self.pdf)]:
            source = self.folder/filename
            source.write_bytes(payload)
            condition = _evidence(payload,source.suffix.lower())
            with patch.object(copy,"_read_fd",wraps=copy._read_fd) as opened:
                actual = copy.read_attachment_candidate(source,**condition)
            self.assertEqual(actual,payload)
            opened.assert_called_once_with(source)
            self.assertEqual(source.read_bytes(),payload)
            self.assertEqual(copy.validate_attachment_bytes(payload,**condition),payload)

    def test_unsupported_bad_text_pdf_and_exact_mismatched_hash(self):
        for suffix,payload in ((".pdf",b"SYN fake PDF"),(".pdf",b"%PDF-1.8\n"),
                               (".txt",b"SYN\x00 binary"),(".txt",b"\xffSYN"),
                               (".docx",b"PK\x03\x04"),(".txt",b"")):
            with self.subTest(suffix=suffix,payload=payload):
                with self.assertRaises(ValueError):
                    copy.validate_attachment_bytes(payload, **_evidence(payload,suffix))
        source = self.folder/"SYN duplicate.txt"
        source.write_bytes(self.txt.replace(b"first",b"other"))
        self.assertEqual(source.stat().st_size,len(self.txt))
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            copy.read_attachment_candidate(source,**_evidence(self.txt,".txt"))
        self.assertEqual(source.read_bytes(),self.txt.replace(b"first",b"other"))

    def test_wrong_size_and_wide_registration_no_payload_and_exact_budget(self):
        source = self.folder/"SYN capacity.txt"
        source.write_bytes(b"x"*(copy.MAX_ATTACHMENT_BYTES+1))
        for invalid_size in (True, copy.MAX_ATTACHMENT_BYTES+1, copy.MAX_ATTACHMENT_BYTES):
            with patch.object(copy,"_read_fd",side_effect=AssertionError("size gate was bypassed")):
                with self.assertRaises(ValueError):
                    copy.read_attachment_candidate(source,suffix=".txt",size=invalid_size,sha256="0"*64)
        payload=b"x"*copy.MAX_ATTACHMENT_BYTES
        source.write_bytes(payload)
        calls=[]
        actual_read=os.read

        def observed(fd, amount):
            calls.append(amount)
            return actual_read(fd,amount)

        with patch.object(copy.os,"read",side_effect=observed):
            self.assertEqual(copy.read_attachment_candidate(source,**_evidence(payload,".txt")),payload)
        self.assertEqual(sum(calls),copy.MAX_ATTACHMENT_BYTES)

    def test_copy_only_reads_internal_staged_bytes_keeps_project_unchanged(self):
        out = self.folder/"SYN restored \u4e2d\u6587.txt"
        p_before = deepcopy(self.service.project)
        self.assertFalse(self.old_place.exists())
        with patch.object(copy,"_read_fd",wraps=copy._read_fd) as opened:
            result = copy.write_attachment_copy(self.service,self.token,out)
        self.assertEqual(result,dict(bytes=len(self.txt),sha256=sha256(self.txt).hexdigest()))
        self.assertEqual(self.service.project,p_before)
        self.assertEqual(out.read_bytes(),self.txt)
        self.assertNotIn(out.name,str(result))
        self.assertEqual(self.resolve.call_count,2)
        opened.assert_called_once()
        self.assertTrue(opened.call_args.args[0].name.startswith(".ecl-attachment-copy-"))
        self.assertFalse(self._owned_temp_files())
        self.assertFalse(self.old_place.exists())

    def test_pdf_copy_keeps_format_and_refuses_renaming_to_other_type(self):
        self.resolve.return_value = (dict(id="SYN PDF attachment",**_evidence(self.pdf,".pdf")),self.pdf)
        wrong = self.folder/"SYN invented.txt"
        good = wrong.with_suffix(".PDF")
        with self.assertRaisesRegex(ValueError,"后缀"):
            copy.write_attachment_copy(self.service,self.token,wrong)
        self.assertFalse(wrong.exists())
        copy.write_attachment_copy(self.service,self.token,good)
        self.assertEqual(good.read_bytes(),self.pdf)

    def test_absent_protected_paths_active_original_relinked_and_detached(self):
        target = self.folder/"SYN already exists.txt"
        target.write_bytes(b"unrelated user file")
        frozen_raw_source = self.folder/"SYN historical raw instrument.txt"
        self.service.project["lab52"]["run_links"]["old"] = {
            "inputs":[{"source":{"path":str(frozen_raw_source)}}]}
        self.service.project["lab52"]["figures"]["prev"] = {
            "path":str(self.folder/"SYN historical export.txt")}
        self.service.draft_path = self.folder/"SYN exact protected draft.txt"
        paths = (self.old_place,self.relinked,self.detached,frozen_raw_source,target,
                 self.service.draft_path,self.folder/"SYN historical export.txt",
                 self.folder/"SYN does not exist folder"/"new.txt")
        with patch.object(copy,"_publish_new",side_effect=AssertionError("protected target publish")):
            for out in paths:
                with self.subTest(out=out),self.assertRaises(ValueError):
                    copy.write_attachment_copy(self.service,self.token,out)
        self.assertEqual(target.read_bytes(),b"unrelated user file")
        self.assertTrue(all(not p.exists() for p in paths if p!=target))
        self.assertFalse(self._owned_temp_files())

    def test_during_stage_authority_change_never_exposes_partial_payload(self):
        out = self.folder/"SYN not published.txt"
        self.resolve.side_effect = [(self.record,self.txt),ValueError("SYN stale token")]
        with self.assertRaisesRegex(ValueError,"stale"):
            copy.write_attachment_copy(self.service,self.token,out)
        self.assertFalse(out.exists())
        self.assertFalse(self._owned_temp_files())

    def test_staged_mismatch_and_last_instant_atomic_collision(self):
        out = self.folder/"SYN winner.txt"
        with patch.object(copy,"_read_exact",return_value=(b"not own bytes",())):
            with self.assertRaisesRegex(ValueError,"暂存"):
                copy.write_attachment_copy(self.service,self.token,out)
        self.assertFalse(out.exists())
        self.assertFalse(self._owned_temp_files())
        publish = copy._publish_new

        def racing_target(temp,target):
            self.assertEqual(target,out)
            target.write_bytes(b"SYN unrelated winner")
            return publish(temp,target)

        with patch.object(copy,"_publish_new",side_effect=racing_target):
            with self.assertRaises(FileExistsError):
                copy.write_attachment_copy(self.service,self.token,out)
        self.assertEqual(out.read_bytes(),b"SYN unrelated winner")
        self.assertFalse(self._owned_temp_files())

    @skipUnless(os.name=="nt","Win32 root and read-sharing rules")
    def test_real_active_writer_and_nonlocal_lexical_paths(self):
        source = self.folder/"SYN being edited.txt"
        source.write_bytes(self.txt)
        with source.open("r+b"):
            with self.assertRaises(ValueError):
                copy.read_attachment_candidate(source,**_evidence(self.txt,".txt"))
        for alias in (source.with_name("SYN ADS:stream.txt"),r"\\localhost\SYN-never-open\other.txt",
                      r"\\?\C:\SYN no access\other.txt",r"C:relative.txt",
                      self.folder/"SYN missing"/".."/source.name):
            with self.subTest(alias=alias), \
                 patch.object(copy,"_read_fd",side_effect=AssertionError("alias payload read")):
                with self.assertRaises(ValueError):
                    copy.read_attachment_candidate(alias,**_evidence(self.txt,".txt"))
                with self.assertRaises(ValueError):
                    copy.write_attachment_copy(self.service,self.token,alias)

    @skipUnless(os.name=="nt","Windows static NTFS reparse point")
    def test_static_junction_rejected_on_read_and_output(self):
        real = self.folder/"SYN ordinary directory"
        real.mkdir()
        source=real/"SYN contents.txt"
        source.write_bytes(self.txt)
        link=self.folder/"SYN static junction"
        made=run([os.environ.get("ComSpec","cmd.exe"),"/d","/c","mklink","/J",str(link),str(real)],
                 capture_output=True)
        if made.returncode:
            self.skipTest("this test directory does not support junctions")
        self.addCleanup(link.rmdir)
        with patch.object(copy,"_read_fd",side_effect=AssertionError("junction payload read")):
            with self.assertRaises(ValueError):
                copy.read_attachment_candidate(link/source.name,**_evidence(self.txt,".txt"))
            with self.assertRaises(ValueError):
                copy.write_attachment_copy(self.service,self.token,link/"SYN would write.txt")
        self.assertEqual(source.read_bytes(),self.txt)
        self.assertFalse((real/"SYN would write.txt").exists())

