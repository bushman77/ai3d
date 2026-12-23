# Character inspection and repair

AI3D characters are inspected and repaired by `ai3d/character_qa`, a CPU-only
package whose only third-party dependency is **numpy**. It does not import
`bpy`, torch or any GPU runtime, so inspection and rig repair work on a laptop
with Blender closed and the GPU idle.

Studio and the terminal call the same code, through
`ai3d.character_qa.api`, so they cannot drift apart.

## From the terminal

Inspection never writes to the asset:

```bash
python3 -m ai3d.character_qa.cli inspect outputs/<name>/07_rigged.glb
python3 -m ai3d.character_qa.cli inspect outputs/<name>/07_rigged.glb --verbose
python3 -m ai3d.character_qa.cli inspect outputs/<name>/07_rigged.glb \
  --json --report outputs/<name>/character-qa-report.json
```

Exit codes: `0` nothing wrong, `1` something blocks release, `2` a human has
to look, `3` the file could not be read at all.

Repair never writes over the asset either. It publishes a **new numbered
sibling revision** and leaves the original run, its images and any earlier
repair exactly as they were:

```bash
python3 -m ai3d.character_qa.cli repair outputs/<name>/07_rigged.glb
python3 -m ai3d.character_qa.cli repair outputs/<name>/07_rigged.glb --dry-run
python3 -m ai3d.character_qa.cli revisions outputs/<name>
```

`repair` exits `0` when the published revision is clean, `1` when it is an
improvement that still fails a gate, and `2` when nothing was published.
Either way the source file's bytes are unchanged.

Thresholds can be overridden one at a time, which is useful when deciding
where to set a gate:

```bash
python3 -m ai3d.character_qa.cli inspect outputs/<name>/07_rigged.glb \
  --set max_torso_flare_ratio=1.4 --set max_shared_texels=500
```

The existing face repair CLI is unchanged and still available:

```bash
python3 -m ai3d.repair_character <name> [--source hd|original|paint] [--profile cutout.png]
```

## From Studio

Open **Characters → the character → Character inspection**.

1. **Inspect character** reads the exported rig and reports what is wrong with
   its structure, UVs, skeleton, weights and animation. It changes nothing.
   Each finding can be expanded to show the measured values, the threshold it
   was judged against and the body regions affected.
2. **Repair character** is enabled once an inspection has found something
   blocking. It asks for confirmation, then publishes a new revision. If the
   revision still fails a gate, the panel says so plainly rather than
   presenting it as finished.
3. **Repaired revisions** lists what has been published and what each one
   still fails. Any revision can be inspected in place.

In the character creator's viewer, the old **Idle** checkbox is now a **Pose**
selector listing an explicit *Rest pose (bind pose)* entry plus every clip the
file actually carries. A status line under the preview always names the file on
screen and what is playing. Unchecking the old checkbox only stopped advancing
the animation, which froze the character mid-clip; the rest entry puts every
node back to its bind transform and then re-applies the body sliders.

## Automatic protection for new characters

`config/default.json` gained a `quality` section. The gate runs after the
**game** and **rig** stages, on that stage's own output, before anything
downstream consumes it, and writes `character-qa-report.json` beside the
assets. A missing or unreadable asset counts as a failure, never as a pass.

- `block_on` lists the check ids that stop the run. Anything else is recorded
  in the report and logged, but does not block.
- `auto_repair` lets **automatic** mode attempt a bounded repair. The attempt
  is published as its own revision first; only if the repaired asset passes
  the gate on re-inspection is it moved into place, and the original is kept as
  `07_rigged.pre-repair.glb`. Guided and manual modes never repair without
  being asked.
- When the gate blocks, the failing stage is deliberately left **incomplete**,
  so a resume rebuilds it instead of carrying a known-bad asset forward, and
  the run can never reach `report` and be reported as game-ready.

