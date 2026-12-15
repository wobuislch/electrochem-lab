import importlib.util
import math
import unittest

from electrochem_lab.science import cv, eis


class CVTest(unittest.TestCase):
    def test_hysteresis_and_incomplete(self):
        e = [0, .4, .39, 1, 1, .4, 0, .6, 1, .6]
        legs = cv.segments(e, reversal_v=.1, closure_v=.02)
        self.assertEqual([l["direction"] for l in legs], [1,-1,1,-1])
        self.assertEqual([l["cycle"] for l in legs], [1,1,None,None])
        self.assertEqual(legs[0]["end"], 4)
        with self.assertRaises(ValueError):
            cv.segments([0,0,.01], reversal_v=.1, closure_v=0)

    def test_peaks_pairing_refusals(self):
        def read(e, i, p="oxidation"):
            return cv.peak(e, i, baseline_a=[1]*len(i), polarity=p, min_height_a=.01)
        ox = read([0,.3,.5], [1,4,1])
        red = read([.5,.2,0], [1,-2,1], "reduction")
        self.assertEqual(red["current_a"], -3)
        self.assertAlmostEqual(cv.separation(ox, red, same_couple_and_cycle=True), .1)
        with self.assertRaises(ValueError):
            cv.separation(ox, red, same_couple_and_cycle=False)
        for y in ([1,2,3,4],[1,4,4,1],[1,0,0,1],[1,math.nan,4,1]):
            with self.assertRaises(ValueError):
                read(range(4), y)

    def test_signed_charge_and_area_on_uneven_grid(self):
        # i-bg = -2t, E = 1 - t/2 on [0,2]; analytical Q=-4 C, area=2 A V.
        def analyze(t,e):
            return cv.charge(t, e, [1,0,-3], baseline_a=[1,1,1])
        self.assertEqual(analyze([0,.5,2],[1,.75,0]), dict(charge_c=-4, oriented_area_av=2))
        for t,e in (([0,0,1],[0,1,2]), ([0,1,2],[0,1,0])):
            with self.assertRaises(ValueError):
                analyze(t,e)

    def test_rate_and_area(self):
        r = cv.scan_rate([1,4,9], [-3,-5,-7])
        self.assertAlmostEqual(r["sqrt_rate"]["slope"], -2)
        self.assertGreater(r["rate"]["rmse_a"], 0)
        # Independent rounded 25 °C coefficient 2.69e5 for cm, mol cm^-3.
        kwargs = dict(peak_magnitude_a=2.69e-5, rate_v_s=.01, electrons=1,
                      diffusion_cm2_s=1e-6, concentration_mol_cm3=1e-6, temperature_k=298.15,
                      reversible=True, planar_semi_infinite=True, diffusion_only=True,
                      baseline_verified=True)
        self.assertAlmostEqual(cv.ecsa(**kwargs), 1, delta=.002)
        with self.assertRaises(ValueError):
            cv.ecsa(**{**kwargs, "diffusion_only":False})


class EISTest(unittest.TestCase):
    def test_signs_and_order(self):
        a = eis.spectrum([3,2,1],[1,1,1],[-1,0,1],convention="im")
        b = eis.spectrum([3,2,1],[1,1,1],[1,0,-1],convention="minus_im")
        self.assertEqual(a["phase_deg"], (-45,0,45))
        self.assertEqual(a["phase_deg"], b["phase_deg"])
        self.assertEqual(a["minus_imag_ohm"], (1,0,-1))
        self.assertAlmostEqual(a["magnitude_ohm"][0], math.sqrt(2))
        for f in ([0,2,3],[2,2,3],[2,1,3],[1,2,math.inf]):
            with self.assertRaises(ValueError):
                eis.spectrum(f,[1]*3,[1]*3,convention="im")
        for x,y,c in ((1,2,"auto"),(1,math.nan,"im"),(0,0,"im")):
            with self.assertRaises(ValueError):
                eis.spectrum([1],[x],[y],convention=c)

    def test_frequency_in_hz_and_no_unverified_fit(self):
        z, = eis.impedance([1/(2*math.pi)],rs_ohm=5,rct_ohm=10,c_f=.1)
        self.assertAlmostEqual(z, 10-5j)
        with self.assertRaises(ValueError):
            eis.fit_rc({}, conditions_verified=False)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "optional SciPy")
    def test_independent_arc_and_failure_modes(self):
        # Exact real formulas versus production complex arithmetic.
        f = [10**(i/5) for i in range(-10,11)]
        x = [20+100/(1+t*t) for t in f]
        y = [100*t/(1+t*t) for t in f]
        def fit(a=f, b=x, d=y, sigma=None):
            s = eis.spectrum(a,b,d,convention="minus_im")
            return eis.fit_rc(s, conditions_verified=True, sigma_ohm=sigma)
        out = fit(sigma=[.05]*len(f))
        self.assertAlmostEqual(out["rs_ohm"],20)
        self.assertAlmostEqual(out["rct_ohm"],100)
        self.assertAlmostEqual(out["c_f"],1/(200*math.pi))
        self.assertGreater(min(out["local_se_rs_rct_c"]), 0)
        self.assertIsNone(fit()["local_se_rs_rct_c"])
        for a,b,d in ((f,x,[-q for q in y]),(f[7:14],x[7:14],y[7:14])):
            with self.assertRaises(ValueError):
                fit(a,b,d)
        with self.assertRaises(ValueError):
            fit(sigma=[0]*len(f))
