#!/usr/bin/env python3
"""
Tolerance-based comparison of FATES-HYDRO end-to-end outputs.

Compares NetCDF files between a golden (baseline) directory and a candidate
directory, variable by variable, using per-variable atol/rtol. File matching
is done by glob pattern from the spec; variables not listed in the spec are
ignored. Semantics mirror reference/hydro_reference.json:

    |a - b| <= atol + rtol * |b|          (b = reference)

Usage:
    python compare_hydro_outputs.py BASELINE_DIR CANDIDATE_DIR [--spec SPEC.json] [--verbose]

Exit codes: 0 = match, 1 = mismatch (drift), 2 = usage/environment error.

Requires numpy + netCDF4 (pip install numpy netCDF4).
NOT YET VALIDATED against real golden outputs — test this against your
artifact before wiring it into CI as a failing step.
"""

import argparse
import fnmatch
import json
import sys
from pathlib import Path

try:
    import numpy as np
    from netCDF4 import Dataset
except ImportError as e:
    sys.exit("compare_hydro_outputs.py requires numpy and netCDF4: %s\n(pip install numpy netCDF4)" % e)

HERE = Path(__file__).resolve().parent
DEFAULT_SPEC = HERE / "hydro_e2e_spec.json"


def load_spec(path):
    with open(path) as f:
        return json.load(f)


def find_files(root, pattern):
    return sorted(p for p in Path(root).rglob("*") if p.is_file() and fnmatch.fnmatch(p.name, pattern))


def compare_var(bset, cset, name, tol):
    b = np.asarray(bset[name][:])
    c = np.asarray(cset[name][:])
    if b.shape != c.shape:
        return None, "shape %s vs %s" % (b.shape, c.shape)
    b = np.where(np.isnan(b), 0.0, b)
    c = np.where(np.isnan(c), 0.0, c)
    err = np.abs(c - b)
    allowed = tol["atol"] + tol["rtol"] * np.abs(b)
    bad = err > allowed
    if bad.any():
        i = int(np.argmax(err - allowed))
        return float(err[i]), "max_abs_err=%.3e at flat index %d (ref=%.6e)" % (err[i], i, b.flat[i])
    return float(err.max()), None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline_dir")
    parser.add_argument("candidate_dir")
    parser.add_argument("--spec", default=str(DEFAULT_SPEC))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    base, cand = Path(args.baseline_dir), Path(args.candidate_dir)
    for d in (base, cand):
        if not d.is_dir():
            sys.exit("directory not found: %s" % d)

    spec = load_spec(args.spec)
    failures, checked, reports = [], 0, []

    for entry in spec["files"]:
        pattern = entry["glob"]
        bfiles = find_files(base, pattern)
        if not bfiles:
            failures.append((pattern, "<no baseline files match>"))
            continue
        for bfile in bfiles:
            rel = bfile.relative_to(base)
            cfile = cand / rel
            if not cfile.exists():
                matches = find_files(cand, bfile.name)
                if not matches:
                    failures.append((str(rel), "<missing in candidate>"))
                    continue
                cfile = matches[0]
            with Dataset(bfile) as bset, Dataset(cfile) as cset:
                for var, tol in entry["variables"].items():
                    if var not in bset.variables:
                        failures.append((str(rel), "%s <absent from baseline>" % var))
                        continue
                    if var not in cset.variables:
                        failures.append((str(rel), "%s <absent from candidate>" % var))
                        continue
                    maxerr, problem = compare_var(bset, cset, var, tol)
                    checked += 1
                    if problem:
                        failures.append((str(rel), "%s: %s" % (var, problem)))
                    elif args.verbose:
                        reports.append((str(rel), var, maxerr))

    for rel, var, maxerr in reports:
        print("ok %-60s %-40s max_abs_err=%.3e" % (rel, var, maxerr))

    if failures:
        print("\nMISMATCH (%d failures, %d variables checked):" % (len(failures), checked))
        for f in failures:
            print("  %s %s" % f)
        return 1
    print("\nAll %d variables match within tolerance." % checked)
    return 0


if __name__ == "__main__":
    sys.exit(main())
