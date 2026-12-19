"""Independent Windows-process bookmark conflicts; synthetic projects and temporary state only."""
import hashlib
import multiprocessing
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest import TestCase

from electrochem_lab.workstation.service5_20 import Workstation520


def _worker(doc, prefs, pipe, gate):
    service = Workstation520(prefs)
    try:
        service.open(doc)
        pipe.send(("ready", os.getpid(), service.project["id"]))
        shown = None
        while True:
            cmd, plan = pipe.recv()
            if cmd == "quit":
                break
            try:
                if cmd == "race":
                    pipe.send(("armed", os.getpid()))
                    if not gate.wait(20):
                        raise RuntimeError("start gate timed out")
                    cmd = "pin"
                if cmd == "show":
                    shown = service.resolve_resume()["marker_revision"]
                    answer = shown
                elif cmd == "pin-shown":
                    answer = service.pin_resume(plan, expected=shown)["state"]
                elif cmd == "clear-shown":
                    answer = service.clear_resume(expected=shown)["state"]
                elif cmd == "pin":
                    answer = service.pin_resume(plan)["state"]
                elif cmd == "clear":
                    answer = service.clear_resume()["state"]
                elif cmd == "resolve":
                    r = service.resolve_resume()
                    answer = (r["state"], r["plan_id"])
                elif cmd == "reopen":
                    service.open(doc)
                    answer = service.project["id"]
                else:
                    raise AssertionError(cmd)
                pipe.send(("ok", answer))
            except (ValueError, OSError) as error:
                pipe.send(("rejected", str(error)))
    finally:
        service.release_drafts()
        pipe.close()


class MarkerProcess5201Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        # Two independently created, valid project identities, not renamed clones.
        from test_resume520 import Resume520Tests
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.seeds = []
        for i in (0, 1):
            Resume520Tests.setUpClass()
            try:
                saved = Path(cls.folder.name) / ("s%d.ecl5_17" % i)
                shutil.copyfile(Resume520Tests.seed, saved)
                cls.seeds.append((saved, Resume520Tests.pid))
            finally:
                Resume520Tests.doClassCleanups()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path, self.prefs = root / "正式 合成.ecl5_17", root / "独立偏好"
        self.base, self.second = self.seeds
        shutil.copyfile(self.base[0], self.path)
        self.ctx = multiprocessing.get_context("spawn")
        self.gate = self.ctx.Event()

    def window(self):
        pipe, child = self.ctx.Pipe()
        proc = self.ctx.Process(target=_worker, args=(self.path, self.prefs, child, self.gate))
        proc.start()
        child.close()
        def cleanup():
            if proc.is_alive():
                try: pipe.send(("quit", None))
                except (OSError, EOFError): pass
            proc.join(20)
            if proc.is_alive():
                proc.terminate()
                proc.join(10)
            pipe.close()
        self.addCleanup(cleanup)
        reply = self.recv(pipe)
        self.assertEqual(reply[0], "ready", reply)
        return pipe, reply[1], reply[2]

    def recv(self, pipe):
        self.assertTrue(pipe.poll(55), "synthetic child did not reply")
        return pipe.recv()

    def ask(self, pipe, command, plan=None):
        pipe.send((command, plan))
        return self.recv(pipe)

    def blocked(self, reply):
        self.assertEqual(reply[0], "rejected", reply)
        self.assertRegex(reply[1], "重载|重新打开|刷新")

    def digest(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_replaced_formal_file_stale_process_cannot_clear_or_pin_after_refresh(self):
        a, pid_a, id_a = self.window()
        self.assertEqual(self.ask(a, "pin", self.base[1]), ("ok", "ready"))
        shutil.copyfile(self.second[0], self.path)
        b, pid_b, id_b = self.window()
        self.assertNotEqual(pid_a, pid_b); self.assertNotEqual(id_a, id_b)
        before = self.digest()
        self.assertEqual(self.ask(b, "pin", self.second[1]), ("ok", "ready"))
        index, = (self.prefs / "resume-520").glob("*.json")
        marker = index.read_bytes()
        self.assertNotEqual(self.ask(a, "resolve")[1][0], "ready")
        self.blocked(self.ask(a, "clear"))
        self.blocked(self.ask(a, "pin", self.base[1]))
        self.assertEqual(index.read_bytes(), marker)
        self.assertEqual(self.ask(b, "resolve"), ("ok", ("ready", self.second[1])))
        self.assertEqual(self.digest(), before)

    def test_same_project_pin_clear_aba_does_not_authorize_stale_window(self):
        before = self.digest()
        a, p, ident = self.window(); b, q, other = self.window()
        self.assertNotEqual(p, q); self.assertEqual(ident, other)
        self.assertEqual(self.ask(b, "pin", self.base[1]), ("ok", "ready"))
        self.blocked(self.ask(a, "clear"))
        self.blocked(self.ask(a, "pin", self.base[1]))
        self.assertEqual(self.ask(b, "clear"), ("ok", "none"))
        self.blocked(self.ask(a, "pin", self.base[1]))  # absent -> pin -> absent
        self.assertEqual(self.ask(a, "resolve"), ("ok", ("none", None)))
        self.assertEqual(self.ask(a, "pin", self.base[1]), ("ok", "ready"))
        self.assertEqual(self.ask(b, "resolve"), ("ok", ("ready", self.base[1])))
        self.assertEqual(self.ask(a, "clear"), ("ok", "none"))
        self.assertEqual(self.ask(a, "pin", self.base[1]), ("ok", "ready"))
        self.blocked(self.ask(b, "clear"))  # same bytes again, different publication
        self.assertEqual(self.ask(a, "resolve"), ("ok", ("ready", self.base[1])))
        self.assertEqual(self.digest(), before)

    def test_simultaneous_pin_one_winner_one_reload_project_untouched(self):
        before = self.digest()
        a, pa, ident = self.window(); b, pb, ident_b = self.window()
        self.assertNotEqual(pa, pb); self.assertEqual(ident, ident_b)
        for pipe in (a, b): pipe.send(("race", self.base[1]))
        for pipe in (a, b): self.assertEqual(self.recv(pipe)[0], "armed")
        self.gate.set()
        answers = [self.recv(a), self.recv(b)]
        self.assertEqual(sorted(r[0] for r in answers), ["ok", "rejected"], answers)
        self.blocked(next(r for r in answers if r[0] == "rejected"))
        self.assertEqual(self.ask(a, "resolve"), ("ok", ("ready", self.base[1])))
        self.assertEqual(self.digest(), before)


    def test_old_display_version_rejected_even_after_background_resolution(self):
        before = self.digest()
        a, pa, _ = self.window(); b, pb, _ = self.window()
        self.assertNotEqual(pa, pb)
        reply = self.ask(a, "show")
        self.assertRegex(reply[1], "^[0-9a-f]{64}$")
        self.assertEqual(self.ask(b, "pin", self.base[1]), ("ok", "ready"))
        self.assertEqual(self.ask(a, "resolve"), ("ok", ("ready", self.base[1])))
        self.blocked(self.ask(a, "pin-shown", self.base[1]))
        self.blocked(self.ask(a, "clear-shown"))
        self.assertEqual(self.ask(b, "resolve"), ("ok", ("ready", self.base[1])))
        self.assertEqual(self.digest(), before)
