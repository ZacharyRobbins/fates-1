# FATES-HYDRO Speed-Plan Reference (for agents)

Priorities: 1=mirrored results, 2=speed locally, 3=small marginal commits.
Source docs: docs/fates_hydro.md (§13 testing/benchmarking), functional_unit_testing/hydro/BENCHMARKS.md.
Branch context: fates-deployer Hydro-CI; fates Hydro-Accel (untracked harness; must be committed there).

## Definitions
- Mirrored = outputs match reference/hydro_reference.json within its per-variable atol/rtol (th_from_psi 1e-9/1e-9, ftc 1e-12/1e-12, dftcdpsi 1e-10/1e-8, etc.).
- Bit-identical = exact same FP sequence; only safe for G2/G3/G4.
- Tolerance-verified = may differ at ~1 ulp / 1e-9 level but passes reference; required for G5.

## Goals (ordered by risk / dependency)

| ID | Change | Type | Pros | Cons / Risks | Priority |
|---|---|---|---|---|---|
| G0 | Commit harness; define mirrored = ref + unittest | process | Enables all testing; no code change | None | 1 |
| G1 | Build flags -O3 -march=native (no -ffast-math) | harness/config | ~10-30% across kernels; easy | May change 1 ulp -> needs re-baseline check; not portable cross-machine | 2 |
| G2 | get_min_ftc_weight: single exp instead of two identical calls | bit-safe | ~2x that kernel; improves every ftc/dftcdpsi; trivial | None | 1+2 |
| G3 | dftcdpsi_*: avoid redundant polymorphic ftc_from_psi call inside derivative | bit-safe | ~30-45% off VG/CCH dftcdpsi (1044->~700 ns); no reference change | Must verify per-family (vg/cch/smooth/tfs) | 1+2 |
| G4 | TFS th_from_psi: remove/re-guard post-bisection psi_check call | bit-safe | Removes ~8 ns + error-path write; numerically identical | Only affects error path if removed outright; guard via #ifdef DEBUG keeps safe | 2 |
| G5 | TFS bisection -> bracketed Newton hybrid (like findGu_SBC_zeroCoeff) | tolerance-verified (needs re-baseline) | ~5-10x on 660-710 ns th_from_psi; biggest solver-path win | Not bit-identical; requires new hydro_reference.json; must verify th_from_psi still within 1e-9 atol | 2 (after G0) |
| G6 | VG ftc/dftcdpsi: replace **2._r8 with x*x; factor (alpha*psi)**n once | bit-safe if verified | Small; compiler may already CSE | Risk of different rounding vs pow; test per-change | 2 |
| G7 | dpsidth_from_th_smooth_cch: derive directly without full psi_from_th inversion | algorithmic; needs smooth_cch reference extension first | Reduces cost of dpsidth for smooth branch | Only if G8 (smooth_cch media) added | 2 (stretch) |
| G8 | Extend harness: smooth_cch media + troot + extend psi to -15 | process/enabler | Needed before G5/G7 fully validated; unlocks missing production WTF types | Requires intentional re-baseline of reference | 1 (enabler) |
| G9 | Benchmark regression gate (--compare against speed_baseline.csv) | process | Prevents silent slowdown; machine-specific ratios only | Absolute values vary by machine; must not block on absolute drift | 3 |

## Sequence recommendation (each = one commit + benchmark CSV + notes in message)

1. G0: harness files committed on Hydro-Accel; BENCHMARKS.md updated.
2. G8: add smooth_cch + troot + extended psi grid; generate_hydro_reference.py; commit code + reference together with diff note.
3. G2: single-exp edit; verify with check_hydro_reference; add CSV row.
4. G3: per-family direct-call edits (vg, cch, smooth, tfs); verify; commit each family if needed.
5. G4: remove/guard psi_check.
6. G5: hybrid Newton-bisection for TFS th_from_psi; run reference check (expect intent re-baseline), review JSON diff, commit both.
7. G1: build-flag experiment; if clean vs G0, adopt; else skip.
8. G6: power-factor micro-optimizations if measurable (>5%).
9. G9: commit gate script / update benchmark_speed.py.

## Key dependencies / blockers
- FATES Hydro-Accel must include functional_unit_testing/hydro/ files (untracked now) or Tier-1 CI fails.
- hydro_reference.json re-baseline only for G5 / G7 / G8; never mix code + unintended baseline changes.
- fates-deployer Hydro-CI branch (65e2b91) needs FATES_REMOTE URL and Hydro-Accel push to run.

## Tools available (agent workspace)
- bash: commands (git, python, gfortran, file ops)
- edit / write / read: edit/text; edit requires prior read
- glob / grep: file/content search
- task: delegate complex multi-step work to sub-agents
- skill: load specialized instructions (only for opencode config)
- bash with py: python3 available via py launcher (win32 env)
- git: branch, commit, status, log in workspace repos (fates, fates-deployer)
- Get-ChildItem / Test-Path / PowerShell: file/directory inspection
- webfetch: external docs only; not needed for repo work
- No docker/container shown; build uses local gfortran

## Verify a speed commit quickly
python build_hydro_f90_objects.py --clean
python -m unittest test_hydro_crucial_outputs -v
python check_hydro_reference.py --verbose
python benchmark_speed.py --csv my_run.csv
# compare ratios vs speed_baseline.csv (not absolutes)
