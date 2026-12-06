# FATES-HYDRO — Developer Reference

This document catalogs every interaction between the FATES-HYDRO (hydraulics)
submodule and the rest of the FATES source tree, as of the `main` branch
snapshot it was generated from. It is intended as a single reference for
developing, testing, and benchmarking the hydraulics code.

Companion artifacts:

- `functional_unit_testing/hydro/` — standalone ctypes harness that exercises
  `biogeophys/FatesHydroWTFMod.F90` (water retention/conductivity transfer
  functions, WTFs) from Python, plus the new benchmark/regression suite
  described in §13 (`BENCHMARKS.md`).
- `parameter_files/fates_params_default.json` — the canonical hydro parameter
  set (§9).

File paths are relative to the repo root. Line numbers refer to the snapshot
at the time of writing and will drift; treat them as signposts, not anchors.

---

## 1. Module inventory and roles

| File | Role |
|---|---|
| `biogeophys/FatesPlantHydraulicsMod.F90` | The hydraulic model kernel: cohort water state, rhizosphere geometry, soil–plant–atmosphere solver dispatch, recruitment/mortality water accounting. Public API used by the HLM and by biogeochem (§5). |
| `biogeophys/FatesHydroWTFMod.F90` | Standalone library of water-transfer functions: water retention (WRF) and hydraulic conductivity (WKF) curves in three flavors — Van Genuchten (`vg`), Campbell/Clapp–Hornberger (`cch`), smooth CCH (Bisht et al. 2018), and the plant "thin film soil"/PV-curve model (`tfs`). Used only by the hydro kernel and the test harness. |
| `main/FatesHydraulicsMemMod.F90` | Data-structure module: `ed_site_hydr_type`, `ed_cohort_hydr_type`, solver-id constants, allocation helpers, `nlevsoi_hyd_max=40`, porous-media indices, `rwcft`/`rwccap`. |
| `biogeophys/FatesBstressMod.F90` | Salinity transpiration-stress factor (`bstress_sal_ft`). Structurally parallel to "btran" but independent of the hydro solve. No callers inside FATES; output consumed by photosynthesis. |
| `biogeophys/EDBtranMod.F90` | Vanilla (non-hydro) transpiration wetness factor `btran_ed`; computes `patch%btran_ft` regardless of hydro mode. Calls `BTranForHLMDiagnosticsFromCohortHydr` for hydro diagnostics. |
| `biogeophys/FatesPlantRespPhotosynthMod.F90` | Photosynthesis driver; two-way coupling point (§7.1). |
| `biogeophys/LeafBiophysicsMod.F90` | Stomatal/photosynthetic leaf biophysics incl. hydro-only `LeafHumidityStomaResis`. |

There is **no** patch-level hydraulics object (`biogeochem/FatesPatchMod.F90:250-251` is a dead comment) and **no** `fates_hydro_properties` derived type anywhere in the tree.

---

## 2. Master switches and solver selection

Defined in `main/FatesInterfaceTypesMod.F90`:

| Flag | Lines | Meaning |
|---|---|---|
| `hlm_use_planthydro` | 146-150 | 1 = plant hydraulics on, 0 = vanilla btran. Set from the host namelist (`use_planthydro`, `FatesInterfaceMod.F90:2074-2078`); requires `hlm_hydr_solver` and `hlm_ipedof` to be set, otherwise `endrun` (`FatesInterfaceMod.F90:1898-1901, 1785-1786`). Prints an EXPERIMENTAL FEATURE banner when on (`FatesInterfaceMod.F90:1630-1638`). |
| `hlm_hydr_solver` | 158-164 | 1 = 1D Taylor, 2 = 2D Picard, 3 = 2D Newton (deprecated). |
| `hlm_ipedof` | 78-83 | Host pedotransfer index; hydraulics checks consistency between the HLM's soil hydraulic functions and FATES' rhizosphere shells. |

Solver constants (`main/FatesHydraulicsMemMod.F90:19-21`): `hydr_solver_1DTaylor=1`, `hydr_solver_2DPicard=2`, `hydr_solver_2DNewton=3`.

`use_ed_planthydraulics` (`FatesPlantHydraulicsMod.F90:123`) is the module's internal copy of the switch (1 = BC/hydro formulation, 0 = off). `do_growthrecruiteffects` (line 150) gates size-dependent update calls in the dynamics cycle and in `EDMainMod`.

---

## 3. Data structures

### 3.1 `ed_site_hydr_type` (`main/FatesHydraulicsMemMod.F90:70-202`)

Per-site (column) state, pointed to by `fates_site_type%si_hydr` (`main/EDTypesMod.F90:457`). Key members:

