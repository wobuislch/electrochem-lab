"""Synthetic tests. No contact with an acquisition, registration DB or network."""
import json
import unittest
from importlib.util import find_spec

from electrochem_lab.science.kinetics import (
    COTTRELL_REQUIRED, compare_models, fit_kinetics, predict, truncation_study,
)


@unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "requires numpy and scipy")
class TestKinetics(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.np = np
        self.x = np.arange(1, 601) * 0.1
        self.y = -3.2 + 4.0 * np.exp(-self.x / 3.5)

    def test_signed_recovery_all_empirical_models(self):
        np, x, y = self.np, self.x, self.y
        examples = {
            "single": (y, {"c": -3.2, "a": 4., "tau_s": 3.5}),
            "double": (y - 1.2*np.exp(-x/17), {"c": -3.2, "a_fast": 4.,
                        "tau_fast_s": 3.5, "a_slow": -1.2, "tau_slow_s": 17.}),
            "drift": (y + x*0.027, {"tau_s": 3.5, "slope_per_s": 0.027}),
            "power": (7 - 3.3*x**-0.7, {"a": -3.3, "p": 0.7, "c": 7}),
        }
        for model, (observed, parameters) in examples.items():
            with self.subTest(model=model):
                f = fit_kinetics(x + 4, observed, model, unit="µA", origin_s=4)
                self.assertTrue(f["ok"])
                self.assertTrue(f["identifiable"], f["warnings"])
                for name, value in parameters.items():
                    self.assertAlmostEqual(f["params"][name], value, places=5)
                np.testing.assert_allclose(predict(f, x + 4), observed, atol=1e-8)
                self.assertIsNone(f["ci95"])
                if model == "drift":
                    self.assertIsNone(f["asymptote"])
                json.dumps(f, allow_nan=False)

    def test_independent_full_fit_and_iid_metrics(self):
        from scipy.optimize import curve_fit
        np, x = self.np, self.x
        v = self.y + np.random.default_rng(88).normal(0, 0.04, len(x))
        f = fit_kinetics(x, v, unit="mV", iid=True, initial=[3])
        # Different solver + all three unknowns simultaneously, not projection.
        vals, cov = curve_fit(lambda t,c,a,tau: c + a*np.exp(-t/tau), x, v,
                              p0=[-3, 3, 5], method="lm")
        np.testing.assert_allclose(list(f["params"].values()), vals, rtol=1e-5)
        self.assertIsNotNone(f["ci95"], f["warnings"])
        np.testing.assert_allclose(list(f["se"].values()), np.sqrt(np.diag(cov)), rtol=0.001)
        self.assertTrue(f["ci95"]["tau_s"][0] < f["params"]["tau_s"] < f["ci95"]["tau_s"][1])
        n, d = len(x), 4
        self.assertAlmostEqual(f["aicc"]-f["aic"], 2*d*(d+1)/(n-d-1))
        self.assertAlmostEqual(f["bic"]-f["aic"], d*(np.log(n)-2))
        self.assertAlmostEqual(f["aic"], n*(1 + np.log(2*np.pi*f["rmse"]**2))+2*d)
        self.assertIsNone(fit_kinetics(x, v, unit="mV")["aic"])

    def test_units_dependence_and_confounding(self):
        x, y, np = self.x, self.y, self.np
        v = y + 0.03*np.sin(x)
        f = fit_kinetics(x, v, unit="uA", iid=True)
        g = fit_kinetics(x, v*1e-6, unit="A", iid=True)
        self.assertAlmostEqual(f["params"]["tau_s"], g["params"]["tau_s"], places=5)
        self.assertAlmostEqual(f["rmse"], g["rmse"]*1e6)
        self.assertGreater(f["residual_lag1"], 0.9)
        self.assertIsNone(f["aic"])
        self.assertIsNone(f["ci95"])
        duplicate = fit_kinetics(x, y, "double", unit="mV", iid=True)
        self.assertFalse(duplicate["identifiable"])
        self.assertIsNone(duplicate["asymptote"])
        boundary = fit_kinetics(x, y, unit="mV", tau_bounds_s=(0.1, 1))
        self.assertFalse(boundary["identifiable"])
        self.assertIn("near_shape_bound", boundary["warnings"])
        short = fit_kinetics(x[:14], y[:14], unit="mV")
        self.assertFalse(short["identifiable"])

    def test_physical_guard(self):
        x, np = self.x, self.np
        v = -9.0/np.sqrt(x)
        evidence = {k: "synthetic stipulated condition" for k in COTTRELL_REQUIRED}
        f = fit_kinetics(x, v, "cottrell", unit="uA", cottrell_evidence=evidence)
        self.assertAlmostEqual(f["params"]["K"], -9)
        self.assertAlmostEqual(predict(f, [4])[0], -4.5)
        with self.assertRaises(ValueError):
            predict(f, [100])
        for u, e in [("mV", evidence), ("A", None), ("A", {**evidence, "known_step_origin": ""})]:
            g = fit_kinetics(x, v, "cottrell", unit=u, cottrell_evidence=e)
            self.assertFalse(g["ok"])
        self.assertFalse(fit_kinetics(x-x[0], v, "power", unit="mV")["ok"])

    def test_nested_cutoff_and_sample_identity(self):
        x, y = self.x, self.y
        fits = compare_models(x, y, unit="V")
        self.assertEqual(len({f["sample_sha256"] for f in fits}), 1)
        rows = truncation_study(x, y, [0.3, 10., 50.], unit="V", models=["single"], target_s=60)
        self.assertEqual([r["n"] for r in rows], [3, 100, 500])
        self.assertFalse(rows[0]["ok"])
        self.assertNotEqual(rows[1]["sample_sha256"], rows[2]["sample_sha256"])
        self.assertAlmostEqual(rows[1]["target_prediction"], y[-1], places=6)
        with self.assertRaises(ValueError):
            truncation_study(x, y, [20], unit="V", target_s=10)

    def test_fail_closed_and_input_unchanged(self):
        x, y, np = self.x.copy(), self.y.copy(), self.np
        with self.assertRaises(ValueError):
            fit_kinetics(x, y, unit="seconds")
        with self.assertRaises(ValueError):
            fit_kinetics(x, y, unit="V", tau_bounds_s=(0., 1.))
        with self.assertRaises(ValueError):
            fit_kinetics(x[::-1], y, unit="V")
        with self.assertRaises(ValueError):
            fit_kinetics(x, y*float("nan"), unit="A")
        with self.assertRaises(ValueError):
            fit_kinetics(x, y, unit="A", origin_s=1.)
        self.assertFalse(fit_kinetics(x, x*0, unit="A")["ok"])
        self.assertFalse(fit_kinetics(x, y, unit="A", max_nfev=1)["ok"])
        np.testing.assert_array_equal(x, self.x)
        np.testing.assert_array_equal(y, self.y)
