"""Independent numeric/cached-value fixtures; old readers, cancellation, mutation and publication."""
from concurrent.futures import CancelledError
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from electrochem_lab.workstation import import519 as api
from electrochem_lab.workstation.service5_18 import Workstation518
from electrochem_lab.desktop import project


def book(path, hidden=False):
    cols='<row r="1"><c r="A1" t="inlineStr"><is><t>Time/s</t></is></c><c r="C1" t="inlineStr"><is><t>Current/uA</t></is></c></row>'
    def cells(n,v):
        return f'<row r="{n}"><c r="A{n}"><v>{n-2}</v></c><c r="C{n}"><f>unchanged()</f>{v}</c></row>'
    with ZipFile(path,"w") as z:
        sheets,rels=[],[]
        for i,name in enumerate(("说明","对照","正式"),1):
            st=' state="hidden"' if i==3 and hidden else ''
            sheets.append(f'<sheet name="{name}" r:id="r{i}"{st}/>')
            rels.append(f'<Relationship Id="r{i}" Type="urn:m/worksheet" Target="worksheets/sheet{i}.xml"/>')
            rows=('<row><c t="inlineStr"><is><t>memo</t></is></c></row>' if i==1 else cols+
                  cells(2,("<v>5</v>" if i==2 else "<v>6</v>"))+cells(3,"")+cells(4,"<v>-3</v>"))
            z.writestr(f'xl/worksheets/sheet{i}.xml',f'<worksheet><sheetData>{rows}</sheetData></worksheet>')
        z.writestr("xl/workbook.xml",'<workbook xmlns:r="urn:r"><sheets>'+''.join(sheets)+'</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",'<Relationships>'+''.join(rels)+'</Relationships>')
    return path


class Reviewed519Tests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(prefix="ecl-import519-",dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.p=Path(tmp.name)
        self.s=Workstation518(self.p/"isolated")
        self.addCleanup(self.s.release_drafts)
        self.e=self.s.add_experiment("合成实验",method="i-t")

    def file(self, name, text="Time/s,Current/uA\n0,-1\n1,-2\n"):
        p=self.p/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text,encoding="utf8")
        return p

    def ctx(self,paths=None):
        return api.batch_context(self.s,self.e,paths)

    def tok(self,c,p,m=None,meta=None):
        q=api.preview(api.catalog(p),{"method":"i-t",**(m or {})})
        return api.review(self.s,c,q,meta)

    def test_519_nondata_first_explicit_selection_cache_and_old_reader(self):
        p=book(self.p/"合成.xlsx",True)
        b=p.read_bytes()
        cat=api.catalog(p)
        self.assertEqual(cat["sheets"],[{"name":"说明","state":"visible"},{"name":"对照","state":"visible"},{"name":"正式","state":"hidden"}])
        with self.assertRaisesRegex(ValueError,"请选择确切"):
            api.preview(cat,{"method":"i-t"})
        with self.assertRaises(ValueError):
            api.preview(cat,{"sheet":"说明"})
        ctx=self.ctx([p])
        for sheet,value in (("对照",5),("正式",6)):
            q=api.preview(cat,{"sheet":sheet,"method":"i-t","x":0,"y":2})
            self.assertEqual((q["usable_count"],q["row_count"],q["first_pair"],q["last_pair"]),
                             (2,3,(0,value),(2,-3)))
        t=api.review(self.s,ctx,q)
        api.confirm(self.s,ctx,[t])
        ds=self.s.datasets[0]
        self.assertEqual(ds["y"],[6,None,-3])
        self.assertEqual(ds["mapping"]["x_header"],"Time/s")
        self.assertEqual(ds["mapping"]["y_header"],"Current/uA")
        self.assertEqual(ds["mapping"]["sheet"],"正式")
        self.assertEqual((ds["mapping"]["x"],ds["mapping"]["y"]),(0,2))
        self.assertTrue(any("缓存" in w for w in ds["warnings"]))
        self.assertEqual(ds["trace_sha256"],project.trace_digest(ds))
        self.assertEqual(ds["source"]["sha256"],sha256(b).hexdigest())
        target=self.p/"reviewed.ecl5_17"
        self.s.save(target)
        p.rename(self.p/"not-original-name.xlsx")
        reader=Workstation518(self.p/"cold")
        self.addCleanup(reader.release_drafts)
        reader.open(target)
        cold=reader.datasets[0]
        self.assertEqual(project.archived_bytes(cold),b)
        self.assertEqual(cold["mapping"],ds["mapping"])

    def test_519_second_file_changed_same_size_and_during_final_read(self):
        a,b=self.file("a.csv"),self.file("b.csv")
        before=(len(self.s.datasets),self.s.generation,len(self.s.project["history"]))
        c=self.ctx([a,b]); tokens=[self.tok(c,p) for p in (a,b)]
        saved=b.read_bytes()
        b.write_bytes(saved.replace(b"-2",b"+2"))
        with self.assertRaisesRegex(ValueError,"b.csv"):
            api.confirm(self.s,c,tokens)
        b.write_bytes(saved)
        reader=api._blob
        calls=[]
        def change_earlier(path):
            calls.append(path)
            if len(calls)==2:
                a.write_bytes(a.read_bytes().replace(b"-2",b"+2"))
            return reader(path)
        with patch.object(api,"_blob",side_effect=change_earlier),self.assertRaisesRegex(ValueError,"a.csv"):
            api.confirm(self.s,c,tokens)
        self.assertEqual(before,(len(self.s.datasets),self.s.generation,len(self.s.project["history"])))
        self.assertFalse(self.s.project["lab52"]["dataset_links"])

    def test_519_omission_old_row_context_cancellation_epoch_and_rollback(self):
        a,b=self.file("dir1/same.csv"),self.file("dir2/same.csv")
        c=self.ctx([a,b]); ta=self.tok(c,a); tb=self.tok(c,b)
        with self.assertRaises(ValueError):
            api.confirm(self.s,c,[ta])
        ra=self.tok(c,a,meta={"concentration":1})
        with self.assertRaises(ValueError):
            api.confirm(self.s,c,[ta,tb])
        self.assertTrue(api.validate_batch(self.s,c,[ra,tb]))
        with self.assertRaises(CancelledError):
            api.confirm(self.s,c,[ra,tb],should_cancel=lambda:True)
        ctx=self.ctx([a,b])
        with self.assertRaises(ValueError):
            api.confirm(self.s,c,[ra,tb])
        ta,tb=(self.tok(ctx,p) for p in (a,b))
        with self.assertRaises(ValueError):
            api.confirm(self.s,ctx,[ta,ra])
        locked_original=project._dump(self.s.project)
        with patch.object(self.s,"_change",side_effect=ValueError("合成提交失败")):
            with self.assertRaisesRegex(ValueError,"提交失败"):
                api.confirm(self.s,ctx,[ta,tb])
        self.assertEqual(project._dump(self.s.project),locked_original)
        self.s.update_experiment(self.e,name="修订")
        with self.assertRaises(ValueError):
            api.confirm(self.s,ctx,[ta,tb])
        self.assertFalse(self.s.datasets)

    def test_519_reject_different_headers_direct_target_unit_and_different_eid(self):
        a=self.file("a.tsv","Time/s\tCurrent/uA\n0\t-1\n")
        b=self.file("b.csv","Time/s,Another/uA\n0,-2\n")
        c=self.ctx([a,b])
        with self.assertRaisesRegex(ValueError,"b.csv"):
            api.confirm(self.s,c,[self.tok(c,a),self.tok(c,b)])
        p=self.file("无单位.csv","Time/s,Current\n0,-4\n")
        cat=api.catalog(p)
        with self.assertRaisesRegex(ValueError,"来源单位"):
            api.preview(cat,{"method":"i-t","y_unit":"nA"})
        q=api.preview(cat,{"method":"i-t"})
        self.assertEqual(q["y_unit"],"")
        self.assertEqual(q["first_pair"],(0,-4))
        e2=self.s.add_experiment("其他")
        c2=api.batch_context(self.s,e2,[p])
        with self.assertRaises(ValueError):
            api.review(self.s,c2,q,acquisition_id="notregistered")
        self.assertFalse(self.s.datasets)

    def test_519_duplicate_original_guards_survive_sheet_selection(self):
        p=book(self.p/"one.xlsx")
        for sheet in ("对照","正式"):
            c=self.ctx([p]); api.confirm(self.s,c,[self.tok(c,p,{"sheet":sheet})])
        first,second=self.s.datasets
        self.assertEqual(first["source"]["sha256"],second["source"]["sha256"])
        self.assertNotEqual(first["mapping"]["sheet"],second["mapping"]["sheet"])
        self.assertNotEqual(first["y"],second["y"])

    def test_519_unchanged_original_stamped_legacy_metadata_not_hindsight(self):
        f=self.file("signed.txt","Time/ms;Current/A\n350;-0.000001\n450;0.000002\n")
        c=self.ctx([f])
        q=api.preview(api.catalog(f),{"method":"i-t","y_unit":"uA"})
        self.assertEqual((q["first_pair"],q["last_pair"]),((0.35,-1),(0.45,2)))
        t=api.review(self.s,c,q)
        api.confirm(self.s,c,[t])
        self.assertEqual(self.s.datasets[0]["y"],[-1,2])
        self.assertEqual(self.s.datasets[0]["mapping"]["x_source_unit"],"ms")
        with self.assertRaises(ValueError):
            api.confirm(self.s,c,[t])

    def test_519_chart_tab_not_implicitly_reduced_to_one_visible_worksheet(self):
        p=book(self.p/"mixed.xlsx")
        with ZipFile(p,"r") as original:
            parts={n:original.read(n) for n in original.namelist()}
        parts["xl/_rels/workbook.xml.rels"]=parts["xl/_rels/workbook.xml.rels"].replace(
            b'urn:m/worksheet',b'urn:m/chartsheet',2)
        with ZipFile(p,"w") as out:
            for n,v in parts.items():
                out.writestr(n,v)
        cat=api.catalog(p)
        self.assertEqual([s["state"] for s in cat["sheets"]],["nonworksheet","nonworksheet","visible"])
        with self.assertRaisesRegex(ValueError,"请选择确切"):
            api.preview(cat)
        with self.assertRaisesRegex(ValueError,"不是可读取"):
            api.preview(cat,{"sheet":"对照"})
        self.assertEqual(api.preview(cat,{"sheet":"正式"})["first_pair"],(0,6))

    def test_519_headerless_columns_not_invented_as_source_labels(self):
        p=self.file("noheader.tsv","0\t-5\n1\t-7\n")
        ctx=self.ctx([p])
        q=api.preview(api.catalog(p),{"method":"i-t"})
        self.assertEqual(q["header_row"],-1)
        self.assertEqual(q["raw_headers"],(None,None))
        t=api.review(self.s,ctx,q)
        api.confirm(self.s,ctx,[t])
        m=self.s.datasets[0]["mapping"]
        self.assertIsNone(m["x_header"])
        self.assertEqual((m["x"],m["y"]),(0,1))
