"""5.11 save-vs-handoff, using ephemeral deterministic synthetic curves only."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service510 import Workstation510
from electrochem_lab.workstation.service5_11 import Workstation511
from test_compare_adapter53 import PARAMS
from test_compare_policy531 import NOTES
import test_continuation56 as prior56


class LineageSave511Tests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.s = self._store(Workstation511, "state")
        self.f = self._fixture(self.s,self.root/"native")

    def _store(self, cls, name):
        s = cls(self.root/name)
        self.addCleanup(s.release_drafts)
        return s

    @staticmethod
    def _fixture(s, folder):
        folder.mkdir()
        _, _, plan = prior56.Continuation56Tests._preconditions(s,folder)
        eid = s.start_continuation(s.preview_continuation(plan))["experiment_id"]
        s.update_experiment(eid,method="i-t",analyte="X",concentration_unit="uM")
        # A was tested at synthetic 26 °C. C needs a new conditions explanation.
        s.confirm_conditions(eid,mode="actual",actor="SYN",reason="核对合成项目台账",
             values=dict(conditions="合成样品 24 °C",protocol="i-t",
                         parameters=[dict(name="温度",value=24,unit="°C")]))
        prep=s.lab.save("batch",dict(name="SYN C batch",status="已完成"))
        sid=s.lab.save("sample",dict(name="SYN C sample",batch_id=prep))
        el=s.lab.save("electrode",dict(name="SYN C electrode",sample_id=sid,batch_id=prep))
        s.lab.save("record",dict(sample_ids=[sid]),eid)

        def acquire(i):
            return s.lab.save("acquisition",dict(
                name=f"SYN C {i}", experiment_id=eid,batch_id=prep,sample_id=sid,electrode_id=el,
                method="i-t",status="已确认",repeat_type="技术重复",replicate_id=f"SYN C {i}"))

        paths, refs = [], []
        for i in range(1,5):
            file=folder/f"SYN C {i}.csv"
            file.write_text("Time (s),Current (uA)\n"
                            +"".join(f"{x},{3-2*i+(x-4)/8}\n" for x in range(9)),encoding="utf-8")
            paths.append(file)
            refs.append(acquire(i))
        replacement=acquire("correct")
        ids=s.import_many(paths,eid,{"method":"i-t"},
             per_file=[{"concentration":i,"concentration_unit":"uM"} for i in range(1,5)],
             acquisition_refs=refs)
        s.analyze(ids,PARAMS)
        cf=s.fit(ids)
        comp=CompareSource(s)
        choices=list_candidates(comp)
        a=next(c["id"] for c in choices if c["experiment_id"]!=eid)
        c=next(c["id"] for c in choices if c["fit_id"]==cf["fit_id"])
        # Same exact archived A/C fit pair and target twice, no fit matching can
        # tell which genuine historical observations were selected later.
        parents=[]
        for note in ("SYN older human interpretation","SYN newer human interpretation"):
            snap=build_comparison(comp,[a,c],target_x=2,confirmation="SYN historical protocol explanation")
            parents.append(s.save_comparison(snap,{**NOTES,"interpretation":note}))
        event=s.commit_identity_rebind(s.preview_identity_rebind(
            eid,ids[0],replacement,actor="SYN",reason="核对合成采集号后确认更正"))
        receipt=s.apply_identity_reanalysis(
            s.preview_identity_reanalysis(event["id"],cf["run_id"],cf["fit_id"]))
        return dict(eid=eid, did=ids[0], old_aid=refs[0], receipt=receipt, parents=parents)

    @staticmethod
    def _seed(s, f, j=0):
        return s.resolve_comparison_revision(
            s.preview_comparison_revision(f["receipt"]["id"],f["parents"][j]))

    @staticmethod
    def _snapshot(s, seed, reason="SYN newly explained actual temperature difference", reverse=False, target=None):
        ids=seed["ids"][::-1] if reverse else seed["ids"]
        return build_comparison(CompareSource(s),ids,
              target_x=seed["target_x"] if target is None else target,
              confirmation=reason,title="SYN new comparison")

    def _state(self):
        return deepcopy(self.s.project),self.s.generation,self.s.dirty

    def test_explicit_older_parent_only_and_reopen_exact_link(self):
        s,f=self.s,self.f
        before=self._state()
        seed=self._seed(s,f)
        new=self._snapshot(s,seed)
        self.assertEqual(self._state(), before)
        child=s.save_linked_comparison(seed,new,{**NOTES,"interpretation":"SYN fresh child interpretation"})
        now=s.comparison_lineage(child)
        self.assertEqual(now["status"],"linked")
        self.assertEqual(now["parent"]["entry_id"],f["parents"][0])
        self.assertNotEqual(now["parent"]["entry_id"],f["parents"][1])
        self.assertEqual(now["child"]["entry_id"],child)
        self.assertEqual(now["reanalysis"],f["receipt"])
        self.assertEqual(now["incoming"]["replaced_role"],"B")
        self.assertEqual(now["incoming"]["at"],now["child"]["recorded_at"])
        self.assertEqual([r for r in s.project["history"] if r.get("lineage_digest")==now["incoming"]["digest"]],
                         [s.project["history"][-1]])
        self.assertEqual(s.project["history"][-1]["lineage_reanalysis_id"],f["receipt"]["id"])
        self.assertEqual(now["parent"]["snapshot"]["target_x"],new["target_x"])
        self.assertEqual(now["child"]["snapshot"]["series"][0]["fit_id"],seed["fit_ids"][0])
        self.assertEqual(now["child"]["snapshot"]["series"][1]["fit_id"],f["receipt"]["fit_id"])
        self.assertEqual(s.project["extra53"]["comparisons"][:-1],before[0]["extra53"]["comparisons"])
        for key in ("extra59","datasets","results","settings","extra58"):
            self.assertEqual(s.project[key],before[0][key],key)
        self.assertEqual(s.generation,before[1]+1)
        path=self.root/"SYN lineage reopen.ecl5_11"
        s.save(path)
        s.open(path)
        self.assertEqual(s.comparison_lineage(child),now)
        self.assertEqual(s.comparison_lineage(f["parents"][0])["outgoing"],[now["incoming"]])
        self.assertFalse(s.comparison_lineage(f["parents"][1])["outgoing"])

    def test_repeat_refused_but_other_explicit_parent_allowed(self):
        s,f=self.s,self.f
        a=self._seed(s,f,0)
        first=s.save_linked_comparison(a,self._snapshot(s,a),NOTES)
        again=self._seed(s,f,0)
        now=self._state()
        with self.assertRaisesRegex(ValueError,"重复"):
            s.save_linked_comparison(again,self._snapshot(s,again),NOTES)
        self.assertEqual(self._state(),now)
        b=self._seed(s,f,1)
        second=s.save_linked_comparison(b,self._snapshot(s,b),NOTES)
        self.assertNotEqual(first,second)
        self.assertEqual(s.comparison_lineage(second)["parent"]["entry_id"],f["parents"][1])

    def test_ordinary_save_no_link_and_legacy_copy_does_not_guess(self):
        s,f=self.s,self.f
        seed=self._seed(s,f)
        ordinary=s.save_comparison(self._snapshot(s,seed),NOTES)
        state=s.comparison_lineage(ordinary)
        self.assertEqual(state["status"],"unrecorded")
        self.assertIsNone(state["incoming"])
        self.assertIsNone(state["parent"])
        self.assertFalse(s.project["extra511"]["comparison_revisions"])
        old=self._store(Workstation510,"state510")
        history=self._fixture(old,self.root/"legacy")
        x=self._seed(old,history)
        old_child=old.save_comparison(self._snapshot(old,x),NOTES)
        p=self.root/"SYN ambiguous old lineage.ecl510"
        old.save(p)
        before=p.read_bytes()
        s.open_legacy_copy(p)
        self.assertEqual(s.comparison_lineage(old_child)["status"],"unrecorded")
        self.assertEqual(before,p.read_bytes())
        self.assertEqual(s.project["extra511"]["comparison_revisions"],[])

    def test_stale_or_wrong_cohort_no_half_commit(self):
        s,f=self.s,self.f
        seed=self._seed(s,f)
        fresh=self._snapshot(s,seed)
        frozen=self._state()
        for snap in (self._snapshot(s,seed,reverse=True),self._snapshot(s,seed,target=3),
                     self._snapshot(s,seed,reason="")):
            with self.assertRaises(ValueError):
                s.save_linked_comparison(seed,snap,NOTES)
            self.assertEqual(self._state(),frozen)
        source_file=self.root/"SYN cross window.ecl5_11"
        s.save(source_file)
        other=self._store(Workstation511,"other")
        other.open(source_file)
        prior=deepcopy(other.project)
        with self.assertRaises(ValueError):
            other.save_linked_comparison(seed,fresh,NOTES)
        self.assertEqual(other.project,prior)
        s.lab.save("record",dict(observations="SYN unrelated intervening research note"), f["eid"])
        changed=self._state()
        with self.assertRaises(ValueError):
            s.save_linked_comparison(seed,fresh,NOTES)
        self.assertEqual(self._state(),changed)

    def test_archive_and_last_write_fail_without_extra_or_counter_changes(self):
        s,f=self.s,self.f
        seed=self._seed(s,f)
        new=self._snapshot(s,seed)
        old=self._state()
        original=s._change

        def fail(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError("SYN fault at final publish")

        with patch.object(s,"_change",side_effect=fail):
            with self.assertRaisesRegex(RuntimeError,"SYN fault"):
                s.save_linked_comparison(seed,new,NOTES)
        self.assertEqual(self._state(),old)
        item=next(d for d in s.project["datasets"] if d["id"]==f["did"])
        item["source"]["archive_b64"]="U1lOIQ=="
        damaged=self._state()
        with self.assertRaises(ValueError):
            s.save_linked_comparison(seed,new,NOTES)
        self.assertEqual(self._state(),damaged)

    def test_one_wrong_edge_or_missing_transaction_marker_is_rejected(self):
        from electrochem_lab.workstation.comparison_lineage511 import (
            seal_comparison_lineage, validate_comparison_lineages)
        s,f=self.s,self.f
        seed=self._seed(s,f)
        snap=self._snapshot(s,seed)
        prior=self._state()
        original=s._change

        def missing_marker(*args,**kwargs):
            original(*args,**kwargs)
            s.project["history"].pop()

        with patch.object(s,"_change",side_effect=missing_marker):
            with self.assertRaises(ValueError):
                s.save_linked_comparison(seed,snap,NOTES)
        self.assertEqual(self._state(),prior)
        child=s.save_linked_comparison(seed,snap,NOTES)
        current=s.comparison_lineage(child)
        shadow=deepcopy(s.project)
        shadow["extra511"]["comparison_revisions"]=[]
        bad=seal_comparison_lineage(shadow,f["parents"][1],current["child"],f["receipt"]["id"])
        shadow["extra511"]["comparison_revisions"]=[bad]
        self.assertNotEqual(current["incoming"]["digest"],bad["digest"])
        with self.assertRaises(ValueError):
            validate_comparison_lineages(shadow)
        orphan=deepcopy(s.project)
        orphan["extra511"]["comparison_revisions"]=[]
        with self.assertRaises(ValueError):
            validate_comparison_lineages(orphan)

    def test_historical_lineage_survives_later_real_correction_not_publication(self):
        s,f=self.s,self.f
        seed=self._seed(s,f)
        snap=self._snapshot(s,seed)
        entry=s.save_linked_comparison(seed,snap,NOTES)
        old=s.comparison_lineage(entry)
        (s.commit_identity_rebind(s.preview_identity_rebind(
             f["eid"],f["did"],f["old_aid"],actor="SYN",reason="核对后人工登记再次更正")))
        self.assertFalse(comparison_status(CompareSource(s),snap)["publishable"])
        p=self.root/"SYN later correction.ecl5_11"
        s.save(p)
        s.open(p)
        self.assertEqual(s.comparison_lineage(entry),old)
        self.assertFalse(comparison_status(CompareSource(s),snap)["publishable"])