- Grid mapping/geometry: `nlevrhiz`, `map_s2r`/`map_r2s` (soil↔rhizosphere), `zi_rhiz`, `dz_rhiz`, `v_shell(:,:)`, `r_node_shell(:,:)`, `r_out_shell(:,:)`, `l_aroot_layer(:)`, `kmax_upper_shell`/`kmax_lower_shell`, `rs1` (fine-root radius, currently fixed `fine_root_radius_const`).
- Prognostic water: `h2osoi_liqvol_shell(:,:)` (m3/m3 per layer per shell).
- Bookkeeping inventories (kg/m2 H2O, site level): `h2oveg`, `h2oveg_dead`, `h2oveg_recruit`, `h2oveg_growturn_err`, `h2oveg_hydro_err`, `trans_err`, `errh2o_hyd`, `dwat_veg`, `recruit_w_uptake`.
- Diagnostics: `sapflow_scpf`, `rootuptake_sl`, `rootl_sl`, `rootuptake{0,10,50,100}_scpf`, `cohort_recruit_water_layer`, `recruit_water_avail_layer`.
- 2D solver workspace (Newton/Picard): `conn_up/conn_dn`, `pm_node`, `node_layer`, `th_node(_init,_prev)`, `dth_node`, `h_node`, `v_node`, `z_node`, `psi_node`, `q_flux`, `dftc_dpsi_node`, `ftc_node`, `kmax_up/dn`, `residual`, `ajac` (num_nodes² Jacobian), `ipiv` (unused), `num_connections`, `num_nodes`.
- Type-bound procedures: `InitHydrSite`, `SetConnections`, `FlushSiteScratch`, `AggBCToRhiz` (harmonic/arithmetic aggregation soil→rhizosphere).

**Lifetime:** allocated once per site in `InitHydrSites` (called by the HLM; **no caller inside FATES**), never deallocated. Filled by `HydrSiteColdStart` (cold start) or `RestartHydrStates` (restart).

### 3.2 `ed_cohort_hydr_type` (`main/FatesHydraulicsMemMod.F90:206-326`)

Per-cohort state, pointed to by `fates_cohort_type%co_hydr` (`biogeochem/FatesCohortMod.F90:285`). Arrays dimensioned `nlevrhiz`; fixed sections by `n_hypool_*`:

- Nodes: `z_node_ag(2)`, `z_upper_ag`, `z_lower_ag`, `z_node_troot`, `z_node_aroot(:)` (relative to soil surface; aroot nodes track soil-layer midpoints).
- Max conductances [kg H2O s-1 MPa-1]: `kmax_petiole_to_leaf`, `kmax_stem_upper/lower`, `kmax_troot_upper`, `kmax_troot_lower(:)`, `kmax_aroot_upper/lower(:)`, `kmax_aroot_radial_in/out(:)`.
- Volumes [m3]: `v_ag(2)`, `v_troot`, `v_aroot_layer(:)` (+ `*_init` counterparts), `l_aroot_layer(:)`.
- State: `th_ag(2)`, `th_troot`, `th_aroot(:)` (volumetric water content; comment says kg H2O/indiv but history divides by volumes → m3 m-3; see §12).
- Diagnostics: `psi_ag(2)`, `psi_troot`, `psi_aroot(:)` [MPa]; `ftc_ag(2)`, `ftc_troot`, `ftc_aroot(:)` [-].
- `btran` — leaf stomatal wetness factor (0-1), literally the FTC of the stomatal porous medium at leaf ψ. **One of three different "btrans" in FATES — see §6.**
- `qtop` — mean transpiration flux [kg/cohort/s]; `supsub_flag`, `iterh1`, `iterh2`, `iterlayer`, `errh2o` — solver diagnostics; `is_newly_recruited`.

Type-bound procedures: `AllocateHydrCohortArrays(nlevrhiz)`, `DeallocateHydrCohortArrays()`, `CopyCohortHydraulics()` (deep copy; used by cohort fusion and cohort copies), `Dump()` (log th/v).

**Lifetime:** allocated in `InitHydrCohort` per cohort; deallocated in `FatesCohortMod::FreeMemory` (biogeochem). Cohort fusion (`FuseCohortHydraulics`) mixes compartment water by volume-conserving weights.

### 3.3 Porous-media indices (`main/FatesHydraulicsMemMod.F90:33-65`)

| Constant | Value | Use |
|---|---|---|
| `nlevsoi_hyd_max` | 40 | Max rhizosphere layers (do not set to 1 except dev testing) |
| `n_porous_media` | 5 | |
| `n_plant_media` / `n_hypool_plant` | 4 | leaf/stem/troot/aroot |
| `n_hypool_ag` | 2 | leaf + stem |
| `n_hypool_tot` | 5 | ag + troot + aroot + 1 rhizosphere shell |
| `stomata_p_media` | 0 | stomatal (virtual) medium |
| `leaf/stem/troot/aroot_p_media` | 1/2/3/4 | |
| `rhiz_p_media` | 5 | |
| `nshell` | 1 | rhizosphere shells per layer |
| `rwcft` | (1.0, .958, .958, .958) | RWC at which elastic drainage begins |
| `rwccap` | (1.0, .947, .947, .947) | RWC at capillary-reserves exhaustion |

`numlevsoil_max=30` (`main/EDTypesMod.F90:84`) is a different, smaller limit for static soil scratch allocation — do not confuse the two.

---

## 4. Water transfer function (WTF) type system (`biogeophys/FatesHydroWTFMod.F90`)

Module-level `private`; public types + `get_min_ftc_weight` only.

**Base classes (never actualized; functions write an error and `endrun`):**
- `wrf_type` — water *retention*: components `psi_max, psi_min, dpsidth_max, dpsidth_min, th_min, th_max`; type-bound functions `th_from_psi`, `psi_from_th`, `dpsidth_from_th`, `get_thsat`, plus non-overridable linear-extrapolation helpers `psi_linear_sat/res`, `th_linear_sat/res`, `set_min_max_from_satres`, `get_thmin`.
- `wkf_type` — water *conductance*: component pointer `wrf` (back-reference used to read `psi_min` for the min-FTC attenuation); functions `ftc_from_psi`, `dftcdpsi_from_psi`.
- `wrf_arr_type` / `wkf_arr_type` — holders (`class(wrf_type), pointer :: p`) used by the kernel's `wrf_plant(:,:)` / `wkf_plant(:,:)` arrays indexed `(media 0-5, numpft)`.

