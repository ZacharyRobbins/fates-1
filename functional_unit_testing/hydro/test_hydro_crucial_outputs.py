#!/usr/bin/env python3
"""
Crucial-output regression tests for FATES-HYDRO (FatesHydroWTFMod).

Two layers of coverage:

1. Golden-reference tests — recompute the outputs recorded in
   reference/hydro_reference.json and compare (see check_hydro_reference.py
   for the same comparison outside the unittest runner).
2. Physical-invariant tests — properties that must hold for any
   implementation: monotonicity, bounds, round-trip consistency.

Run: python -m unittest test_hydro_crucial_outputs -v
(Build first: python build_hydro_f90_objects.py)
"""

import math
import unittest
from pathlib import Path

import numpy as np

from hydro_bench_common import (
    MEDIA, REFERENCE, HydroLibrary, compare_results, compute_results,
    load_reference, psi_grid, theta_grid,
)


class CrucialOutputsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = HydroLibrary()
        cls.computed = compute_results(cls.lib)

    def test_reference_file_exists(self):
        self.assertTrue(REFERENCE.exists(),
                        "reference/hydro_reference.json missing; run generate_hydro_reference.py")

    def test_outputs_match_golden_reference(self):
        ref = load_reference()
        failures, max_err = compare_results(self.computed, ref, ref["tolerances"])
        msg = "\n".join("%s %s max_abs_err=%s" % (n, k, e) for n, k, e, _ in failures)
        self.assertFalse(failures, "golden-reference mismatch:\n" + msg)


class PhysicalInvariantsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = HydroLibrary()
        cls.psi = psi_grid()

    def test_ftc_bounded_zero_to_one(self):
        for m in MEDIA:
            ftc = np.array([self.lib.ftc_from_psi(m, p) for p in self.psi])
            self.assertTrue(np.all(ftc >= -1e-12), "ftc < 0 for medium %d" % m)
            self.assertTrue(np.all(ftc <= 1.0 + 1e-12), "ftc > 1 for medium %d" % m)

    def test_ftc_monotone_increasing_toward_zero_psi(self):
        for m in MEDIA:
            ftc = np.array([self.lib.ftc_from_psi(m, p) for p in self.psi])
            d = np.diff(ftc)
            self.assertTrue(np.all(d >= -1e-10),
                            "ftc not non-decreasing as psi -> 0 for medium %d" % m)

    def test_dftcdpsi_non_negative(self):
        for m in MEDIA:
            d = np.array([self.lib.dftcdpsi_from_psi(m, p) for p in self.psi])
            self.assertTrue(np.all(d >= -1e-8), "dftcdpsi < 0 for medium %d" % m)

    def test_dftcdpsi_matches_finite_difference(self):
        h = 1e-6
        for m in MEDIA:
            for p in (-8.0, -3.0, -1.0, -0.1):
                f1 = self.lib.ftc_from_psi(m, p + h)
                f0 = self.lib.ftc_from_psi(m, p - h)
                fd = (f1 - f0) / (2.0 * h)
                analytic = self.lib.dftcdpsi_from_psi(m, p)
                denom = max(abs(fd), 1e-6)
                self.assertLess(abs(analytic - fd) / denom, 1e-2,
                                "dftcdpsi mismatch medium %d psi %.2f" % (m, p))

    def test_retention_roundtrip(self):
        for m, meta in MEDIA.items():
            if not meta["wrf"]:
                continue
            th = theta_grid(m)
            th = th[th <= meta["theta_sat"]]
            rt = np.array([self.lib.th_from_psi(m, self.lib.psi_from_th(m, t)) for t in th])
            err = np.abs(rt - th)
            self.assertLess(err.max(), 1e-6, "th->psi->th roundtrip drift medium %d" % m)

    def test_psi_from_th_monotone_nondecreasing(self):
        for m, meta in MEDIA.items():
            if not meta["wrf"]:
                continue
            th = theta_grid(m)
            psi = np.array([self.lib.psi_from_th(m, t) for t in th])
            d = np.diff(psi)
            self.assertTrue(np.all(d >= -1e-10),
                            "psi_from_th not non-decreasing in theta for medium %d" % m)

    def test_dpsidth_positive(self):
        for m, meta in MEDIA.items():
            if not meta["wrf"]:
                continue
            th = theta_grid(m)
            d = np.array([self.lib.dpsidth_from_th(m, t) for t in th])
            self.assertTrue(np.all(d > 0.0), "dpsidth not positive for medium %d" % m)

    def test_dpsidth_matches_finite_difference(self):
        h = 1e-7
        for m, meta in MEDIA.items():
            if not meta["wrf"]:
                continue
            th = theta_grid(m)
            th = th[(th > meta["theta_res"] + 0.02) & (th < meta["theta_sat"] - 0.02)]
            for t in th[::20]:
                fd = (self.lib.psi_from_th(m, t + h) - self.lib.psi_from_th(m, t - h)) / (2.0 * h)
                analytic = self.lib.dpsidth_from_th(m, t)
                self.assertLess(abs(analytic - fd) / max(abs(fd), 1e-12), 1e-4,
                                "dpsidth mismatch medium %d theta %.4f" % (m, t))

    def test_min_ftc_weight_bounds_and_limits(self):
        for m in MEDIA:
            hi = self.lib.ftcminwt_from_psi(m, 0.0)
            self.assertTrue(0.0 <= hi <= 1.0)
            w = np.array([self.lib.ftcminwt_from_psi(m, p) for p in self.psi])
            self.assertTrue(np.all(w >= -1e-12))
            self.assertTrue(np.all(w <= 1.0 + 1e-12))
            self.assertTrue(np.all(np.diff(w) <= 1e-10),
                            "min_ftc_weight not non-increasing as psi -> 0 for medium %d" % m)

    def test_ftc_saturates_to_one_near_zero_psi(self):
        for m in MEDIA:
            ftc = self.lib.ftc_from_psi(m, 0.0)
            self.assertGreater(ftc, 0.99)

    def test_psi_min_boundary_min_ftc_weight(self):
        # At psi -> psi_min, min_ftc_weight should approach 1 (attentuation to min_ftc)
        # CCH soil has psi_min = -15; other media have much lower psi_min values
        m = 1
        # Use a very negative psi near CCH minimum (-15) for soil media
        w = self.lib.ftcminwt_from_psi(m, -14.9)
        self.assertGreater(w, 0.5)

    def test_smooth_cch_monotone_th_from_psi(self):
        # Basic monotonicity check for smooth_cch media (8/9)
        for m in (8, 9):
            th = np.array([self.lib.th_from_psi(m, p) for p in self.psi])
            self.assertTrue(np.all(np.diff(th) >= -1e-8), "th_from_psi not monotone for smooth_cch %d" % m)


if __name__ == "__main__":
    unittest.main()