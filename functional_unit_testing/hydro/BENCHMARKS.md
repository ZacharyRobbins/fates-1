# FATES-HYDRO benchmarks and crucial-output tests

Standalone ctypes-based harness for `biogeophys/FatesHydroWTFMod.F90` (the
water retention/conductivity transfer functions behind FATES-HYDRO). Requires
only a Fortran compiler (tested with gfortran) and Python 3 with numpy.

## Files

| File | Purpose |
|---|---|
| `build_hydro_f90_objects.py` | Cross-platform build (Windows/Linux/macOS) → `bench_bld/fates_hydro_bench.{dll,so,dylib}`. Does not modify production sources; reuses `f90_src` stubs. |
| `hydro_bench_common.py` | Shared loader + canonical 6 media (`cch_soil`, `vg_soil`, `tfs_aroot`, `tfs_stem`, `tfs_leaf`, `tfs_stomata`) and evaluation grids. |
| `reference/hydro_reference.json` | Golden outputs (committed). Regenerate only via `generate_hydro_reference.py`. |
| `generate_hydro_reference.py` | Writes the golden reference (records git commit). |
| `check_hydro_reference.py` | Compares current outputs to golden reference; exits 1 on drift. `--verbose` prints max abs/rel errors. |
| `test_hydro_crucial_outputs.py` | unittest suite: golden comparison + physical invariants. |
| `benchmark_speed.py` | Kernel timing (Fortran-side loops, no ctypes overhead). `--iters N --repeat N --csv out.csv`. |
| `f90_src/HydroBenchSpeedMod.F90` | Speed harness module (new code, not part of FATES). |
| `speed_baseline.csv` | Example baseline captured on one machine; absolute numbers are machine-specific — compare ratios, not absolutes. |

Note on calling convention: arguments are passed **by reference** (gfortran
Fortran ABI). `f90_src/UnitWrapMod.F90` and `HydroUnitWrapMod.F90` contain the
ctypes-visible wrappers; `print*` chatter from the wrappers is suppressed
outside the timed regions.

## Quick start

```
python build_hydro_f90_objects.py
python -m unittest test_hydro_crucial_outputs -v
python check_hydro_reference.py --verbose
python benchmark_speed.py --csv my_machine.csv
```

## Re-baselining after intentional changes

1. Edit production code (not this harness).
2. `python build_hydro_f90_objects.py --clean`
3. `python check_hydro_reference.py --verbose` — inspect the per-variable max-error table.
4. If the change is intentional, `python generate_hydro_reference.py`, review the JSON diff, and commit code + reference together.
5. Re-run `python benchmark_speed.py` and compare against your previous CSV.

## Tolerances

Per-variable atol/rtol live in `reference/hydro_reference.json` under
`tolerances` (psi_from_th/ftc/min_ftc_weight: tight; dpsidth/th_from_psi:
looser, TFS uses bisection). Loosen only with justification in the commit
message.

## What "crucial outputs" means here

For each medium (except stomata, which is conductance-only):

- `psi_from_th`, `dpsidth_from_th` (theta grid, incl. slightly supersaturated theta)
- `th_from_psi` (psi grid, -10..0 MPa)
- `ftc_from_psi`, `dftcdpsi_from_psi`, `min_ftc_weight` (psi grid)

These curves are what `UpdatePlantPsiFTCFromTheta`, the 1D/2D solvers, and the
stomatal `btran` consume, so any implementation drift that survives these
checks will not silently change FATES-HYDRO results.