**Implementations** (each with `set_wrf_param`/`set_wkf_param`, `th/psi/dpsidth`, `ftc`, `dftcdpsi`):
- `wrf_type_vg`/`wkf_type_vg` — Van Genuchten 1980: params `alpha, n, m, th_sat, th_res` (+ WKF `tort`).
- `wrf_type_cch`/`wkf_type_cch` — Campbell/Clapp–Hornberger: `th_sat, psi_sat (bubbling pressure, MPa), beta`.
- `wrf_type_smooth_cch`/`wkf_type_smooth_cch` — smooth CCH (Bisht et al., GMD 11:4085–4102, 2018); params `th_sat, psi_sat, beta, styp`; uses `findGu_SBC_zeroCoeff` internally.
- `wrf_type_tfs`/`wkf_type_tfs` — plant PV-curve model: WRF `th_sat, th_res, pinot, epsil, rwc_ft, cap_corr, cap_int, cap_slp, pmedia`; WKF `p50` (MPa, ψ at 50% conductivity loss), `avuln`. `th_from_psi` inverts the curve by `bisect_pv` (bisection, no analytic inverse) because of the two-stage quadratic smoothing (`quad_a1=0.80`, `quad_a2=0.99`).

**Public free subroutine:** `get_min_ftc_weight(psi_min, psi, min_ftc_weight, dmin_ftc_weight_dpsi)` — smooth attenuation sending FTC→0 as ψ→ψ_min (`exp(2*max(psi_min-psi,-10))`, clipped).

Key module-private scalars (not API): `min_ftc=0`, `min_ftc_scalar=2.0`, `min_sf_interp=0.01`, `max_sf_interp=0.998`, `quad_a1=0.80`, `quad_a2=0.99`, `min_psi_cch=-15.0`.

Soil WRFs/WKFs are Campbell by default (`soil_wrf_type = soil_wkf_type = campbell_type = 3`, `FatesPlantHydraulicsMod.F90:214-215`), built in `HydrSiteColdStart`. Plant WTFs are TFS (`hydr_htftype_node`, default `[1,1,1,1]`), built in `InitHydroGlobals`.

---

## 5. Public API of `FatesPlantHydraulicsMod.F90` (with file:line)

No module-level `private` (except `sourcefile`). Called by the HLM (API boundary) or internally/by biogeochem.

| Routine | Line | Purpose | Called from |
|---|---|---|---|
| `hydraulics_drive(nsites, sites, bc_in, bc_out, dtime)` | 282 | HLM entry point; dispatches on `use_ed_planthydraulics`: `FillDrainRhizShells` then `hydraulics_BC` | host land model |
| `RestartHydrStates(sites, nsites, bc_in, bc_out)` | 312 | Re-derive ψ/FTC/geometry after restart read-in | host / restart path |
| `InitPlantHydStates(site, cohort)` | 530 | Seed cohort ψ/θ/FTC from rhizosphere shells (init_mode=2) | cohort creation |
| `UpdatePlantPsiFTCFromTheta(ccohort, csite_hydr)` | 684 | Recompute ψ/FTC from θ; sets `co_hydr%btran` from stomata WKF | restart, fusion |
| `UpdatePlantHydrNodes(ccohort, ft, plant_height, csite_hydr)` | 735 | z_node/upper/lower heights | cohort creation, props update |
| `SavePreviousCompartmentVolumes(ccohort_hydr)` | 825 | `v_* → v_*_init` | creation, fusion |
| `UpdateSizeDepPlantHydProps(currentSite, ccohort)` | 843 | Size-dependent properties (roots, volumes, lengths, Kmax) — no state change | growth (`EDMainMod:718-724`), fusion |
| `UpdatePlantHydrLenVol(ccohort, csite_hydr)` | 888 | Storage volumes/lengths from geometry | creation, props |
| `UpdateSizeDepPlantHydStates(currentSite, ccohort)` | 1097 | Mass-conserving state update when volumes change; accumulates `h2oveg_growturn_err` | growth (`EDMainMod:722`) |
| `FuseCohortHydraulics(currentSite, currentCohort, nextCohort, newn)` | 1205 | Volume-conserving fusion of two cohorts' water | fusion (`EDCohortDynamicsMod:970`) |
| `InitHydrCohort(currentSite, currentCohort)` | 1309 | Allocate `co_hydr` (no-op if hydro off) | everywhere cohorts are spawned (§8) |
| `DeallocateHydrCohort(currentCohort)` | 1326 | Deallocate `co_hydr` (normally via `FatesCohortMod::FreeMemory:832-835`) | cohort teardown |
| `InitHydrSites(sites, bc_in)` | 1343 | Site setup: rhizosphere aggregation, allocate `si_hydr`; HLM must call before cohorts/restart | host |
| `HydrSiteColdStart(sites, bc_in)` | 1516 | Cold-start soil/rhizosphere water state; build soil WTFs | host |
| `UpdateH2OVeg(csite, bc_out, prev_site_h2o, icall)` | 1705 | Site water accounting; `bc_out%plant_stored_h2o_si = h2oveg + h2oveg_dead − err pools`; optional conservation abort | dynamics end (`EDCanopyStructureMod:1592`), host |
| `RecruitWUptake(nsites, sites, dtime, recruitflag)` | 1791 | Remove establishment water from soil (first step after recruitment) | hydro driver |
| `ConstrainRecruitNumber(csite, ccohort, cpatch, bc_in, mean_temp)` | 1876 | Clip recruit density to available soil water; refund seed to `litter%seed_germ`; zero below 273.15 K | recruit (`EDCohortDynamicsMod:218`) |
| `SavePreviousRhizVolumes` / `UpdateSizeDepRhizVolLenCon` | 1977 / 1993 | Rhizome shell geometry bookkeeping | props update |
| `UpdateSizeDepRhizHydProps(currentSite, bc_in)` | 2107 | Update rhizosphere geometry after fusion/growth | dynamics (`EDMainMod:325`), init |
| `BTranForHLMDiagnosticsFromCohortHydr(nsites, sites, bc_out)` | 2137 | Biomass-weighted patch `btran_pa` diagnostics (does not touch the solve) | `EDBtranMod:268` |
| `FillDrainRhizShells(nsites, sites, bc_in)` | 2187 | Distribute layer infiltration/drainage among shells (driest-first fill) | `hydraulics_drive` |
| `hydraulics_bc(...)` | 2337 | The BC solver driver (transpiration partition, fluxes, `bc_out` writes) | `hydraulics_drive` |
| `UpdatePlantKmax(ccohort_hydr, ccohort, csite_hydr)` | 2908 | Set all `kmax_*` from conductivity/geometry (vessel taper `xylemtaper`) | creation, props |
| `AccumulateMortalityWaterStorage(csite, ccohort, delta_n)` | 4297 | Move dead-plant water `h2oveg → h2oveg_dead` | all mortality/litter paths (§8) |
| `RecruitWaterStorage(nsites, sites)` | 4426 | Diagnostic `h2oveg_recruit` | dynamics end |
| `InitHydroGlobals()` | 6362 | Allocate/wire `wrf_plant`/`wkf_plant` for all PFTs incl. stomatal TFS (`hydr_p50_gs`/`hydr_avuln_gs`) | `FatesInterfaceMod:1096` |

