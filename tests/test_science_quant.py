"""Synthetic and independent checks; no local measurements are test fixtures."""
from importlib.util import find_spec
import math
import unittest

from electrochem_lab.science import quant as q


X = [1, 2, 3, 4]
Y = [2, 4, 5, 9]
UNITS = dict(ids=["e1", "e2", "e3", "e4"], independent=True)


class CalibrationTests(unittest.TestCase):
    def test_hand_ols(self):
        f = q.fit_linear(X, Y)
        self.assertAlmostEqual(f["slope"], 2.2)
        self.assertAlmostEqual(f["intercept"], -.5)
        self.assertAlmostEqual(f["rmse"], math.sqrt(1.8/4))
        self.assertAlmostEqual(f["mae"], .55)
        self.assertAlmostEqual(f["r2"], 1-1.8/26)
        self.assertAlmostEqual(sum(f["leverage"]), 2)
        self.assertAlmostEqual(f["cooks_distance"][0], .3**2*.7/(2*.9*.3**2))
        self.assertIsNone(f["slope_ci"])
        self.assertIsNone(q.predict(f, 2)["prediction_interval"])
        self.assertTrue(q.predict(f, 0)["extrapolated"])

    def test_no_pseudo_repeats(self):
        for ids in [None, ["a", "b", "c"], ["a", " a", "b", "c"],
                    ["a", "unknown", "c", "d"], ["a", None, "c", "d"]]:
            with self.assertRaises(ValueError):
                q.fit_linear(X, Y, ids=ids, independent=True)
        with self.assertRaises(ValueError):
            q.repeatability(Y, ids=["trace"]*4, independent=True, unit="mV", mean_floor=0)
        with self.assertRaises(ValueError):
            q.fit_linear(X, Y, ids=UNITS["ids"], independent="yes")

    def test_constant_response_and_zero_degrees_of_freedom(self):
        f = q.fit_linear(X, [5]*4, **UNITS)
        self.assertIsNone(f["r2"])
        self.assertIsNone(f["slope_se"])
        self.assertIsNone(q.fit_linear([0, 1], [3, 4], ids=["a", "b"],
                                       independent=True)["intercept_ci"])
        near = q.fit_linear([1e10+i for i in range(4)], Y)
        self.assertAlmostEqual(q.predict(near, 1e10+1.5)["mean"], 5)

    def test_wls_known_variance_no_prediction_without_new_weight(self):
        f = q.fit_linear(X, Y, weights=[4]*4, absolute_sigma=True, **UNITS)
        self.assertAlmostEqual(f["slope_se"], math.sqrt(1/20))
        self.assertAlmostEqual(f["critical"], 1.95996398454)
        pr = q.predict(f, 2.5)
        self.assertIsNone(pr["prediction_interval"])
        self.assertAlmostEqual(pr["mean_ci"][1], 5+1.95996398454/4)
        pp = q.predict(f, 2.5, new_weight=4)
        self.assertAlmostEqual(pp["prediction_interval"][1], 5+1.95996398454*math.sqrt(5/16))
        with self.assertRaises(ValueError):
            q.predict(f, 2.5, new_weight=0)

    def test_degenerate_inputs(self):
        for x, y, w in [([1]*4, Y, None), (X, [1, math.nan, 3, 4], None),
                        (X, Y[:3], None), (X, Y, [1, 1, 1, 0]),
                        (X, Y, [1, math.inf, 1, 1]), (X, Y, [1, -1, 1, 1])]:
            with self.assertRaises(ValueError):
                q.fit_linear(x, y, weights=w)
        with self.assertRaises(ValueError):
            q.fit_linear(X, Y, absolute_sigma=True)

    def test_log_units_and_nernst_sign(self):
        f = q.fit_calibration([1, 10, 100], [-5, -3, -1], unit="mM", model="log10")
        g = q.fit_calibration([1e3, 1e4, 1e5], [-5, -3, -1], unit="µM", model="log10")
        self.assertAlmostEqual(f["slope"], g["slope"])
        self.assertAlmostEqual(g["intercept"], f["intercept"]-3*f["slope"])
        for x, unit in [([0, 1, 10], "mM"), ([1, 2, 3], "mm")]:
            with self.assertRaises(ValueError):
                q.fit_calibration(x, [5, 6, 7], unit=unit, model="log10")
        result = q.fit_nernst([.01, .1, 1], [60, 30, 0], charge=-2, temperature_k=298.15)
        self.assertAlmostEqual(result["slope"], -30)
        self.assertAlmostEqual(result["ideal_mv_per_decade"], -29.58, places=2)
        with self.assertRaises(ValueError):
            q.fit_nernst([1, 2], [3, 4], charge=0, temperature_k=298)

    def test_sd_recovery_near_zero_denominator(self):
        r = q.repeatability([-1, -2, -3], ids=["a", "b", "c"], independent=True,
                            mean_floor=.1, unit="µA")
        self.assertAlmostEqual(r["sd"], 1)
        self.assertAlmostEqual(r["rsd_percent"], 50)
        self.assertIsNone(q.describe([-1, 1.001], mean_floor=.01)["rsd_percent"])
        self.assertIsNone(q.describe([0, 0])["rsd_percent"])
        self.assertAlmostEqual(q.recovery(4.1, 2, 2, unit="mM"), 105)
        with self.assertRaises(ValueError):
            q.recovery(4, 2, 0, unit="mM")


