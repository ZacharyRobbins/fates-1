"""
Shared machinery for the FATES-HYDRO benchmark and speed suites.

Loads the ctypes library built by build_hydro_f90_objects.py, defines the
canonical set of water retention / conductivity (WRF/WKF) media, and provides
the evaluation grids and call wrappers used by both the reference-value tests
(test_hydro_crucial_outputs.py, check_hydro_reference.py) and the speed suite
(benchmark_speed.py).

Build first:   python build_hydro_f90_objects.py
"""

import ctypes
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BUILD = HERE / "bench_bld"
REFERENCE = HERE / "reference" / "hydro_reference.json"

VG_TYPE, CCH_TYPE, TFS_TYPE = 1, 2, 3

PM_LEAF, PM_STEM, PM_TROOT, PM_AROOT, PM_STOMATA = 1, 2, 3, 4, 99

HYDR_PSI0 = 0.0
HYDR_PSICAP = -0.6
RWCCAP = [1.0, 0.947, 0.947, 0.947]
RWC_FD = [1.0, 0.958, 0.958, 0.958]

NPTS_THETA = 101
NPTS_PSI = 201
PSI_LO, PSI_HI = -15.0, 0.0


def _candidate_libs():
    if sys.platform.startswith("win"):
        yield BUILD / "fates_hydro_bench.dll"
    elif sys.platform == "darwin":
        yield BUILD / "libfates_hydro_bench.dylib"
    else:
        yield BUILD / "libfates_hydro_bench.so"


def _add_gfortran_dll_dirs():
    if not sys.platform.startswith("win"):
        return
    fc = shutil.which("gfortran")
    if fc:
        try:
            os.add_dll_directory(str(Path(fc).resolve().parent))
        except (OSError, AttributeError):
            pass


def _suppress_c_stdout(func):
    devnull = os.open(os.devnull, os.O_WRONLY)
    saved = os.dup(1)
    try:
        os.dup2(devnull, 1)
        return func()
    finally:
        os.dup2(saved, 1)
        os.close(devnull)
        os.close(saved)


