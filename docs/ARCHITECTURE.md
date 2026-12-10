# Architecture — CLI guide

[Back to AI3D](../README.md)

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
