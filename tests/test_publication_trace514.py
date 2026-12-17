"""Read-only 5.14 evidence queries over fresh synthetic Windows output/reopen cases."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from electrochem_lab.workstation import comparison_figure_output513 as figure
from electrochem_lab.workstation import publication_trace514 as lookup
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_figure_drafts513 import DEFAULT_STYLE
from electrochem_lab.workstation.service5_13 import Workstation513
import test_identity_reanalysis59 as replay
import test_identity_rebind58 as binding


class PublicationTrace514Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        s = Workstation513(cls.root / "source state")
        cls.addClassCleanup(s.release_drafts)
        register = s.lab.save

        def technical(kind, values, *args, **kwargs):
            if kind == "acquisition" and values.get("repeat_type") == "独立采集":
                values = {**values, "repeat_type":"技术重复"}
            return register(kind, values, *args, **kwargs)

        with patch.object(s.lab, "save", side_effect=technical):
            cls.eids, ab, _, cls.eid, cls.aid, cls.target, cls.did = binding.Rebind58Tests._fixture(s, cls.root)
        s.update_experiment(cls.eid, method="i-t", analyte="X",
                            batch_id=s.lab.get("acquisition", cls.aid)["batch_id"])
        registered = s.lab.get("acquisition", cls.aid)
        cls.target = s.lab.save("acquisition",
            {k: registered[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id",
                                        "method", "status", "repeat_type")}
            | dict(name="SYN exact replacement in original group", replicate_id="SYN alternate acquisition"))
        make = SimpleNamespace(s=s, a=cls.aid, eid=cls.eid, root=cls.root)
        ids = [cls.did, *[replay.IdentityReanalysis59Tests.other_curve(make, x) for x in (1, 3, 4)]]
        s.analyze(ids, replay.PARAMS)
        fit_id = s.fit(ids)["fit_id"]
        source = CompareSource(s)
        candidate = {r["fit_id"]:r["id"] for r in list_candidates(source)}[fit_id]
        a = s.read_figure_source(ab)["entry"]["snapshot"]["series"][0]["id"]
        cls.snap = build_comparison(source, [a,candidate], target_x=2.0,
                                   confirmation="SYN deliberately compares different recorded conditions.")
        notes = dict(observation="synthetic exact pair", interpretation="", next_step="")
        cls.entries = [s.save_comparison(cls.snap, notes), s.save_comparison(cls.snap, notes), ab]
        cls.project = cls.root / "SYN source project.ecl5_13"
        s.save(cls.project)
        cls.drafts = [s.save_figure_draft(e, DEFAULT_STYLE)["id"] for e in cls.entries]
        cls.pending_draft = s.save_figure_draft(cls.entries[0], {**DEFAULT_STYLE, "grid":True})["id"]
        s.save()

        # Real writer/registration, with independent SVG graphics tested by the
        # exporter suite. Small deterministic safe SVG keeps these structural
        # readback tests free of font setup and timing dependencies.
        cls.files, cls.exports, cls.csv = [], [], []
        for i, draft in enumerate(cls.drafts):
            path = cls.root / f"synthetic publication {i}.svg"
            with patch.object(figure, "_render", return_value=f'<svg xmlns="http://www.w3.org/2000/svg"><title>SYN {i}</title></svg>'.encode()):
                row = s.write_figure_svg(s.prepare_figure_svg(draft), path)["receipt"]
            cls.exports.append(row)
            cls.files.append(path)
            entry = s.read_figure_source(cls.entries[i])["entry"]
            token = s.prepare_csv_receipt(entry["entry_id"], entry["snapshot"]["digest"])
            cls.csv.append(s.write_csv_receipt(token, cls.root/f"SYN companion {i}.csv")["receipt"])
        s.save()
        cls.original_sha = sha256(cls.project.read_bytes()).hexdigest()

    def setUp(self):
        self.work = self.root / self._testMethodName
        self.work.mkdir()
        self.s = Workstation513(self.work / "private autosave")
        self.addCleanup(self.s.release_drafts)
        self.s.open(self.project)

    def resolve(self, index=0, *, pin=None, cancelled=None):
        if pin is None:
            pin = lookup.prepare_publication_review(self.s)
        data = self.files[index].read_bytes()
        return lookup.resolve_publication_review(self.s, pin, len(data), sha256(data).hexdigest(), cancelled=cancelled)

    def state(self):
        return deepcopy(self.s.project), self.s.generation, self.s.dirty, lookup._durability(self.s)

    def correction(self):
        return self.s.preview_identity_rebind(self.eid, self.did, self.target, actor="SYN control",
                     reason="Confirm exact synthetic acquisition in the original execution notebook")

    def test_exact_entry_distinguishes_same_snapshot_and_links_only_its_own_csv(self):
        before = self.state()
        a, b = self.resolve(), self.resolve(1)
        for got, i in ((a,0),(b,1)):
            self.assertEqual(got["status"], "matched", got)
            self.assertEqual(got["receipt"], self.exports[i])
            self.assertEqual(got["draft"]["id"], self.drafts[i])
            self.assertEqual(got["entry"]["entry_id"], self.entries[i])
            self.assertEqual(got["companion_csv"], [self.csv[i]])
            self.assertEqual(got["companion_csv_state"], "known")
            self.assertEqual(got["comparison"]["state"], "current", got["comparison"])
        self.assertEqual(a["receipt"]["snapshot_digest"], b["receipt"]["snapshot_digest"])
        self.assertNotEqual(a["receipt"]["entry_digest"], b["receipt"]["entry_digest"])
        self.assertNotEqual(a["companion_csv"], b["companion_csv"])
        a["draft"]["style"]["grid"] = True
        self.assertEqual(self.state(), before)
        self.assertEqual(sha256(self.project.read_bytes()).hexdigest(), self.original_sha)

    def test_byte_mismatch_cancelled_and_scope_are_not_false_matches(self):
        pin = lookup.prepare_publication_review(self.s)
        data = self.files[0].read_bytes()
        modified = b"X" + data[1:]
        before = self.state()
        for scale, digest in ((len(data), sha256(modified).hexdigest()), (1,None)):
            got = lookup.resolve_publication_review(self.s, pin, scale, digest)
            self.assertEqual(got["status"], "unmatched")
            self.assertIsNone(got["receipt"])
        self.assertEqual(self.resolve(pin=pin, cancelled=lambda: True)["status"], "cancelled")
        self.assertEqual(self.state(), before)
        self.s.new("SYN another project")
        self.assertEqual(self.resolve(pin=pin)["status"], "unavailable")
        self.assertEqual(self.resolve()["status"], "unmatched")

    def test_real_identity_correction_matches_older_svg_still_historical_and_impact_exact(self):
        proposal = self.correction()
        impacts = lookup.figure_publication_impact(self.s, proposal["impact"])
        self.assertEqual({r["id"] for r in impacts}, {e["id"] for e in self.exports[:2]})
        event = self.s.commit_identity_rebind(proposal)
        formal = self.work / "SYN corrected formal file.ecl5_13"
        self.s.save(formal)
        self.s.open(formal)
        before = self.state()
        got = self.resolve()
        self.assertEqual(got["status"], "matched")
        self.assertEqual(got["comparison"]["state"], "historical", got["comparison"])
        self.assertEqual(got["corrections_state"], "known")
        correction, = got["corrections"]
        self.assertEqual((correction["id"], correction["dataset_id"]), (event["id"], self.did))
        self.assertEqual(correction["before"]["acquisition_id"], self.aid)
        self.assertEqual(correction["after"]["acquisition_id"], self.target)
        self.assertEqual(got["companion_csv"], [self.csv[0]])
        self.assertEqual(self.resolve(2)["comparison"]["state"], "current")
        self.assertEqual(self.resolve(2)["corrections"], [])
        with self.assertRaises(ValueError):
            self.s.prepare_figure_svg(self.drafts[0])
        self.assertEqual(lookup.figure_publication_impact(
            self.s, event["impact"], event_id=event["id"]), impacts)
        self.assertEqual(self.state(), before)

    def test_exact_ordinals_exclude_later_svg_without_wall_clock_comparison(self):
        event = self.s.commit_identity_rebind(self.correction())
        with self.assertRaises(ValueError):
            lookup.figure_publication_impact(self.s, {**event["impact"], "comparisons":[]}, event_id=event["id"])
        log = self.s.project["history"]
        late = next(r for r in log if r.get("figure_export_id") == self.exports[1]["id"])
        # Independent synthesized chronology counterexample: the stamped UTC
        # remains earlier but the corresponding marker is after this event.
        log.remove(late)
        log.append(late)
        got = lookup.figure_publication_impact(self.s, event["impact"], event_id=event["id"])
        self.assertEqual([r["id"] for r in got], [self.exports[0]["id"]])
        self.assertEqual(self.resolve(1)["corrections"], [])
        log.remove(next(r for r in log if r.get("identity_rebind_id") == event["id"]))
        with self.assertRaisesRegex(ValueError, "顺序"):
            lookup.figure_publication_impact(self.s, event["impact"], event_id=event["id"])
        outcome = self.resolve()
        self.assertEqual(outcome["status"], "matched")
        self.assertEqual(outcome["corrections_state"], "unavailable")
        self.assertEqual(outcome["comparison"]["state"], "unknown")

    def test_actual_condition_change_stays_historical_without_identity_event(self):
        preview = self.s.preview_condition_correction(self.eid, mode="actual",
            values=dict(conditions="SYN 27 °C", protocol="i-t", parameters=[dict(name="温度",value=27,unit="°C")]), actor="SYN",
            reason="C confirmed logged condition was transcribed incorrectly")
        self.s.commit_condition_correction(preview)
        before = self.state()
        got = self.resolve()
        self.assertEqual(got["status"], "matched")
        self.assertEqual(got["comparison"]["state"], "historical")
        self.assertEqual(got["corrections_state"], "known")
        self.assertEqual(got["corrections"], [])
        self.assertEqual(self.state(), before)

    def test_unknown_current_evidence_does_not_erase_exact_byte_match(self):
        self.s.project["datasets"][0]["source"]["archive_b64"] = "YQ=="
        before = self.state()
        got = self.resolve()
        self.assertEqual(got["status"], "matched")
        self.assertEqual(got["comparison"]["state"], "unknown", got["comparison"])
        self.assertEqual(self.state(), before)

    def test_unsaved_bound_row_and_formal_save_without_generation_invalidate_pin(self):
        path = self.work / "synthetic not yet formal.svg"
        with patch.object(figure, "_render", return_value=b"<svg/>"):
            pending = self.s.write_figure_svg(self.s.prepare_figure_svg(self.pending_draft), path)["receipt"]
        before = lookup.prepare_publication_review(self.s)
        epoch = self.s.generation
        def chosen(pin):
            return lookup.resolve_publication_review(self.s, pin, pending["size_bytes"], pending["sha256"])
        self.assertEqual(chosen(before)["status"], "unmatched")
        proposal = self.correction()
        self.assertNotIn(pending["id"], {r["id"] for r in lookup.figure_publication_impact(self.s, proposal["impact"])})
        self.s.save(self.work / "SYN durable.ecl5_13")
        self.assertGreater(self.s.generation, epoch)
        self.assertEqual(chosen(before)["status"], "unavailable")
        # Even with the current epoch inserted, the old formal ledger is not a
        # valid pin. Generation alone is not the saved-file proof.
        self.assertEqual(chosen({**before, "generation": self.s.generation})["status"], "unavailable")
        self.assertEqual(chosen(lookup.prepare_publication_review(self.s))["receipt"], pending)

    def test_duplicate_formal_fingerprint_is_ambiguous_even_with_two_exact_valid_bindings(self):
        # A fully ledger-valid ambiguity: build an independent entry's receipt
        # with the same two byte fields, not a forged project/source identity.
        p = self.s.project
        draft = next(r for r in p["extra513"]["figure_drafts"] if r["id"] == self.drafts[1])
        base = self.exports[0]
        fields = figure._binding(p, draft, uuid4().hex)
        row = {**fields, **{k:base[k] for k in ("format", "sha256", "size_bytes", "exported_at")}}
        row["digest"] = figure._digest(row)
        p["extra513"]["figure_exports"].append(row)
        p["history"].append(dict(event=figure._EVENT, at=row["exported_at"], **figure._audit_fields(row)))
        self.s.save(self.work / "SYN ambiguity fixture.ecl5_13")
        got = self.resolve()
        self.assertEqual(got["status"], "ambiguous", got)
        self.assertIsNone(got["entry"])

    def test_generation_is_rechecked_after_authority_on_the_detached_state(self):
        pinned = lookup.prepare_publication_review(self.s)
        actual = lookup._check_scientific_state

        def changed(stream, entry):
            self.assertIsNot(stream.service.project, self.s.project)
            self.assertIsNot(stream.service._lock, self.s._lock)
            got = actual(stream, entry)
            self.assertEqual(got["state"], "current")
            self.s.open(self.project)  # exact same project/receipts, new generation
            return got

        with patch.object(lookup, "_check_scientific_state", side_effect=changed):
            checked = self.resolve(pin=pinned)
        self.assertEqual(checked["status"], "unavailable")
        self.assertIsNone(checked["actual_sha256"])
