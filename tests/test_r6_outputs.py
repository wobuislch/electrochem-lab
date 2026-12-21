"""Independent synthetic F01 scenarios with legitimate native saved receipts."""
from copy import deepcopy
from pathlib import Path
from shutil import copyfile
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.v60 import r6_outputs as f
from electrochem_lab.v60.r3_impact import CorrectionReader
from electrochem_lab.workstation import comparison_figure_output513 as svg, compare53, reanalysis54
from electrochem_lab.workstation.compare_adapter53 import CompareSource
import test_publication_trace514 as native
import test_resume520 as resume


class RegisteredOutputsTests(TestCase):
    setUpClass=classmethod(native.PublicationTrace514Tests.setUpClass.__func__)
    correction=native.PublicationTrace514Tests.correction

    def setUp(self):
        self.work=self.root/self._testMethodName
        self.work.mkdir()
        self.formal=self.work/"SYN independent valid formal.ecl5_13"
        copyfile(self.project,self.formal)
        self.s=native.Workstation513(self.work/"state")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.formal)
        self.reader=f.RegisteredOutputs(self.s)

    def rows(self,num):
        eid=self.entries[num]
        entry=next(r for r in self.s.project["extra53"]["comparisons"] if r["entry_id"]==eid)
        return self.reader.catalog(eid,entry["snapshot"]["id"],entry["snapshot"]["digest"])

    def key(self,num,fmt):
        return next(r["key"] for r in self.rows(num) if r["format"]==fmt)

    def close_state(self):
        return (self.s.generation,self.s.dirty,self.formal.read_bytes())

    def test_catalog_has_exact_distinct_entries_and_does_not_access_files(self):
        original=self.close_state()
        with patch.object(f,"_payload",side_effect=AssertionError("catalog checked file")), \
             patch.object(f.persistence,"load",side_effect=AssertionError("catalog opened formal file")), \
             patch.object(f.trace,"_check_scientific_state",side_effect=AssertionError("catalog checked science")):
            first,second=self.rows(0),self.rows(1)
        self.assertEqual({a["format"] for a in first},{"csv","svg"})
        a,b=self.key(0,"svg"),self.key(1,"svg")
        self.assertEqual(a.snapshot_digest,b.snapshot_digest)
        self.assertNotEqual(a.entry_id,b.entry_id)
        self.assertNotEqual(a.entry_digest,b.entry_digest)
        self.assertTrue(all(r["registration"]=="saved" and r["bytes_state"]=="not_checked"
                            and r["science_state"]=="not_checked" for r in first+second))
        with self.assertRaises(ValueError):
            self.reader.catalog(a.entry_id,b.snapshot_id,"a"*64)
        self.assertEqual(original,self.close_state())

    def test_selected_bytes_positive_renamed_wrong_or_missing_plus_same_handle(self):
        target=self.work/"renamed for verification.svg";copyfile(self.files[0],target)
        original=target.read_bytes()
        selected=self.key(0,"svg")
        before=self.close_state()
        with patch.object(f,"_read_fd",wraps=f._read_fd) as opener:
            proof,raw=self.reader.registered_bytes(selected,target,4<<20)
        opener.assert_called_once()
        self.assertEqual(raw,original)
        self.assertEqual(proof["bytes_state"],"match")
        self.assertEqual(proof["science_state"],"current")
        self.assertEqual(proof["anchor"]["entry_id"],self.entries[0])
        self.assertNotIn(str(target),str(proof))
        mismatched=self.reader.inspect(self.key(1,"svg"),target)
        self.assertEqual(mismatched["bytes_state"],"mismatch")
        target.write_bytes(bytes([original[0]^1])+original[1:])
        self.assertEqual(self.reader.inspect(selected,target)["bytes_state"],"mismatch")
        missing=self.reader.inspect(selected,self.work/"never written.svg")
        self.assertEqual(missing["bytes_state"],"missing")
        self.assertEqual(missing["science_state"],"current")
        with self.assertRaises(ValueError):
            self.reader.registered_bytes(selected,target,4<<20)
        with patch.object(f,"_read_fd",side_effect=AssertionError("oversize attempted read")):
            with self.assertRaises(ValueError):
                self.reader.registered_bytes(selected,target,len(original)-1)
        self.assertEqual(self.close_state(),before)

    def test_svg_duplicate_receipts_ambiguous_reverse_not_selected(self):
        s=self.s
        chosen=self.files[0];dup=self.work/"duplicate but registered.svg"
        with patch.object(svg,"_render",return_value=chosen.read_bytes()):
            extra=s.write_figure_svg(s.prepare_figure_svg(self.drafts[1]),dup)["receipt"]
        s.save()
        self.assertEqual(extra["sha256"],self.exports[0]["sha256"])
        rev=self.reader.reverse("svg",chosen)
        self.assertEqual(rev["bytes_state"],"ambiguous")
        self.assertIsNone(rev["key"])
        exact=self.reader.inspect(self.key(0,"svg"),dup)
        self.assertEqual(exact["bytes_state"],"match")
        self.assertEqual(exact["key"].receipt_id,self.exports[0]["id"])

    def test_conditions_ordinal_matches_old_and_new_exact_output(self):
        s=self.s
        at_entry=next(r for r in s.project["extra53"]["comparisons"] if r["entry_id"]==self.entries[0])
        a,b=at_entry["snapshot"]["series"]
        tok=s.preview_condition_correction(self.eid,mode="actual",
            values=dict(conditions="SYN chamber 28 °C",protocol="i-t",parameters=[dict(name="温度",value=28,unit="°C")]),
            actor="SYN",reason="Bench log condition recheck")
        ev=s.commit_condition_correction(tok)
        relation=f.CorrectionKey("conditions",ev["id"],ev["digest"])
        old_svg=self.key(0,"svg")
        self.assertEqual(self.reader.inspect(old_svg,self.files[0],relation)["order_state"],"unknown")
        s.save()
        old=self.reader.inspect(old_svg,self.files[0],relation)
        self.assertEqual((old["bytes_state"],old["science_state"],old["order_state"],old["correction_affects"]),
                         ("match","historical","before",True))
        self.assertEqual(old["related_corrections"][0]["key"],relation)
        p=reanalysis54.preview_reanalysis(s,ev["id"],b["run_id"],b["fit_id"])
        self.assertTrue(p["can_apply"],p["blockers"])
        fit=reanalysis54.apply_reanalysis(s,p)
        adapter=CompareSource(s)
        nc=next(x["id"] for x in compare53.list_candidates(adapter) if x["fit_id"]==fit["fit_id"])
        snap=compare53.build_comparison(adapter,[a["id"],nc],reference_id=a["id"],target_x=2.0,
                                      confirmation="SYN confirmed different measured conditions, descriptive only.")
        eid=s.save_comparison(snap,dict(observation="SYN new",interpretation="",next_step=""))
        s.save()
        target=self.work/"new after corrected C.csv"
        s.write_csv_receipt(s.prepare_csv_receipt(eid,snap["digest"]),target)
        s.save()
        row,=self.reader.catalog(eid,snap["id"],snap["digest"])
        after=self.reader.inspect(row["key"],target,relation)
        self.assertEqual((after["bytes_state"],after["science_state"],after["order_state"],after["correction_affects"]),
                         ("match","current","after",False))
        self.assertEqual(self.reader.reverse("csv",target)["key"],row["key"])
        self.assertEqual(after["anchor"]["reference_id"],a["id"])
        self.assertEqual(self.reader.inspect(old_svg,self.files[0],relation)["science_state"],"historical")
        self.assertNotEqual(old["anchor"]["entry_id"],after["anchor"]["entry_id"])

        old_panel=CorrectionReader(s).read_history("conditions",ev["id"])
        self.assertEqual(next(r["registered_order"] for r in old_panel["outputs"]
                              if r["id"]==old_svg.receipt_id),"before")

        # A second event of the *same* registration kind is a real ambiguity.
        # This only mutates the disposable synthetic document, never authority.
        rows=[r for r in s.project["history"] if r.get("event")=="登记已确认条件更正"
              and r.get("correction_id")==ev["id"]]
        self.assertEqual(len(rows),1)
        s.project["history"].append(deepcopy(rows[0]))
        s._change()
        s.save()
        duplicate=self.reader.inspect(row["key"],target,relation)
        self.assertEqual((duplicate["bytes_state"],duplicate["science_state"],duplicate["order_state"]),
                         ("match","current","unknown"))


        old_panel=CorrectionReader(s).read_history("conditions",ev["id"])
        self.assertEqual(next(r["registered_order"] for r in old_panel["outputs"]
                              if r["id"]==old_svg.receipt_id),"unknown")


    def test_identity_correction_only_affects_exact_membership_and_unknown_file_independent(self):
        s=self.s
        before=self.key(0,"svg")
        unrelated=self.key(2,"csv")
        ev=s.commit_identity_rebind(self.correction())
        key=f.CorrectionKey("identity",ev["id"],ev["digest"])
        s.save()
        self.assertEqual(self.reader.inspect(before,self.files[0],key)["order_state"],"before")
        self.assertEqual(self.reader.inspect(before,self.files[0],key)["science_state"],"historical")
        other=self.reader.inspect(unrelated,correction_key=key)
        self.assertEqual((other["science_state"],other["correction_affects"]),("current",False))
        p=s.project
        p["history"]=[item for item in p["history"] if item.get("identity_rebind_id")!=ev["id"]]
        # Formal on-disk sequence is authoritative when the identical event
        # body is present; a different or invalid selected event is unknown.
        wrong=f.CorrectionKey("identity",ev["id"],"a"*64)
        r=self.reader.inspect(before,self.files[0],wrong)
        self.assertEqual((r["bytes_state"],r["order_state"]),("match","unknown"))

    def test_pending_export_does_not_supply_bytes_and_failed_journal_is_not_a_receipt(self):
        s=self.s
        r=self.key(1,"csv")
        pending=self.work/"SYN pending.csv"
        added=s.write_csv_receipt(s.prepare_csv_receipt(r.entry_id,r.snapshot_digest),pending)["receipt"]
        probe=next(x for x in self.rows(1) if x["receipt_id"]==added["id"])
        self.assertEqual(probe["registration"],"session")
        with patch.object(f,"_payload",side_effect=AssertionError("pending file accessed")):
            self.assertEqual(self.reader.inspect(probe["key"],pending)["bytes_state"],"unavailable")
        original=s._change
        def failed(event=None,**fields):
            if event==svg._EVENT:
                raise RuntimeError("synthetic _change failure")
            return original(event,**fields)
        ghost=self.work/"SYN no receipt.svg"
        with patch.object(s,"_change",side_effect=failed),patch.object(svg,"_render",return_value=b"<svg>fresh</svg>"):
            res=s.write_figure_svg(s.prepare_figure_svg(self.drafts[0]),ghost)
        self.assertEqual(res["status"],"exported_unregistered")
        self.assertTrue(ghost.is_file())
        self.assertEqual(self.reader.reverse("svg",ghost)["bytes_state"],"mismatch")

    def test_cancel_unknown_archive_and_stale_open_document(self):
        s=self.s
        k=self.key(0,"svg")
        with patch.object(f,"_payload",side_effect=AssertionError("cancel must stop before open")):
            self.assertEqual(self.reader.inspect(k,self.files[0],cancelled=lambda:True)["bytes_state"],"cancelled")
        retained=deepcopy(s.project)
        s.project["datasets"][0]["source"]["archive_b64"]="YQ=="
        r=self.reader.inspect(k,self.files[0])
        self.assertEqual((r["bytes_state"],r["science_state"]),("match","unknown"))
        s.project["datasets"][0]["source"]["archive_b64"]=retained["datasets"][0]["source"]["archive_b64"]
        original=f._payload
        def during(*args,**kw):
            value=original(*args,**kw)
            s.open(self.formal)
            return value
        with patch.object(f,"_payload",side_effect=during):
            self.assertEqual(self.reader.inspect(k,self.files[0])["registration"],"unknown")
        before=self.formal.read_bytes()
        self.formal.write_bytes(before+b" ")
        with patch.object(f,"_payload",side_effect=AssertionError("stale project should not read artifact")):
            self.assertEqual(self.reader.inspect(k,self.files[0])["registration"],"unknown")


