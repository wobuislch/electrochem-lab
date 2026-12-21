"""Trace two distinct kinds of saved evidence without distributing project data."""
from unittest import TestCase
import test_resume520 as fixture
from electrochem_lab.v60.r2_trace import R2TraceReader

class GeneratedTrace(TestCase):
    setUpClass=classmethod(fixture.Resume520Tests.setUpClass.__func__)
    setUp=fixture.Resume520Tests.setUp
    start=fixture.Resume520Tests.start
    propose=fixture.Resume520Tests.propose

    def test_observed_uses_target_inputs_and_model_uses_fit_inputs(self):
        entry=self.s.commit_ac(self.propose(),fixture.NOTES)
        self.s.save()
        untouched=self.doc.read_bytes()
        snapshot=self.s.read_followup_result(self.pid,entry)["entry"]["snapshot"]
        delta,=snapshot["deltas"]
        reader=R2TraceReader(self.s)
        view=reader.read(self.s.project["id"],self.pid)
        frame=reader.read_trace(view,entry)
        self.assertEqual(frame.target_x,2.)
        evidence={}
        for metric in ("observed","model"):
            choice,=(c for c in frame.choices if c.side=="C-A" and c.x==2. and c.metric==metric)
            point=reader.read_point(view,choice.key)
            self.assertIsNotNone(point.choice.value)
            self.assertEqual(point.choice.value,delta["observed" if metric=="observed" else "predicted"])
            evidence[metric]={(s.side,s.point_x,s.dataset_id) for s in point.sources}
        self.assertEqual({(s,x) for s,x,_ in evidence["observed"]},{("A",2.),("C",2.)})
        self.assertTrue(evidence["observed"]<evidence["model"])
        self.assertEqual(untouched,self.doc.read_bytes())
