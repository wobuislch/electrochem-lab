from types import SimpleNamespace
from unittest import TestCase
from electrochem_lab.v60.reader import QuestionReader

class ReaderContract(TestCase):
    def test_choices_only_read_id_list_not_expensive_context(self):
        svc = SimpleNamespace(followup_review_plans=lambda:[
            {"id":"alpha","name":"同名","started":False},
            {"id":"beta","name":"同名","started":True}])
        self.assertEqual([(r.id,r.has_execution) for r in QuestionReader(svc).choices()],
                         [("alpha",False),("beta",True)])

    def test_ambiguous_duplicate_or_missing_plan_fails_closed(self):
        for rows in ([{"id":"x","name":"A","started":True}]*2,
                     [{"id":" ","name":"A","started":True}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                QuestionReader(SimpleNamespace(followup_review_plans=lambda: rows)).choices()

    def test_wrong_project_or_returned_plan_is_rejected_before_projection(self):
        calls=[]
        def resolve(pid):
            calls.append(pid)
            return {"project_id":"other", "plan_id":pid}
        r=QuestionReader(SimpleNamespace(resume_context=resolve))
        with self.assertRaises(ValueError): r.read("this","requested-id")
        self.assertEqual(calls,["requested-id"])
        r=QuestionReader(SimpleNamespace(resume_context=lambda _:{"project_id":"this","plan_id":"wrong"}))
        with self.assertRaises(ValueError): r.read("this","requested-id")

    def test_null_selection_does_not_call_resolver(self):
        with self.assertRaises(ValueError): QuestionReader(object()).read("project",None)