Module-private helpers (solver core): `OrderLayersForSolve1D` (3142), `ImTaylorSolve1D` (3267), `Report1DError` (3975), `GetImTaylorKAB` (4114), `GetKAndDKDPsi` (4208), `MatSolve2D` (4854, 2D Newton), `PicardSolve2D` (5624, 2D Picard), `Hydraulics_Tridiagonal` (4775), `SetMaxCondConnections` (6273), `MaximumRootingDepth` (4486, Zeng 2001 dbh-scaled logistic), `bisect_rootfr` (4522), `shellGeom` (4622), `CalculateTotalAvailW` (4336), `constrain_water_contents` (1179), `UpdateSizeDepRhizVolLenCon` (1993), `UpdateLWPMemFLCMin` (commented out, 6505).

---

## 6. The three "btrans" (do not confuse them)

1. `patch%btran_ft(pft)` — vanilla wetness factor from soil resistances (`EDBtranMod.btran_ed`). Still computed with hydro **on**; then used only for CWD fragmentation, history, and (hydro-off) mortality/photosynthesis.
2. `cohort%co_hydr%btran` — hydro stomatal FTC at leaf ψ (`wkf_plant(stomata_p_media,ft)%p%ftc_from_psi(psi_ag(1))`, set at `FatesPlantHydraulicsMod.F90:664, 711, 1294, 2689`). Drives photosynthesis and stomatal conductance when hydro is on; exported to HLM diagnostics via `btran_pa`.
3. `bc_out(s)%btran_pa(ifp)` — patch-area, biomass-weighted diagnostic (`BTranForHLMDiagnosticsFromCohortHydr`); "should not be used by the HLM".

Salinity stress `patch%bstress_sal_ft` (`FatesBstressMod`) multiplies the effective btran in photosynthesis independently of hydro mode.

---

## 7. Coupling points with the rest of FATES

### 7.1 Photosynthesis / stomatal conductance (two-way)

- `FatesPlantRespPhotosynthDrive` (`biogeophys/FatesPlantRespPhotosynthMod.F90`):
  - `btran_eff = co_hydr%btran` when hydro on (line 523), else `patch%btran_ft` (line 541); salinity multiplies after (554-556).
  - `leaf_psi = co_hydr%psi_ag(1)` when hydro on (537), else unset.
  - `LeafLayerBiophysicalRates` receives `btran_eff` → scales Vcmax (`agross_btran_model`), stomatal gs0/gs1/gs2 (`stomatal_btran_model`, `btran_on_gs_*` constants in `LeafBiophysicsMod.F90:165-178`).
  - Hydro-only post-processing: `LeafHumidityStomaResis(leaf_psi, hydr_k_lwp(ft), …)` when `hlm_use_planthydro .and. hydr_k_lwp(ft)>nearzero` (808-816); else `rs_z = 1/gstoma`. Vesala et al. 2017 scaling `lwp_star = exp(k_lwp * leaf_psi * M_w/(R T))` (`LeafBiophysicsMod.F90:1415-1529`).
  - Photosynthesis is re-solved **per cohort per leaf layer** when hydro is on (`rate_mask_z(iv,ft,cl) .or. hlm_use_planthydro`, lines 507-511).
  - Produces `cohort%g_sb_laweight = Σ_layers (1/(rs_llz+rb))*eleaf_area` (line 1319) — **the quantity the hydraulics solver uses to partition the HLM's imposed transpiration flux `bc_in%qflx_transp_pa` among cohorts** (`FatesPlantHydraulicsMod.F90:2509-2549`). This closes the loop: ψ_leaf → gs → g_sb_laweight → transpiration partition → plant water loss → ψ_leaf.
