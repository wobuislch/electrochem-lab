"""Independent Windows-usable synthetic controls for frozen comparison SVG output."""
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree

from electrochem_lab.workstation import comparison_figure_output513 as export
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_figure_drafts513 import DEFAULT_STYLE
from electrochem_lab.workstation.service5_13 import Workstation513
from test_compare_adapter53 import PARAMS, register_synthetic


def svg_document(path):
    root = ElementTree.fromstring(path.read_bytes())
    desc = root.find(".//{http://purl.org/dc/elements/1.1/}description")
    return root, json.loads(desc.text)


class FigureOutput513Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        service = Workstation513(cls.root / "initial")
        cls.addClassCleanup(service.release_drafts)
        service.new("SYN exact comparison figures")
        cls.eids, fit_ids = [], []
        actual_import = service.import_many

        def customize(paths, *args, **kw):
            # Change one concentration's entire synthetic response before import.
            path = next(Path(current) for current in paths if Path(current).stem == "曲线 2")
            header, *body = path.read_text("utf-8").splitlines()
            actual = []
            for row in body:
                x, y = row.split(",")
                actual.append(f"{x},{float(y) + .25}")
            path.write_text("\n".join([header, *actual, ""]), encoding="utf-8")
            return actual_import(paths, *args, **kw)

        for group, offset in (("A", 1.0), ("B", 1.5)):
            if group == "B":
                with patch.object(service, "import_many", side_effect=customize):
                    eid, ids = register_synthetic(service, cls.root, group, offset)
            else:
                eid, ids = register_synthetic(service, cls.root, group, offset)
            cls.eids.append(eid)
            batch = next(x for x in service.lab.list("batch") if x["code"] == "B-" + group)
            service.lab.save("batch", {"status": "已完成"}, batch["id"])
            service.confirm_conditions(eid, mode="actual", values=dict(
                conditions="合成温度 26 °C", protocol="i-t"), actor="SYN checker", reason="SYN never real")
            service.analyze(ids, PARAMS)
            fit_ids.append(service.fit(ids)["fit_id"])
        source = CompareSource(service)
        candidates = {r["fit_id"]: r["id"] for r in list_candidates(source)}
        cls.snap = build_comparison(source, [candidates[f] for f in fit_ids], target_x=2.0)
        notes = dict(observation="SYN same frozen comparison", interpretation="", next_step="")
        cls.entries = [service.save_comparison(cls.snap, notes) for _ in range(2)]
        cls.project = cls.root / "SYN figure project.ecl5_13"
        service.save(cls.project)
        cls.styles = [dict(DEFAULT_STYLE), dict(DEFAULT_STYLE, width_mm=126, font_pt=11,
                                                line_pt10=18, palette="teal_plum", grid=True)]
        cls.drafts = [service.save_figure_draft(entry, skin)["id"]
                      for entry, skin in zip(cls.entries, cls.styles, strict=True)]
        service.save()

    def setUp(self):
        self.folder = self.root / self._testMethodName
        self.folder.mkdir()
        self.s = Workstation513(self.folder / "state")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.project)

    def writer(self, side, filename):
        p = self.folder / filename
        return self.s.write_figure_svg(self.s.prepare_figure_svg(self.drafts[side]), p), p

    def assert_honest_roundtrip(self, receipt, path):
        self.assertEqual(receipt["size_bytes"], len(path.read_bytes()))
        self.assertEqual(receipt["sha256"], sha256(path.read_bytes()).hexdigest())
        self.assertFalse({"path", "filename", "source_path"}.intersection(receipt))
        self.assertEqual(receipt["format"], "svg")
        self.assertIn(receipt["entry_id"], path.read_text("utf-8"))
        self.assertIn(receipt["draft_id"], path.read_text("utf-8"))

    def test_different_style_actual_svg_keeps_frozen_science_and_exact_entry_binding(self):
        result_a, output_a = self.writer(0, "SYN first.svg")
        result_b, output_b = self.writer(1, "SYN second.svg")
        ra, rb = (r["receipt"] for r in (result_a, result_b))
        a, ma = svg_document(output_a)
        b, mb = svg_document(output_b)
        for i, (receipt, file, m) in enumerate(((ra, output_a, ma), (rb, output_b, mb))):
            self.assert_honest_roundtrip(receipt, file)
            self.assertEqual(m["figure_draft"]["entry_id"], self.entries[i])
            self.assertEqual(m["figure_draft"]["draft_id"], self.drafts[i])
            self.assertEqual(m["figure_draft"]["id"], receipt["id"])
            for key in ("entry_digest", "draft_digest", "snapshot_digest", "snapshot_id"):
                self.assertEqual(m["figure_draft"][key], receipt[key])
            self.assertEqual(m["figure_style"], self.styles[i])
            self.assertIn("描述性比较，不据此认定显著性", file.read_text("utf-8"))
        self.assertNotEqual(a.attrib["width"], b.attrib["width"])
        self.assertNotEqual(ra["entry_id"], rb["entry_id"])
        self.assertNotEqual(ra["entry_digest"], rb["entry_digest"])
        self.assertEqual(ra["snapshot_digest"], rb["snapshot_digest"])
        self.assertEqual(ma["frozen_plot"], mb["frozen_plot"])
        fp = ma["frozen_plot"]
        self.assertEqual((fp["direction"], fp["x_unit"], fp["y_unit"]), ("B−A", "uM", "uA"))
        ap, bp = [next(q for q in side["points"] if q["x"] == 2) for side in fp["series"]]
        observed = Fraction(str(bp["y"])) - Fraction(str(ap["y"]))
        predicted = Fraction(str(bp["predicted"])) - Fraction(str(ap["predicted"]))
        self.assertEqual(observed, Fraction(3, 4))
        self.assertAlmostEqual(float(predicted), .575, places=12)
        self.assertNotEqual(observed, predicted)
        self.assertEqual([len(s["points"]) for s in fp["series"]], [4, 4])
        self.assertFalse(result_a["project_saved"])
        self.assertFalse(self.s.figure_exports_for(self.drafts[0])[0]["project_saved"])
        copy = self.folder / "SYN formal project.ecl5_13"
        self.s.save(copy)
        self.s.open(copy)
        self.assertTrue(self.s.figure_exports_for(self.drafts[0])[0]["project_saved"])
        self.assertEqual(self.s.figure_exports_for(self.drafts[1])[0]["sha256"], rb["sha256"])

    def test_in_memory_or_tampered_identity_never_publishes(self):
        pending = self.s.save_figure_draft(self.entries[0], self.styles[1])["id"]
        with self.assertRaises(ValueError):
            self.s.prepare_figure_svg(pending)
        token = self.s.prepare_figure_svg(self.drafts[0])
        out = self.folder / "never written.svg"
        with self.assertRaises(ValueError):
            self.s.write_figure_svg(dict(token, draft_id=self.drafts[1]), out)
        self.s.update_project(name="SYN generation moved")
        with self.assertRaises(ValueError):
            self.s.write_figure_svg(token, out)
        self.assertFalse(out.exists())
        self.assertFalse(self.s.figure_exports_for(self.drafts[0]))

    def test_second_authority_archive_gate_and_existing_file(self):
        target = self.folder / "existing.svg"
        target.write_bytes(b"SYN protected")
        token = self.s.prepare_figure_svg(self.drafts[0])
        with self.assertRaises(ValueError):
            self.s.write_figure_svg(token, target)
        self.assertEqual(target.read_bytes(), b"SYN protected")
        gate = export.require_publishable
        calls = []

        def fail_second(*args):
            calls.append(True)
            if len(calls) == 2:
                raise ValueError("SYN archive changed immediately before publish")
            return gate(*args)

        out = self.folder / "without final proof.svg"
        with patch.object(export, "require_publishable", side_effect=fail_second):
            with self.assertRaisesRegex(ValueError, "archive changed"):
                self.s.write_figure_svg(token, out)
        self.assertEqual(len(calls), 2)
        self.assertFalse(out.exists())
        self.assertFalse(list(self.folder.glob(".ecl-figure-*.part")))
        self.assertFalse(self.s.figure_exports_for(self.drafts[0]))

    def test_physical_orphan_is_reported_without_deletion_or_registration(self):
        token = self.s.prepare_figure_svg(self.drafts[0])
        path = self.folder / "SYN orphan.svg"
        before = deepcopy(self.s.project), self.s.generation, self.s.dirty
        with patch.object(self.s, "_change", side_effect=ValueError("SYN injected ledger append failure")):
            got = self.s.write_figure_svg(token, path)
        self.assertEqual(got["status"], "exported_unregistered")
        self.assertFalse(got["project_saved"])
        self.assertIsNone(got["receipt"])
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), got["sha256"])
        self.assertEqual((self.s.project, self.s.generation, self.s.dirty), before)
        with self.assertRaises(ValueError):
            self.s.write_figure_svg(token, self.folder / "must not reuse orphan ID.svg")
        self.assertFalse(self.s.figure_exports_for(self.drafts[0]))

    def test_resealed_receipt_wrong_draft_and_missing_marker_are_rejected(self):
        result, p = self.writer(0, "SYN integrity.svg")
        with self.assertRaises(ValueError):
            bad = deepcopy(self.s.project)
            bad["history"] = [e for e in bad["history"] if e["event"] != export._EVENT]
            export.validate_figure_exports(bad)
        other, _ = export.validated_figure_draft(self.s, self.drafts[1])
        bad = deepcopy(self.s.project)
        receipt = bad["extra513"]["figure_exports"][0]
        # Same snapshot, different draft AND entry; changing all binding keys
        # and the receipt digest alone still cannot reattribute the output.
        receipt.update(export._binding(bad, other, receipt["id"]))
        receipt["digest"] = export._digest({k: v for k, v in receipt.items() if k != "digest"})
        with self.assertRaises(ValueError):
            export.validate_figure_exports(bad)
        self.assert_honest_roundtrip(result["receipt"], p)

    def test_changed_source_history_keeps_exact_image_receipt_but_cannot_reexport(self):
        result, p = self.writer(0, "SYN historical after correction.svg")
        copy = self.folder / "SYN durable before change.ecl5_13"
        self.s.save(copy)
        original = sha256(p.read_bytes()).hexdigest()
        self.s.update_experiment(self.eids[0], analyte="SYN no longer current")
        with self.assertRaises(ValueError):
            self.s.prepare_figure_svg(self.drafts[0])
        view = self.s.render_figure_preview(self.entries[0], self.styles[0], draft_id=self.drafts[0])
        self.assertFalse(view["status"]["publishable"])
        self.assertTrue(view["png"].startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(view["entry_id"], self.entries[0])
        self.assertEqual(sha256(p.read_bytes()).hexdigest(), original)
        self.assertEqual(self.s.figure_exports_for(self.drafts[0])[0]["sha256"], original)
        self.assertEqual(result["receipt"]["sha256"], original)

    def test_dispatched_render_is_detached_and_outside_project_lock(self):
        token = self.s.prepare_figure_svg(self.drafts[0])
        path = self.folder / "SYN controlled renderer.svg"
        expected = b'<svg xmlns="http://www.w3.org/2000/svg"><desc>synthetic control</desc></svg>'
        phases = []

        def dispatch(paint):
            self.assertFalse(self.s._lock._is_owned())
            self.assertFalse(path.exists())
            phases.append("dispatch")
            return paint()

        def generate(entry, style, status, *, draft, exported_at, export_id):
            phases.append("render")
            self.assertFalse(self.s._lock._is_owned())
            self.assertIsNot(entry, export.validated_figure_draft(self.s, draft["id"])[1])
            self.assertEqual((entry["entry_id"], export_id), (self.entries[0], token["id"]))
            self.assertEqual(style, self.styles[0])
            self.assertTrue(status["publishable"])
            self.assertTrue(exported_at)
            return expected

        with patch.object(export, "_render", side_effect=generate):
            got = export.write_figure_svg(self.s, token, path, render_on_ui=dispatch)
        self.assertEqual(phases, ["dispatch", "render"])
        self.assertEqual(got["status"], "registered")
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(got["receipt"]["sha256"], sha256(expected).hexdigest())
