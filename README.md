# AI3D

Local, one-command pipeline: **one front image of a character in → one
rigged, textured, game-ready GLB out**, on a 6 GB GPU.

```text
reference → views → cutout → shape → paint-mesh → paint → texture-views → game → rig → report
```

| Stage | Tool | Output |
|---|---|---|
| reference | copy your image (or Qwen text-to-image from `--prompt-file`) | `01_reference.png` |
| views | **Qwen-Image-Edit** draws the same character from left / back / right | `01_view_*.png` |
| cutout | background removal (Hunyuan's rembg) for every view | `02_cutout*.png` |
| shape | **Hunyuan3D-2mv** builds the mesh from all views (2mini if front only) | `03_shape.glb` |
| paint-mesh | Blender clean-up + reduction | `04_paint_mesh.glb` |
| paint | Paint3D texturing | `05_painted.glb` |
| texture-views | Qwen-Image-Edit redraws each view at 1024 px (same content, sharper) | `01_hd_*.png`, `02_hd_cutout_*.png` |
| game | Blender: watertight **quad** mesh, baked colour / normal / roughness, colour **painted straight from the sharp views** | `06_game.glb` |
| rig | Blender: **Mixamo-named skeleton**, automatic weights, test animation, any Mixamo clips in `gestures/` | `07_rigged.glb`, `07_rigged.blend` |
| report | measurements, silhouette match, preview renders | `report.json`, `index.html`, `previews/` |

Everything for a run lands in `outputs/<name>/`. Inputs are never modified.

## One command: `make_character.sh`

Runs the whole procedure and asks you at the two points that need eyes:

```bash
cd ~/ai3d
bash make_character.sh --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --install-as mara_venn
```

1. **Views:** makes left / back / right views and opens them. Press Enter if
   they're right, type the ones to redo (`back`, `left right`, ...; each
   redo is a new seed), `none` to build from the front only, or `q` to stop.
2. **Build:** shape → paint → sharp 1024 px copies of the views → game mesh
   painted from those views (2048 px JPEG, extra texture for the face) → rig with
   `idle` → report. Out of GPU memory in shape? It retries with two views,
   then mv-turbo (if downloaded), then front-only. In Paint3D? It retries
   with the light 6 GB settings. If sharpening the views does, it projects
   the 512 px views as they are.
3. **Review:** prints the numbers and warnings, opens the gallery, asks if
   the poses look right.
4. **Install:** copies the GLB to
   `~/SunRacer/apps/sunracer_web/priv/static/images/game/station/mara_venn.glb`
   and checks the 5 MB target.

It always resumes, so after `q` (or a crash) run the same command again.
`--yes` answers everything for you, `--fresh` starts over,
`--texture-size 1024` for smaller files, `--sunracer PATH` if SunRacer lives
elsewhere. Same as `python3 -m ai3d make ...`.

## Step by step (Mara)

```bash
cd ~/ai3d
git pull

# See the plan and check that every tool/model is found. Nothing runs.
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --dry-run

# Run everything.
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png

firefox outputs/mara_v1/index.html
blender outputs/mara_v1/07_rigged.blend
```

The run checks every tool and model **before** using the GPU and lists
anything missing, so it can't fail halfway through for a missing file.

### Recommended: check the views before the 3D stages

The side/back views are the step most worth a look. Stop after them,
inspect, then continue:

```bash
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --stop-after views
xdg-open outputs/mara_v1/01_view_back.png

# Happy? Continue; finished stages are skipped.
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --resume
```

Bad view? Regenerate just that one with a new random seed (the others are kept):

```bash
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png \
  --stop-after views --resume --redo-view back
```

Or edit/redraw it yourself and pass it in; your own views always win over
generated ones:

```bash
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png \
  --view-back my_fixed_back.png --resume
```

## Gestures

The generated idle only breathes and looks around. For real movement, drop
Mixamo `.fbx` clips into `gestures/` and the rig stage merges each one as an
extra clip named after the file, retargeted by bone name onto the rig this
pipeline builds. SunRacer plays them over the idle at random intervals.

```bash
# Download > FBX Binary, Without Skin, 30 fps, In Place
cp ~/Downloads/Brushing\ Shoulder.fbx gestures/brush_shoulder.fbx
bash make_character.sh --name juno_v1 --prompt-file examples/juno/prompt.txt
```

