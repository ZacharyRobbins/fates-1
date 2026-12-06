#!/usr/bin/env python3
"""
Compare the outputs of FatesHydroWTFMod against the golden reference file
(reference/hydro_reference.json). Exits non-zero and prints a failure table
if any crucial output drifts beyond its tolerance.

Usage: python check_hydro_reference.py [--verbose]
"""

import argparse
import sys

from hydro_bench_common import (
    REFERENCE, HydroLibrary, compare_results, compute_results, load_reference,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true", help="print max errors for every variable")
    args = parser.parse_args()

    if not REFERENCE.exists():
        print("Reference file missing: %s\nRun: python generate_hydro_reference.py" % REFERENCE)
        return 2

    lib = HydroLibrary()
    computed = compute_results(lib)
    reference = load_reference()
    failures, max_err = compare_results(computed, reference, reference["tolerances"])

    if args.verbose:
        print("%-14s %-18s %12s %12s" % ("medium", "variable", "max_abs_err", "max_rel_err"))
        for (name, key), (abserr, relerr) in sorted(max_err.items()):
            print("%-14s %-18s %12.3e %12.3e" % (name, key, abserr, relerr))

    if failures:
        print("\nFAIL: %d variable(s) drifted beyond tolerance" % len(failures))
        for name, key, abserr, refval in failures:
            print("  %-14s %-18s max_abs_err=%s ref_value=%s" % (
                name, key,
                "n/a" if abserr is None else "%.3e" % abserr,
                "n/a" if refval is None else "%.6e" % refval))
        return 1
    print("PASS: all crucial outputs match %s" % REFERENCE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
