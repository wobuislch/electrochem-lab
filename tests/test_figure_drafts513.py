"""5.13 exact comparison figure layouts, using only new synthetic projects."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import comparison_figure_drafts513 as figures
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service5_13 import Workstation513
from test_compare_adapter53 import PARAMS, register_synthetic


STYLE_OTHER = dict(width_mm=126, font_pt=11, line_pt10=18, palette="teal_plum", grid=True)


class FigureDraft513Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        service = Workstation513(cls.folder / "producer")
        cls.addClassCleanup(service.release_drafts)
        service.new("SYN exact saved comparison figures")
        cls.eids, fit_ids = [], []
        for group, offset in (("A", 1), ("B", 1.75)):
            eid, ids = register_synthetic(service, cls.folder, group, offset)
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
        cls.notes = {"observation":"SYN equal notes", "interpretation":"", "next_step":""}
        cls.entry = [service.save_comparison(cls.snap, cls.notes) for _ in range(2)]
        cls.origin = cls.folder / "SYN matching exact entries.ecl5_13"
        service.save(cls.origin)
        cls.origin_sha = sha256(cls.origin.read_bytes()).hexdigest()

    def setUp(self):
        self.work = self.folder / self._testMethodName
        self.work.mkdir()
        self.s = Workstation513(self.work / "prefs")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.origin)

    def state(self):
        return (deepcopy(self.s.project), self.s.dirty, self.s.generation,
                self.s._durable_comparison_ids, self.s._durable_figure_draft_ids)

    def draft(self, source=None, **kwargs):
        return self.s.save_figure_draft(source or self.entry[0], kwargs.pop("style", figures.DEFAULT_STYLE), **kwargs)

    def test_light_selector_distinguishes_exact_entries_and_allows_detached_read(self):
        before = self.state()
        with patch.object(CompareSource, "verify_comparison", side_effect=AssertionError("selector is metadata only")):
            choices = self.s.list_figure_sources()
        self.assertEqual([r["entry_id"] for r in choices], self.entry)
        self.assertNotEqual(choices[0]["entry_digest"], choices[1]["entry_digest"])
        self.assertEqual(choices[0]["snapshot_digest"], choices[1]["snapshot_digest"])
        self.assertEqual([r["target_x"] for r in choices], [2.0, 2.0])
        self.assertTrue(all(r["project_saved"] for r in choices))
        current = self.s.read_figure_source(self.entry[0])
        self.assertTrue(current["status"]["publishable"])
        current["entry"]["snapshot"]["title"] = "SYN detached text"
        self.assertEqual(self.state(), before)

    def test_style_allowlist_rejects_data_units_notes_and_bools_as_ints(self):
        self.assertEqual(figures.normalize_figure_style(STYLE_OTHER), STYLE_OTHER)
        self.assertIsNot(figures.normalize_figure_style(STYLE_OTHER), STYLE_OTHER)
        before = self.state()
        invalid = [{"entry_id":self.entry[0]}, {"x_unit":"mM"}, {"notes": self.notes},
                   {"font_pt": True}, {"grid": 1}, {"width_mm": 178.0}, {"palette":"phase5-unknown"},
                   {"line_pt10":1.3}]
        for extra in invalid:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.draft(style={**figures.DEFAULT_STYLE, **extra})
        self.assertEqual(self.state(), before)

    def test_formal_save_reopen_exact_variant_and_no_implicit_draft_approval(self):
        draft = self.draft()
        variant = self.draft(style=STYLE_OTHER)
        self.assertNotEqual(draft["id"], variant["id"])
        self.assertTrue(all(r["project_saved"] is False for r in self.s.list_figure_drafts()))
        with self.assertRaises(ValueError):
            figures.validated_figure_draft(self.s, draft["id"], durable=True)
        self.s.autosave()
        with self.assertRaises(ValueError):
            figures.validated_figure_draft(self.s, draft["id"], durable=True)
        with self.assertRaises((ValueError, OSError)):
            self.s.save(self.work)  # no formal publication
        self.assertFalse(self.s.list_figure_drafts()[0]["project_saved"])
        formal = self.work / "SYN new formal copy.ecl5_13"
        self.s.save(formal)
        self.s.open(formal)
        records = self.s.list_figure_drafts()
        self.assertEqual([r["id"] for r in records], [draft["id"], variant["id"]])
        self.assertEqual([r["style"] for r in records], [figures.DEFAULT_STYLE, STYLE_OTHER])
        self.assertTrue(all(r["project_saved"] for r in records))
        actual, entry = figures.validated_figure_draft(self.s, draft["id"], durable=True)
        self.assertEqual(entry["entry_id"], self.entry[0])
        self.assertEqual(entry["snapshot"], self.snap)
        self.assertEqual(entry["digest"], actual["entry_digest"])
        self.assertEqual(sha256(self.origin.read_bytes()).hexdigest(), self.origin_sha)

    def test_reuse_only_exact_durable_style_to_explicit_different_entry(self):
        donor = self.draft(style=STYLE_OTHER)
        before = self.state()
        with self.assertRaises(ValueError):
            self.draft(self.entry[1], style=STYLE_OTHER, reuse_from=donor["id"])
        self.assertEqual(self.state(), before)
        self.s.save(self.work / "SYN seal donor.ecl5_13")
        before = self.state()
        with self.assertRaises(ValueError):
            self.draft(style=STYLE_OTHER, reuse_from=donor["id"])
        with self.assertRaises(ValueError):
            self.draft(self.entry[1], reuse_from=donor["id"])
        self.assertEqual(self.state(), before)
        fresh = self.draft(self.entry[1], style=STYLE_OTHER, reuse_from=donor["id"])
        self.assertEqual(fresh["style"], donor["style"])
        self.assertEqual(fresh["derived_from"], donor["id"])
        self.assertNotEqual(fresh["entry_id"], donor["entry_id"])
        self.assertNotEqual(fresh["entry_digest"], donor["entry_digest"])
        self.assertEqual(fresh["snapshot_digest"], donor["snapshot_digest"])
        self.assertEqual(set(fresh), set(donor))
        self.assertNotIn("notes", fresh)
        self.assertEqual(self.s.project["extra513"]["figure_exports"], [])

    def test_new_source_in_memory_and_old_epoch_are_blocked_without_writes(self):
        new = self.s.save_comparison(self.snap, self.notes)
        self.assertFalse(self.s.read_figure_source(new)["status"]["project_saved"])
        self.assertFalse(self.s.read_figure_source(new)["status"]["publishable"])
        before = self.state()
        with self.assertRaises(ValueError):
            self.draft(new)
        self.s.autosave()
        with self.assertRaises(ValueError):
            self.draft(new)
        self.assertEqual(self.state(), before)
        epoch = self.s.generation
        self.s.update_project(name="SYN changed after selecting")
        before = self.state()
        with self.assertRaises(ValueError):
            self.draft(expected_generation=epoch)
        self.assertEqual(self.state(), before)

    def test_historical_view_preserves_old_style_but_cannot_create_variant(self):
        draft = self.draft()
        self.s.save(self.work / "SYN frozen before evidence change.ecl5_13")
        self.s.update_experiment(self.eids[0], analyte="SYN superseding changed scientific fact")
        faded = self.s.read_figure_source(self.entry[0])
        self.assertFalse(faded["status"]["publishable"])
        before = self.state()
        with self.assertRaises(ValueError):
            self.draft(style=STYLE_OTHER)
        self.assertEqual(self.state(), before)
        original, entry = figures.validated_figure_draft(self.s, draft["id"], durable=True)
        self.assertEqual(original["style"], figures.DEFAULT_STYLE)
        self.assertEqual(entry["snapshot"], self.snap)

    def test_corrupt_actual_archive_marks_selected_preview_historical(self):
        self.s.project["datasets"][0]["source"]["archive_b64"] = "YQ=="
        before = self.state()
        status = self.s.read_figure_source(self.entry[0])["status"]
        self.assertFalse(status["current"])
        self.assertFalse(status["publishable"])
        self.assertTrue(status["project_saved"])
        with self.assertRaises(ValueError):
            self.draft()
        self.assertEqual(self.state(), before)

    def test_resealed_wrong_identical_entry_and_missing_audit_do_not_validate(self):
        draft = self.draft()
        before = self.state()
        shadow = deepcopy(self.s.project)
        other = self.s.read_figure_source(self.entry[1])["entry"]
        replacement = {k:v for k,v in draft.items() if k not in ("digest","project_saved")}
        replacement.update(figures._binding(other))
        replacement["digest"] = figures._digest(replacement)
        shadow["extra513"]["figure_drafts"] = [replacement]
        with self.assertRaisesRegex(ValueError, "独立"):
            figures.validate_figure_drafts(shadow)
        shadow["extra513"]["figure_drafts"] = []
        with self.assertRaisesRegex(ValueError, "独立"):
            figures.validate_figure_drafts(shadow)
        self.assertEqual(self.state(), before)

    def test_audit_and_draft_rollback_on_append_failure(self):
        old = self.s._change

        def fail(*args, **kwargs):
            old(*args, **kwargs)
            raise OSError("SYN failed registration")

        before = self.state()
        with patch.object(self.s, "_change", side_effect=fail), self.assertRaisesRegex(OSError, "failed registration"):
            self.draft()
        self.assertEqual(self.state(), before)
