"""Only synthetic matrix records. These tests do not read an actual project."""
from copy import deepcopy
from dataclasses import asdict, replace
import json
import unittest

from electrochem_lab.workstation.workflow521 import (
    MatrixContext, commit, current, preview, remap_ids,
)


def sample_context(n=4):
    return MatrixContext(
        project_id="project", plan_id="plan", plan_version="1", experiment_id="ELN-b",
        batch_id="B", batch_label="合成批次 B",
        rows=[dict(row_id=f"row{i}", planned_code=f"拟制{i}", group=f"组{i}",
                   detail=f"{i} µM") for i in range(1, n+1)],
        samples=[dict(sample_id=s, code="同名", batch_id=b)
                 for s, b in (("X-1", "A"), ("X-2", "B"), ("X-3", "B"))])


def choice(n, action="new", **kw):
    return dict(row_id=f"row{n}", action=action, **kw)


DECISIONS = [choice(1, code="B1"), choice(2, "link", sample_id="X-3"),
             choice(3, "defer", reason="待制备"), choice(4, "replace", code="B5", reason="破损")]


class Registration(unittest.TestCase):

    def test_preview_is_not_a_commit_and_repeated_commit_refused(self):
        ctx = sample_context()
        initial = deepcopy(ctx)
        p = preview(ctx, DECISIONS)
        self.assertEqual(ctx, initial)
        self.assertEqual(len(p.created), 2)
        applied = commit(ctx, p)
        self.assertEqual(ctx, initial)
        self.assertEqual([v["group"] for v in applied.samples[-2:]], ["组1", "组4"])
        self.assertEqual(current(applied)["row2"]["sample_id"], "X-3")
        self.assertEqual(current(applied)["row3"]["sample_id"], "")
        with self.assertRaises(ValueError):
            commit(applied, p)
        with self.assertRaises(ValueError):
            preview(applied, [choice(1, code="B7")])
        self.assertEqual(len(applied.history), 4)

    def test_snapshot_survives_reorder_renumber_insert_then_makeup(self):
        ctx = sample_context()
        first = commit(ctx, preview(ctx, DECISIONS))
        recovered = MatrixContext(**json.loads(json.dumps(asdict(first))))
        new_row = dict(row_id="extra", planned_code="拟制4")
        recovered = replace(recovered, rows=[new_row] + [
            dict(r, planned_code=f"新{i}") for i, r in enumerate(reversed(recovered.rows))])
        self.assertNotIn("extra", current(recovered))
        self.assertEqual(current(recovered)["row4"]["planned_code"], "拟制4")
        self.assertEqual(current(recovered)["row4"]["reason"], "破损")
        self.assertEqual(current(recovered)["row3"]["reason"], "待制备")
        p = preview(recovered, [choice(3, code="B3")])
        final = commit(recovered, p)
        actual = current(final)["row3"]
        self.assertTrue(actual["makeup"])
        self.assertEqual(actual["previous_id"], first.history[2]["event_id"])
        self.assertEqual(final.history[:-1], first.history)
        self.assertEqual(first.rows, ctx.rows)

    def test_old_plan_and_other_execution_are_not_the_same_rows(self):
        ctx = sample_context()
        first = commit(ctx, preview(ctx, DECISIONS))
        for key in ("plan_id", "plan_version", "experiment_id"):
            self.assertEqual(current(replace(first, **{key: "different"})), {})
        with self.assertRaises(ValueError):
            current(replace(first, project_id="foreign"))

    def test_linked_replacement_distinct_by_id_even_with_identical_names(self):
        ctx = sample_context()
        dec = [choice(1, "replace", reason="替换", sample_id="X-3")]
        final = commit(ctx, preview(ctx, dec))
        self.assertEqual(final.samples, ctx.samples)
        self.assertEqual(current(final)["row1"]["sample_id"], "X-3")
        self.assertEqual(current(final)["row1"]["reason"], "替换")

    def test_entire_plan_refused_when_one_row_conflicts(self):
        ctx = sample_context()
        snapshot = deepcopy(ctx)
        for invalid in (
            choice(4, "replace", code="B4"), choice(4, "replace", code="B4", reason=" "),
            choice(4, "link", sample_id="X-1"), choice(4, "link", sample_id="X-3"),
            choice(4, "link"), choice(4, "new", code="B4", sample_id="X-2"),
            choice(4, "defer", code="B4"), choice(4, code="b1"), choice(4, code="同名"),
            choice(4, code="B\n4"), choice(2, code="B4"), choice(6, code="B4"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                preview(ctx, [*DECISIONS[:3], invalid])
            self.assertEqual(ctx, snapshot)
        for invalid in (replace(ctx, rows=ctx.rows * 2), replace(ctx, samples=ctx.samples * 2),
                        replace(ctx, rows=[{}]), replace(ctx, batch_id="")):
            with self.assertRaises(ValueError):
                current(invalid)

    def test_unrelated_objects_and_stale_ids_fail_closed(self):
        ctx = sample_context()
        p = preview(ctx, DECISIONS)
        for changed in (replace(ctx, batch_id="A"), replace(ctx, plan_version="2"),
                        replace(ctx, experiment_id="ELN-c"), replace(ctx, samples=ctx.samples[:-1]),
                        replace(ctx, rows=ctx.rows[:-1])):
            with self.assertRaises(ValueError):
                commit(changed, p)
        p.created[0]["code"] = "改动"
        with self.assertRaises(ValueError):
            commit(ctx, p)

    def test_native_id_mapping_checks_completeness_collision_and_snapshot(self):
        ctx = sample_context()
        p = preview(ctx, DECISIONS)
        a, b = [s["sample_id"] for s in p.created]
        for invalid in ({}, {a: "T1"}, {a: "T1", b: "T1"}, {a: "T1", b: "X-3"}):
            with self.assertRaises(ValueError):
                commit(ctx, p, sample_ids=invalid)
        ids = {a: "real1", b: "real4"}
        mapped = remap_ids(p, ids)
        applied = commit(ctx, p, sample_ids=ids)
        self.assertEqual(current(applied)["row1"]["sample_id"], "real1")
        self.assertEqual(current(applied)["row4"]["sample_id"], "real4")
        self.assertEqual(mapped.events, applied.history)
        self.assertEqual(p.created[0]["sample_id"], a)

    def test_broken_prior_link_cannot_turn_into_a_valid_makeup(self):
        ctx = sample_context()
        first = commit(ctx, preview(ctx, [choice(3, "defer")]))
        with self.assertRaises(ValueError):
            preview(first, [choice(3, "defer")])
        final = commit(first, preview(first, [choice(3, code="B3")]))
        for field, bad in (("previous_id", "wrong"), ("makeup", False),
                           ("at", "2026-12-15"), ("sample_id", "missing")):
            broken = deepcopy(final)
            broken.history[-1][field] = bad
            with self.assertRaises(ValueError):
                current(broken)
        with self.assertRaises(ValueError):
            current(replace(final, samples=ctx.samples))


if __name__ == "__main__":
    unittest.main()

