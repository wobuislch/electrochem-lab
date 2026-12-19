"""I09: stable attachment-only read projection, including equal timestamps."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from electrochem_lab.desktop import project
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.service5_17 import Workstation517


class Import519CompatibilityOrder(TestCase):
    def test_reverse_identifiers_and_tie_before_after_read_only_reopen(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as name:
            p = Path(name)
            service = Workstation517(p/"writer")
            scope = service.add_experiment("合成主实验")
            outside = service.add_experiment("另一个合成实验")
            ids = ("f"*32, "8"*32, "4"*32, "1"*32)
            stamp1="2026-01-01T00:00:00.000000+00:00"
            stamp2="2026-01-01T00:00:01.000000+00:00"
            trace=LabTrace(service)
            with patch("electrochem_lab.workstation.lab_trace.uuid4",
                       side_effect=[UUID(h) for h in ids]), patch(
                           "electrochem_lab.workstation.lab_trace._now",
                           side_effect=[stamp1,stamp2,stamp2,stamp1]):
                for i, eid in enumerate((scope,scope,scope,outside)):
                    file=p/f"generated-{i}.txt"
                    file.write_bytes(b"synthetic "+bytes([i]))
                    trace.attach("record",eid,file)
            def flags(w):
                return (w.generation,w.dirty,project._dump(w.project))
            pending=flags(service)
            before=trace.attachments("record",scope)
            self.assertEqual([row["id"] for row in before],[ids[0],ids[2],ids[1]])
            self.assertEqual([row["id"] for row in trace.attachments("record",outside)],[ids[3]])
            self.assertEqual(flags(service),pending)
            # Projection must remain detached; original entries/order are unchanged.
            trace.attachments()[0]["name"]="not in project"
            self.assertEqual(flags(service),pending)
            self.assertEqual(list(service.project["lab52"]["attachments"]),list(ids))
            loc=p/"baseline.ecl5_17"
            service.save(loc)
            service.release_drafts()
            payload=loc.read_bytes()
            reader=Workstation517(p/"reader")
            try:
                reader.open(loc)
                self.assertEqual(list(reader.project["lab52"]["attachments"]),sorted(ids))
                cold=flags(reader)
                self.assertEqual(LabTrace(reader).attachments("record",scope),before)
                self.assertFalse(reader.dirty)
                self.assertEqual(flags(reader),cold)
                self.assertEqual(loc.read_bytes(),payload)
            finally:
                reader.release_drafts()
