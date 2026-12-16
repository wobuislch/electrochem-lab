"""Frozen comparison-lineage verification with real synthetic v2 snapshots."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.workstation.compare53 import (
    _digest, build_comparison, comparison_status, list_candidates, require_publishable,
)
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_lineage511 import (
    AUDIT_EVENT, lineage_audit_fields, seal_comparison_lineage, validate_comparison_lineages,
)
import test_compare_revision_policy510 as source_fixture


class ArchivedLineage511(TestCase):
    # Reuse the established 5.10 stock Windows service, not a mock provenance.
    setUp = source_fixture.RevisionScience510.setUp
    make_curve = source_fixture.RevisionScience510.make_curve
    fit = source_fixture.RevisionScience510.fit
    save_old = source_fixture.RevisionScience510.save_old
    rerun = source_fixture.RevisionScience510.rerun

    def build_and_save(self, ordered, target, note, *, reason=None):
        provider = CompareSource(self.s)
        ids = {x["fit_id"]:x["id"] for x in list_candidates(provider)}
        snap = build_comparison(provider,[ids[x] for x in ordered],target_x=target,
                     confirmation=reason or "SYN 本次独立确认温度差异，只作描述性比较")
        key = self.s.save_comparison(snap,dict(observation=note,interpretation="SYN",next_step=""))
        return next(r for r in self.s.project["extra53"]["comparisons"] if r["entry_id"] == key)

    def staged(self):
        p = deepcopy(self.s.project)
        p["extra511"] = {"comparison_revisions":[]}
        return p

    def sealed(self, project, parent, child, receipt):
        edge = seal_comparison_lineage(project,parent["entry_id"],child,receipt["id"])
        project["extra511"]["comparison_revisions"].append(edge)
        project["history"].append(dict(event=AUDIT_EVENT,at=core._now(),**lineage_audit_fields(edge)))
        validate_comparison_lineages(project)
        return edge

    def test_only_selected_identical_numeric_parent_linked_and_exact_history_frozen(self):
        a = self.save_old("DC",target=2)
        b = self.build_and_save([self.d_fit["fit_id"],self.c_fit["fit_id"]],2,"SYN second independent note")
        self.assertEqual(a["snapshot"]["series"],b["snapshot"]["series"])
        self.assertNotEqual(a["entry_id"],b["entry_id"])
        self.assertNotEqual(a["notes"],b["notes"])
        receipt = self.rerun()
        child = self.build_and_save([self.d_fit["fit_id"],receipt["fit_id"]],2,"SYN new child")
        p = self.staged()
        before = deepcopy(p["extra53"])
        edge = self.sealed(p,b,child,receipt)
        self.assertEqual(p["extra53"],before)
        self.assertEqual(edge["parent_entry_id"],b["entry_id"])
        self.assertEqual(edge["parent_entry_digest"],b["digest"])
        self.assertEqual(edge["child_entry_id"],child["entry_id"])
        self.assertEqual(edge["at"],child["recorded_at"])
        self.assertEqual((edge["replaced_role"],edge["target_x"],edge["x_unit"],edge["y_unit"]),
                         ("B",2.,"uM","uA"))
        self.assertNotIn(a["entry_id"],str(edge))
        self.assertNotIn("second independent note",str(edge))
        self.assertNotIn(child["snapshot"]["confirmation"],str(edge))
        self.assertNotIn("actual_protocol",str(edge))

        # Replacing only a reference and rehashing the edge does not transplant
        # the selected old entry's digest and complete frozen snapshot.
        bad = deepcopy(p)
        fake = bad["extra511"]["comparison_revisions"][0]
        fake["parent_entry_id"] = a["entry_id"]
        fake["digest"] = _digest({k:v for k,v in fake.items() if k!="digest"})
        with self.assertRaisesRegex(ValueError,"冻结对象不一致"):
            validate_comparison_lineages(bad)
        # More dangerous than flipping one ID: a different genuine parent
        # matches the same fits, target and values. A fully resealed replacement
        # would pass geometric checks, but is not the independently chosen one.
        swapped = deepcopy(p)
        swapped["extra511"]["comparison_revisions"].clear()
        alternate = seal_comparison_lineage(swapped,a["entry_id"],child,receipt["id"])
        swapped["extra511"]["comparison_revisions"].append(alternate)
        with self.assertRaisesRegex(ValueError,"独立保存日志"):
            validate_comparison_lineages(swapped)

    def test_history_remains_readable_after_later_actual_condition_and_binding_changes(self):
        parent = self.save_old("CD",target=None)
        receipt = self.rerun()
        child = self.build_and_save([receipt["fit_id"],self.d_fit["fit_id"]],None,"SYN inverse")
        p = self.staged()
        lineage = self.sealed(p,parent,child,receipt)
        self.assertEqual(lineage["replaced_role"],"A")
        self.assertIsNone(lineage["target_x"])
        self.assertTrue(require_publishable(CompareSource(self.s),child["snapshot"])["publishable"])
        q = self.s.preview_condition_correction(self.d_eid,mode="actual",
                       values=dict(conditions="SYN 28 °C",protocol="i-t"),
                       actor="SYN",reason="另一次核对对照侧实况")
        self.s.commit_condition_correction(q)
        x = self.s.preview_identity_rebind(self.c_eid,self.did,self.aq_old,
                         actor="SYN",reason="后续另更正原采集编号")
        self.s.commit_identity_rebind(x)
        after = deepcopy(self.s.project)
        after["extra511"] = deepcopy(p["extra511"])
        after["history"].append(deepcopy(p["history"][-1]))
        self.assertFalse(comparison_status(CompareSource(self.s),child["snapshot"])["publishable"])
        self.assertFalse(comparison_status(CompareSource(self.s),parent["snapshot"])["publishable"])
        with (patch.object(core,"archived_bytes",side_effect=AssertionError("historic read opened an archive")),
              patch.object(CompareSource,"comparison_records",side_effect=AssertionError("historic read inspected slots"))):
            validate_comparison_lineages(after)
        self.assertEqual(after["extra511"]["comparison_revisions"],[lineage])

    def test_equally_fitted_newer_counterpart_and_different_target_or_role_rejected(self):
        parent = self.save_old("DC",target=2)
        receipt = self.rerun()
        near = self.fit(self.dids)
        self.assertEqual(near["y"],self.d_fit["y"])
        self.assertNotEqual(near["fit_id"],self.d_fit["fit_id"])
        for ids,target,match in (
            ([near["fit_id"],receipt["fit_id"]],2,"未更正的一侧"),
            ([self.d_fit["fit_id"],receipt["fit_id"]],3,"目标浓度"),
            ([receipt["fit_id"],self.d_fit["fit_id"]],2,"未更正的一侧"),
        ):
            with self.subTest(ids=ids,target=target):
                child = self.build_and_save(ids,target,"SYN ordinary comparison")
                p = self.staged()
                with self.assertRaisesRegex(ValueError,match):
                    seal_comparison_lineage(p,parent["entry_id"],child,receipt["id"])
                self.assertEqual(p["extra511"],{"comparison_revisions":[]})

    def test_no_duplicates_and_missing_frozen_endpoint_is_not_a_historical_status(self):
        parent = self.save_old("DC",target=2)
        receipt = self.rerun()
        ids = [self.d_fit["fit_id"],receipt["fit_id"]]
        one = self.build_and_save(ids,2,"SYN first")
        two = self.build_and_save(ids,2,"SYN second")
        p = self.staged()
        edge = self.sealed(p,parent,one,receipt)
        with self.assertRaisesRegex(ValueError,"重复保存"):
            seal_comparison_lineage(p,parent["entry_id"],two,receipt["id"])
        p["extra511"]["comparison_revisions"].append(deepcopy(edge))
        with self.assertRaisesRegex(ValueError,"重复"):
            validate_comparison_lineages(p)
        p["extra511"]["comparison_revisions"].pop()
        orphan = deepcopy(p)
        orphan["extra511"]["comparison_revisions"].clear()
        with self.assertRaisesRegex(ValueError,"对应谱系缺失"):
            validate_comparison_lineages(orphan)
        absent = deepcopy(p)
        absent["history"].pop()
        with self.assertRaisesRegex(ValueError,"独立保存日志"):
            validate_comparison_lineages(absent)
        p["extra59"]["identity_reanalysis"].clear()
        with self.assertRaisesRegex(ValueError,"同工程已登记重算"):
            validate_comparison_lineages(p)
