"""In-memory and disposable synthetic project tests. No legacy registry or real data required."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from electrochem_lab.desktop.importer import preview_file, read_dataset
from electrochem_lab.desktop.project import (
    archived_bytes, load_project, missing_fields, new_experiment, new_project,
    relocate_source, save_project,
)


class TestProject(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.p = self.base / "中文 课题" / "新课题 α.eclab"

    def source(self, text="t/s,i/uA\n1,-2\n2,-4\n", name="data.csv", enc="utf-8"):
        file = self.base / name
        file.write_bytes(text.encode(enc))
        return file

    def test_arbitrary_name_empty_and_failed_experiment(self):
        d = new_project("新项目 / α-1")
        e = new_experiment("失败，无采集", concentration=0, anomalies="中止", custom={"膜":"A"})
        d["experiments"].append(e)
        self.assertNotIn("concentration", missing_fields(e))
        self.assertIn("electrode_id", missing_fields(e))
        save_project(d, self.p)
        self.assertEqual(load_project(self.p), d)
        d["settings"]["window"] = [0.5, 25]
        save_project(d, self.p)
        self.assertEqual(load_project(self.p)["revision"], 2)

    def test_save_as_migrate_and_relocate_without_file_reanalysis(self):
        source = self.source()
        data = new_project("Wearable Sensor Demo")
        ds = read_dataset(source)
        data["datasets"].append(ds)
        save_project(data, self.p)
        original = self.p.read_bytes()
        moved = self.base / "2" / "换 盘.eclab"
        save_project(data, moved)
        self.assertEqual(self.p.read_bytes(), original)
        renamed = source.rename(self.base / "更名.csv")
        data = load_project(moved)
        same = data["datasets"][0]
        self.assertEqual(archived_bytes(same), renamed.read_bytes())
        self.assertEqual(same["id"], ds["id"])
        with self.assertRaises(ValueError):
            relocate_source(same, self.source("different", "wrong.csv"))
        relocate_source(same, renamed)
        self.assertEqual(same["history"][-1]["action"], "relocate")
        save_project(data, moved)
        self.assertEqual(load_project(moved), data)

    def test_content_trace_and_container_integrity(self):
        d = new_project("α")
        ds = read_dataset(self.source())
        d["datasets"].append(ds)
        save_project(d, self.p)
        ds["source"]["archive_b64"] = base64.b64encode(b"wrong").decode()
        with self.assertRaises(ValueError):
            save_project(d, self.p)
        d = load_project(self.p)
        d["datasets"][0]["x"][0] = 123
        with self.assertRaises(ValueError):
            save_project(d, self.p)
        doc = json.loads(self.p.read_bytes())
        doc["name"] = "altered"
        self.p.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_project(self.p)

    def test_atomic_interruption_and_collisions_do_not_overwrite_old_project(self):
        d = new_project("new")
        save_project(d, self.p)
        old = self.p.read_bytes()
        d["name"] = "edited"
        with patch("electrochem_lab.desktop.project.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                save_project(d, self.p)
        with self.assertRaises(ValueError):
            save_project(new_project("other"), self.p)
        with self.assertRaises(ValueError):
            save_project(d, self.source())
        self.assertEqual(self.p.read_bytes(), old)
        self.assertEqual(d["revision"], 1)

    def test_missing_and_malformed_do_not_change_alignment(self):
        f = self.source("time_s,电流（µA）,other\n0,2,9\n1,,8\n2,bad,7\n3,4,6\n", enc="gb18030")
        ds = read_dataset(f, {"x":0, "y":1})
        self.assertEqual(ds["y"], [2, None, None, 4])
        self.assertEqual(ds["invalid_rows"], [3,4])
        self.assertEqual(ds["y_unit"], "uA")
        self.assertEqual(ds["method"], "")
        alt = read_dataset(f, {"x":0, "y":2})
        self.assertEqual(ds["source"]["sha256"], alt["source"]["sha256"])
        self.assertNotEqual(ds["id"], alt["id"])
        self.assertEqual(alt["y"], [9,8,7,6])

    def test_headerless_data_and_manual_column_selection(self):
        f = self.source("0\t1\t4\n1\t2\t7\n2\t3\t5\n")
        view = preview_file(f)
        self.assertEqual(view["header_row"], -1)
        self.assertEqual(view["delimiter"], "\t")
        ds = read_dataset(f, {"x":0,"y":2,"method":"i-t","x_unit":"s","y_unit":"A"})
        self.assertEqual(ds["x"], [0,1,2])
        self.assertEqual(ds["y"], [4,7,5])
        with self.assertRaises(ValueError):
            read_dataset(f, {"x":1, "y":1})
        with self.assertRaises(ValueError):
            read_dataset(self.source(name="archive.opju"))

    def test_conversion_and_full_precision_boundary(self):
        f = self.source("Time (ms);Current (A)\n350;-1e-6\n450;2e-6\n")
        d = read_dataset(f, {"x_unit":"s","y_unit":"µA"})
        self.assertEqual(d["x"], [0.35,0.45])
        self.assertEqual(d["y"], [-1.,2.])
        self.assertEqual(d["mapping"]["x_source_unit"], "ms")
        with self.assertRaises(ValueError):
            read_dataset(f, {"y_unit":"mV"})

    def test_strict_chi_and_corrupt_chi(self):
        raw = ("2026-01-01\nAmperometric i-t Curve\nInstrument Model: synthetic\n"
               "Run Time (sec) = 2\nSample Interval (s) = 1\nTime/s, Current/A\n1,-1e-6\n2,-2e-6\n")
        f = self.source(raw)
        data = read_dataset(f)
        self.assertEqual(data["method"], "i-t")
        self.assertEqual(data["y_unit"], "uA")
        self.assertEqual(data["y"], [-1,-2])
        with self.assertRaises(ValueError):
            read_dataset(self.source(raw.replace("sec) = 2", "sec) = 3")))
        with self.assertRaises(ValueError):
            read_dataset(self.source(raw), {"method":"OCP"})

    def test_xlsx_sparse_cells_formula_cache_and_sheets(self):
        f = self.base / "合成 数值.xlsx"
        with ZipFile(f, "w") as z:
            z.writestr("xl/workbook.xml",
                       '<workbook xmlns="urn:m" xmlns:r="urn:r"><sheets><sheet name="对照" r:id="r1"/>'
                       '<sheet name="B" r:id="r2"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels",
                       '<Relationships><Relationship Id="r1" Type="a/worksheet" Target="worksheets/sheet1.xml"/>'
                       '<Relationship Id="r2" Type="a/worksheet" Target="/xl/worksheets/sheet2.xml"/></Relationships>')
            z.writestr("xl/sharedStrings.xml", '<sst xmlns="urn:m"><si><t>Time/s</t></si></sst>')
            sheet = ('<worksheet xmlns="urn:m"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
                     '<c r="C1" t="inlineStr"><is><t>I/uA</t></is></c></row><row r="2">'
                     '<c r="A2"><v>0</v></c><c r="C2"><f>2+3</f><v>5</v></c></row>'
                     '<row r="3"><c r="A3"><v>1</v></c><c r="C3"><f>1-1</f></c></row></sheetData></worksheet>')
            z.writestr("xl/worksheets/sheet1.xml", sheet)
            z.writestr("xl/worksheets/sheet2.xml", sheet.replace("<v>5</v>", "<v>6</v>"))
        self.assertEqual(preview_file(f)["sheets"], ["对照","B"])
        d = read_dataset(f, {"sheet":"B","x":0,"y":2})
        self.assertEqual(d["y_unit"], "uA")
        self.assertEqual(d["y"], [6,None])
        self.assertTrue(any("缓存" in w for w in d["warnings"]))

    def test_mad_and_uneven_axis_warn_but_keep_observations(self):
        f = self.source("t/s,current/uA\n0,0\n1,0\n2,0\n3,12\n5,0\n6,0\n7,0\n")
        d = read_dataset(f)
        self.assertEqual(d["suspect_indices"], [3])
        self.assertEqual(d["y"][3], 12)
        self.assertEqual(len(d["x"]), 7)
        self.assertTrue(any("采样间隔" in w for w in d["warnings"]))