`uv.overlap` is deliberately **not** in `block_on`. See the limitation below.

The unwrap in `ai3d/blender/retopo_bake.py` now validates the atlas after
unwrapping and **before anything bakes**, retrying `smart_project` with
progressively tighter angle limits (66°, 52°, 40°, 30°) and keeping the first
atlas with no self-overlap. The chosen strategy and every attempt are recorded
in the stage's stats under `uv_validation`. A folded chart is nearly free to
fix at that point and impossible to fix afterwards: once a bake has happened,
the colour in the folded area is already a blend of two surfaces.

## What the checks mean

Every check has a stable id so reports can be compared across revisions, and
one of five states. `unavailable` never counts as a pass: a required check
that could not run blocks release just as a failure does.

| id | what it means |
| --- | --- |
| `glb.structure.*` | container, accessor ranges, finite data, texture sizes |
| `subject.classification` | whether this is a rigged AI3D character, an unrigged mesh or something else |
| `anatomy.arm_separation` | whether the arms could be told apart from the torso, and how |
| `anatomy.landmarks` | limb lengths and joint order against the subject's own stature |
| `mesh.integrity.*` | collapsed triangles, disconnected shells |
| `uv.overlap` | charts sharing texels with an unrelated surface |
| `uv.flipped` / `uv.degenerate` | inverted or zero-area UV triangles |
| `uv.gutter` | gap between charts at the real texture size, and the mip level it survives |
| `skin.weights.*` | normalisation, influence count, unweighted vertices, joint range |
| `skin.leak.hand_lower_body` | hands driven by the legs |
| `skin.leak.arm_torso` | belt, trousers and central chest driven by the arms |
| `rig.joints.naming` | the Mixamo names Studio's station controls need |
| `rig.joints.placement` | joints against the measured anatomy |
| `rig.bind.matrices` | inverse bind matrices finite and invertible |
| `anim.pose.*` | finite posed geometry, torso flare, hand leak, edge stretch |
| `anim.loop.continuity` | whether a looping clip returns to its first frame |

Thresholds are fractions of the subject's own stature or ratios against its
own rest measurements, never world-space sizes, so they carry to a character
of any scale.

## Known limitations

**A folded UV chart cannot be fully repaired from an exported GLB.** The
inspector locates it exactly, but resolving it means splitting the chart,
re-unwrapping and then rebaking every dependent map from the source views.
Moving UVs without rebaking would leave the old maps attached and make the
character worse. For an existing run the honest outcome is therefore a
precise report plus the statement that a rebake is required; for new runs the
unwrap gate above prevents the fold in the first place. This is why
`uv.overlap` is a recorded warning rather than a blocking gate by default: add
it to `block_on` once your own runs come out clean.

**The elbow is a proportional estimate.** The wrist has a measurable waist
where the hand swells past it, and the shoulder is a volume the joint must sit
inside, but a limb that hangs straight has no geometric feature that says
"elbow". The placement check holds the wrist tight and the elbow loose for
that reason.

**Orientation is derived, not assumed.** The up axis comes from the mesh's
extents with a tie broken toward Y, the shoulder line from a PCA of the upper
body, and the facing from the head-to-chest depth skew. Verified invariant
under scale, translation, mirroring, arbitrary yaw and a Blender Z-up export.
A character lying down or in a strongly non-standing pose is reported as
ambiguous rather than guessed at.

## Tests

```bash
python3 -m unittest tests.test_character_qa          # synthetic only, no assets needed
python3 -m unittest tests.test_studio_character_job  # includes the pipeline gate
python3 -m unittest discover -s tests
```

`tests/character_qa_fixtures.py` builds parametric humanoids with real UV seam
duplicates and per-part charts, so the suite needs no private models. To also
run the regression comparisons against the handoff bundle:

```bash
AI3D_QA_FIXTURES=~/Downloads/ai3d-claude python3 -m unittest tests.test_character_qa
```
