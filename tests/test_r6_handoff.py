"""F02 conditions on isolated, native-written synthetic archives."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import zipfile

from electrochem_lab.v60 import r6_handoff as h
from electrochem_lab.workstation import attachment_copy517 as attachment
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.raw_export import _publish_new
from electrochem_lab.workstation.service5_20 import Workstation520

TXT=b"\xef\xbb\xbfSYN acquisition context\r\nControlled comparison.\r\n"
OTHER=TXT.replace(b"Controlled",b"Alternative")
PRIVATE=b"SYN only: a fake address E:\\Users\\SYN-PRIVATE\\lab-note.txt \r\n"

class OfflineSynthetic(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(prefix="syn-f02-")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.s=self.make("local prefs")
        self.s.new("SYN fixture private-name sentinel")
        self.record=self.s.add_experiment("SYN exact experiment")
        self.a_path,self.a=self.note("甲","相同 文件.txt",TXT)
        self.b_path,self.b=self.note("乙","相同 文件.txt",OTHER)
        self.ext,self.x=self.note("外部","未复制.txt",b"SYN never studied\n")
        self.archive(self.a,self.a_path);self.archive(self.b,self.b_path)
        self.doc=self.root/"SYN label never serialize.ecl5_17"
        self.s.save(self.doc)
        self.api=h.OfflineHandoff(self.s)
        self.dest=self.root/"中文 空格"
        self.dest.mkdir()
        self.z=self.dest/"single review.zip"

    def make(self, sub):
        s=Workstation520(self.root/sub)
        self.addCleanup(s.release_drafts)
        return s

    def note(self, parent, name, raw):
        directory=self.root/parent;directory.mkdir(exist_ok=True)
        path=directory/name;path.write_bytes(raw)
        aid=LabTrace(self.s).attach("record",self.record,path)
        return path,aid

    def archive(self,aid,raw):
        self.s.confirm_attachment_archive(self.s.prepare_attachment_archive(aid,raw))

    def choice(self,aid,api=None):
        api=api or self.api
        r,=tuple(t for t in api.inventory().rows if getattr(t.key,"attachment_id",t.key)==aid)
        return h.HandoffChoice(r)

    def approvals(self,p):
        return tuple(h.ReviewConsent(x.review_key,x.sha256,x.size,True) for x in p.items)

    def check_published(self,payload):
        data=self.z.read_bytes()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names=["README.txt","manifest.json",*[f"items/item-{i:03d}{fmt}" for i,(fmt,raw) in enumerate(payload,1)]]
            self.assertEqual(z.namelist(),names)
            self.assertIsNone(z.testzip())
            for info in z.infolist():
                self.assertEqual(info.compress_type,zipfile.ZIP_STORED)
            m=json.loads(z.read("manifest.json"))
            self.assertEqual(set(m),{"schema","items"})
            self.assertEqual(len(m["items"]),len(payload))
            for row,(_,raw) in zip(m["items"],payload,strict=True):
                self.assertEqual(set(row),{"source","member","alias","format","bytes","sha256","status"})
                self.assertEqual(z.read(row["member"]),raw)
                self.assertEqual(row["bytes"],len(raw))
                self.assertEqual(row["sha256"],sha256(raw).hexdigest())
            joined=(z.read("README.txt")+z.read("manifest.json")).decode("utf8")
            for private in (self.doc.name,str(self.a_path),self.a_path.name,self.a,self.b,self.record,
                            self.s.project["id"],self.s.project["name"],"draft","archives_b64"):
                self.assertNotIn(private,joined)
        return sha256(data).hexdigest()

    def test_exact_selected_only_also_verifies_after_offline_move(self):
        original=self.doc.read_bytes()
        moved=self.a_path.with_name("Moved real synthetic text.txt")
        self.a_path.rename(moved)
        self.ext.unlink() # this known fixture case is not a default external availability assertion
        with patch.object(attachment,"read_attachment_candidate",side_effect=AssertionError("unexpected old external open")):
            inv=self.api.inventory()
            rs={getattr(r.key,"attachment_id",r.key):r for r in inv.rows}
            self.assertEqual(rs[self.x].status,"external")
            self.assertIn("未核",rs[self.x].reason)
            self.assertFalse(rs[self.x].selectable)
            p=self.api.prepare((self.choice(self.a),),self.z)
            self.assertEqual(self.api.review_bytes(p,p.items[0].review_key),TXT)
            self.assertFalse(self.z.exists());self.assertFalse(list(self.dest.glob("*.part")))
            report=self.api.publish(p,self.approvals(p))
        self.assertEqual(report.sha256,self.check_published([(".txt",TXT)]))
        self.assertEqual(report.warnings,())
        outside=self.root/"隔离接手"/"new name.zip";outside.parent.mkdir()
        self.z.rename(outside)
        # Read only this container. Even project and source file can be
        # absent when verifying it, without inferring current eligibility.
        self.doc.rename(self.root/"no longer at former project location.ecl5_17")
        verified=h.verify_package(outside)
        self.assertEqual(verified.sha256,report.sha256)
        self.assertEqual(verified.items,report.items)
        self.assertEqual(moved.read_bytes(),TXT)
        self.assertEqual(self.b_path.read_bytes(),OTHER)
        self.assertEqual((self.root/"no longer at former project location.ecl5_17").read_bytes(),original)

    def test_same_names_keep_distinct_archive_keys_and_order(self):
        a,b=self.choice(self.a),self.choice(self.b)
        self.assertEqual(a.row.title,b.row.title)
        self.assertNotEqual(a.row.key,b.row.key)
        with self.assertRaises(h.HandoffError):
            self.api.prepare((a,a),self.z)
        p=self.api.prepare((b,a),self.z)
        self.api.publish(p,self.approvals(p))
        self.check_published([(".txt",OTHER),(".txt",TXT)])

    def test_pending_add_remove_external_and_recovery_never_fall_back(self):
        fresh,c=self.note("待加入","不同本机记录.txt",b"SYN not formal\n")
        self.archive(c,fresh)
        self.s.confirm_attachment_archive_removal(self.s.preview_attachment_archive_removal(self.a))
        inv=self.api.inventory()
        rows={getattr(r.key,"attachment_id",r.key):r for r in inv.rows}
        for target,state in ((self.a,"remove"),(c,"add"),(self.x,"external")):
            self.assertEqual(rows[target].status,state)
            with self.assertRaises(h.HandoffError):
                self.api.prepare((h.HandoffChoice(rows[target]),),self.z)
        self.assertFalse(self.z.exists())
        self.s.autosave()
        draft=self.s.draft_path
        recovered=self.make("recovered local")
        recovered.restore(draft)
        api=h.OfflineHandoff(recovered)
        row=self.choice(self.b,api)
        self.assertEqual(row.row.status,"draft")
        with self.assertRaises(h.HandoffError):
            api.prepare((row,),self.z)
        self.assertFalse(self.z.exists())

    def test_rejects_no_implicit_consent_bad_hash_and_replayed_preview(self):
        for mode in ("missing","bad","duplicate","declined"):
            with self.subTest(mode=mode):
                p=self.api.prepare((self.choice(self.a),self.choice(self.b)),self.z)
                a,b=self.approvals(p)
                invalid={"missing":(a,),"bad":(a,h.ReviewConsent(b.review_key,"f"*64,b.size,True)),
                         "duplicate":(a,b,b),"declined":(a,h.ReviewConsent(b.review_key,b.sha256,b.size,False))}[mode]
                with self.assertRaises(h.HandoffError):
                    self.api.publish(p,invalid)
                with self.assertRaises(h.HandoffError):
                    self.api.publish(p,(a,b))
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_unreviewed_plain_text_and_conspicuous_private_paths(self):
        f,c=self.note("隐私","声称格式没问题.txt",PRIVATE)
        self.archive(c,f);self.s.save()
        with self.assertRaisesRegex(h.HandoffError,"疑似"):
            self.api.prepare((self.choice(self.a),self.choice(c)),self.z)
        self.assertFalse(self.z.exists())
        self.assertEqual(f.read_bytes(),PRIVATE)
        # Even ordinary TXT with no machine match still requires exact human acknowledgment.
        p=self.api.prepare((self.choice(self.a),),self.z)
        with self.assertRaises(h.HandoffError):self.api.publish(p,())
        self.assertFalse(self.z.exists())

    def test_mixed_session_revocation_after_confirmation_invalidates_whole_set(self):
        p=self.api.prepare((self.choice(self.a),self.choice(self.b)),self.z)
        old_file=self.doc.read_bytes()
        self.s.confirm_attachment_archive_removal(self.s.preview_attachment_archive_removal(self.b))
        with self.assertRaises(h.HandoffError):
            self.api.publish(p,self.approvals(p))
        self.assertFalse(self.z.exists())
        self.assertEqual(self.doc.read_bytes(),old_file)

    def test_external_replacement_same_path_refuses_old_project_authority(self):
        p=self.api.prepare((self.choice(self.a),),self.z)
        other=self.make("replacement")
        other.new("Another synthetic project")
        repl=self.root/"incoming replacement.ecl5_17";other.save(repl)
        next_bytes=repl.read_bytes();repl.replace(self.doc)
        with self.assertRaises(h.HandoffError):
            self.api.publish(p,self.approvals(p))
        self.assertEqual(self.doc.read_bytes(),next_bytes)
        self.assertFalse(self.z.exists())

    def test_existing_destination_no_clobber_even_atomic_name_race(self):
        self.z.write_bytes(b"unrelated preexisting")
        with self.assertRaises((ValueError,OSError)):
            self.api.prepare((self.choice(self.a),),self.z)
        self.assertEqual(self.z.read_bytes(),b"unrelated preexisting")
        self.z.unlink()
        p=self.api.prepare((self.choice(self.a),),self.z)
        def race(temp,path):
            with path.open("xb") as f:f.write(b"competitor")
            return _publish_new(temp,path)
        with patch.object(h,"_publish_new",side_effect=race):
            with self.assertRaises(FileExistsError):
                self.api.publish(p,self.approvals(p))
        self.assertEqual(self.z.read_bytes(),b"competitor")
        self.assertFalse(list(self.dest.glob("*.part")))

    def test_cancel_after_staged_write_and_retry_without_partial(self):
        stop=[False]
        p=self.api.prepare((self.choice(self.a),),self.z)
        real=h._write_package
        def stage(*args,**kwargs):
            real(*args,**kwargs)
            stop[0]=True
        with patch.object(h,"_write_package",side_effect=stage):
            with self.assertRaises(h.HandoffCancelled):
                self.api.publish(p,self.approvals(p),cancelled=lambda:stop[0])
        self.assertFalse(self.z.exists())
        self.assertFalse(list(self.dest.glob("*.part")))
        new=self.api.prepare((self.choice(self.a),),self.z)
        self.api.publish(new,self.approvals(new))
        self.check_published([(".txt",TXT)])

    def test_disk_write_or_fsync_failure_never_exports_and_cleans_owned_temp(self):
        for method in ("_write_package","fsync"):
            with self.subTest(method=method):
                p=self.api.prepare((self.choice(self.a),),self.z)
                obj=h if method=="_write_package" else os
                with patch.object(obj,method,side_effect=OSError("SYN injected write error")):
                    with self.assertRaises(OSError):
                        self.api.publish(p,self.approvals(p))
                self.assertFalse(self.z.exists())
                self.assertFalse(list(self.dest.glob("*.part")))

    def test_success_survives_error_deleting_its_hardlink_on_other_platform(self):
        p=self.api.prepare((self.choice(self.a),),self.z)
        unlink=Path.unlink
        def cleanup(file, *args,**kwargs):
            if file.suffix==".part":
                raise PermissionError("synthetic matching temp locked")
            return unlink(file,*args,**kwargs)
        # Exercise the prior existing POSIX no-replace publication semantics
        # as a labelled boundary injection on Windows, using real NTFS links.
        with patch.object(h,"_publish_new",side_effect=os.link),patch.object(Path,"unlink",cleanup):
            got=self.api.publish(p,self.approvals(p))
        self.assertTrue(got.warnings)
        self.assertEqual(h.verify_package(self.z).sha256,got.sha256)
        self.assertEqual(len(list(self.dest.glob("*.part"))),1)

    def test_malformed_or_overbudget_zip_fails_without_any_extract(self):
        p=self.api.prepare((self.choice(self.a),),self.z)
        self.api.publish(p,self.approvals(p))
        exact=self.z.read_bytes()
        cases=[]
        bad_count=bytearray(exact);bad_count[-14:-12]=(65535).to_bytes(2,"little")
        cases.append(bytes(bad_count))
        with zipfile.ZipFile(io.BytesIO(exact)) as source:
            manifest=source.read("manifest.json")
            data=source.read("items/item-001.txt")
        for wrong,control,raw in [
            ("items/item-001.txt",manifest,TXT[:-1]+b"X"),
            ("items/item-001.txt",manifest.replace(b'"schema":',b'"schema":"ignored","schema":'),data),
            ("../item-001.txt",manifest,data),
            ("/private.txt",manifest,data),
            ("items/ITEM-001.txt",manifest,data),
            ("extra/undeclared.txt",manifest,data),
        ]:
            out=io.BytesIO()
            with zipfile.ZipFile(out,"w") as zipobj:
                zipobj.writestr(h._zipinfo("README.txt"),h.README)
                zipobj.writestr(h._zipinfo("manifest.json"),control)
                zipobj.writestr(h._zipinfo(wrong),raw)
            cases.append(out.getvalue())
        for i,raw in enumerate(cases):
            bad=self.dest/f"synthetic invalid {i}.zip";bad.write_bytes(raw)
            with patch.object(zipfile.ZipFile,"extract",side_effect=AssertionError("cannot extract")), \
                 patch.object(zipfile.ZipFile,"extractall",side_effect=AssertionError("cannot extract")):
                with self.assertRaises(h.HandoffError):h.verify_package(bad)
        self.assertEqual(self.z.read_bytes(),exact)
        self.assertFalse((self.root/"item-001.txt").exists())


if __name__=="__main__":
    main(verbosity=2)
