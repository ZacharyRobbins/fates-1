#!/usr/bin/env python3
"""
Speed benchmark for FATES-HYDRO kernels (FatesHydroWTFMod).

Times each public kernel over each canonical medium using a rotating grid of
inputs evaluated inside Fortran (see f90_src/HydroBenchSpeedMod.F90), so the
numbers reflect kernel cost rather than ctypes/Python call overhead. Reports
ns/call and Mcalls/s, and optionally writes a CSV.

Usage: python benchmark_speed.py [--repeat N] [--iters N] [--csv out.csv]
(Build first: python build_hydro_f90_objects.py)
"""

import argparse
import csv
import sys
import time

import numpy as np

from hydro_bench_common import MEDIA, HydroLibrary, psi_grid, theta_grid

BENCH_SYMBOLS = {
    "psi_from_th": "bench_psi_from_th",
    "dpsidth_from_th": "bench_dpsidth_from_th",
    "th_from_psi": "bench_th_from_psi",
    "ftc_from_psi": "bench_ftc_from_psi",
    "dftcdpsi_from_psi": "bench_dftcdpsi_from_psi",
    "ftcminwt_from_psi": "bench_min_ftc_weight",
}


def load_bench_lib(lib):
    import ctypes
    bench = {}
    for kernel, symbol in BENCH_SYMBOLS.items():
        f = getattr(lib.lib, "__hydrobenchspeedmod_MOD_%s" % symbol)
        f.restype = ctypes.c_double
        f.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                      ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_int)]
        bench[kernel] = f
    return bench


def call_bench(f, index, grid, iters):
    import ctypes
    grid_arr = (ctypes.c_double * len(grid))(*grid)
    start = time.perf_counter()
    f(ctypes.c_int(index), ctypes.c_int(len(grid)), grid_arr, ctypes.c_int(iters))
    return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5, help="timing repetitions, keep best (default 5)")
    parser.add_argument("--iters", type=int, default=2000, help="grid repetitions per call (default 2000)")
    parser.add_argument("--csv", type=str, default=None, help="optional path to write results as CSV")
    args = parser.parse_args()

    lib = HydroLibrary()
    bench = load_bench_lib(lib)
    psi = psi_grid()

    print("FATES-HYDRO kernel speed benchmark (best of %d repetitions, %d iters x grid size per call)"
          % (args.repeat, args.iters))
    header = "%-14s %-18s %12s %12s" % ("medium", "kernel", "ns/call", "Mcalls/s")
    print(header)
    print("-" * len(header))

    rows = []
    order = list(BENCH_SYMBOLS)
    for m, meta in sorted(MEDIA.items()):
        grids = {}
        if meta["wrf"]:
            th = theta_grid(m)
            grids["psi_from_th"] = th
            grids["dpsidth_from_th"] = th
            grids["th_from_psi"] = psi
        grids["ftc_from_psi"] = psi
        grids["dftcdpsi_from_psi"] = psi
        grids["ftcminwt_from_psi"] = psi
        for kernel in order:
            if kernel not in grids:
                continue
            grid = np.ascontiguousarray(grids[kernel], dtype=np.float64)
            best = None
            for _ in range(args.repeat):
                dt = call_bench(bench[kernel], m, grid, args.iters)
                per_call = dt / (args.iters * len(grid))
                if best is None or per_call < best:
                    best = per_call
            ns = best * 1e9
            mcalls = 1e3 / ns
            rows.append((meta["name"], kernel, ns, mcalls))
            print("%-14s %-18s %12.1f %12.3f" % (meta["name"], kernel, ns, mcalls))

    if args.csv:
        with open(args.csv, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["medium", "kernel", "ns_per_call", "mcalls_per_s"])
            for r in rows:
                writer.writerow(r)
        print("Wrote", args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