- Salinity factor applies to both hydro and vanilla paths.
- Maintenance respiration drought-reduction hook exists but is disabled (`FatesPlantRespPhotosynthMod.F90:1064-1066`, `LeafBiophysicsMod.F90:1762`).

### 7.2 Mortality (hydraulic failure)

`EDMortalityFunctionsMod.F90:168-181` (hydro on): `flc = 1 - min(minval(ftc_ag), ftc_troot, minval(ftc_aroot))`; if `flc >= hf_flc_threshold`, `hmort = mort_scalar_hydrfailure(pft)*(flc-hf_flc_threshold)/(1-hf_flc_threshold)`. **The leafless-deciduous (`is_decid_dormant`) guard is applied only in the hydro-off branch (line 192) — an asymmetry to be aware of.** `hmort` → `Mortality_Derivative` → `dmort` → canopy disturbance (`EDPatchDynamicsMod:251-265`) and `mort_natural` for history. Parameters: `hf_flc_threshold` (default 0.5), `mort_scalar_hydrfailure` (0.1/yr). Hydro-off proxy branch uses `btran_ft` and thawed ≥75% of rooting zone (`get_thaw_layer_index`, 412-451).

### 7.3 Cohort / patch / site lifecycle (where hydro state is created, copied, fused, destroyed)

Creation paths (all call `InitHydrCohort`): `create_cohort` (`EDCohortDynamicsMod:185`, with node/lenvol/Kmax/state init and, for recruits, `ConstrainRecruitNumber`), `DamageRecovery` (`:1570`), damage spawn (`EDPhysiologyMod:318`), `spawn_patches` (`EDPatchDynamicsMod:812`), `split_patch` (`:1787`), canopy-layer `PromoteOrDemote` (`EDCanopyStructureMod:665`, fresh `co_hydr` then `Copy`), cohort copies via `CopyCohortHydraulics` (`FatesCohortMod:809-811`).

Update paths: growth (`EDMainMod:718-724` — `UpdateSizeDepPlantHydProps` + `UpdateSizeDepPlantHydStates`), patch-fusion rhizosphere update (`EDMainMod:320-327`), size-dependent state conservation on fusion (`fuse_cohorts`, `EDCohortDynamicsMod:969-971, 1155-1157`).

Destruction/transfer: mortality & litter water accounting `AccumulateMortalityWaterStorage` — called from `terminate_cohort` (`EDCohortDynamicsMod:484`, all mortality types), fire (`EDPatchDynamicsMod:2241`), canopy disturbance (`:2543`), land-use clearing (`:2720`), logging (`EDLoggingMortalityMod:943`); fire/landuse paths call it outside/inside the element loop as noted in source; `EDMainMod:764-775` for declining cohorts. Deallocation: `FatesCohortMod::FreeMemory` (832-835). Newly recruited cohorts are excluded from the end-of-dynamics `UpdateH2OVeg` conservation check (`FatesPlantHydraulicsMod.F90:1724-1732`) until their first hydro step (`RecruitWUptake`).

### 7.4 Soil-water bookkeeping

The hydro solver owns the rhizosphere shell store (`si_hydr%h2osoi_liqvol_shell`). `FillDrainRhizShells` redistributes layer-mean Δwater among shells (driest-first fill, wettest-first drain, skipping layers without roots). Uptake fluxes go to `bc_out(s)%qflx_soil2root_sisl` (+ `rootuptake_sl` diagnostic); disaggregation to soil layers uses `hksat*ftc` (flux-limited) or root length weights. Recruit water (`RecruitWUptake`) is withdrawn at the layer level and added back into `qflx_soil2root_rhiz`. Dead-plant water leaves the soil only through the HLM (`bc_out%plant_stored_h2o_si`). Growth/turnover imbalance accumulates in `h2oveg_growturn_err`; solver imbalance in `errh2o`/`h2oveg_hydro_err`; transpiration shortfall in `trans_err`.

Frozen soil is **not** inhibited inside the solver; the thawed-soil gates live in vanilla btran (`check_layer_water`), in hydro-off mortality (`get_thaw_layer_index`), in moisture-memory for drought phenology (`UpdateMemoryMoisture` substitutes `smp_lwr_bound`), and in `ConstrainRecruitNumber` (hard stop below 273.15 K).

### 7.5 History output (selected; full list in `main/FatesHistoryInterfaceMod.F90`)

