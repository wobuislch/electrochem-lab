"""Synthetic, production codec and local file boundary checks for method cards."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from electrochem_lab.desktop import workflow
from electrochem_lab.workstation import method_card516 as card


def _project_template(method="i-t", y_unit="uA"):
    return dict(schema=1,name="SYN SOURCE SECRET / C:/SYN-private/instrument",
                fields=dict(method=method,x_unit="s",y_unit=y_unit),
                columns=dict(x=0,y=1,header_row=0),
                analysis=dict(start=0,end=3,closed="right"))


def _envelope(recipe):
    # Independent canonical implementation for deliberately hostile inputs;
    # this does not delegate rejection to the writer under test.
    def encode(value):
        return json.dumps(value,sort_keys=True,separators=(",",":"),
                          ensure_ascii=False,allow_nan=False).encode("utf-8")
    return encode(dict(format="electrochem-lab.method-card",version=1,
                       recipe=recipe,recipe_sha256=sha256(encode(recipe)).hexdigest()))


class MethodCardCodecTests(TestCase):
    def setUp(self):
        super().setUp()
        self.template = _project_template()
        self.recipe = card.project_recipe(self.template)
        self.blob = card.encode_method_card(self.recipe)

    def test_canonical_hash_has_exact_scientific_payload_no_name(self):
        expected = (b'{"analysis":{"baseline":"none","closed":"right","degree":2,'
                    b'"end":3,"smooth":"none","start":0,"width":11},'
                    b'"columns":{"header_row":0,"x":0,"y":1},'
                    b'"fields":{"method":"i-t","x_unit":"s","y_unit":"uA"}}')
        parsed = card.decode_method_card(self.blob)
        self.assertEqual(set(parsed),{"format","version","recipe","recipe_sha256"})
        self.assertEqual((parsed["recipe"],parsed["recipe_sha256"]),
                         (json.loads(expected),sha256(expected).hexdigest()))
        self.assertEqual(card.recipe_sha256(self.recipe),sha256(expected).hexdigest())
        self.assertNotIn(b"SYN",self.blob)
        self.assertNotIn(b'"name"',self.blob)
        self.assertNotIn(b"instrument",self.blob)
        self.assertIsNot(parsed["recipe"]["fields"],self.template["fields"])
        self.assertEqual(self.blob,card.encode_method_card(parsed["recipe"]))
        another = deepcopy(self.template)
        another["name"] = "SYN entirely different study"
        self.assertEqual(card.encode_method_card(card.project_recipe(another)),self.blob)

    def test_alias_and_numeric_normalization_preserve_recipe_semantics(self):
        alias = deepcopy(self.template)
        alias["fields"] = dict(method="i\u2011t",x_unit="sec",y_unit="\u00b5A")
        alias["analysis"].update(start=-0.,end=3.,max_abs_slope=.125,
                                 max_noise_sd=.1,min_duration_s=2,
                                 limit_unit="\u00b5A",limit_time_unit="sec")
        a = card.project_recipe(alias)
        b = deepcopy(a)
        b["analysis"].update(start=0.0,end=3.0,min_duration_s=2.0)
        self.assertEqual(card.recipe_sha256(a),card.recipe_sha256(b))
        self.assertEqual(a["analysis"]["limit_unit"],"uA")
        self.assertEqual(a["analysis"]["limit_time_unit"],"s")
        self.assertEqual(a["analysis"]["max_abs_slope"],.125)
        self.assertEqual(a["analysis"]["max_noise_sd"],.1)
        with self.assertRaises(ValueError):
            card.project_recipe(alias | {"analysis":dict(alias["analysis"],limit_unit="mV")})
        with self.assertRaises(ValueError):
            card.project_recipe(alias | {"fields":dict(alias["fields"],x_unit="ms")})

    def test_transferred_method_keeps_actual_time_grid_model_and_units(self):
        recipe = card.decode_method_card(card.encode_method_card(
            card.project_recipe(_project_template("OCP","mV"))))["recipe"]
        target = dict(id="SYN NEW",x=[i*.5 for i in range(9)],y=[i*2+1 for i in range(9)],
                      mapping=dict(x=0,y=1,header_row=5),method="OCP",x_unit="s",y_unit="mV")
        named = {"schema":1,"name":"SYN fresh local name",**recipe}
        result, = workflow.run_batch(named,[target])["results"]
        # Window is (0,3] s, not the first three readings of the donor file.
        self.assertEqual((result["n"],result["mean"],result["x"],result["y_unit"]),
                         (6,8.,[.5,1.,1.5,2.,2.5,3.],"mV"))
        for invalid in [dict(target,y_unit="V"),dict(target,method="i-t"),
                        dict(target,mapping=dict(x=1,y=0)),dict(target,x=[0.,.5,1.,1.5])]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    workflow.apply_template(named,invalid)

    def test_closed_structure_method_dimensions_and_typed_columns(self):
        specimens = [
            {"fields":{"method":"OCP","x_unit":"s","y_unit":"uA"}},
            {"fields":{"method":"i-t [SYN secret protocol]","x_unit":"s","y_unit":"uA"}},
            {"fields":{"method":"i-t","x_unit":"mM","y_unit":"uA"}},
            {"fields":{"method":"i-t","x_unit":"s","y_unit":"nonsense"}},
            {"fields":{"method":"i-t","x_unit":"s","y_unit":"uA","experiment_id":"SYN"}},
            {"columns":{"x":0,"y":0}},{"columns":{"x":0}},{"columns":{"x":True,"y":1}},
            {"columns":{"x":0,"y":1,"header_row":-1}},
            {"columns":{"x":0,"y":1,"sample_id":"SYN"}},
            {"analysis":{"start":0,"end":2,"path":"SYN"}},
            {"analysis":{"start":0,"end":2,"closed":1}},
            {"analysis":{"start":True,"end":2}},
            {"analysis":{"start":3,"end":2}},
            {"analysis":{"start":0,"end":2,"read_time":None}},
            {"analysis":{"start":0,"end":2,"smooth":"savgol","width":9,"degree":6}},
            {"analysis":{"start":0,"end":2,"limit_unit":"mA","limit_time_unit":"s"}},
            {"name":"SYN secret donor name"},
        ]
        for change in specimens:
            sample = self.recipe | change
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    card.decode_method_card(_envelope(sample))
                with self.assertRaises(ValueError):
                    card.encode_method_card(sample)
        self.assertEqual(card.project_recipe(self.template | {
            "columns":{"x":0,"y":1}})["columns"], {"x":0,"y":1})

    def test_decoder_denies_duplicate_keys_nonfinite_fake_digest_and_extra(self):
        envelop = json.loads(self.blob)
        specimens = (
            self.blob.replace(b'"version":1', b'"version":1,"version":1'),
            self.blob.replace(b'"start":0', b'"start":0,"\\u0073tart":0'),
            self.blob.replace(b'"start":0', b'"start":NaN'),
            self.blob.replace(b'"start":0', b'"start":Infinity'),
            self.blob.replace(b'"start":0', b'"start":1e1000'),
            self.blob.replace(b'"end":3', b'"end":7'),
            self.blob.replace(b'"version":1', b'"version":true'),
            self.blob.replace(b'"version":1', b'"version":2'),
            json.dumps(dict(envelop,recipe_sha256="A"*64)).encode(),
            json.dumps(dict(envelop,source_file="SYN")).encode(),
            b"\xff" + self.blob, b"", b"[]" , b" [" * 5000 + b"]" * 5000,
        )
        for i, data in enumerate(specimens):
            with self.subTest(i=i):
                with self.assertRaises(ValueError):
                    card.decode_method_card(data)
        self.assertEqual(card.decode_method_card(b" \r\n" + self.blob),
                         card.decode_method_card(self.blob))

    def test_no_algorithm_label_or_coefficients_smuggled_through_recipe(self):
        template = deepcopy(self.template)
        template["fit"] = {"slope":1.25,"r2":1.}
        with self.assertRaises(ValueError):
            card.project_recipe(template)
        template = deepcopy(self.template)
        template["analysis"]["trend_model"] = "linear"
        with self.assertRaises(ValueError):
            card.project_recipe(template)
        template = deepcopy(self.template)
        template["analysis"]["end"] = 10 ** 400
        with self.assertRaises(ValueError):
            card.project_recipe(template)


class MethodCardFileTests(TestCase):
    def setUp(self):
        super().setUp()
        root = TemporaryDirectory(prefix="method-card516-")
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.blob = card.encode_method_card(card.project_recipe(_project_template()))

    def test_selected_file_one_protected_open_no_source_read_or_mutation(self):
        folder = self.root / "SYN \u4e2d\u6587 (space)"
        folder.mkdir()
        selected = folder / "SYN explicit.ECMETHOD"
        selected.write_bytes(self.blob)
        unrelated = folder / "SYN never opened.ecmethod"
        unrelated.write_bytes(b"not a method")
        with patch.object(card,"_read_fd",wraps=card._read_fd) as app_open:
            self.assertEqual(card.read_method_card(selected),card.decode_method_card(self.blob))
            app_open.assert_called_once_with(selected)
        self.assertEqual(selected.read_bytes(),self.blob)
        self.assertEqual(unrelated.read_bytes(),b"not a method")
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         sorted([selected.name,unrelated.name]))

    def test_size_gate_exact_boundary_and_oversize_zero_payload(self):
        selected = self.root / "SYN maximum.ecmethod"
        maximum = self.blob.ljust(card.MAX_CARD_BYTES,b" ")
        selected.write_bytes(maximum)
        total_request = []
        actual_read = os.read

        def observed(fd,size):
            total_request.append(size)
            return actual_read(fd,size)

        with patch.object(card.os,"read",side_effect=observed):
            card.read_method_card(selected)
        self.assertEqual(sum(total_request),card.MAX_CARD_BYTES)
        oversized = maximum + b" "
        for body in (oversized,b""):
            selected.write_bytes(body)
            with patch.object(card,"_read_fd",side_effect=AssertionError("size gate opened payload")):
                with self.assertRaises(ValueError):
                    card.read_method_card(selected)
            with self.assertRaises(ValueError):
                card.decode_method_card(body)

    def test_output_plain_local_new_only_and_no_parents_created(self):
        destination = self.root / "SYN new.ecmethod"
        self.assertEqual(card.method_card_output_path(destination),destination)
        self.assertFalse(destination.exists())
        destination.write_bytes(self.blob)
        for other in (destination,self.root / "SYN missing" / "SYN new.ecmethod",
                      self.root / "SYN relative.csv",Path("relative.ecmethod"),
                      self.root / "a" / ".." / "other.ecmethod"):
            with self.subTest(absolute=other):
                with self.assertRaises(ValueError):
                    card.method_card_output_path(other)
        self.assertEqual(destination.read_bytes(),self.blob)
        self.assertFalse((self.root/"SYN missing").exists())

    @skipUnless(os.name=="nt","Windows native nonsharing read")
    def test_active_writer_and_windows_aliases_denied(self):
        selected = self.root / "SYN editing.ecmethod"
        selected.write_bytes(self.blob)
        with selected.open("r+b"):
            with self.assertRaises(ValueError):
                card.read_method_card(selected)
        for alias in (selected.with_name("SYN:stream.ecmethod"),
                      r"\\localhost\unknown\SYN.ecmethod",
                      r"\\?\C:\example\SYN.ecmethod",
                      r"C:relative.ecmethod"):
            with self.subTest(alias=alias), \
                 patch.object(card,"_read_fd",side_effect=AssertionError("alias payload was read")):
                with self.assertRaises(ValueError):
                    card.read_method_card(alias)
                with self.assertRaises(ValueError):
                    card.method_card_output_path(alias)

    @skipUnless(os.name=="nt","Windows static NTFS junction")
    def test_static_junction_is_rejected_for_both_directions(self):
        actual = self.root / "SYN original folder"
        actual.mkdir()
        source = actual / "SYN valid.ecmethod"
        source.write_bytes(self.blob)
        link = self.root / "SYN junction"
        # Junction creation does not require admin on ordinary NTFS. Paths
        # originate in the disposable single test directory, never user input.
        process = subprocess.run([os.environ.get("ComSpec","cmd.exe"),"/d","/c",
                                  "mklink","/J",str(link),str(actual)],
                                 capture_output=True)
        if process.returncode:
            self.skipTest("cannot create an NTFS junction in this test location")
        self.addCleanup(link.rmdir)
        with patch.object(card,"_read_fd",side_effect=AssertionError("junction payload was read")):
            with self.assertRaises(ValueError):
                card.read_method_card(link/source.name)
            with self.assertRaises(ValueError):
                card.method_card_output_path(link/"SYN different.ecmethod")
        self.assertEqual(source.read_bytes(),self.blob)
        self.assertFalse((actual/"SYN different.ecmethod").exists())

