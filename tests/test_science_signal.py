"""Synthetic risk controls, independent polynomial identities, no historical files."""
import json
import math
import unittest

from electrochem_lab.science import signal as sig, chrono


class SignalChecks(unittest.TestCase):
    def test_axis_gaps_and_wrong_header(self):
        info = sig.time_axis([0, .1, .2, .4, .5], expected_hz=10)
        self.assertEqual(info["gap_after"], [2])
        self.assertFalse(info["regular"])
        self.assertFalse(info["rate_matches"])
        self.assertAlmostEqual(info["hz"], 10)
        self.assertFalse(sig.time_axis(range(4), expected_hz=2)["rate_matches"])
        for t in ([0, 1, 1], [0, 2, 1], [0, float("nan")], [0, None], [0], []):
            with self.assertRaises(ValueError):
                sig.time_axis(t)

    def test_screen_labels_only(self):
        values = [2]*10 + [20] + [2]*5 + [None, math.inf]
        report = sig.scan_values(values)
        self.assertEqual(report["missing"], [16, 17])
        self.assertIn(10, report["flat_departures"])
        self.assertEqual(values[10], 20)
        regular = [1, 2, 3, 40, 1, 2, 3]
        self.assertIn(3, sig.scan_values(regular)["suspect"])
        with self.assertRaises(ValueError):
            sig.window_stats(range(18), values, 1, 10)

    def test_endpoint_membership_is_exact(self):
        t = [.3, .35, math.nextafter(.35, 1), .4]
        y = [1, 2, 3, 4]
        self.assertEqual(sig.cut(t, y, .30, .35)[1], (1, 2))
        self.assertEqual(sig.cut(t, y, .35, .40, closed="right")[1], (3, 4))
        self.assertEqual(sig.observed_at(t, y, .35), 2)
        self.assertIsNone(sig.observed_at(t, y, .36))
        with self.assertRaises(ValueError):
            sig.cut(t, y, .25, .35)
        with self.assertRaises(ValueError):
            sig.cut(t, y, .3, .41)
        with self.assertRaises(ValueError):
            sig.window_stats(t, y, .30, .31)

    def test_phase_windows_on_synthetic_ramps(self):
        for count, hz, start, closed, n in [(360, 2, 150, "both", 61),
                (1000, 10, 80, "both", 201), (5000, 10, 450, "right", 500)]:
            t = [i/hz for i in range(1, count+1)]
            ref = sig.window_stats(t, [-x for x in t], start, t[-1], closed=closed)
            self.assertEqual(ref["n"], n)
            self.assertAlmostEqual(ref["mean"], -t[-1]+(n-1)/(2*hz))
            self.assertAlmostEqual(ref["drift"], -(n-1)/hz)
            self.assertAlmostEqual(ref["noise_sd"], 0, places=10)
        self.assertEqual(sig.cut(t, t, 0, .2, closed="right")[1], (.1, .2))

    def test_linear_detrending_and_snr(self):
        # y = 2 + 3t + e with sum(e) = sum(t e) = 0; residual SSE = 4.
        stat = sig.window_stats(range(4), [3, 4, 7, 12], 0, 3)
        self.assertEqual(stat["slope"], 3)
        self.assertEqual(stat["drift"], 9)
        self.assertEqual(stat["baseline_at_first"], 2)
        self.assertAlmostEqual(stat["sd"], math.sqrt(49/3))
        self.assertAlmostEqual(stat["noise_sd"], math.sqrt(2))
        self.assertEqual(sig.snr(-20, 2)["db"], 20)
        self.assertIsNone(sig.snr(1, 0)["ratio"])
        self.assertIsNone(sig.snr(0, 1)["db"])
        self.assertIsNone(sig.window_stats([0, 1], [1, 0], 0, 1)["noise_sd"])

    def test_sg_reproduces_quadratic_including_boundaries(self):
        t = list(range(15))
        y = [2*x*x - 5*x + 1 for x in t]
        for observed, expected in zip(sig.smooth(t, y), y):
            self.assertAlmostEqual(observed, expected, places=10)
        # Independent exact 5-point quadratic smoothing kernel; edge row from interpolation LS.
        self.assertAlmostEqual(sig.smooth(range(5), [0, 0, 1, 0, 0], width=5)[2], 17/35)
        self.assertAlmostEqual(sig.smooth(range(5), [1, 0, 0, 0, 0], width=5)[0], 31/35)

    def test_filter_comparison_is_paired(self):
        t, y = range(5), [2, 2, 8, 2, 2]
        self.assertEqual(sig.smooth(t, y, method="mean", width=3), (2, 4, 4, 4, 2))
        self.assertEqual(sig.smooth(t, y, method="median", width=3), (2,)*5)
        self.assertEqual(sig.compare_methods(t, y, width=5)["median"]["max_abs"], 6)
        self.assertEqual(y[2], 8)
        with self.assertRaises(ValueError):
            sig.smooth([0, 1, 2, 4, 5], y, width=3)
        for args in ({"width": 4}, {"width": 7}, {"width": 3, "degree": 3}):
            with self.assertRaises(ValueError):
                sig.smooth(t, y, **args)

    def test_nonuniform_parabolic_derivatives(self):
        t = [0, .9, 2, 3, 4.2]
        y = [2*x*x-7*x+6 for x in t]
        for x, d1, d2 in zip(t, sig.derivative(t, y), sig.derivative(t, y, order=2)):
            self.assertAlmostEqual(d1, 4*x-7)
            self.assertAlmostEqual(d2, 4)
        with self.assertRaises(ValueError):
            sig.derivative([0, 1, 2, 5], [1, 1, 1, 1])

    def test_linear_interpolation_refuses_extrapolation_and_gaps(self):
        t = [0, 1, 2, 5]
        self.assertEqual(sig.resample(t, t, [.5, 1.2, 5]), (.5, 1.2, 5))
        self.assertEqual(sig.resample(t, t, [3], max_gap_s=3), (3,))
        for points in ([3], [2, 1], [5.5], [-.1]):
            with self.assertRaises(ValueError):
                sig.resample(t, t, points)

    def test_transformation_provenance(self):
        y = [1]*6 + [9]
        chain = [{"op": "smooth", "method": "median", "width": 3},
                 {"op": "resample", "target_s": [1, 1.5, 2, 2.5]},
                 {"op": "derivative"}, {"op": "cut", "start": 1, "end": 2}]
        run = sig.process(range(7), y, chain, unit="mV", source_id="sim")
        self.assertEqual(run["raw"]["y"][-1], 9)
        self.assertEqual(run["kind"], "derived")
        self.assertEqual(run["unit"], "mV/s")
        self.assertEqual(run["y"], (0, 0, 0))
        self.assertEqual(run["history"][2]["parameters"]["order"], 1)
        self.assertEqual(run["history"][1]["output_sha256"], run["history"][2]["input_sha256"])
        json.dumps(run, allow_nan=False)


