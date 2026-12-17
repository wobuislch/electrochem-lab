"""Synthetic filesystem controls for reverse SVG lookup; no SVG rendering or XML parsing."""
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from electrochem_lab.workstation import comparison_csv_check5121 as io
from electrochem_lab.workstation import publication_svg_match514 as match


class SvgMatchFile514Tests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        self.content = b"SYN opaque bytes <svg><label>unsupported markup & </svg>\n"
        self.file = self.folder / "SYN held image.svg"
        self.file.write_bytes(self.content)
        self.exact = sha256(self.content).hexdigest()
        self.service = {"generation": 12}
        self.provider_calls = []

    def verify(self, selected, *, candidates=None, cancelled=None):
        if candidates is None:
            candidates = {len(self.content): [self.exact]}
        pin = {"sizes": tuple(sorted(candidates)), "generation": self.service["generation"]}

        def prepare(service):
            self.assertIs(service, self.service)
            return pin

        def resolve(service, bound, size, digest, *, cancelled=None):
            self.assertIs(service, self.service)
            self.assertIs(bound, pin)
            self.provider_calls.append((size, digest))
            if self.service["generation"] != bound["generation"]:
                return match._result("unavailable", "SYN new generation")
            results = candidates.get(size, []).count(digest) if digest else 0
            status = ("matched" if results == 1 else "ambiguous" if results > 1 else "unmatched")
            return dict(match._result(status, "SYN identification only"),
                        actual_size=size, actual_sha256=digest)

        with patch.object(match, "prepare_publication_review", side_effect=prepare), \
                patch.object(match, "resolve_publication_review", side_effect=resolve):
            return match.review_saved_svg(self.service, selected, cancelled=cancelled)

    def test_explicit_moved_unicode_uses_one_handle_for_the_exact_opaque_bytes(self):
        changed = self.folder / "SYN 已改名 (副本).SVG"
        self.file.rename(changed)
        with patch.object(io, "_read_fd", wraps=io._read_fd) as reader:
            verdict = self.verify(changed)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(verdict["status"], "matched")
        self.assertEqual(self.provider_calls, [(len(self.content), self.exact)])
        self.assertNotIn(changed.name, str(verdict))
        self.assertNotIn(str(changed), str(verdict))
        self.assertFalse(self.file.exists())
        self.assertEqual(changed.read_bytes(), self.content)

    def test_same_length_edit_reaches_matcher_but_cannot_match_ids_or_names(self):
        payload = self.content[:5] + b"X" + self.content[6:]
        self.assertEqual(len(self.content), len(payload))
        self.file.write_bytes(payload)
        result = self.verify(self.file)
        self.assertEqual(result["status"], "unmatched")
        self.assertEqual(result["actual_sha256"], sha256(payload).hexdigest())
        self.assertNotEqual(result["actual_sha256"], self.exact)

    def test_wrong_size_or_empty_formal_set_has_no_payload_read(self):
        with self.file.open("ab") as stream:
            stream.write(b"\n")
        with patch.object(io, "_read_fd", side_effect=AssertionError("wrong length must not open")):
            result = self.verify(self.file)
        self.assertEqual(result["status"], "unmatched")
        self.assertEqual(self.provider_calls[-1], (len(self.content) + 1, None))
        with patch.object(match, "_measure_sizes", side_effect=AssertionError("no ledger -> no filesystem IO")):
            result = self.verify(self.file, candidates={})
        self.assertEqual(result["status"], "unmatched")
        self.assertEqual(self.provider_calls[-1], (None, None))

    def test_exact_bound_does_not_read_an_extra_byte_and_over_limit_never_opens(self):
        n = len(self.content)
        observed = []
        read = os.read

        def log(fd, count):
            observed.append(count)
            return read(fd, count)

        self.assertEqual(match._MAX_SVG_BYTES, 64 * 1024 * 1024)
        with patch.object(match, "_MAX_SVG_BYTES", n), patch.object(io.os, "read", side_effect=log):
            self.assertEqual(self.verify(self.file)["status"], "matched")
        self.assertEqual(observed, [n])
        self.file.write_bytes(self.content + b"\n")
        with patch.object(match, "_MAX_SVG_BYTES", n), \
                patch.object(io, "_read_fd", side_effect=AssertionError("oversized must never open")):
            result = self.verify(self.file)
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn(str(self.file), str(result))
        self.assertIsNone(result["actual_sha256"])

    def test_same_byte_duplicates_and_cancelled_read_do_not_select_a_receipt(self):
        verdict = self.verify(self.file, candidates={len(self.content): [self.exact, self.exact]})
        self.assertEqual(verdict["status"], "ambiguous")
        self.assertIsNone(verdict["receipt"])
        last = len(self.provider_calls)
        with patch.object(match, "prepare_publication_review", side_effect=AssertionError("cancel before project")):
            result = match.review_saved_svg(self.service, self.file, cancelled=lambda: True)
        self.assertEqual(result["status"], "cancelled")
        called = []
        read = os.read

        def log(fd, count):
            called.append(count)
            return read(fd, count)

        with patch.object(io, "_BLOCK", 7), patch.object(io.os, "read", side_effect=log):
            result = self.verify(self.file, cancelled=lambda: bool(called))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(called, [7])
        self.assertEqual(len(self.provider_calls), last)
        self.assertIsNone(result["actual_sha256"])

    def test_switch_while_reading_does_not_return_a_stale_success(self):
        read = os.read

        def during(fd, count):
            self.service["generation"] += 1
            return read(fd, count)

        with patch.object(io.os, "read", side_effect=during):
            result = self.verify(self.file)
        self.assertEqual(self.provider_calls, [(len(self.content), self.exact)])
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["receipt"])
        self.assertIsNone(result["actual_sha256"])

    def test_relative_wrong_type_missing_and_lexical_network_aliases_fail_without_open(self):
        relative = self.file.name
        txt = self.file.with_suffix(".txt")
        txt.write_bytes(self.content)
        invalid = (relative, txt, self.folder / "SYN not here.svg", self.folder / ".." / "other.svg")
        if os.name == "nt":
            invalid += (r"\\synthetic.invalid\never\target.svg", r"\\.\C:\SYN.svg",
                        r"\\?\UNC\synthetic.invalid\never\target.svg", str(self.file) + ":other.svg")
        with patch.object(io, "_read_fd", side_effect=AssertionError("invalid must not open")):
            for selected in invalid:
                with self.subTest(target=selected):
                    verdict = self.verify(selected)
                    self.assertEqual(verdict["status"], "unavailable", verdict)
                    self.assertIsNone(verdict["actual_sha256"])
                    self.assertNotIn(str(selected), str(verdict))

    @skipUnless(os.name == "nt", "Windows only: native junction, mapped alias gate, writer sharing")
    def test_native_junction_and_open_writer_fail_with_no_payload(self):
        junction = self.folder / "SYN directory junction"
        tangible = self.folder / "SYN actual"
        tangible.mkdir()
        path = tangible / self.file.name
        path.write_bytes(self.content)
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(tangible)],
                       check=True, capture_output=True)
        try:
            self.assertTrue(junction.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            with patch.object(io, "_read_fd", side_effect=AssertionError("junction must not open")):
                verdict = self.verify(junction / path.name)
            self.assertEqual(verdict["status"], "unavailable")
        finally:
            os.rmdir(junction)  # Remove the one new reparse directory itself; no recursion.
        with patch.object(io, "_windows_device", return_value=r"\??\C:\synthetic_dos_alias"), \
                patch.object(io, "_ordinary", side_effect=AssertionError("alias must not reach path stat")):
            verdict = self.verify(path)
        self.assertEqual(verdict["status"], "unavailable")
        with path.open("r+b", buffering=0), \
                patch.object(io.os, "read", side_effect=AssertionError("file open for writing must not be read")):
            verdict = self.verify(path)
        self.assertEqual(verdict["status"], "unavailable")
        self.assertEqual(self.verify(path)["status"], "matched")