Every run resumes, so this re-runs only the rig stage and reuses the cached
shape and texture work. The clips are stage inputs, so adding, replacing or
removing one re-runs the rig on its own; no flag is needed.

Name one of them `idle.fbx` and it replaces the generated idle, whose arms
never move. Rotation is taken and translation is not, so a clip can never walk
a station attendant off its spot. Bones the rig does not have are dropped, which means
Mixamo's finger curves are skipped: this skeleton ends at the hand. With no
clips the stage says so and carries on. See `gestures/README.md`.

## Settings

All settings live in **`config/default.json`** (paths, steps, Paint3D
quality, poly budget, texture size...). Two ways to change them:

```bash
# one-off
python3 -m ai3d generate ... --set shape.steps=50 --set retopo.target_faces=12000

# your own profile, merged over the defaults
cp config/default.json config/mine.json
vim config/mine.json
python3 -m ai3d generate ... --config config/mine.json
```

`config/fast_6gb.json` is the old, quickest Paint3D profile. Every run saves
the exact settings it used in `outputs/<name>/settings.json`. Changing a
setting and using `--resume` reruns only the stages it affects.

Useful switches: `--no-views` (front only), `--no-retopo` (old decimate
behaviour), `--no-rig`, `--seed N`, `--stop-after STAGE`, `--force`,
`--paint-debug`, `--shape-mesh` / `--painted-mesh` to reuse earlier meshes.

## Reading the report

`outputs/<name>/index.html` shows the reference, the views, front / side /
back renders, and the rig in four test poses. `report.json` has the numbers
and a **warnings** list, e.g.:

- **silhouette match** below 0.80: the 3D shape doesn't follow the
  reference outline. Look at the views/cutouts and `03_shape.glb`.
- **pieces > 1 / holes**: the game mesh isn't one closed surface.
- **QuadriFlow failed**: the game mesh fell back to triangles.
- **surface error high**: the low-poly mesh lost detail; raise
  `retopo.target_faces`.
- **automatic weights missed vertices**: check the pose renders.

## The rig

Bones use Mixamo names with the `mixamorig:` prefix (Hips, Spine, Spine1,
Spine2, Neck, Head, Left/Right Shoulder, Arm, ForeArm, Hand, UpLeg, Leg,
Foot, ToeBase). Three.js strips the colon, so tracks named
`mixamorigHips.quaternion` from Mixamo FBX animations line up by name; use
`SkeletonUtils.retargetClip` because the rest pose (A-pose) differs from
Mixamo's T-pose. The character is turned to face −Y (glTF forward) if the
toes point the other way. `07_rigged.blend` is there for hand fixes.

The GLB carries two animations: **`idle`** (8 s seamless loop: arms relaxed
at the sides, angled to clear the hips; breathing; a slow look around) for
use in game, and `ai3d_pose_test` for the report's deformation check. For a
game build with smaller textures: `--set retopo.texture_size=1024`.

