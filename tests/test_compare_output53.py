"""Synthetic read-back tests: no real projects and no dependence on the desktop shell."""
from copy import deepcopy
import csv
from importlib.util import find_spec, spec_from_file_location, module_from_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_output53 import export_comparison, metric_rows

_spec = spec_from_file_location("cmp_fixture", Path(__file__).with_name("test_compare53.py"))
_t = module_from_spec(_spec)
_spec.loader.exec_module(_t)


class ComparisonExport(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.service = _t.SyntheticService()
        self.good = self.service.records[0]
        self.identifier = "=SUM(2+1)_x0041_编号"
        self.good["sources"][0].update(sample_id=self.identifier, filename="000A.csv",
                                        planned_conditions="25 °C", deviation="偏离 1 °C", plan_version=3)
        self.good["excluded"] = [{"dataset_id": "D5", "reason": "样品破损"}]
        self.ids = [s["id"] for s in list_candidates(self.service)]
        self.snapshot = build_comparison(self.service, self.ids, target_x=2)
        self.notes = dict(observation=" +SUM(1+1)", interpretation="测试\n换行", next_step="'下一步")

    def export(self, kind, **kwargs):
        return export_comparison(self.folder / ("对照." + kind), self.snapshot,
                                 service=self.service, notes=self.notes, **kwargs)

    def test_target_and_reverse_direction(self):
        rows = metric_rows(self.snapshot)
        self.assertEqual(rows[0][2:], (-2, -2, 0))
        self.assertEqual(rows[1][2:], (1, 1.5, .5))
        self.assertEqual(rows[3][2:], (-3.125, -2.625, .5))
        self.assertEqual(rows[4][2:], (-3, -2.5, .5))
        reverse = build_comparison(self.service, self.ids, reference_id=self.ids[1], target_x=2)
        self.assertEqual(metric_rows(reverse)[3][2:], (-2.625, -3.125, -.5))
        missing = build_comparison(self.service, self.ids, target_x=5)
        self.assertEqual(metric_rows(missing)[3][2:], (None, None, None))

    def test_csv_reversible_ids_notes_warnings_and_exclusions(self):
        self.notes["next_step"] *= 1000
        source_copy = deepcopy(self.service.records)
        p = self.export("csv")
        self.assertEqual(source_copy, self.service.records)
        with p.open("r", encoding="utf-8-sig", newline="") as src:
            records = list(csv.DictReader(src))
        data = [r for r in records if r["区段"] == "来源与条件"]
        self.assertEqual(data[0]["样品编号"], "'" + self.identifier)
        self.assertEqual(json.loads(data[0]["可逆编号 JSON"])["sample_id"], self.identifier)
        self.assertEqual(data[0]["计划版本"], "3")
        self.assertEqual(data[0]["偏离说明"], "偏离 1 °C")
        self.assertEqual(records[3]["A"], "-3.125")
        self.assertEqual(records[3]["B−A"], "0.5")
        self.assertTrue(any("样品破损" in r["排除原因"] for r in records))
        self.assertTrue(any(r["内容"] == "' +SUM(1+1)" for r in records))
        chunks = [r for r in records if r["区段"] == "冻结记录"]
        self.assertGreater(len(chunks), 1)
        field = next(k for k in chunks[0] if k.startswith("完整记录 JSON"))
        raw = json.loads("".join(r[field][5:] for r in chunks))
        self.assertEqual(raw["snapshot"], self.snapshot)
        self.assertEqual(raw["notes"], self.notes)

    def test_office_xml_type_safety(self):
        with ZipFile(self.export("xlsx")) as z:
            for name in z.namelist():
                doc = ET.fromstring(z.read(name))
                self.assertIsNone(doc.find(".//{*}f"))
            workbook = ET.fromstring(z.read("xl/workbook.xml"))
            titles = [s.attrib["name"] for s in workbook.findall(".//{*}sheet")]
            def read(name, cell):
                sheet = ET.fromstring(z.read(f"xl/worksheets/sheet{titles.index(name)+1}.xml"))
                return sheet.find(f'.//{{*}}c[@r="{cell}"]')
            self.assertEqual(read("来源与条件", "C2").attrib["t"], "inlineStr")
            self.assertEqual(float(read("比较表", "C5").find("{*}v").text), -3.125)
            self.assertEqual(float(read("比较表", "E5").find("{*}v").text), .5)

    @unittest.skipUnless(find_spec("openpyxl"), "optional independent reader")
    def test_openpyxl_reconstruction(self):
        from openpyxl import load_workbook
        wb = load_workbook(self.export("xlsx"), read_only=True)
        self.addCleanup(wb.close)
        self.assertEqual(wb["比较表"]["E5"].data_type, "n")
        self.assertEqual(wb["来源与条件"]["C2"].data_type, "s")
        self.assertEqual(wb["标曲点"]["F3"].value, -.125)
        chunks = list(wb["冻结记录"].values)[1:]
        self.assertEqual(json.loads("".join(s[5:] for _, s in chunks))["snapshot"], self.snapshot)

    def test_current_and_path_guards_before_write(self):
        with self.assertRaises(ValueError):
            self.export("csv", history=True)
        p = self.export("csv")
        saved = p.read_bytes()
        with self.assertRaises(FileExistsError):
            self.export("csv")
        self.assertEqual(p.read_bytes(), saved)
        self.good["current"] = False
        with self.assertRaises(ValueError):
            self.export("xlsx")
        self.assertFalse((self.folder/"对照.xlsx").exists())

    def test_final_live_recheck(self):
        def on_safety_check(_):
            self.good["sources"][0]["acquisition_id"] = "other"
        with self.assertRaises(ValueError):
            self.export("csv", export_safe=on_safety_check)
        self.assertFalse((self.folder/"对照.csv").exists())

    @unittest.skipUnless(find_spec("matplotlib"), "Matplotlib required for plots")
    def test_svg_vector_evidence(self):
        svg = self.export("svg").read_text(encoding="utf-8")
        self.assertIsNotNone(ET.fromstring(svg))
        for token in ("FIT-A", "FIT-B", "RUN-A", "RUN-B", "样品破损", "仅为合成", "B − A"):
            self.assertIn(token, svg)
        self.assertNotIn("<image ", svg)


if __name__ == "__main__":
    unittest.main()