Groups: `group_hydr_simple=5`, `group_hydr_complx=6` (`FatesIOVariableKindMod.F90:77,81`). Registered only when `hlm_use_planthydro==itrue`:
`FATES_SAPFLOW`, `FATES_ROOTWGT_SOILVWC[SAT|MATPOT]`, `FATES_ROOTUPTAKE`, `FATES_VEGH2O[_HYDRO_ERR|_DEAD|_RECRUIT|_GROWTURN_ERR]`, `FATES_VEGH2O_GROWTURN_ERR`, `FATES_TRAN_SZPF`, `FATES_ERRH2O_SZPF`, `FATES_SAPFLOW_SZPF`, `FATES_ITERH1/2_SZPF`, `FATES_{ABSROOT,TRANSROOT,STEM,LEAF}_H2O_SZPF`, `..._H2OPOT_SZPF` (Pa), `..._CONDFRAC_SZPF` (first four default **active**), `FATES_BTRAN_SZPF`, `FATES_SOILMATPOT/SOILVWC/SOILVWCSAT/ROOTUPTAKE_SL`, `FATES_ROOTUPTAKE{0,10,50,100}_SZPF`, plus dynamics-stage `FATES_MORTALITY_HYDRO_CFLUX_PF`, `FATES_MORTALITY_HYDRAULIC_SZ[PF]`, `FATES_BTRAN_PF`, `FATES_MEANBTRAN24_PF`, `FATES_MEANLIQVOL/MEANSMP_DROUGHTPHEN_PF`. (`Update_history_hydraulics`, `FatesHistoryInterfaceMod.F90:6105-6485`.)

### 7.6 Restart variables (`main/FatesRestartInterfaceMod.F90:357-365, 1357-1419, 2828-2840, 3955-3968, 4170-4193`)

Registered only with hydro on: `fates_hydro_th_ag` (cohort vector, 2), `fates_hydro_th_troot`, `fates_hydro_th_aroot` (cohort vector, 40 slots), `fates_hydro_liqvol_shell` (site-in-cohort-space layout — requires `fates_maxElementsPerSite >= nshell*nlevsoi_hyd_max`, enforced `FatesInterfaceMod.F90:968-970` and restart-side `:1359-1369`), `fates_hydro_recruit_h2o`, `fates_hydro_dead_h2o`, `fates_hydro_growturn_err`, `fates_hydro_hydro_err`, `fates_errh2o`. On read, `UpdatePlantPsiFTCFromTheta` rebuilds ψ/FTC.

---

## 8. Parameters (JSON → Fortran)

