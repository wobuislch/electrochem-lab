"""Byte-exact recovery from real Workstation saved comparisons (synthetic only)."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.workstation import source_copy5_11_3 as copy
from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service5_11 import Workstation511
from test_compare_adapter53 import PARAMS, register_synthetic
from test_compare_policy531 import NOTES


class SourceCopy5113Tests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.s=self._store("state")
        self.s.new("SYN exact original archived bytes")
        self.blobs={}
        self.datasets=[]
        fits=[]
        for g,z in (("A",1),("B",1.75)):
            import_many=self.s.import_many

            def with_unmapped_column(paths,*args,**kwargs):
                carried=[]
                for old in paths:
                    body=old.read_text(encoding="utf8").splitlines()
                    note="SYN instrument extra column Æ"
                    raw=[body[0]+",Instrument comment",*(line+","+note for line in body[1:])]
                    p=old.with_suffix(".txt") if g=="B" and old.stem.endswith("4") else old
                    blob=("\r\n".join(raw)+"\r\n").encode("utf-8-sig")
                    p.write_bytes(blob)
                    self.blobs[p.name,g]=blob
                    carried.append(p)
                return import_many(carried,*args,**kwargs)

            with patch.object(self.s,"import_many",side_effect=with_unmapped_column):
                eid,ids=register_synthetic(self.s,self.root,g,z)
            self.datasets.append(ids)
            b=next(x["id"] for x in self.s.lab.list("batch") if x["code"]=="B-"+g)
            self.s.lab.save("batch",dict(status="已完成"),b)
            self.s.confirm_conditions(eid,mode="actual",values={"conditions":"SYN matched conditions",
                       "protocol":"i-t"},actor="SYN reviewer",reason="合成项目记录")
            self.s.analyze(ids,PARAMS)
            fits.append(self.s.fit(ids)["fit_id"])
        engine=CompareSource(self.s)
        ids={c["fit_id"]:c["id"] for c in list_candidates(engine)}
        self.snap=build_comparison(engine,[ids[f] for f in fits],target_x=2)
        self.entry=self.s.save_comparison(self.snap,NOTES)

    def _store(self,name):
        s=Workstation511(self.root/name)
        self.addCleanup(s.release_drafts)
        return s

    def _token(self,side="A",point=0):
        sealed,=copy.prepare_sources(self.s,self.entry,self.snap["digest"],side,point)
        return sealed

    def _dataset(self,did):
        return next(x for x in self.s.datasets if x["id"]==did)

    def _state(self):
        return deepcopy(self.s.project),self.s.generation,self.s.dirty

    def _part_files(self,dir=None):
        return list((dir or self.root).glob(".ecl-source-copy-*.part"))

    def test_original_bom_crlf_extra_column_when_missing_and_same_basenames(self):
        a,b=self._token(),self._token("B")
        self.assertTrue(a["available"],a["reason"])
        self.assertTrue(b["available"],b["reason"])
        self.assertEqual(a["basename"],b["basename"])
        self.assertNotEqual(a["sha256"],b["sha256"])
        originals=[Path(self._dataset(x["dataset_id"])["source"]["path"]) for x in (a,b)]
        for p in originals:
            p.unlink()
        frozen=self._state()
        open_original=Path.open

        def no_old_path(path,*args,**kwargs):
            if path in originals:
                raise AssertionError("must not read the old external files")
            return open_original(path,*args,**kwargs)

        for side,t in zip("AB",(a,b),strict=True):
            dest=self.root/f"原档副本 {side}.csv"
            with patch.object(Path,"open",no_old_path):
                result=copy.write_source_copy(self.s,t,dest)
            blob=self.blobs[t["basename"],side]
            self.assertTrue(blob.startswith(b"\xef\xbb\xbf"))
            self.assertIn(b"\r\n",blob)
            self.assertIn(b"Instrument comment",blob)
            self.assertEqual(dest.read_bytes(),blob)
            self.assertEqual(result,dict(filename=dest.name,bytes=len(blob),
                                        sha256=sha256(blob).hexdigest(),dataset_id=t["dataset_id"]))
            self.assertEqual(self._state(),frozen)
        self.assertFalse(self._part_files())

    def test_txt_only_same_extension_no_serialized_output_substitute(self):
        token=self._token("B",3)
        self.assertEqual(token["allowed_suffix"],".txt")
        with self.assertRaises(ValueError):
            copy.write_source_copy(self.s,token,self.root/"renamed.csv")
        self.assertFalse((self.root/"renamed.csv").exists())
        p=self.root/"raw text.txt"
        copy.write_source_copy(self.s,token,p)
        self.assertEqual(p.read_bytes(),self.blobs[token["basename"],"B"])

    def test_history_remains_recoverable_with_same_archived_bits_not_publishable(self):
        a=self._token()
        self.s.update_experiment(self._dataset(a["dataset_id"])["experiment_id"],analyte="SYN altered conditions")
        self.assertFalse(comparison_status(CompareSource(self.s),self.snap)["publishable"])
        with self.assertRaises(ValueError):
            copy.write_source_copy(self.s,a,self.root/"stale.csv")
        fresh=self._token()
        dest=self.root/"retained history.csv"
        copy.write_source_copy(self.s,fresh,dest)
        self.assertEqual(dest.read_bytes(),self.blobs[a["basename"],"A"])
        self.assertFalse(comparison_status(CompareSource(self.s),self.snap)["publishable"])

    def test_seals_wrong_digest_point_foreign_project_and_incorrect_size(self):
        a=self._token()
        dest=self.root/"wrong point.csv"
        for e,d,s,p in ((self.entry,"a"*64,"A",0),(self.entry,self.snap["digest"],"A",99),
                        (self.entry,self.snap["digest"],"a",0),(self.entry,self.snap["digest"],"A",False)):
            with self.assertRaises(ValueError):
                copy.prepare_sources(self.s,e,d,s,p)
        for replacement in (dict(dataset_id=self.datasets[0][1]),dict(point_index=1),dict(side="B")):
            with self.assertRaises(ValueError):
                copy.write_source_copy(self.s,{**a,**replacement},dest)
        other=self._store("off project")
        other.new("SYN other")
        with self.assertRaises(ValueError):
            copy.write_source_copy(other,a,dest)
        self._dataset(a["dataset_id"])["source"]["size_bytes"]+=1
        changed=self._token()
        with self.assertRaisesRegex(ValueError,"字节"):
            copy.write_source_copy(self.s,changed,dest)
        self.assertFalse(dest.exists())

    def test_corrupt_missing_archive_or_mapped_trace_lose_no_state(self):
        a=self._token()
        ds=self._dataset(a["dataset_id"])
        prev=deepcopy(ds)
        target=self.root/"must not appear.csv"
        for corrupt in (dict(archive_b64="YQ=="),dict(archive_b64=None),
                        dict(sha256="a"*64)):
            ds["source"].update(corrupt)
            t=self._token()
            before=self._state()
            with self.assertRaises(ValueError):
                copy.write_source_copy(self.s,t,target)
            self.assertEqual(self._state(),before)
            ds["source"]=deepcopy(prev["source"])
        ds["x"][1]+=0.125
        with self.assertRaisesRegex(ValueError,"映射"):
            copy.write_source_copy(self.s,self._token(),target)
        self.assertFalse(target.exists())
        self.assertFalse(self._part_files())

    def test_no_overwrite_of_absolute_relative_or_frozen_original_locations(self):
        token=self._token()
        d=self._dataset(token["dataset_id"])
        frozen_path=Path(d["source"]["path"])
        base=self.root/"project"
        base.mkdir()
        file=base/"SYN portable.ecl5_11"
        self.s.save(file)
        self.s.open(file)
        d=self._dataset(token["dataset_id"])
        other=base/"raw"/"missing.csv"
        other.parent.mkdir()
        d["source"].update(path="raw/missing.csv",relative_path="raw/missing.csv")
        frozen_path.unlink()
        for target in (other,frozen_path):
            with self.assertRaisesRegex(ValueError,"原件地址"):
                copy.write_source_copy(self.s,self._token(),target)
            self.assertFalse(target.exists())
        occupied=self.root/"existing.csv"
        occupied.write_bytes(b"do not overwrite")
        with self.assertRaises(ValueError):
            copy.write_source_copy(self.s,self._token(),occupied)
        self.assertEqual(occupied.read_bytes(),b"do not overwrite")

    def test_disk_failure_and_last_second_generation_or_collision_remain_atomic(self):
        token=self._token()
        target=self.root/"atomic.csv"
        before=self._state()
        actual=copy._publish_new
        with patch.object(copy,"_publish_new",side_effect=OSError("SYN rename failure")):
            with self.assertRaisesRegex(OSError,"SYN rename"):
                copy.write_source_copy(self.s,token,target)
        self.assertEqual(self._state(),before)
        self.assertFalse(target.exists())
        self.assertFalse(self._part_files())

        def stale(_fileno):
            self.s.update_project(name="SYN changed in another task")

        with patch.object(copy.os,"fsync",side_effect=stale):
            with self.assertRaisesRegex(ValueError,"预览已过期"):
                copy.write_source_copy(self.s,token,target)
        self.assertFalse(target.exists())
        self.assertFalse(self._part_files())

        def concurrently_create(tmp,final):
            final.write_bytes(b"other owner")
            actual(tmp,final)

        after=self._state()
        with patch.object(copy,"_publish_new",side_effect=concurrently_create):
            with self.assertRaises(FileExistsError):
                copy.write_source_copy(self.s,self._token(),target)
        self.assertEqual(target.read_bytes(),b"other owner")
        self.assertEqual(self._state(),after)
        self.assertFalse(self._part_files())