@unittest.skipUnless(find_spec("scipy") and find_spec("numpy"), "optional science stack")
class ScientificTests(unittest.TestCase):
    def test_t_ols_ci_pi_and_p(self):
        from scipy.stats import linregress
        f = q.fit_linear(X, Y, **UNITS)
        ref = linregress(X, Y)
        self.assertAlmostEqual(f["slope_p_two_sided"], ref.pvalue)
        self.assertAlmostEqual(f["slope_se"], ref.stderr)
        self.assertAlmostEqual(f["intercept_se"], ref.intercept_stderr)
        # t(.975, 2) by inversion of F(t) = 1/2 + t/(2 sqrt(2+t^2)).
        critical = math.sqrt(2*.95**2/(1-.95**2))
        self.assertAlmostEqual(f["critical"], critical)
        self.assertAlmostEqual(f["slope_ci"][1], 2.2+critical*math.sqrt(.9/5))
        pr = q.predict(f, 2.5)
        self.assertAlmostEqual(pr["mean_ci"][1], 5+critical*math.sqrt(.9/4))
        self.assertAlmostEqual(pr["prediction_interval"][1], 5+critical*math.sqrt(.9*1.25))

    def test_wls_independent_lstsq_and_weight_invariance(self):
        import numpy as np
        w = np.array([2., 1., 3., 4.])
        A = np.c_[np.ones(4), X]*np.sqrt(w)[:, None]
        a, b = np.linalg.lstsq(A, np.sqrt(w)*Y, rcond=None)[0]
        errors = np.sqrt(w)*(np.array(Y)-a-b*np.array(X))
        scale = errors@errors/2
        cov = np.linalg.inv(A.T@A)*scale
        f = q.fit_linear(X, Y, weights=w, **UNITS)
        self.assertAlmostEqual(a, f["intercept"])
        self.assertAlmostEqual(b, f["slope"])
        self.assertAlmostEqual(cov[1, 1], f["slope_se"]**2)
        self.assertAlmostEqual(cov[0, 0], f["intercept_se"]**2)
        pr = q.predict(f, 2, new_weight=3)
        h = np.array([1, 2])
        self.assertAlmostEqual(pr["prediction_interval"][1],
                               a+2*b+f["critical"]*math.sqrt(h@cov@h+scale/3))
        g = q.fit_linear(X, Y, weights=w*20, **UNITS)
        self.assertAlmostEqual(pr["prediction_interval"][1],
                               q.predict(g, 2, new_weight=60)["prediction_interval"][1])

    def test_robust_analytic_recovery(self):
        x = list(range(7))
        y = [1+2*i for i in x]
        y[3] += 100
        f = q.fit_huber(x, y, delta=1)
        # Six inliers balance one clipped residual at the center.
        self.assertAlmostEqual(f["slope"], 2, places=6)
        self.assertAlmostEqual(f["intercept"], 1+1/6, places=6)
        self.assertLess(f["influence_weights"][3], .02)
        self.assertEqual(len(f["residuals"]), 7)
        self.assertIsNone(f["slope_ci"])

    def test_nonlinear_parameter_recovery_and_nonidentifiability(self):
        xs = [0, .2, .5, 1, 2, 4, 8, 10]
        ys = [1-2*x/(.6+x) for x in xs]
        f = q.fit_langmuir(xs, ys, unit="mM", initial=[0, -1, 1],
                           bounds=([-10, -10, 0], [10, 10, 20]))
        for a, b in zip(f["parameters"], [1, -2, .6]):
            self.assertAlmostEqual(a, b, places=6)
        self.assertIsNone(f["parameter_ci"])
        g = q.fit_nonlinear(X, Y, lambda x, a, b: (a+b)*x, initial=[1, 1],
                            bounds=([-5, -5], [5, 5]), **UNITS)
        self.assertIn("ill_conditioned_jacobian", g["warnings"])
        self.assertIsNone(g["parameter_ci"])
        with self.assertRaises(ValueError):
            q.fit_nonlinear(X, Y, lambda x, a: a*x, initial=[1],
                            bounds=([0], [5]), max_nfev=1)

    def test_nonlinear_ci_vs_exact_linear_case(self):
        f = q.fit_nonlinear(X, Y, lambda x, a, b: a+b*x, initial=[1, 1],
                            bounds=([-30, -30], [30, 30]), **UNITS)
        g = q.fit_linear(X, Y, **UNITS)
        self.assertAlmostEqual(f["parameter_ci"][1][1], g["slope_ci"][1], places=6)
        self.assertAlmostEqual(f["parameter_se"][0], g["intercept_se"], places=6)

    def test_lod_gates_and_conventions(self):
        c = [1, 2, 3, 4]
        y = [-2, -4.01, -5.98, -8.01]
        f = q.fit_calibration(c, y, unit="µM", y_unit="µA", **UNITS)
        args = dict(blank_ids=["b1", "b2", "b3"], response_unit="µA",
                    independent=True, evidence="synthetic low-range validation")
        for k, v in [("3/10", 3), ("3.3/10", 3.3)]:
            a = q.detection_limits(f, [-1, 0, 1], convention=k, **args)
            self.assertAlmostEqual(a["lod"], v/abs(f["slope"]))
            self.assertAlmostEqual(a["loq"], 10/abs(f["slope"]))
        for bad in [dict(blank_ids=["e1", "b2", "b3"]), dict(blank_ids=["x"]*3),
                    dict(response_unit="mA"), dict(independent=False), dict(evidence="")]:
            with self.assertRaises(ValueError):
                q.detection_limits(f, [-1, 0, 1], **(args | bad))
        for b in [[], [1], [1, 2], [1, 1, 1]]:
            with self.assertRaises(ValueError):
                q.detection_limits(f, b, **args)
        for invalid in [q.fit_calibration(c, y, unit="µM", y_unit="µA", model="log10", **UNITS),
                        q.fit_calibration(c, [1, 0, 0, 1], unit="µM", y_unit="µA", **UNITS)]:
            with self.assertRaises(ValueError):
                q.detection_limits(invalid, [-1, 0, 1], **args)

    def test_hypothesis_and_uncertainty(self):
        from scipy.stats import ttest_1samp
        f, g = q.mean_test(Y, 2, **UNITS), ttest_1samp(Y, 2)
        self.assertAlmostEqual(f["t"], g.statistic)
        self.assertAlmostEqual(f["p_two_sided"], g.pvalue)
        with self.assertRaises(ValueError):
            q.mean_test([1]*4, 0, **UNITS)
        self.assertAlmostEqual(q.propagated_sd([1, -1], [[4, 1], [1, 9]]), math.sqrt(11))
        self.assertEqual(q.propagated_sd([1, -1], [[1, 1], [1, 1]]), 0)
        for c in [[[1, 2], [2, 1]], [[1, 2], [3, 5]], [[0, 1], [1, 1e20]]]:
            with self.assertRaises(ValueError):
                q.propagated_sd([1, -1], c)