class ExactReviewBacklinkTests(TestCase):
    setUpClass=classmethod(resume.Resume520Tests.setUpClass.__func__)
    setUp=resume.Resume520Tests.setUp
    start=resume.Resume520Tests.start
    propose=resume.Resume520Tests.propose

    def test_anchor_only_exact_formally_saved_review(self):
        s=self.s
        entry=s.commit_ac(self.propose(),resume.NOTES)
        e=next(x for x in s.project["extra53"]["comparisons"] if x["entry_id"]==entry)
        q=e["snapshot"]
        s.save()
        target=self.root/"SYN point link.csv"
        s.write_csv_receipt(s.prepare_csv_receipt(entry,q["digest"]),target)
        s.save()
        reader=f.RegisteredOutputs(s)
        row,=reader.catalog(entry,q["id"],q["digest"])
        self.assertIsNone(reader.inspect(row["key"],target)["anchor"]["plan_id"])
        rv=s.commit_followup_review(s.preview_followup_review(self.pid,entry,decision="unresolved",
           author="SYN scientist",basis="SYN measured case under verification",gap="SYN another sample needed"))
        self.assertEqual(reader.inspect(row["key"],target)["anchor"]["review_ids"],())
        s.save()
        got=reader.inspect(row["key"],target)
        self.assertEqual((got["anchor"]["plan_id"],got["anchor"]["review_ids"]),(self.pid,(rv["id"],)))
        self.assertEqual(got["anchor"]["entry_id"],entry)

