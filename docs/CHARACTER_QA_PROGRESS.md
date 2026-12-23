# Character QA — progress checklist

Working branch: `ai3d-character-qa`, based on `character-creator` @ `e64c0e4`.

A box is ticked only when the code exists **and** was executed successfully.
Anything not ticked is not written yet. Resume at the first unticked box.

## Evidence reproduced from the handoff bundle
- [x] `sha256sum -c SHA256SUMS` — 17/17 OK
- [x] `measure_attendant_uv.py` — 8,869 → 0 shared texels, 134 UVs moved, 0 flips
- [x] `reproduce_attendant_rig.py` — all 445 accessors bit-identical to the
      bundled V3; the GLB JSON differs only in last-ULP arm quaternions
      (~1e-16), which is the cross-machine variance the handoff anticipated
- [x] `check_studio.mjs` — all 12 lines of `expected_studio.txt` reproduced

## Phase 1 — shared diagnostics
- [x] `glb.py` — bounds-checked GLB reader/writer (sparse accessors, byte
      strides, normalized integers, every offset validated against the BIN chunk)
- [x] `report.py` — versioned machine-readable report, stable check IDs,
      5-state status vocabulary; `unavailable` never counts as a pass
- [x] `subject.py` — asset classification: supported / mesh_only / unsupported
- [x] `pose.py` — CPU linear-blend skinning. **Validated: reproduces the
      three.js + GLTFLoader + AnimationMixer harness numbers exactly**
- [ ] `checks.py` — assemble the checks into a report
- [ ] Human-readable gallery

## Phase 2 — anatomical region detection
- [x] `anatomy.py`
- [x] Frame derived from the mesh (up axis, PCA shoulder line, facing sign).
      Verified invariant under scale ×3, translation, X-mirroring, 37° yaw,
      180° yaw and Blender Z-up: identical landmarks in all six cases
- [x] Armpit located by sweeping connectivity cuts — derives 0.643 × stature
      (y 1.278) where the reference hard-codes `cut(1.28)`
- [x] Medial-axis joint estimation — wrist within 4 mm, elbow 1.5 cm and
      shoulder 2.4 cm of the hand-placed V3 joints, with no fixture constants
- [x] Welded analysis mesh mapping seam duplicates back to render vertices
- [x] Limb-length and joint-order plausibility measures
- [ ] Accessory / belt / pouch discrimination
- [ ] Explicit ambiguity reporting wired into the report

## Phase 3 — UV and texture projection
- [x] Full-atlas overlap detection: bounded raster pass confirmed by exact
      triangle clipping. Cross-checked against an independent Monte-Carlo
      estimate (117.67 vs 117.14 texels² on the largest conflict)
- [x] Conflict classification — mirrored / folded / incompatible, plus a
      cross-anatomical-region flag
- [x] Degenerate, flipped, out-of-bounds, gutter and mip-bleed measures
- [x] **Finding: V2 removed exactly 8,869 shared texels (20,702 → 11,833),
      matching the reference's regional figure — but 443 incompatible overlaps
      and 11,833 shared texels remain atlas-wide. V2 was never full-atlas clean.**
- [ ] CPU UV conflict repair
- [ ] Texture rebake after UV changes — needs Blender
- [ ] Projection gating by anatomical region / visibility / depth

## Phase 4 — joints, weights, animation
- [ ] Joint rebuild from the anatomical medial axis
- [ ] Anatomically constrained weights and leakage tests
- [ ] Inverse bind, rest transform and animation channel update
- [ ] Procedural idle fallback

## Phase 5 — quality gates and bounded recovery
- [ ] Pose sampling and torso-relative metrics wired into gates
- [ ] Bounded retry, best-revision retention
- [ ] Comparison renders

## Phase 6 — CLI and Studio
- [ ] Inspection-only CLI
- [ ] Full repair CLI
- [ ] Tauri commands
- [ ] Inspect / Repair actions in the character editor and GLB viewer

## Environment limitation affecting verification
Blender is **not installed** in the environment this work was done in, and
there is no GPU and no display. Everything above that is ticked was executed
on the CPU against the bundled fixtures. Blender-side integration, Tauri
`dev`/`build` and on-screen Studio behaviour cannot be executed here and must
be verified on the Pop!_OS machine; they are reported as unverified rather
than as passing.