class ChronoChecks(unittest.TestCase):
    def summary(self, **opts):
        cfg = dict(unit="µA", method="i-t", initial=(0, 1), reference=(3, 5),
                   read_times=(.5, 2, 5), segments=[(1, 3)])
        return chrono.analyze(range(6), [-4, -4, -3, -2, -2, -2], **(cfg | opts))

    def test_signed_readouts_and_missing_timestamp(self):
        report = self.summary()
        self.assertEqual(report["delta"], 2)
        self.assertEqual(report["readings"][1]["error"], -1)
        self.assertIsNone(report["readings"][0]["value"])
        self.assertNotIn("unmeasured_time", self.summary(read_times=(2,))["warnings"])
        self.assertFalse(report["readings"][2]["before_reference"])
        self.assertEqual(report["segments"][0]["slope"], 1)
        self.assertIsNone(report["stability"]["passes"])
        json.dumps(report, allow_nan=False)

    def test_unit_mismatch_and_overlap_are_errors(self):
        for args in ({"unit": "mV"}, {"method": "OCP"}, {"method": "CV"},
                     {"initial": (0, 3)}, {"max_noise_sd": 1}):
            with self.assertRaises(ValueError):
                self.summary(**args)
        self.assertEqual(self.summary(unit="mV", method="OCP")["unit"], "mV")

    def test_limits_are_local_not_a_steady_state_claim(self):
        limits = dict(max_abs_slope=.01, max_noise_sd=.01, min_duration_s=2)
        result = self.summary(**limits)
        self.assertTrue(result["stability"]["passes"])
        self.assertIn("reference_is_not_confirmed_steady_state", result["warnings"])
        self.assertIsNone(self.summary(expected_hz=10, **limits)["stability"]["passes"])
        self.assertIsNone(self.summary(reference=(3, 4), **limits)["stability"]["passes"])
        self.assertFalse(self.summary(reference=(2, 5), **limits)["stability"]["passes"])

    def test_exponential_t90_recovery_and_bracket(self):
        # Progress = 1-exp(-t/tau). True t90 = tau*ln(10), independent of polarity.
        ts = [i/10 for i in range(101)]
        for polarity, kind in ((1, "response"), (-1, "recovery")):
            vals = [polarity*(1-math.exp(-x/2)) for x in ts]
            r = chrono.transition_time(ts, vals, step_s=0, baseline=0, target=polarity,
                                       reference_verified=True, dwell_s=.5, kind=kind)
            low, high = r["crossing_bracket_s"]
            self.assertLess(low, 2*math.log(10))
            self.assertGreaterEqual(high, 2*math.log(10))
            self.assertAlmostEqual(r["elapsed_s"], 4.7)
            self.assertAlmostEqual(r["confirmed_at_s"], 5.2)

    def test_fraction_and_hold_at_decimal_boundary(self):
        r = chrono.transition_time([0, .1, .2, .3], [-2, -1.1, -1.1, -1.1],
                                   step_s=0, baseline=-2, target=-1, dwell_s=.2,
                                   reference_verified=True)
        self.assertEqual(r["elapsed_s"], .1)
        self.assertEqual(r["confirmed_at_s"], .3)

    def test_noise_recrossing_and_hysteresis(self):
        opts = dict(step_s=1, baseline=0, target=1, dwell_s=2, reference_verified=True)
        vals = [0, 0, .92, .88, .93, .96, 1]
        self.assertEqual(chrono.transition_time(range(7), vals, **opts)["elapsed_s"], 3)
        self.assertEqual(chrono.transition_time(range(7), vals, hysteresis=.03,
                                               **opts)["elapsed_s"], 1)

    def test_censored_and_unsupported_are_not_numbers(self):
        opts = dict(step_s=0, baseline=0, target=1, dwell_s=1, reference_verified=True)
        for args in ({"step_s": None}, {"step_s": -1}, {"reference_verified": False},
                     {"target": 0}, {"min_amplitude": 2}, {"dwell_s": 4}, {"step_s": 2}):
            r = chrono.transition_time(range(4), [0, .7, .95, 1], **(opts | args))
            self.assertIsNone(r["elapsed_s"])
            self.assertTrue(r["reason"])
        for t, y in (([0, 1, 3, 4], [0, .7, .95, 1]), (range(4), [0, None, .95, 1]),
                     (range(4), [0, .1, .2, .3])):
            self.assertEqual(chrono.transition_time(t, y, **opts)["status"], "not_computable")