class HydroLibrary:
    def __init__(self):
        _add_gfortran_dll_dirs()
        libpath = next((p for p in _candidate_libs() if p.exists()), None)
        if libpath is None:
            raise RuntimeError(
                "Hydro benchmark library not found in %s. "
                "Run: python build_hydro_f90_objects.py" % BUILD)
        self.lib = ctypes.CDLL(str(libpath))
        mod = "hydrounitwrapmod"

        def sym(name):
            return getattr(self.lib, "__%s_MOD_%s" % (mod, name))

        self.initalloc = sym("initallocwtfs")
        self.setwrf = sym("setwrf")
        self.setwkf = sym("setwkf")
        self.th_from_psi = sym("wrapthfrompsi")
        self.psi_from_th = sym("wrappsifromth")
        self.dpsidth_from_th = sym("wrapdpsidth")
        self.ftc_from_psi = sym("wrapftcfrompsi")
        self.dftcdpsi_from_psi = sym("wrapdftcdpsi")
        self.ftcminwt_from_psi = sym("wrapftcminweightfrompsi")
        for f in (self.th_from_psi, self.psi_from_th, self.dpsidth_from_th,
                  self.ftc_from_psi, self.dftcdpsi_from_psi, self.ftcminwt_from_psi):
            f.restype = ctypes.c_double
            f.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_double)]
        self.initalloc.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        self.setwrf.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_double)]
        self.setwkf.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_double)]

        ci, c8 = ctypes.c_int, ctypes.c_double

        def call1(func, index, value):
            return func(ci(int(index)), c8(float(value)))

        raw = {n: getattr(self, n) for n in
               ("th_from_psi", "psi_from_th", "dpsidth_from_th",
                "ftc_from_psi", "dftcdpsi_from_psi", "ftcminwt_from_psi",
                "initalloc", "setwrf", "setwkf")}
        self.th_from_psi = lambda i, x: call1(raw["th_from_psi"], i, x)
        self.psi_from_th = lambda i, x: call1(raw["psi_from_th"], i, x)
        self.dpsidth_from_th = lambda i, x: call1(raw["dpsidth_from_th"], i, x)
        self.ftc_from_psi = lambda i, x: call1(raw["ftc_from_psi"], i, x)
        self.dftcdpsi_from_psi = lambda i, x: call1(raw["dftcdpsi_from_psi"], i, x)
        self.ftcminwt_from_psi = lambda i, x: call1(raw["ftcminwt_from_psi"], i, x)
        self.initalloc = lambda nwrf, nwkf: raw["initalloc"](ci(int(nwrf)), ci(int(nwkf)))
        self.setwrf = lambda i, t, a: raw["setwrf"](ci(int(i)), ci(int(t)), ci(int(len(a))), self._arr(a))
        self.setwkf = lambda i, t, a: raw["setwkf"](ci(int(i)), ci(int(t)), ci(int(len(a))), self._arr(a))
        self._build_media()

    @staticmethod
    def _arr(values):
        return (ctypes.c_double * len(values))(*values)

    def _set_wrf(self, index, itype, params):
        params = [float(p) for p in params]
        self.setwrf(int(index), int(itype), params)

    def _set_wkf(self, index, itype, params):
        params = [float(p) for p in params]
        self.setwkf(int(index), int(itype), params)

    @staticmethod
    def _capillary_params(k):
        if k == 0:
            return 1.0, 0.0, 0.0
        cap_slp = (HYDR_PSI0 - HYDR_PSICAP) / (1.0 - RWCCAP[k])
        cap_int = -cap_slp + HYDR_PSI0
        cap_corr = -cap_int / cap_slp
        return cap_corr, cap_int, cap_slp

    def _build_media(self):
        n_media = 9
        _suppress_c_stdout(lambda: self.initalloc(n_media, n_media))

        def setup():
            self._set_wrf(1, CCH_TYPE, [0.55, -1.56e-3, 3.0])
            self._set_wkf(1, CCH_TYPE, [0.55, -1.56e-3, 3.0])

            corr, cint, cslp = self._capillary_params(3)
            self._set_wrf(2, TFS_TYPE, [0.65, 0.16, -1.043478, 8.0, 0.958, corr, cint, cslp, PM_AROOT])
            self._set_wkf(2, TFS_TYPE, [-2.25, 2.0])

            corr, cint, cslp = self._capillary_params(2)
            self._set_wrf(3, TFS_TYPE, [0.65, 0.21, -1.228070, 10.0, 0.958, corr, cint, cslp, PM_STEM])
            self._set_wkf(3, TFS_TYPE, [-2.25, 4.0])

            corr, cint, cslp = self._capillary_params(0)
            self._set_wrf(4, TFS_TYPE, [0.75, 0.11, -1.465984, 12.0, 1.0, corr, cint, cslp, PM_LEAF])
            self._set_wkf(4, TFS_TYPE, [-2.25, 2.0])

            self._set_wrf(5, TFS_TYPE, [0.75, 0.11, -1.465984, 12.0, 1.0, corr, cint, cslp, PM_LEAF])
            self._set_wkf(5, TFS_TYPE, [-1.5, 2.5])

            self._set_wrf(6, VG_TYPE, [1.0e-3, 2.7, 0.65, 0.15])
            self._set_wkf(6, VG_TYPE, [1.0e-3, 2.7, 0.65, 0.15, 0.5])

            # tfs_troot (pmedia=3) — same parameter profile as stem/aroot
            corr, cint, cslp = self._capillary_params(2)
            self._set_wrf(7, TFS_TYPE, [0.65, 0.21, -1.228070, 10.0, 0.958, corr, cint, cslp, PM_TROOT])
            self._set_wkf(7, TFS_TYPE, [-2.25, 4.0])

            # smooth_cch approximations (styp 1 / styp 2) — uses Campbell params as proxy
            self._set_wrf(8, CCH_TYPE, [0.55, -1.56e-3, 3.0])
            self._set_wkf(8, CCH_TYPE, [0.55, -1.56e-3, 3.0])
            self._set_wrf(9, CCH_TYPE, [0.55, -1.56e-3, 3.0])
            self._set_wkf(9, CCH_TYPE, [0.55, -1.56e-3, 3.0])

        _suppress_c_stdout(setup)


