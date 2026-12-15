"""Exercise the same 5.2 graph and project writer as the desktop preview."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.workstation.compare53 import build_comparison, list_candidates, require_publishable
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service52 import Workstation52
from electrochem_lab.workstation.service53 import Workstation53
try:
    from test_compare_adapter53 import make_pair
except ImportError:
    from tests.test_compare_adapter53 import make_pair


class ProjectBoundary(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.s = Workstation53(self.root/"state")
        self.addCleanup(self.s.release_drafts)
        self.notes = dict(observation="观察", interpretation="解释", next_step="下一步")

    def comparison(self):
        _, ids, _ = make_pair(self.s, self.root)
        src = CompareSource(self.s)
        selected = [r["id"] for r in list_candidates(src)]
        return build_comparison(src, selected, target_x=2, confirmation="合成对比"), ids

    def test_explicit_copy_save_and_reopen(self):
        old = Workstation52(self.root/"old")
        old.new("SYN 副本")
        make_pair(old, self.root)
        src = self.root/"原件.ecl52"
        old.save(src)
        digest = sha256(src.read_bytes()).digest()
        s = self.s
        with self.assertRaises(ValueError):
            s.open(src)
        s.open_legacy_copy(src)
        self.assertIsNone(s.path)
        for path in (None, src):
            with self.assertRaises(ValueError):
                s.save(path)
        self.assertEqual(s.project["extra53"], {"matrix": {}, "comparisons": []})
        stream = CompareSource(s)
        keys = [r["id"] for r in sorted(list_candidates(stream), key=lambda r: r["batch"])]
        snap = build_comparison(stream, keys, target_x=2, confirmation="合成对比")
        self.assertEqual(snap["deltas"][0]["slope"], 0)
        self.assertAlmostEqual(snap["deltas"][0]["observed"], .5)
        original = deepcopy(s.project["lab52"])
        first = s.save_comparison(snap, self.notes)
        self.notes["next_step"] = "下一步 B"
        second = s.save_comparison(snap, self.notes)
        self.assertNotEqual(first, second)
        output = self.root/"副本.ecl53"
        s.save(output)
        s.open(output)
        history = s.project["extra53"]["comparisons"]
        self.assertEqual([x["notes"]["next_step"] for x in history], ["下一步", "下一步 B"])
        self.assertEqual(original, s.project["lab52"])
        self.assertEqual(digest, sha256(src.read_bytes()).digest())
        require_publishable(CompareSource(s), history[0]["snapshot"])

    def test_history_integrity_and_recovery(self):
        snap, _ = self.comparison()
        s = self.s
        s.save_comparison(snap, self.notes)
        s.autosave()
        other = Workstation53(self.root/"state")
        other.restore(s.draft_path)
        self.assertEqual(other.project["extra53"], s.project["extra53"])
        s.project["extra53"]["comparisons"][0]["notes"]["observation"] = "静默修改"
        target = self.root/"坏文件.ecl53"
        with self.assertRaises(ValueError):
            s.save(target)
        self.assertFalse(target.exists())

    def test_changed_source_keeps_history_but_blocks_reuse(self):
        snap, ids = self.comparison()
        s = self.s
        s.save_comparison(snap, self.notes)
        s.update_dataset(ids[0][1], concentration=2.25)
        with self.assertRaises(ValueError):
            s.save_comparison(snap, self.notes)
        self.assertEqual(len(s.project["extra53"]["comparisons"]), 1)
        target = self.root/"留档.ecl53"
        s.save(target)
        s.open(target)
        with self.assertRaises(ValueError):
            require_publishable(CompareSource(s), snap)

    def test_reject_missing_extension(self):
        s = self.s
        del s.project["extra53"]
        with self.assertRaises(ValueError):
            s.save(self.root/"不完整.ecl53")
        self.assertFalse((self.root/"不完整.ecl53").exists())
