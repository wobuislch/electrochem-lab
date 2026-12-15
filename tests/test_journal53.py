from copy import deepcopy
from importlib.util import spec_from_file_location, module_from_spec
import json
from pathlib import Path
import unittest

from electrochem_lab.workstation import compare53 as engine
from electrochem_lab.workstation import journal53 as journal

_spec = spec_from_file_location("compare_fixture", Path(__file__).with_name("test_compare53.py"))
_fixture = module_from_spec(_spec)
_spec.loader.exec_module(_fixture)


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.svc = _fixture.SyntheticService()
        self.keys = [r["id"] for r in engine.list_candidates(self.svc)]
        self.notes = dict(observation="B 相同浓度电流高 0.5 µA。", interpretation="尚无法归因。",
                          next_step="另取独立电极进行验证。")
        self.snapshot = engine.build_comparison(self.svc, self.keys, target_x=2.0)
        self.first = journal.append_entry(self.svc, [], self.snapshot, self.notes)

    def test_detached_after_save_and_serialization(self):
        copy = json.loads(json.dumps(self.first))
        self.snapshot.clear()
        self.notes["next_step"] = "其他"
        self.svc.records[0]["sources"][0]["conditions"] = "已改"
        self.assertEqual(self.first, copy)
        journal.validate_history(self.svc.project_id, copy)
        with self.assertRaises(ValueError):
            journal.append_entry(self.svc, copy, copy[0]["snapshot"], self.notes)

    def test_two_annotations_preserved(self):
        self.notes["next_step"] = "第二次批注"
        second = journal.append_entry(self.svc, self.first, self.snapshot, self.notes)
        self.assertEqual(second[0], self.first[0])
        self.assertNotEqual(second[0]["entry_id"], second[1]["entry_id"])
        self.assertNotEqual(second[0]["notes"], second[1]["notes"])
        second[0]["notes"].clear()
        self.assertTrue(self.first[0]["notes"])

    def test_missing_excessive_and_malformed_notes(self):
        for invalid in ({}, dict(self.notes, next_step="a"*16001),
                        dict(self.notes, observation=None), dict(self.notes, observation="\x00")):
            with self.assertRaises(ValueError):
                journal.append_entry(self.svc, self.first, self.snapshot, invalid)

    def test_duplicate_foreign_and_corrupt_entries(self):
        duplicate = self.first + self.first
        damaged = deepcopy(self.first)
        damaged[0]["notes"]["interpretation"] = "篡改"
        for pid, entries in ((self.svc.project_id, duplicate), ("OTHER", self.first),
                             (self.svc.project_id, damaged)):
            with self.assertRaises(ValueError):
                journal.validate_history(pid, entries)

    def test_failed_fit_cannot_be_committed(self):
        self.svc.records[1]["current"] = False
        with self.assertRaises(ValueError):
            journal.append_entry(self.svc, self.first, self.snapshot, self.notes)
        journal.validate_history(self.svc.project_id, self.first)