Texture quality in the game mesh: the colour comes straight from the sharp
1024 px views. Each surface takes the view that faces it most directly and
can see it (an arm in front doesn't paint the body); Paint3D's colour only
fills what no view sees (top of the head, under the arms). Each view's
outline is fitted to the mesh and side views flip to whichever side
matches; a view that doesn't line up (match < 0.7) is skipped and
reported. Turn off with `texture_views.enabled=false`; use the 512 px views
without redrawing with `texture_views.upscale=false`.

Also: Paint3D's black gaps between
UV pieces are filled before baking (no dark "stitch" seams), the head gets
2.5x the texture density of the body (`retopo.head_boost`), and textures are
stored as JPEG so 2048 px stays near 5 MB (`retopo.image_format`).

## Models you need

Already used before: Qwen-Image-2512 GGUF + Qwen2.5-VL + VAE,
Hunyuan3D-2 checkout and venv, Hunyuan3D-2mini, AiGameKit Paint3D, Blender.
New for multi-view:

```bash
# Qwen-Image-Edit-2509 (side/back views)
hf download QuantStack/Qwen-Image-Edit-2509-GGUF Qwen-Image-Edit-2509-Q3_K_M.gguf \
  --local-dir ~/models/Qwen-Image-Edit-2509
# its vision projector (1.35 GB) lives in QuantStack's older Qwen-Image-Edit repo
hf download QuantStack/Qwen-Image-Edit-GGUF mmproj/Qwen2.5-VL-7B-Instruct-mmproj-BF16.gguf \
  --local-dir ~/models/Qwen-Image-Edit-2509

# Hunyuan3D-2mv (multi-view shape). Without this folder it downloads itself.
hf download tencent/Hunyuan3D-2mv --include "hunyuan3d-dit-v2-mv/*" \
  --local-dir ~/ai3d/models/Hunyuan3D-2mv
```

Older `huggingface_hub` installs call the command `huggingface-cli` instead
of `hf`. If your file names differ, set them in your config
(`views.diffusion_model`, `views.llm_vision`). Your `stable-diffusion.cpp`
build must support Qwen-Image-Edit: `sd-cli --help` should list `-r` and
`--llm_vision`. If not, `git pull` and rebuild it.

**6 GB notes.** Hunyuan3D-2mv is 1.1B parameters, the same size as
standard Hunyuan3D-2, which Tencent rates at 6 GB for shape. That's tight
on a 6 GB card, so `shape.low_vram` (on by default) keeps only the diffusion
model on the GPU while it samples. If shape still runs out of memory, try in
this order:

1. Fewer views: `--set 'views.angles=["left","back"]'`
2. The guidance-distilled turbo model, which runs one pass per step instead
   of two (another download):
   `hf download tencent/Hunyuan3D-2mv --include "hunyuan3d-dit-v2-mv-turbo/*" --local-dir ~/ai3d/models/Hunyuan3D-2mv`
   then `--set shape.model=mv-turbo --set shape.steps=10`
3. Front view only: `--set shape.model=mini`

`shape.num_chunks` only matters after sampling, when the mesh is extracted.

Paint3D defaults are higher than before (4 views at 384 px, 2K texture). If
Paint3D runs out of memory, use `--config config/fast_6gb.json`.

## Other commands

```bash
python3 -m ai3d inspect outputs/mara_v1/07_rigged.glb --require-texture
python3 -m ai3d validate-blender some_painted.glb --name check1 --dry-run
```

## Layout

- `pipelines/image_to_3d.py`: the pipeline (standard-library Python)
- `config/`: settings profiles
- `backends/`: scripts run inside the Hunyuan venv (shape, cutout); now tracked here
  instead of living untracked inside the Hunyuan checkout
- `ai3d/blender/`: Blender scripts (prepaint, retopo_bake, rig, quality)
- `ai3d/`: small helpers (config, GLB validation, stage runner, command builders)
- `tests/`: `python3 -m unittest discover -s tests -v`; Blender stage tests run
  when `blender` is on PATH or `AI3D_BLENDER` is set
- `legacy/`: the old parts-based Mara workflow (separate body / head / outfit
  meshes, assembly, cut planes, custom 51-bone rig). Still works; see
  `legacy/README.md`.
- `doctor.sh`, `install.sh`: dependency audit and cautious installer

See `DEPENDENCIES.md` for the full dependency inventory.


## Static architecture kits (no AI inference)

The architecture importer accepts existing .gltf or .glb files and preserves
their static mesh geometry, UVs and glTF-compatible materials. It does not
run character generation, remeshing, rigging or repainting.

For the Fab converted outpost, group direct mesh siblings by parent and
select architectural nodes (exclude spacecraft and miscellaneous objects):

    python3 -m ai3d architecture import \
      ~/Downloads/scifi_outpost_gltf/scene.gltf \
      --name industrial_outpost --group-parent --include 'SM_*'

Outputs are local, under outputs/architecture/industrial_outpost/:

- modules/: individual self-contained GLB modules, structurally validated.
- manifest.json: source group, dimensions, bounds, triangle counts and GLB stats.
- catalogue.blend: packed visual inspection scene with modules in named collections.

Open catalogue.blend, press Home to frame all modules and Z then M for
Material Preview. Each module is centered horizontally and grounded at Z=0
in Blender space before GLB export (glTF is Y-up). World orientation is
preserved, not guessed. Use --include multiple times to select other groups;
omit it to include all meshes. Without --group-parent each mesh is separate.
The command refuses to replace an existing output; choose a new name for
another run. The original files are never modified.

This is a first milestone: no automatic connectors, building assembly,
collision generation, LOD generation or SunRacer installation yet. It cannot
restore missing source PBR maps. Bounds are based on imported scale;
attachment points and physical clearances need manual review.

Licensed source assets and extracted files must stay in ignored local
directories, not public GitHub repositories. Review license requirements
before integrating them into distributable games.


### Assemble a building

    python3 -m ai3d architecture assemble \
      --kit outputs/architecture/industrial_outpost \
      --blueprint examples/architecture/shuttle_terminal.json \
      --name shuttle_terminal_v1 --dry-run

Remove --dry-run to export building.glb, building.blend, plan.json and
report.json to outputs/architecture/buildings/shuttle_terminal_v1/.
The example uses the measured converted outpost kit module IDs and native
box foundations, corner fillers and roof. It is a visual prototype, not
authoritative collision or a verified watertight shell.

Blueprint schema ai3d.building.v1 has an ordered parts array. Each part
has a unique id, kind (module or box), yaw_deg (optional, counterclockwise
around Z), and either position [x,y,z] or attach. A module names the
manifest module ID; a box specifies size [x,y,z] and optional linear RGBA
color. Positions reference a bottom-centered origin, in Blender Z-up
meters. Attachment example:

    {"id":"second","kind":"box","size":[2,2,2],"yaw_deg":90,
     "attach":{"to":"first","target_point":[1,0,0],"point":[0,1,0]}}

Both points are local to their respective part before rotation; the target
must precede the attached part. Only point alignment is automatic; yaw
and connector coordinates are explicitly authored, not inferred. Export
uses standard glTF Y-up. No remeshing, LOD generation, UV generation for
native boxes, physics or installation is performed. Licensed outputs
remain local.


### Industrial detailing

    python3 -m ai3d architecture assemble \
      --kit outputs/architecture/industrial_outpost \
      --blueprint examples/architecture/shuttle_terminal_detailed.json \
      --name shuttle_terminal_v2

The original prototype is unchanged. A detail part has kind "detail",
a unique id, detail recipe, position, optional yaw_deg and (for signs)
label. Recipes are hvac, cabinet, column, canopy, exhaust, ramp and sign.
Local front is -Y; recipe placements rotate with yaw. Recipes expand into
ordinary parts before validation. Native primitives now include a 16-sided
cylinder, a wedge rising toward +Y, and front-facing mesh text. Native
materials support emission (0–10). Text triangle counts are measured in
Blender; every other part retains its expected triangle-count check.
These are simple visual details, not actual powered equipment, light
sources, collision shapes or restored source PBR texture maps. Review
the prototype in Blender before use. The licensed asset policy is unchanged.


### Continental Gateway architectural family

Build the approved terminal blueprint plus five role-specific visual prototypes:

    python3 -m ai3d architecture family \
      --kit outputs/architecture/industrial_outpost \
      --family examples/architecture/continental_gateway_family.json \
      --name continental_gateway_v1 --dry-run

Remove --dry-run to generate each building in
outputs/architecture/families/continental_gateway_v1/ and a family.json
summary (dimensions in Blender XYZ, triangles, bytes, relative GLB path).
Every blueprint is preflighted before Blender starts; the batch is
published only after all exports succeed. Existing outputs are preserved.

Individual blueprints also work with architecture assemble. All use the
same imported kit and native palette. New detail recipes: cargo_crate,
transformer and antenna. The freight bay is an open native framed opening,
not an animated door. Glazing alignment, entrance clearances, seams,
physical scale and equipment mounting require visual review. The designs
are not yet authoritative game collision geometry or production LODs.
No licensed asset files are committed.


### Interactive building and settlement prototypes

    python3 -m ai3d architecture family \
      --kit outputs/architecture/industrial_outpost \
      --family examples/architecture/continental_gateway_interactive_family.json \
      --name continental_gateway_v2

V2 preserves the earlier exterior blueprints and adds named sliding door
leaves, basic furniture, native weathered base-color textures and explicit
collision candidates for selected native solids. Each door leaf has an
independently exported opening clip; a game must synchronize leaves by
group, play the clip forward/reverse and enforce permissions and collision.
The Blender timeline previews opening. interactions.json contains the
clip/node names, travel, duration and partial box/wedge collision candidates
in Blender Z-up coordinates. Imported wall openings and floors, furniture,
ramps and swept door clearance still need authoritative collision authoring.
The weathering is generated color variation, not restored vendor PBR maps.

    python3 -m ai3d architecture settlement \
      --family outputs/architecture/families/continental_gateway_v2 \
      --layout examples/architecture/continental_gateway_layout.json \
      --name continental_gateway_layout_v1

The layout exporter resolves building references and rejects overlapping
closed-pose conservative XY bounding boxes. Roads, pads, lighting and
utility zones are layout descriptors only, not exported geometry. This is
a local prototype, not an installed game settlement. Source assets stay
outside GitHub.


### Complete settlement preview

Use the existing local V2 family (no rebuilding required):

    python3 -m ai3d architecture settlement \
      --family outputs/architecture/families/continental_gateway_v2 \
      --layout examples/architecture/continental_gateway_scene.json \
      --name continental_gateway_scene_v1 --scene

The --scene switch adds settlement.blend (all building instances and
infrastructure, preview ground, lights and overview camera), infrastructure.glb
(only infrastructure meshes, excluding buildings, preview ground and actual
Blender lights), and scene_report.json to the layout output. The layout includes
the six buildings, road segments, pedestrian connections, marked landing pad,
utility equipment and streetlights. Building GLBs are imported under independent
instance roots without altering their original files or flattening their animation
hierarchies. Original per-building animation and interaction metadata remain in
the family. Blender preview animation playback and physical clearances need
visual verification. The output is flat, not terrain-conformed; road/path
junctions and approach slopes are preliminary. No server collision, game
installation, or production light logic is generated. Without --scene, the
settlement command continues exporting layout data alone.


### Local game asset pack

    python3 -m ai3d architecture game-pack \
      --settlement outputs/architecture/settlements/continental_gateway_scene_v1 \
      --name continental_gateway_game_v1

This reads the previously generated settlement layout, original interactive
building .blend files, plans and GLBs. It exports one near model per building
type with static meshes joined (material slots and UVs preserved) and animated
door leaves separate, plus a far closed-door shell with minor equipment and
furniture omitted. Multi-UV static meshes remain independent, retaining their original UV layers.
Single-UV meshes are joined only when their layer names and render selection
match; UV layers are never renamed. Untextured/no-UV meshes batch separately.
No geometry decimation, automatic material equivalence or texture atlas is
attempted. Near geometry and door translation clips must validate; far models
must not exceed the near primitive/triangle counts. pack.json contains relative
paths, SHA-256, measured triangle and draw-primitive counts, building placement
and infrastructure descriptors. Draw primitives are an estimate, not measured
GPU draw calls. Original GLBs and Blender scenes are unchanged. Inspect the
optimized meshes and their textures before using them.

Output is under outputs/architecture/game_packs/ and stays local. LOD distance
is a suggested 100 m, not a game setting. Collision metadata is copied unchanged
and incomplete. No server layout changes, terrain deformation, asset installer
or runtime renderer changes are made; align these with the game separately.


### Sealed Continental Gateway family

The six sealed blueprints preserve the original interactive parts and add
continuous roof perimeter trim, opaque wall backing and small glass perimeter
trim. Solid vendor wall bays with decorative apertures (including the freight
depot's non-animated secondary portal) are now backed; the original animated
entrance leaves and glass panes are unchanged. These are architectural infill
parts, not a guarantee of watertight geometry. Inspect the actual exported
models for remaining gaps and door travel clearance.

    python3 -m unittest tests.test_architecture_sealed -v
    python3 -m ai3d architecture family \
      --kit outputs/architecture/industrial_outpost \
      --family examples/architecture/continental_gateway_sealed_family.json \
      --name continental_gateway_v3
    python3 -m ai3d architecture settlement \
      --family outputs/architecture/families/continental_gateway_v3 \
      --layout examples/architecture/continental_gateway_scene.json \
      --name continental_gateway_scene_v2 --scene
    python3 -m ai3d architecture game-pack \
      --settlement outputs/architecture/settlements/continental_gateway_scene_v2 \
      --name continental_gateway_game_v2

The earlier family and game pack are untouched. Regenerate the server's
automatic-door collision layout from the new game pack before switching
the native client. No purchased asset files are committed. Geometry and
Blender export require local verification.