`fates_params_default.json` (and the 14-PFT and noresm variants, which agree on every hydro value; `fates_hydro_solver` existed only in API ≤ 37.x and was moved to the HLM namelist in API 38, PR #1300).

**Scalars** (`main/EDParamsMod.F90`, read in `TransferParamsGeneric`): `fates_hydro_kmax_rsurf1=20.0` (kg H2O m-2 root m-2... actually kg water/m2 root area/MPa/s, into root), `fates_hydro_kmax_rsurf2=1.0e-4` (out of root), `fates_hydro_psi0=0.0` (MPa, saturation), `fates_hydro_psicap=-0.6` (MPa, capillary reserves exhausted), `fates_hydro_htftype_node=[1,1,1,1]` (1=TFS, 2=VG, 3=Campbell, 31=smooth1, 32=smooth2), `fates_hydr_organs=4` dimension, `fates_hydro_organ_name` (metadata, **unread by Fortran**).

**PFT-scalar** (`main/EDPftvarcon.F90`): `hydr_p_taper=0.333`, `hydr_rs2=1e-4` (m), `hydr_srl=25.0` (m/g), `hydr_rfrac_stem=0.625`, `hydr_avuln_gs=2.5`, `hydr_p50_gs=-1.5` (MPa), `hydr_k_lwp=0.0`, `mort_scalar_hydrfailure=0.1` (1/yr), `hf_flc_threshold=0.5`, `hf_sm_threshold` (non-hydro), `smpso/smpsc` (non-hydro btran), `seedling_psi_emerg=-15744.65`, `seedling_psi_crit=-251995.7` (mm H2O).

**PFT × organ (fates_hydr_organs, leaf/stem/troot/aroot):** `hydr_thetas_node=[0.65,0.65,0.65,0.75]`, `hydr_resid_node=[0.16,0.21,0.21,0.11]`, `hydr_epsil_node=[12,10,10,8]`, `hydr_pinot_node=[-1.466,-1.228,-1.228,-1.043]`, `hydr_pitlp_node=[-1.67,-1.4,-1.4,-1.2]`, `hydr_fcap_node=[0,0.08,0.08,0]`, `hydr_avuln_node=[2,2,2,2]`, `hydr_p50_node=[-2.25×4]`, `hydr_kmax_node=[-999,3.0,-999,-999]` (stem-only), `hydr_vg_alpha_node=[5e-4 (PFT 1-5) / 5e-3]`, `hydr_vg_m_node=0.5`, `hydr_vg_n_node=2.0`.

**Leaf/btran plumbing:** `fates_leaf_stomatal_btran_model=1` (btran_on_gs_gs0=1), `fates_leaf_agross_btran_model=1` (btran_on_ag_vcmax), `fates_leaf_stomatal_intercept`, `fates_leaf_stomatal_slope_{ballberry,medlyn}`, `fates_phen_leaf_habit` (3 = stress/hydro-deciduous), `fates_phen_{drought,moist}_threshold`.

---

## 9. Solvers (`hydraulics_bc`, `FatesPlantHydraulicsMod.F90:2337`)

- `use_ed_planthydraulics=1` → BC formulation. `dtime` is the fast time step.
- **1D Taylor (default, `hydr_solver_1DTaylor`):** `OrderLayersForSolve1D` (3142) orders soil layers by dryness; `ImTaylorSolve1D` (3267) integrates the plant water balance compartment-by-compartment (leaf → stem → troot → aroot layers) with an explicit Taylor expansion of K(ψ) (`GetImTaylorKAB` 4114, `GetKAndDKDPsi` 4208); tridiagonal back-substitution (`Hydraulics_Tridiagonal` 4775). Convergence tracked per cohort (`iterh1/iterh2/iterlayer`); residual to `co_hydr%errh2o` and site pools.
- **2D Picard (`hydr_solver_2DPicard`):** `PicardSolve2D` (5624) iterates the full soil+root+plant network matrix (`SetMaxCondConnections` builds the connection graph; Jacobian/residual workspace in `si_hydr`).
- **2D Newton (`hydr_solver_2DNewton`, deprecated):** `MatSolve2D` (4854) uses LAPACK `dgesv` on the `ajac` matrix.
- `supsub_flag` records the outermost node hitting super-/sub-saturation; supersaturation is handled by redistributing to shells (`FillDrainRhizShells`) and `qflx_ro_sisl` runoff; `purge_supersaturation` exists but is explicitly do-not-turn-on.
- Whole-column check: `UpdateH2OVeg` compares recomputed `h2oveg` against the previous value and `fates_endrun`s on drift > `error_thresh` (1e-5 mm) when `prev_site_h2o` is supplied (dynamics path, `icall=1`).

---

## 10. Interaction inventory (all hydro touch points, by directory)

**biogeophys:** `FatesPlantHydraulicsMod.F90` (kernel), `FatesHydroWTFMod.F90` (WTF library), `EDBtranMod.F90` (btran_ed + hydro diagnostic call), `FatesBstressMod.F90` (salinity btran multiplier; no FATES callers), `FatesPlantRespPhotosynthMod.F90` (btran_eff, leaf_psi, hydr_k_lwp, gs scaling, g_sb_laweight), `LeafBiophysicsMod.F90` (LeafHumidityStomaResis, LeafLayerBiophysicalRates btran scaling, Medlyn/Ball-Berry btran_on_gs_*), `FatesLeafBiophysParamsMod.F90` (btran model params), `LeafBiophysicsMod` consumers…

**biogeochem:** `EDCohortDynamicsMod.F90` (create_cohort init, fuse_cohorts, DamageRecovery), `EDPatchDynamicsMod.F90` (disturbance/fire/LC/logging mortality water accounting, patch fusion btran24, split copies), `EDPhysiologyMod.F90` (damage spawn init, phenology moisture memory smp/liqvol [independent], seedling moisture [independent], CWD fragmentation via btran_ft), `EDCanopyStructureMod.F90` (PromoteOrDemote init, end-of-dynamics UpdateH2OVeg + RecruitWaterStorage), `EDMortalityFunctionsMod.F90` (hmort from FLC; hydro-off btran proxy), `EDLoggingMortalityMod.F90` (mortality water), `FatesCohortMod.F90` (co_hydr store/Copy/FreeMemory/Dump), `FatesPatchMod.F90` (btran_ft, bstress_sal_ft, btran24_ft, sdlng_emerg_smp/mdd), `FatesAllometryMod.F90` (`set_root_fraction` — shared with non-hydro paths; hydro uses Zeng 2001 internally).

**main:** `FatesHydraulicsMemMod.F90` (state types), `FatesInterfaceTypesMod.F90` (flags + bc_in/bc_out hydro members), `FatesInterfaceMod.F90` (allocation of hydro BCs only when on; `InitHydroGlobals` call; export of `plant_stored_h2o_si`), `EDMainMod.F90` (size-dependent props/states after growth; mortality water; rhizosphere update after patch fusion), `EDInitMod.F90` (rhizosphere init in init_patches), `EDParamsMod.F90` (hydro scalar params), `EDPftvarcon.F90` (PFT hydro params), `FatesHistoryInterfaceMod.F90` (hydro history vars, `update_history_hydraulics`), `FatesRestartInterfaceMod.F90` (hydro restart vars), `FatesIOVariableKindMod.F90` (groups 5/6), `FatesConstantsMod.F90` (conversions: `mpa_per_mm_suction`, `pa_per_mpa`, `ha_per_m2`, …), `EDTypesMod.F90` (`si_hydr` pointer, `numlevsoil_max`).

**parameter_files:** hydro parameter set (§8) + archive CDLs (history of `fates_hydro_solver`).

---

## 11. Initialization / restart flow (order matters)

1. Host allocates FATES, reads params (`set_fates_ctrlparms`); hydro flags must be set or `endrun`.
2. Host calls `InitHydrSites(sites, bc_in)` — allocates `si_hydr`, builds rhizosphere map (`rhizlayer_aggmeth_combine12`), soil arrays, solver workspace; (re)called as soils are known.
3. `call InitHydroGlobals()` (from `FatesInterfaceMod:1096`) — builds plant WTFs/WKFs + stomatal WKF.
4. `init_patches` → `init_cohorts` → `create_cohort` → `InitHydrCohort` + node/lenvol/Kmax init + `InitPlantHydStates`; then per site `updateSizeDepRhizHydProps` (`EDInitMod:1141-1149`).
5. Cold start: `HydrSiteColdStart` (soil shells from `bc_in%h2o_liqvol_sl`, Campbell WTFs). Restart: read `th_*`, `liqvol_shell`, site h2oveg pools; `UpdatePlantPsiFTCFromTheta` rebuilds ψ/FTC (`FatesRestartInterfaceMod:3955-3968, 4170-4193`); needs `InitHydrSites` to have run before restart read.
6. Steady state: host calls `hydraulics_drive` every fast time step; dynamics cycle does size-dependent updates + conservation check at each dynamics step.

---

## 12. Known inconsistencies / gotchas (for developers)

1. `FatesPlantRespPhotosynthMod.F90:811` passes `bc_in(s)%cair_pa(ifp)` (canopy CO2) as the `can_vpress` (vapor pressure) argument of `LeafHumidityStomaResis` — likely a bug or misnamed variable.
2. Leafless-deciduous protection against hydraulic-failure mortality exists only in the hydro-off branch (`EDMortalityFunctionsMod.F90:118-120,192`); hydro-on branch applies `hmort` regardless of leaf status.
3. `btran_ft` is computed even with hydro on; maintenance-respiration drought reduction reads it unconditionally.
4. Dead imports: `EDPhysiologyMod.F90:104` (`AccumulateMortalityWaterStorage`), `EDPatchDynamicsMod.F90:66` (`DeallocateHydrCohort`), duplicate `hlm_use_planthydro` at `EDCohortDynamicsMod.F90:11,47`.
5. `FatesInterfaceTypesMod.F90:146-150` says hydro is "CURRENTLY NOT SUPPORTED"; history/restart machinery exists and is fully registered — comment is stale.
6. `th_*` documented as kg H2O/indiv but reported as m3 m-3 in history (`FatesHistoryInterfaceMod.F90:6409+`).
7. `fates_hydro_organ_name` unread by Fortran; `fates_hydro_solver` moved to HLM namelist in API 38 (PR #1300).
8. `nlevsoi_hyd_max=40` ≠ `numlevsoil_max=30`; `ipiv` unused; `kmax_up/kmax_dn` deliberately not flushed in `FlushSiteScratch`.
9. `FATES_ABSROOT/TRANSROOT/STEM/LEAF_CONDFRAC_SZPF` default active unlike the other SZPF hydro vars; `FATES_MORTALITY_HYDRO_CFLUX_PF` units "kg m-2 s-1".
10. Two root profiles coexist by design: hydro uses Zeng-2001 exponential-2 (`zeng2001_crootfr` + dbh-scaled `MaximumRootingDepth`); BGC/litter/memory uses `set_root_fraction` (Jackson-beta / 1p/2p exponential, `fnrt_prof_mode`).
11. `ed_site_hydr_type` arrays are allocated per `InitHydrSites`/restart call; `si_hydr` is never deallocated; cohort `co_hydr` is freed in `FatesCohortMod::FreeMemory`.
12. `InitHydrSites` has **no caller inside FATES** — the HLM owns it; the restart path depends on that ordering (`FatesRestartInterfaceMod.F90:4170-4173`).
13. Salinity stress (`FatesBstressMod`) has no callers in FATES; it multiplies `btran_eff` in photosynthesis once the host provides `bstress_sal_ft`.
14. `h2oveg_dead` never returns to soil within FATES — passed to the host via `plant_stored_h2o_si`.

---

## 13. Testing and benchmarking

`functional_unit_testing/hydro/` contains:

- `HydroUTestDriver.py` — original interactive plotting driver (pre-existing; requires the bash `build_hydro_f90_objects.sh` + Linux-style ctypes loading; **not** registered in CTest/CI).
- `build_hydro_f90_objects.py` — new, cross-platform build (Windows/Linux/macOS) producing `bench_bld/fates_hydro_bench.*` from the unmodified production `FatesHydroWTFMod.F90` plus the existing `f90_src` stubs.
- `hydro_bench_common.py` — shared loader, canonical 6-media set (Campbell soil, TFS leaf/stem/aroot, stomatal TFS, Van Genuchten soil), evaluation grids.
- `generate_hydro_reference.py` → `reference/hydro_reference.json` — golden outputs (regenerate only for intentional re-baselining; commit the diff).
- `check_hydro_reference.py` — CI-style comparison, exits non-zero on drift.
- `test_hydro_crucial_outputs.py` — unittest suite: golden-reference comparison **plus** physical invariants (FTC bounds/monotonicity, ψ↔θ round-trip, derivative consistency with finite differences, min-FTC-weight limits).
- `benchmark_speed.py` + `f90_src/HydroBenchSpeedMod.F90` — kernel timing suite measured inside Fortran (no ctypes overhead); `--csv` for baselines. `speed_baseline.csv` captured on the dev machine (absolute numbers are machine-specific; use ratios when comparing).
- `BENCHMARKS.md` — how to run all of the above.

Typical use:

```
python build_hydro_f90_objects.py     # once, after any hydro source edit
python -m unittest test_hydro_crucial_outputs -v
python check_hydro_reference.py --verbose
python benchmark_speed.py --csv my_run.csv
```

Re-baselining procedure: edit code → rebuild → run `check_hydro_reference.py` (expect FAIL, inspect diff in `--verbose` max_abs/rel_err table) → if the change is intentional, `python generate_hydro_reference.py`, eyeball the JSON diff, commit both code and reference together.

---

## 14. Suggested reading order for new developers

1. This document, §2–§4.
2. `biogeophys/FatesHydroWTFMod.F90` in full (small, self-contained).
3. `main/FatesHydraulicsMemMod.F90` (state layout).
4. `biogeophys/FatesPlantHydraulicsMod.F90` — `hydraulics_drive` → `hydraulics_bc` → the solver you care about (`ImTaylorSolve1D` for the default).
5. `biogeophys/FatesPlantRespPhotosynthMod.F90` around lines 500-560 and 1245-1370 (the btran/FTC two-way coupling).
6. The benchmark suite output — it shows exactly which curves the solvers consume.
