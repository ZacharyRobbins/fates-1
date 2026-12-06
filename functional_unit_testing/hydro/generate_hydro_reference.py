#!/usr/bin/env python3
"""
Generate the golden reference file (reference/hydro_reference.json) for the
FATES-HYDRO benchmark suite. Run this only when intentionally re-baselining
after a deliberate change to FatesHydroWTFMod.F90, and review the diff.

Usage: python generate_hydro_reference.py
"""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from hydro_bench_common import REFERENCE, HydroLibrary, compute_results

ROOT = Path(__file__).resolve().parent.parent.parent


def git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    except Exception:
        return "unknown"


def main():
    lib = HydroLibrary()
    results = compute_results(lib)
    ref = {
        "meta": {
            "description": "Golden outputs of FatesHydroWTFMod for the FATES-HYDRO benchmark suite",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "git_commit": git_commit(),
            "note": "Regenerate only for intentional, reviewed re-baselining",
        },
        "tolerances": {
            "default": {"atol": 1e-12, "rtol": 1e-9},
            "psi_from_th": {"atol": 1e-12, "rtol": 1e-12},
            "dpsidth_from_th": {"atol": 1e-10, "rtol": 1e-9},
            "th_from_psi": {"atol": 1e-9, "rtol": 1e-9},
            "ftc_from_psi": {"atol": 1e-12, "rtol": 1e-12},
            "dftcdpsi_from_psi": {"atol": 1e-10, "rtol": 1e-8},
            "min_ftc_weight": {"atol": 1e-12, "rtol": 1e-12},
        },
        "results": results,
    }
    REFERENCE.parent.mkdir(exist_ok=True)
    REFERENCE.write_text(json.dumps(ref, indent=1))
    print("Wrote", REFERENCE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
