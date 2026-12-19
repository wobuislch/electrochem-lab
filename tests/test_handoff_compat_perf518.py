"""Small offline gates for the 5.18 matrix. Full three-process/256-row timing lives in tools."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from electrochem_lab.workstation.service5_17 import Workstation517
from electrochem_lab.workstation.service5_18 import Workstation518
from electrochem_lab.workstation import attachment_archive517 as archive
from electrochem_lab.workstation.lab_trace import LabTrace


class NoScan(list):
    def __iter__(self):
        raise AssertionError("summary must not traverse correction history")
    def __reversed__(self):
        raise AssertionError("do not reverse-scan each attachment")
    def __getitem__(self,k):
        raise AssertionError("no indexed history dereferencing")


class HandoffCompatibility518(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(prefix="ecl518-synthetic-compat-")
        self.addCleanup(tmp.cleanup); self.root=Path(tmp.name)
    def service(self,cls,where):
        s=cls(self.root/where)
        self.addCleanup(s.release_drafts)
        return s
    def test_full_source_roundtrip_no_upgrade_and_no_rewrite_of_former_file(self):
        old=self.service(Workstation517,"old-author")
        old.new("SYN compatibility"); record=old.add_experiment("SYN compiled record")
        path=self.root/"one.txt"; payload=b"\xef\xbb\xbfSYN\r\n";path.write_bytes(payload)
        key=LabTrace(old).attach('record',record,path)
        old.confirm_attachment_archive(old.prepare_attachment_archive(key,path))
        one=self.root/"as 517.ecl5_17"; two=self.root/"as 518.ecl5_17"
        old.save(one); before=sha256(one.read_bytes()).digest()
        path.rename(self.root/'original unplugged.txt')
        new=self.service(Workstation518,"new-reader");new.open(one)
        self.assertEqual((new.suffix,new.format_id),(old.suffix,old.format_id))
        ready=new.attachment_handoff('record',record)
        self.assertEqual((ready.registered,ready.formal,ready.expected,ready.rows[0].status),(1,1,1,'saved'))
        self.assertFalse(new.dirty)
        new.save(two)
        back=self.service(Workstation517,"old-reader");back.open(two)
        self.assertEqual(back.project['extra517'],old.project['extra517'])
        dest=self.root/'result.txt';back.write_attachment_copy(back.prepare_attachment_recovery(key),dest)
        self.assertEqual(dest.read_bytes(),payload)
        self.assertEqual(sha256(one.read_bytes()).digest(),before)
    def test_summary_and_idle_token_do_not_scan_history_or_decode_archive(self):
        s=self.service(Workstation518,"app");s.new("SYN");eid=s.add_experiment("SYN record")
        donor=self.root/"SYN.txt";donor.write_bytes(b"SYN dry fixture")
        aid=LabTrace(s).attach('record',eid,donor)
        s.confirm_attachment_archive(s.prepare_attachment_archive(aid,donor))
        s.save(self.root/'SYN.ecl5_17')
        raw_history=s.project['history']
        with patch.object(archive,'_verified_bytes',side_effect=AssertionError("summary decoded payload")), \
             patch.object(archive,'_pending_removal',side_effect=AssertionError("per-row history check")), \
             patch('electrochem_lab.workstation.lab_trace._fingerprint',side_effect=AssertionError("summary read external source")):
            try:
                s.project['history']=NoScan(raw_history)
                generation=s.generation
                tokens=[s.attachment_handoff_token() for _ in range(24)]
                self.assertTrue(all(t==tokens[0] for t in tokens))
                for _ in range(4):
                    out=s.attachment_handoff()
                    self.assertEqual((out.formal,out.expected,out.rows[0].id),(1,1,aid))
                self.assertEqual(s.generation,generation);self.assertFalse(s.dirty)
            finally:
                s.project['history']=raw_history
