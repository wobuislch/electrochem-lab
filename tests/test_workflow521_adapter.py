"""End-to-end storage, rollback and identity controls. Never touch a user project."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from electrochem_lab.workstation import matrix_adapter53 as adapter
from electrochem_lab.workstation.service53 import Workstation53
from electrochem_lab.workstation.workflow521 import preview, current


class MatrixAdapterTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = s = Workstation53(state_dir=self.root / "state")
        self.addCleanup(s.release_drafts)
        self.lab = lab = s.lab
        self.project = s.new("SYN / 矩阵")
        self.pid = lab.save("plan", dict(name="合成", matrix=[
            dict(sample_code=f"M-{i}", group="组一", levels={"浓度": i}) for i in range(4)]))
        self.bid = lab.save("batch", dict(name="制备", code="B"))
        self.eid = lab.start(self.pid)
        self.args = (s, self.eid, self.bid)

    def context(self):
        return adapter.prepare_context(*self.args)

    def test_no_live_plan_fallback_or_implicit_assignment(self):
        self.lab.save("sample", dict(name="同名", code="M-0", batch_id=self.bid))
        old = self.context()
        self.assertEqual(current(old), {})
        self.lab.save("plan", dict(matrix=[dict(sample_code="修订拟制号")] + [
            dict(sample_code=f"重排{i}") for i in reversed(range(4))]), self.pid)
        self.assertEqual(self.context().rows, old.rows)
        actual = self.lab.start(self.pid)
        new = adapter.prepare_context(self.service, actual, self.bid)
        self.assertNotEqual(new.plan_version, old.plan_version)
        self.assertEqual(current(new), {})
        self.assertTrue({r["row_id"] for r in new.rows}.isdisjoint(r["row_id"] for r in old.rows))
        with self.assertRaises(ValueError):
            adapter.prepare_context(self.service, self.lab.save("record", {"name":"独立记录"}), self.bid)

    def test_legacy_and_new_number_conflicts_normalized_across_batches(self):
        other = self.lab.save("batch", {"name": "另一批"})
        self.lab.save("sample", {"name": "同名", "code": "Ｍ-２", "batch_id": other})
        ctx = self.context()
        with self.assertRaises(ValueError):
            preview(ctx, [dict(row_id=r["row_id"], action="new", code=r["planned_code"])
                          for r in ctx.rows])
        self.assertEqual(len(self.lab.list("sample")), 1)
        self.assertFalse(self.project["extra53"]["matrix"])

    def test_partial_failure_in_native_validation_and_double_confirm(self):
        ctx = self.context()
        p = preview(ctx, [dict(row_id=r["row_id"], action="new", code=r["planned_code"])
                          for r in ctx.rows])
        before, generation = deepcopy(self.project), self.service.generation
        with patch.object(adapter.lab, "validate", side_effect=ValueError("synthetic")):
            with self.assertRaisesRegex(ValueError, "synthetic"):
                adapter.commit_samples(*self.args, p)
        self.assertEqual(before, self.project)
        self.assertEqual(generation, self.service.generation)
        adapter.commit_samples(*self.args, p)
        with self.assertRaises(ValueError):
            adapter.commit_samples(*self.args, p)
        self.assertEqual(len(self.lab.list("sample")), 4)
        self.assertEqual(generation + 1, self.service.generation)

    def test_native_roundtrip_identity_guards_and_templates(self):
        existing = self.lab.save("sample", dict(name="无号", batch_id=self.bid))
        ctx = self.context()
        row = [r["row_id"] for r in ctx.rows]
        p = preview(ctx, [dict(row_id=row[0], action="link", sample_id=existing),
                          dict(row_id=row[1], action="replace", reason="破损", code="R-1"),
                          dict(row_id=row[2], action="defer", reason="稍后"),
                          dict(row_id=row[3], action="new", code="M-3")])
        partial = adapter.commit_samples(*self.args, p)
        self.service.save(self.root / "暂缓.ecl53")
        self.service.open(self.root / "暂缓.ecl53")
        self.assertEqual(partial.history, self.context().history)
        final = adapter.commit_samples(*self.args, preview(self.context(), [
            dict(row_id=row[2], action="new", code="M-2")]))
        self.assertTrue(current(final)[row[2]]["makeup"])
        self.assertEqual(len(self.lab.get("record", self.eid)["sample_ids"]), 4)
        self.assertFalse(self.lab.list("acquisition"))
        for kind, oid, data in [("sample", existing, dict(batch_id="")),
                                ("record", self.eid, dict(sample_ids=[]))]:
            with self.assertRaises(ValueError):
                self.lab.save(kind, data, oid)
        template = self.lab.save_template("plan", self.pid, "复制结构")
        values = self.lab.template_values(template)
        self.assertNotIn("sample_ids", values)
        self.assertNotIn("matrix", values)
        self.assertNotIn("history", values)

    def test_corrupt_or_crossed_row_links_fail_explicitly(self):
        ctx = self.context()
        p = preview(ctx, [dict(row_id=ctx.rows[0]["row_id"], action="defer")])
        adapter.commit_samples(*self.args, p)
        for field in ("row_id", "plan_version", "batch_id", "experiment_id", "plan_id"):
            altered = deepcopy(self.service.project)
            altered["extra53"]["matrix"]["history"][0][field] = "unrelated"
            with self.subTest(field=field), self.assertRaises(ValueError):
                adapter.validate_matrix(altered)
        altered = deepcopy(self.service.project)
        altered["lab52"]["records"][self.eid]["planned_snapshot"]["matrix"].reverse()
        with self.assertRaises(ValueError):
            adapter.validate_matrix(altered)

    def test_mismatch_with_confirmed_acquisition_rejects_entire_set(self):
        sample = self.lab.save("sample", dict(name="先制备", code="pre", batch_id=self.bid))
        self.lab.save("acquisition", dict(name="旧采集", experiment_id=self.eid, sample_id=sample))
        ctx = self.context()
        p = preview(ctx, [dict(row_id=ctx.rows[0]["row_id"], action="new", code="sample-1")])
        before = deepcopy(self.project)
        with self.assertRaises(ValueError):
            adapter.commit_samples(*self.args, p)
        self.assertEqual(self.project, before)

    def test_legacy_52_cannot_be_overwritten(self):
        del self.project["extra53"]
        with self.assertRaises(ValueError):
            adapter.commit_samples(*self.args, None)


if __name__ == "__main__":
    unittest.main()

