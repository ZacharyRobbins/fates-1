#!/usr/bin/env python3
"""
Cross-platform build of the FATES-HYDRO ctypes benchmark objects.

Mirrors build_hydro_f90_objects.sh but avoids sed/grep so it runs on
Windows and Unix alike. Generates a ctypes-compatible FatesConstantsMod
(fates_r8 -> c_double, fates_int -> c_int) in the build directory and
compiles the production FatesHydroWTFMod plus the hydro unit-test wrappers.

Usage: python build_hydro_f90_objects.py [--fc gfortran] [--clean]
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BUILD = HERE / "bench_bld"
SRC = HERE / "f90_src"


def patch_constants():
    src = (ROOT / "main" / "FatesConstantsMod.F90").read_text()
    r8_pat = re.compile(r"^\s*integer, parameter, public :: fates_r8\b")
    int_pat = re.compile(r"^\s*integer, parameter, public :: fates_int\b")
    out = []
    for line in src.splitlines(keepends=True):
        if re.match(r"^\s*implicit none", line, re.I):
            out.append("use iso_c_binding, only: fates_r8 => c_double\n")
            out.append("use iso_c_binding, only: fates_int => c_int\n")
        if r8_pat.match(line) or int_pat.match(line):
            continue
        if re.match(r"^\s*private\b", line):
            out.append("public :: fates_r8\n")
            out.append("public :: fates_int\n")
        out.append(line)
    BUILD.mkdir(exist_ok=True)
    target = BUILD / "FatesConstantsMod.F90"
    target.write_text("".join(out))
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fc", default="gfortran", help="Fortran compiler (default: gfortran)")
    parser.add_argument("--clean", action="store_true", help="remove the build directory first")
    args = parser.parse_args()

    if args.clean and BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(exist_ok=True)

    constants = patch_constants()
    sources = [
        SRC / "UnitWrapMod.F90",
        constants,
        ROOT / "biogeophys" / "FatesHydroWTFMod.F90",
        SRC / "HydroUnitWrapMod.F90",
        SRC / "HydroBenchSpeedMod.F90",
    ]
    if sys.platform.startswith("win"):
        libname = "fates_hydro_bench.dll"
    elif sys.platform == "darwin":
        libname = "libfates_hydro_bench.dylib"
    else:
        libname = "libfates_hydro_bench.so"
    cmd = ([args.fc, "-shared", "-fPIC", "-O2", "-Wno-line-truncation", "-ffree-line-length-none", "-J", str(BUILD), "-I", str(BUILD),
            "-o", str(BUILD / libname)] + [str(s) for s in sources])
    print("+", " ".join(cmd))
    subprocess.check_call(cmd)
    constants.unlink()
    print("Build complete:", BUILD / libname)
    return 0


if __name__ == "__main__":
    sys.exit(main())
