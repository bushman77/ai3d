# Character QA — progress and state

Branch: `ai3d-character-qa`, based on `character-creator` @ `e64c0e4`.
User guide: [CHARACTER_QA.md](CHARACTER_QA.md).

A box is ticked only when the code exists **and** was executed successfully in
the environment this work was done in. Anything unticked is either not written
or could not be run here; the environment section at the bottom says which.

## Evidence reproduced from the handoff bundle
- [x] `sha256sum -c SHA256SUMS` — 17/17 OK, unchanged afterwards
- [x] `measure_attendant_uv.py` — 8,869 → 0 shared texels, 134 UVs moved, 0 flips
- [x] `reproduce_attendant_rig.py` — all 445 accessors bit-identical to the
      bundled V3; the GLB JSON differs only in last-ULP arm quaternions
      (~1e-16), the cross-machine variance the handoff anticipated
- [x] `check_studio.mjs` — all 12 lines of `expected_studio.txt` reproduced

## Phase 1 — shared diagnostics
- [x] `glb.py` bounds-checked reader/writer (sparse accessors, byte strides,
      normalized integers; every offset validated against the BIN chunk)
- [x] `report.py` versioned machine-readable report, stable ids, five-state
      vocabulary; `unavailable` never counts as a pass
- [x] `subject.py` classification: supported / mesh_only / unsupported
- [x] `pose.py` CPU skinning — **reproduces the three.js harness exactly**
- [x] `checks.py` the check suite
- [x] Inspection CLI, machine-readable and human-readable output
- [ ] Rendered HTML gallery (the CLI emits JSON and text; comparison renders
      are produced by a script, not by the package)

## Phase 2 — anatomical region detection
- [x] Frame derived from the mesh: up axis by extent with a Y tiebreak,
      shoulder line by PCA, facing from head-to-chest depth skew
- [x] Verified invariant under scale 0.6/1.8/3.4, translation, X-mirroring,
      37° and 180° yaw, and Blender Z-up — identical landmark fractions
- [x] Armpit found by sweeping connectivity cuts; derives 0.643 × stature on
      the attendant, where the reference hard-codes `cut(1.28)`
- [x] Medial-axis joints — wrist 3 cm, elbow 2.9 cm, shoulder 3.4 cm from the
      hand-placed V3 joints, with no fixture constants
- [x] T-pose and hands-against-thighs handled; ambiguity reported, not guessed
- [x] Welded analysis mesh mapping seam duplicates back to render vertices
- [x] Limb-length and joint-order plausibility
- [ ] Accessories, belts and pouches told apart from limbs as a named region
      (they currently fall into the torso/arm regions by position)

## Phase 3 — UV and texture projection
- [x] Full-atlas overlap: bounded raster confirmed by exact triangle clipping;
      cross-checked against Monte-Carlo (117.67 vs 117.14 texels²)
- [x] Conflicts classified mirrored / folded / incompatible, with a
      cross-anatomical-region flag
- [x] Degenerate, flipped, out-of-bounds, gutter and mip-bleed measures
- [x] **Finding: V2 removed exactly 8,869 shared texels (20,702 → 11,833),
      matching the reference's regional figure — but 443 incompatible overlaps
      remain atlas-wide, all of them charts folded onto themselves. V2 was
      never full-atlas clean, and neither is V3.**
- [x] Unwrap gate in `retopo_bake.py`: validates the atlas before baking and
      retries with tighter angle limits (written; see environment note)
- [ ] Repairing a folded chart in an already-baked GLB. Deliberately not
      done — it needs a rebake from the source views; see CHARACTER_QA.md
- [ ] Projection gating by view/visibility/depth inside the paint stage

## Phase 4 — joints, weights, animation
- [x] Joint rebuild from the measured medial axis, keeping each bone's axes
- [x] Inverse binds recomputed for every joint whose world transform changed
- [x] Anatomically constrained weights, enforced after smoothing as well as
      before; smoothing over welded connectivity only
- [x] Leakage tested independently of the assignment heuristic
- [x] Parent-first retarget with quaternion continuity; clip names and
      durations preserved; constant translation keys handled
- [ ] Procedural idle fallback that *synthesises* a clip. `ensure_idle`
      currently keeps an existing idle and reports honestly when there is
      none; it does not invent one

## Phase 5 — quality gates and bounded recovery
- [x] Pose sampling, torso-relative flare, hand-leak and stretch metrics
- [x] Bounded retry, stop on no improvement, best candidate retained
- [x] Written file re-inspected rather than the in-memory buffer trusted
- [x] Pipeline gate after the game and rig stages; a blocked stage is left
      incomplete so a resume rebuilds it and `report` is never reached
- [x] Before/after comparison renders (geometry only, via the CPU skinning)
- [ ] Textured preview renders from six angles with close-ups — needs a
      renderer; only geometry renders were possible here

## Phase 6 — CLI and Studio
- [x] `inspect`, `repair`, `revisions` CLIs backed by the same implementation
- [x] Tauri commands with validated paths, symlink refusal, real cancellation
- [x] Inspection panel with plain-language findings, evidence and revisions
- [x] Rest-pose control distinct from pausing, plus a clip selector and a line
      naming the file on screen
- [ ] Inspect/Repair for an arbitrary GLB opened through the viewer's file
      picker. The commands address a workspace character by directory and
      file; a browser `File` has no path, so this needs a native-dialog
      command that was not added

## Verified in this environment
```
python3 -m unittest discover -s tests                      413 pass, 31 skipped
python3 -m unittest tests.test_character_qa                 59 pass, 4 skipped
AI3D_QA_FIXTURES=... python3 -m unittest tests.test_character_qa   59 pass
npm --prefix apps/studio run typecheck                     clean
npm --prefix apps/studio run build                         ok
cd apps/studio && node --test tests/*.test.mjs             130 pass
rustfmt --check apps/studio/src-tauri/src/character_qa.rs  parses clean
```

## Could NOT be verified here, and why
The work was done in a Linux container with **no Blender, no GPU, no display
and no GTK3 development headers** (and none installable).

- `cargo test` / `cargo check` — the Tauri crate needs `gdk-3.0`. The new Rust
  is unverified beyond parsing and formatting. **Build it first on Pop!_OS.**
- `npm run tauri -- dev` — needs the same libraries and a display.
- Every Blender-side change (`retopo_bake.py` unwrap gate) is written but
  **never executed**. The detector it calls is tested directly on synthetic
  folded atlases, but the bpy glue around it is not.
- No real generation run: the pipeline gate is exercised against synthetic
  character GLBs through the job's stubbed generator, not against Hunyuan or
  Qwen output.
- No on-screen check of the Studio panel or the pose selector.