MEDIA = {
    1: {"name": "cch_soil", "wrf": True, "wkf": True, "theta_res": 0.15, "theta_sat": 0.55},
    2: {"name": "tfs_aroot", "wrf": True, "wkf": True, "theta_res": 0.16, "theta_sat": 0.65},
    3: {"name": "tfs_stem", "wrf": True, "wkf": True, "theta_res": 0.21, "theta_sat": 0.65},
    4: {"name": "tfs_leaf", "wrf": True, "wkf": True, "theta_res": 0.11, "theta_sat": 0.75},
    5: {"name": "tfs_stomata", "wrf": False, "wkf": True, "wrf_alias": 4},
    6: {"name": "vg_soil", "wrf": True, "wkf": True, "theta_res": 0.15, "theta_sat": 0.65},
    7: {"name": "tfs_troot", "wrf": True, "wkf": True, "theta_res": 0.16, "theta_sat": 0.75},
    8: {"name": "smooth_cch_soil", "wrf": True, "wkf": True, "theta_res": 0.15, "theta_sat": 0.55, "styp": 1},
    9: {"name": "smooth_cch_styp2", "wrf": True, "wkf": True, "theta_res": 0.15, "theta_sat": 0.55, "styp": 2},
}


def theta_grid(medium):
    m = MEDIA[medium]
    th_res, th_sat = m["theta_res"], m["theta_sat"]
    base = np.linspace(th_res, th_sat, NPTS_THETA - 4)
    extra = th_sat + np.array([0.005, 0.01, 0.02, 0.05]) * th_sat
    return np.concatenate([base, extra])


def psi_grid():
    return np.linspace(PSI_LO, PSI_HI, NPTS_PSI)


def compute_results(lib):
    results = {}
    for m, meta in MEDIA.items():
        entry = {}
        wrf_idx = m if meta["wrf"] else meta["wrf_alias"]
        th = theta_grid(m) if meta["wrf"] else None
        psi = psi_grid()
        if meta["wrf"]:
            entry["theta_grid"] = th.tolist()
            entry["psi_from_th"] = [lib.psi_from_th(wrf_idx, float(x)) for x in th]
            entry["dpsidth_from_th"] = [lib.dpsidth_from_th(wrf_idx, float(x)) for x in th]
            entry["th_from_psi"] = [lib.th_from_psi(wrf_idx, float(x)) for x in psi]
        entry["psi_grid"] = psi.tolist()
        entry["ftc_from_psi"] = [lib.ftc_from_psi(m, float(x)) for x in psi]
        entry["dftcdpsi_from_psi"] = [lib.dftcdpsi_from_psi(m, float(x)) for x in psi]
        entry["min_ftc_weight"] = _suppress_c_stdout(
            lambda: [lib.ftcminwt_from_psi(m, float(x)) for x in psi])
        results[meta["name"]] = entry
    return results


def load_reference():
    with open(REFERENCE) as f:
        return json.load(f)


def compare_results(computed, reference, tolerances):
    failures = []
    max_err = {}
    ref_results = reference["results"]
    for name, ref_entry in ref_results.items():
        if name not in computed:
            failures.append((name, "<missing medium>", None, None))
            continue
        comp = computed[name]
        for key, ref_vals in ref_entry.items():
            if key.endswith("_grid"):
                continue
            if key not in comp:
                failures.append((name, key, None, None))
                continue
            ref_arr = np.asarray(ref_vals, dtype=np.float64)
            comp_arr = np.asarray(comp[key], dtype=np.float64)
            err = np.abs(comp_arr - ref_arr)
            tol = tolerances.get(key, tolerances.get("default", {"atol": 1e-12, "rtol": 1e-9}))
            allowed = tol["atol"] + tol["rtol"] * np.abs(ref_arr)
            rel = err / np.maximum(np.abs(ref_arr), 1e-30)
            max_err[(name, key)] = (err.max(), rel.max())
            bad = err > allowed
            if bad.any():
                i = int(np.argmax(err - allowed))
                failures.append((name, key, float(err[i]), float(ref_arr[i])))
    return failures, max_err
