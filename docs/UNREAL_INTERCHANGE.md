# EQ-003A: native Unreal geometry interchange

The original CUE4Parse diagnostic decoded a static terrain mesh with valid
indices. This milestone makes a standalone .NET 10 GLB exporter and a Blender
import helper. It does not change the existing EQG compiler.

From the repository, with .NET SDK 10 installed:

    dotnet build tools/unreal/UnrealInterchange.csproj
    mkdir -p outputs/unreal/fixture
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- fixture outputs/unreal/fixture/terrain.glb
    python3 -m ai3d inspect outputs/unreal/fixture/terrain.glb
    ~/opt/blender-4.5.17-linux-x64/blender --background --python-exit-code 1 --python tools/unreal/import_glb.py -- outputs/unreal/fixture/terrain.glb outputs/unreal/fixture/terrain.blend

Fixture: eight source vertices, four triangles, two adjacent original squares
with a shared edge. GLB bounds are (0,0,0) through (200,10,100) metres.
Blender bounds should be (0,-100,0) through (200,0,10), within numerical
tolerance (glTF Y-up to Blender Z-up). No source game files required.
Existing outputs are not intentionally overwritten.

For assets you own or have permission to convert:

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- export /path/to/authorized/paks GAME_UE5_2 'full/indexed/asset.uasset' /new/path/mesh.glb --authorized

The flag records the caller's assertion, not a license verification. No key
submission or encrypted container bypass is implemented. The exporter selects
the first conventional usable LOD and requires one complete material section,
valid indices, one UV set minimum, and valid packed normals. It preserves
UV0, normal directions and triangle indices, uses CUE4Parse's glTF Y/Z swap
and 0.01 position scale. The neutral material is diagnostic only. It does
not export original materials, textures, collision, Nanite-only geometry,
or world transforms. It does not assume tile dimensions or placement from
names. Multiple sections, map instances and tiled assembly are future work.

The existing EQG tool can compile the resulting Blender scene:

    python3 -m ai3d eqemu export --scene outputs/unreal/fixture/terrain.blend --zone terrain_fixture --blender ~/opt/blender-4.5.17-linux-x64/blender --checkerboard

EQ scale is provisional; opt-in EQ Sage white vertex lighting is now
available (see EQEMU.md). The generated fixture is original and can be reused.

## EQ-003C: independent terrain tiles

    dotnet build tools/unreal/UnrealInterchange.csproj
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- grid-fixture outputs/unreal/grid003c
    ~/opt/blender-4.5.17-linux-x64/blender --background --python-exit-code 1 --python tools/unreal/assemble_terrain.py -- outputs/unreal/grid003c/manifest.json outputs/unreal/grid003c/assembled.blend
    python3 -m ai3d eqemu export --scene outputs/unreal/grid003c/assembled.blend --zone grid003c --blender ~/opt/blender-4.5.17-linux-x64/blender --checkerboard --white-lighting

Original fixture: 64 independent 100 m square GLBs, 81 vertices and 128 triangles
per source tile, 8192 triangles in total, 112 adjacent boundaries. Bounds in
Blender: X 0..800 m, Y -800..0 m; elevation varies smoothly. The JSON manifest
specifies Blender-space metre translation, XYZ Euler degrees, positive local
scale, tile size, origin and tolerance. Tile indices increase along +X/-Y.
GLB internal transforms are applied first, then the manifest transform.
Each tile must occupy its declared rectangle with complete nonoverlapping
boundary segments; neighboring segments must match in XY and Z within 1 mm
for the fixture. A mismatched segmentation is rejected, not resampled.
No welding, interior overlap/hole detection, collision or automatic Unreal
streaming transform extraction. This is a strict regular-grid assembler, not
a general mesh repair engine. Source GLBs must be authorized and local to
the manifest directory. Neutral material / checkerboard are diagnostic.
The report contains actual Blender geometry counts and seam statistics.

    python3 -m unittest discover -s tests -p 'test_terrain_grid.py' -v

## EQ-004A: read-only Unreal level inspection

    dotnet build tools/unreal/UnrealInterchange.csproj
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-level /path/to/paks GAME_UE5_2 'full/indexed/level.umap' /new/path/level.json

Optional final argument: a local, authorized .usmap matching the cooked build.
Inspect a persistent world and one streamed level separately. The command mounts
readable containers, loads only the selected package's exports, and reports
world/level references, actor roots, scene component relative transforms,
attachment/template references, static mesh references, and streaming transforms.
Reference resolution can consult package metadata but does not load mesh geometry.
The report preserves serialized field presence and values rather than assuming
missing fields are zero or identity. Rotations retain Unreal pitch/yaw/roll or
quaternion XYZW; translation is in native centimetres. No world-space
composition or conversion to Blender is claimed. Origin and partition metadata
may require additional inspection; instanced meshes and streamed cells are not
expanded. The inspector reports per-export failures; exit 3 means partial or
failed package inspection, but a diagnostic JSON may still be written.
Existing output is not replaced. A complete export pass does not prove schema
coverage or world placement. Unversioned properties may require matching mappings.
Use only assets you are authorized to inspect or convert; no archive key submission.

## EQ-004B: batch level grid metadata inspection

    dotnet build tools/unreal/UnrealInterchange.csproj
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-grid-inspector
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-grid /path/to/paks GAME_UE5_2 'full/indexed/tile_x{x}_y{y}.umap' 8 8 0 0 10000 /new/path/grid.json

Arguments after pattern are width, height, expected X/Y origin in cm, expected
positive spacing in cm, new report path, and optionally a matching local
.usmap. The expected Z is zero. Archives are mounted once. Each level is
inspected using EQ-004A and the full report is retained in the consolidated
JSON. Expected coordinates are checked to 0.1 cm (1 mm). Requires exactly
one static mesh component linked to its actor root; flags repeated mesh
references for review, unresolved or nonidentity serialized rotations/scales,
attachment/template evidence, and incomplete level inspection. Absent
rotation/scale are counted separately, not treated as proven identity.
Status serialized_grid_consistent is NOT proof of world-space placement.
Exit 3 indicates review required; report is retained. No meshes extracted.
The self-test checks synthetic metadata without mounting game containers.

## EQ-004C: aggregate geometry compatibility audit

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-mesh-audit
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- audit-grid-meshes /path/to/paks GAME_UE5_2 /path/to/grid.json /new/path/mesh_audit.json

Consumes a consistent EQ-004B report, mounts once, resolves each static mesh
object reference and examines the first conventional non-skipped LOD (same
selection as the GLB exporter). Reports vertex/index/triangle counts, invalid
indices, zero/nonfinite normals, nonfinite positions and UV0, degenerate
triangles and the one-complete-section requirement. Local XY bounds are
compared against [0,spacing] in both axes, with 0.1 cm tolerance. A footprint
mismatch is a review finding, not necessarily corrupt geometry. AABB agreement
alone does not establish interior coverage, seam compatibility or actual world
transforms. No source mesh data is written beyond aggregate diagnostics.
Exit 3 means one or more meshes need review; report retained. A matching local
.usmap may be supplied as the last argument. No automatic assembly manifest is
emitted until placement and authorization are established.

## EQ-004D: sampled surface topology audit

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-topology-audit
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- audit-grid-topology /path/to/paks GAME_UE5_2 /path/to/grid.json /new/path/topology.json

Consumes EQ-004B metadata; loads mesh positions/indices in memory only. Counts
raw and 0.1 cm rounded XYZ-bin edge incidence, non-manifold edges, collapsed
triangles after quantization and zero projected area triangles. Samples each
nominal tile on a 64x64 cell-center grid for coverage, strict triangle interior
overlap and multiple elevations (1 cm threshold). Samples each adjacent pair
at 128 points on the exact nominal boundary, comparing elevations where both
surfaces have a unique height within tolerance. Identity rotation/scale and
no additional offsets are hypothetical, not verified. No exact area, hole
intent, continuous seam validation, repair, welding or asset export is claimed.
Exit 3 means incomplete or sampled checks require review; JSON is retained.
Optional matching local .usmap is accepted. Use authorized sources only.

## EQ-005A: native landscape discovery and heightfield decoder foundation

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-heightfield
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-landscapes /path/to/authorized/paks GAME_UE5_2 'full/indexed/tile_x{x}_y{y}.umap' 8 8 /new/path/native_landscapes.json

Inspect non-LOD level packages for native Landscape/StreamingProxy actors,
LandscapeComponent and collision component exports, explicit section bases,
subsection dimensions, texture references, scale/bias and visibility-related
weightmap metadata. No texture payload is read explicitly. Missing serialized
fields are preserved as unknown. Exit 3 is an inspection/references review
result; report retained. References found does not guarantee available pixels.
The independent Heightfield decoder accepts only already decoded tightly packed
linear mip-zero BGRA8 atlas pixels with explicit integer component offsets and
1x1 or 2x2 subsections. It validates duplicate border heights and removes extra
texels, decodes R:G to unsigned 16-bit samples and converts to local height
(encoding - 32768)/128. Tested by an original in-memory fixture only; actual
cooked mip decoding, atlas offset derivation, visibility masks, XY offsets,
world transforms, cross-component stitching and EQG output are not implemented.
Reference: https://dev.epicgames.com/documentation/unreal-engine/landscape-technical-guide-in-unreal-engine
Use authorized sources only; no asset extraction or license assertion inferred.

## EQ-005B: heightmap metadata compatibility and synthetic shared-edge tests

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-heightmap-audit
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- audit-heightmaps /path/to/authorized/paks GAME_UE5_2 /path/to/native_landscapes.json /new/path/heightmap_audit.json

Consumes EQ-005A output. Resolves nested texture exports in their owning level,
reports pixel format, platform dimensions, stored mip count/first mip, checks
component atlas rectangles against the stored dimensions and flags overlap.
Reports serialized root/component transforms and weightmap layer allocations;
visibility-name candidates are not resolved masks. No bulk payload explicitly
read, no source elevation samples written or compared. The original synthetic
fixture tests exact raw 16-bit shared edges along both axes and detects a
single altered sample. Mip metadata compatibility is not proof of decoded
pixels, world placement, source seam continuity or reuse rights. Exit 3 means
review required; JSON retained. Optional final argument: matching local usmap.

## EQ-005C: stitch original or authorized decoded heightfield atlases

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-heightfield-grid
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- heightfield-fixture outputs/unreal/height005c_atlases
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- stitch-heightfields outputs/unreal/height005c_atlases/atlases.json outputs/unreal/height005c_mesh 32 --authorized
    ~/opt/blender-4.5.17-linux-x64/blender --background --python-exit-code 1 --python tools/unreal/assemble_terrain.py -- outputs/unreal/height005c_mesh/manifest.json outputs/unreal/height005c_mesh/assembled.blend
    python3 -m ai3d eqemu export --scene outputs/unreal/height005c_mesh/assembled.blend --zone height005c --blender ~/opt/blender-4.5.17-linux-x64/blender --checkerboard --white-lighting

Fixture uses an original analytic elevation function, 64 raw 1024x1024 BGRA8
atlases (256 MiB disk), 8x8 components per tile, 127 quads per component,
one subsection, nominal 1 m sample spacing and 1 m per decoded local height
unit. Input schema ai3d.heightfield-atlas-grid.v1 describes a regular row-major
component atlas layout, explicit dimensions and scales, and local .bgra files.
Only already decoded linear mip-zero tightly packed pixels are accepted.
The authorized flag asserts the caller's rights, not license verification.
Stitcher verifies every duplicated component sample and every adjacent tile
edge exactly before writing any GLBs, including unsampled points. Retains
per-tile unique heightfields in memory; caps total stored samples at 100M
and mesh triangles at 2.5M. Uniform per-tile stride always includes the last
sample even if the stride does not divide the tile width. Normals use native
neighbor heights. No resampling, averaging, hole filling or visibility mask.
The default example stride 32 produces 131072 triangles across 8128 m square;
GLBs use local positions, manifest places them in Blender metres. Full-resolution
geometry is intentionally rejected by the budget. No cooked game texture
extraction, custom world offsets, original material or collision conversion.

## EQ-005D: native heightmap adapter (authorized desktop source)

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- prepare-native-heightfields /path/to/authorized/paks GAME_UE5_2 /path/to/heightmap_audit.json /new/path/native_atlases --authorized
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- stitch-heightfields /new/path/native_atlases/atlases.json /new/path/native_mesh 16 --authorized

Uses the successful EQ-005B metadata report and current native landscape
component/texture references. Restricted to regular square-component tiles,
one subsection per component, one full-size linear desktop BGRA8 atlas per
tile, consistent axis-aligned root placement/scale and no XY-offset maps.
Calls CUE4Parse GetMip(0), checks payload length and writes native atlas bytes
and an EQ-005C-compatible manifest; no synthetic heights or fallback mips.
Fails closed on incompatible layouts or missing payloads. Output is staged
and published only after all tiles succeed. The existing stitcher validates
all duplicate heights and tile seams before exporting geometry. Root origin
is recorded but rebased in the preview. Root transform checks use the audit
report (rerun if packages change). Visibility/occlusion, runtime offsets,
materials, static rocks and collision are not reconstructed. Omitted local
transform properties use standard defaults. Authorization flag is the user's
assertion of rights, not a license check. Do not use on sources without
permission or other applicable legal basis. No access-control bypass.

## EQ-005F: explicitly partial native terrain preview

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-heightfield-preview
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- preview-heightfields /path/to/authorized/atlases.json /new/path/preview 16 0.10 0 0 --authorized
    blender --background --python-exit-code 1 --python tools/unreal/assemble_terrain.py -- /new/path/preview/manifest.json /new/path/preview/assembled.blend --preview

The preview command takes sample step, maximum original shared-sample spread
in metres (hard ceiling 0.10), and one explicitly excluded tile coordinate.
All intra-tile samples must still agree exactly. Retained shared samples,
including four-way corners, are checked as groups before editing any in-memory
values. Groups within tolerance are averaged and rounded to uint16; every
changed copy is logged in seam_corrections.json. Larger discrepancies fail.
All retained boundaries are then checked exactly. Source atlases are unchanged.
The excluded tile is written separately under excluded_tile/terrain.glb and
is not in the main manifest. The preview schema explicitly declares the missing
tile and the Blender assembler requires --preview; strict full-grid behavior
remains the default. No replacement terrain or hole filling. This is a
diagnostic preview, not a playable zone; visibility, collision, source reuse
rights and unresolved runtime offsets are still outstanding.

### Large EQG compilation

For a large already assembled Blender scene, use `ai3d eqemu export`
with `--compiler-timeout 1800` to allow 30 minutes for EQGZI under Wine.
The default remains 180 seconds; a timeout reports the final captured
compiler output and does not publish a partial archive. Retrying export
recreates OBJ sources but does not rebuild the native terrain or Blender scene.
A longer timeout is not a guarantee of compiler scalability.

### Native checkerboard EQG writer

Pass `--native-compiler` to `ai3d eqemu export --checkerboard` or
`ai3d eqemu generate` to bypass EQGZI/Wine. The writer reads the strict
AI3D OBJ dialect with compact numeric arrays, emits EQGT v2 and EQGZ,
and uses the existing PFS packer and archive round-trip validator.
Face corners remain separate, no geometry simplification. The single
checkerboard material, shader, flags and PNG are explicit; other material
modes remain on EQGZI. Supports optional white vertex lighting. Binary
layouts checked against xackery/eqgzi v1.9.3 src/geo.h, src/ter.h,
src/util.cpp and src/zon.h. EQ Sage and game-client compatibility need
runtime verification. Test with `python3 -m unittest discover -s tests -p test_eqemu_native.py`.

## EQ-006A: indexed sequential grid export

    python3 -m ai3d eqemu grid-export --manifest /path/to/authorized/manifest.json --zone terrain006a --work-dir /path/to/checkpoints --white-lighting --authorized

Use `--preview` only for manifests with explicitly excluded tiles. The new
Linux path consumes the existing AI3D GLB grid directly, one tile at a time.
It preserves the source index buffer, applies translation and the existing EQ
coordinate transform, flips glTF V to match the Blender UV convention, and
validates sampled mesh boundaries. Each tile is checkpointed by SHA-256 of
source bytes, placement and settings; reused checkpoints are verified by
file lengths and SHA-256. A lock prevents concurrent use of the work directory.
Final EQGT vertex and index buffers are streamed to temporary files; PFS
compression and decompressed verification use 8 KiB blocks. No full Blender
scene, OBJ, Wine or full-archive decompression is required. The report includes
peak process RSS (Linux), timing, tile counts and exclusions. Keep checkpoints
for resume; use a new zone name for another completed output. This stage is
restricted to translation-only, indexed AI3D GLBs and checkerboard material.
The existing 512 MiB archive payload ceiling and per-tile budgets remain.
Native extraction and full-resolution heightfield stitching still need their
own bounded-memory implementation. Client compatibility and reuse rights
are not established by successful conversion.

    python3 -m unittest discover -s tests -p test_eqemu_grid_stream.py

## EQ-006B: grid-aware render groups

EQ Sage's v3 GLTF exporter (sage/lib/eqg/gltf-export/v3.js) expands each
triangle to three corners, then creates Uint16Array indices. Its existing
200000-position-component split threshold can exceed the 65536-index range.
Grid export now assigns each tile a distinct named material, splitting
larger tiles into batches of at most 21845 triangles (65535 expanded
vertices). All materials reference the same terrain.png and shader.
The indexed vertex buffer, triangle order, coordinates, flags and lighting
are unchanged. Existing EQ-006A checkpoints remain valid because render
groups are assigned only during final assembly. Run the same grid-export
command with a fresh zone name and the same work directory; inspect
material_count, render_groups and max_expanded_vertices_per_group in the
report. Actual deployed EQ Sage and game client behavior need verification.

    python3 -m unittest discover -s tests -p test_eqemu_grid_stream.py

## EQ-006C: read-only native spatial registration audit

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-spatial-audit
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- audit-spatial /path/to/authorized/atlases.json /new/report.json 0 0 0.10 2.0 --authorized

Reads one atlas at a time and reuses strict component duplicate validation.
Retains four native-resolution edge signatures and compact statistics per
tile. Checks every declared neighbor, ranks the selected suspect's eight
orientations against all its current neighbors, and searches other tile
edges in either direction for absolute or constant-offset matches. Signed
offset estimates are neighbor minus suspect. A rise/run threshold of 2.0
flags greater than 2 m height change per 1 m sample spacing. Reports both
all steep sample counts and those adjacent to component boundaries, with
the strongest local jumps. Exact raw atlas duplicates are reported by
SHA-256. No geometry is moved, no seam is altered, and no source is changed.
Candidate matches do not prove correct spatial registration. This is a
diagnostic step toward a bounded-memory heightfield converter, not a
replacement for the existing stitcher.

## EQ-006D: local terrain diagnostic viewer

    python3 -m unittest discover -s tests -p test_terrain_viewer.py
    python3 tools/unreal/terrain_viewer.py --manifest /path/to/authorized/atlases.json --audit /path/to/spatial-report.json --metadata /path/to/heightmap_audit.json --port 8765 --authorized

Open http://127.0.0.1:8765/ in a local browser. Metadata is optional. The
viewer uses Python's standard library only, binds loopback, rejects foreign
Host headers and does not upload or modify source data. It checks each
atlas against the audit SHA-256 when loaded, verifies duplicate component
edges, and retains only one decoded tile. Overview elevation uses nearest
samples and slope uses max-pooled native neighboring rises (logarithmic
color ramp). Native tile inspection supports zoom, largest jump markers,
sample values, seam metrics, and serialized source placement metadata.
The audit's all-grid elevation range is shared by every tile. Source
coordinates are relative native grid coordinates, not resolved runtime
world positions. This is an inspection tool, not an automatic repair,
visibility-mask reconstruction or proof of source reuse permission.

## EQ-006E: interactive 3D terrain inspection

Restart the same local viewer command. The WebGL2 viewport renders raw,
independently sampled tile surfaces at their declared grid locations. Use
whole-grid, selected-plus-neighbors or single-tile scope; orbit by dragging,
pan with Shift-drag, zoom with the wheel, and set exaggeration to 1 for
true vertical scale. Red/amber lines show both sides of discrepant seams
and red connectors show sampled gaps. Selected outlines are yellow.
The native edge profile below the viewport plots both original 1 m edge
series on common axes and reports exact maximum and mean discrepancies.
The 3D surface is decimated for interactive viewing and does not capture
every narrow native feature; the original 2D slope overlay and sample
inspector remain available. No correction or source changes are made.
WebGL2 required for 3D; no CDN dependencies.

## EQ-006F: cursor-anchored 3D navigation

Left-drag orbits around the actual rendered terrain intersection under the
initial mouse position; the pivot remains at that screen location. Scroll
zoom preserves the point beneath the cursor even off-center. Shift-drag,
middle-drag or right-drag pans. Reset camera restores the scope center and
initial zoom/orientation. Picking intersects the displayed piecewise linear
surface using a bounded traversal of grid cells crossed by the orthographic
ray; it does not read back GPU buffers or load native atlases. Empty-space
orbit uses the current pivot elevation plane. The additional CPU copy is
the sampled display vertex buffer only, not full-resolution heightfields.

    node --test tests/test_terrain_camera.cjs

## EQ-006G: drag-first navigation

Plain left-drag pans the map. Hold Ctrl while left-dragging to orbit about
the picked terrain point. Pressing or releasing Ctrl during a drag switches
modes without a camera jump; Shift-drag and middle/right drag remain pan
shortcuts. Cursor-anchored scroll zoom is unchanged. Both Ctrl keys are
accepted through the browser's ctrlKey modifier.

## EQ-006H: interactive tile elevation

Click terrain in 3D or select a tile in the original-source overview.
Enter Z offset metres or use Raise/Lower with a configurable increment.
Offsets are session-only, limited to +/-2000 m, and applied as a GPU
uniform. Picking, seam connectors, native adjacent edge metrics and the
profile graph account for offsets. Undo/reset is available. The 2D
overview and sample inspector remain original-source views. Reloading
discards edits; export of a registration plan is future work. Source
heights and EQG files are never modified.

    node --test tests/test_terrain_camera.cjs

## EQ-006I: reference-anchored normalization preview

Choose selected, neighborhood or whole-grid scope, optional best-fit Z
alignment and boundary stitch/blend, width and strength. Vertical least
squares moves only in-scope tiles with no acceptable original shared edge;
all others retain their current manual offsets. Unanchored components
keep one deterministic reference. Native profiles determine residual edge
corrections, with common corners and smoothstep taper into each tile.
Large ambiguous seams with no isolated suspect remain unresolved.
The preview reports before/after native maximum and RMS discrepancies
and major seam counts. Before means current manual edits. Compare or
discard without modifying source. Manual editing is locked while a
normalization preview exists. 2D views remain source-only. Display
geometry is sampled, not native-resolution exported terrain; no EQG or
atlas is written. This is reconstruction, not proof of authentic terrain.

## EQ-006J: whole-grid interior slope normalization preview

Entire grid is the default normalization scope. Enable Normalize interior
slopes to inspect every native sample in every in-scope tile, regardless
of the 3D camera scope. The server processes one tile at a time, detects
steep native horizontal/vertical neighbor pairs, and computes localized
square-window averaging corrections for the union of display LOD sample
axes. Corrections taper by distance to steep samples and the tile
perimeter; shared boundary values are unchanged by the interior pass.
The default threshold is rise/run 2, radius 64 m and strength 100%.
The effective radius is capped at 256 native samples. The existing edge
registration pass still handles seams separately. Before/after and
discard include interior changes. Counts describe source steep pairs
and sampled display corrections, not a verified post-repair native slope
limit. Genuine cliffs may be affected; inspect before accepting any
future export. This is a preview only, no source or EQG modification.

    python3 -m unittest discover -s tests -p test_terrain_viewer.py
    node --test tests/test_terrain_camera.cjs

## EQ-006K: continuous shared-grid slope limit

The per-tile interior pass deliberately tapers to zero at boundaries.
The optional whole-grid cross-tile pass removes that restriction by
building a single decimated height lattice (up to 128 intervals per
tile axis), averaging coincident samples only for the solver and applying
the same correction to every owner of a shared coordinate. It computes
symmetric upper/lower Lipschitz envelopes with real interval distances;
their midpoint meets the specified cardinal rise/run ceiling on the
solver lattice. Preview reports maximum cardinal slope, counts above
limit and maximum added displacement. It refuses unresolved major seams.
It reads one source tile per request, stores only the sampled lattice,
and bilinearly interpolates corrections for other display LODs and native
edge plots. Existing native seam differences are unchanged by this
common displacement. The limit is not guaranteed at native resolution
or along diagonal directions. It may reshape genuine cliffs and reach
outside local blend radii. Default .75 rise/run; disable for local scope.
No source changes or corrected native export.

    node --test tests/test_terrain_camera.cjs

## EQ-007A: environmental package candidate inventory

Read-only metadata scan for authorized indexed Unreal packages. Supply a
plain text inventory (one full indexed path per line) and the exact world
directory prefix. The scanner mounts once, examines candidate map packages
and any listed external actor/object assets below that prefix, and writes
one streamed JSON report. Mesh component classification includes static,
ISM, HISM and foliage candidates, explicit mesh references, serialized
relative transforms, and instance-related property names. It does not decode
instance buffers or establish runtime streaming membership or world transforms.
External actor directories outside the prefix and unlisted packages are not
discovered. The report is not a placement manifest. Exit 3 means review
partial/failed packages, not necessarily that the report was unwritten.

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-environment-inspector
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-environment /path/to/authorized/paks GAME_UE5_2 /path/to/indexed-paths.txt 'Content/Maps/World' /new/path/environment.json --authorized

Optional final matching local mappings.usmap. Use only sources you have
permission to inspect; authorization flag is caller assertion.

## EQ-007B: content-block candidate metadata

Given an environment v1 report, revisit only packages whose export classes
include terrain block actor candidates. Record standard and event actors
separately, preserve property names and bounded typed metadata probes,
and link explicitly referenced roots within the package when unique.
Manager records are retained for context. No recursive reference traversal,
instance buffer decoding, template inheritance, runtime placement or geometry
export is performed. A successful scan is not a placement manifest.
Use authorized sources only; unknown nested properties remain unresolved.

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-content-block-inspector
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-content-blocks /path/to/authorized/paks GAME_UE5_2 /path/to/environment.json /new/path/blocks.json --authorized

Optional final matching local mappings.usmap. Exit 3 indicates partial
package reads; inspect the report rather than interpreting unknowns as empty.

## EQ-007C: single block definition metadata

Select one exact standard block asset name from the EQ-007B report.
The command records property names and parser types, walks supported
serialized struct fields and array entries (depth 12, 512 entries per
collection, 20,000 visited values), and reports explicit object and soft
object reference candidates. Other property values remain opaque. No
dependency recursion, world placement or geometry export occurs. Use
authorized sources only.

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-block-definition-inspector
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-block-definition /path/to/authorized/paks GAME_UE5_2 /path/to/blocks.json ExactBlockName /new/path/definition.json --authorized

Optional final matching local mappings.usmap. Exit 3 means bounded scan
review required. An opaque property is not a proven empty field.

## EQ-007D: candidate assembly sublevel inspection

Read an EQ-007C definition report and an indexed map path inventory.
Classify explicit base, art, LOD and art-collision level candidates using
field paths and names. Resolve only unique indexed map matches and retain
the full level metadata plus mesh ownership/root/attachment audit. Other
sublevels and nested dependencies are not recursively inspected. Missing
or ambiguous matches remain explicit; LOD and collision candidates are
not combined with visual candidates. This is not a scene placement manifest.

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-assembly-inspector
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-assembly /path/to/authorized/paks GAME_UE5_2 /path/to/definition.json /path/to/indexed-maps.txt /new/path/assembly.json --authorized

Optional final matching local mappings.usmap. Exit 3 indicates incomplete
source metadata or missing/ambiguous/partial candidate packages. No geometry
export or transform synthesis. Use only authorized source data.

## EQ-007E: environmental viewer preview

The 3D viewer has independent terrain and environment toggles and an
original procedural hoodoo fixture. Select a tile and click "Show original
hoodoo test" to place six instances of a reusable mesh at sampled native
terrain heights. This is a synthetic preview, not reconstructed source
placements. Geometry stays at fixed coordinates when terrain edits are
previewed. Camera picking remains terrain-only.

An optional --environment /path/to/authorized-preview.json flag serves a
local JSON manifest, loaded using "Load supplied environment". Schema:
ai3d.environment-preview.v1; coordinate_space: viewer_grid_m_z_up;
meshes: [{id,positions:[x,y,z,...],indices:[a,b,c,...],color:[r,g,b]}];
placements: [{mesh:mesh_id,position_m:[x,y,z],rotation_xyzw:[x,y,z,w],
scale:[sx,sy,sz]}]. Coordinates are rebased viewer metres, not Unreal
absolute coordinates or glTF axes. Only explicit placements are accepted;
GLB conversion, source assembly transforms, collision and materials remain
separate future tasks. The renderer uses indexed instanced draw calls.

## EQ-007F: authorized static geometry import

Use export-preview-mesh with an explicit authorized static mesh object
and conventional LOD index. It merges validated non-overlapping material
section triangle ranges into a neutral geometry GLB, retaining the local
pivot and rejecting unavailable LODs or invalid buffers. It does not
decode Nanite-only data or materials. The Python preview importer accepts
the strict AI3D static-interchange GLB layout (not arbitrary glTF scenes).
Choose axes explicitly: ai3d-unreal reverses the exporter Y/Z swap; gltf
converts right-handed Y-up to Z-up. Neither resolves source world placement.

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- test-preview-mesh-exporter
    python3 -m unittest discover -s tests -p test_environment_glb.py
    python3 -m tools.unreal.environment_glb model.glb preview.json --axes ai3d-unreal --position 1000 1000 20 --authorized

Alternatively supply --anchor-sample with a local viewer /sample JSON to
ground the local mesh minimum Z at a manually selected terrain point,
or --placements with a list of explicit position_m, rotation_xyzw and scale
records. Start the viewer with --environment preview.json and click
"Load supplied environment". "Focus environment" frames the imported mesh.
Manual or user-supplied placement is not a verified source arrangement.
No source assets are included.

## EQ-007G: larger viewport and diagnostic multi-mesh gallery

The viewer defaults to 1× vertical exaggeration, collapses terrain diagnostics,
provides a whole-grid fit and uses a larger viewport. Loading an environmental
manifest preserves the camera; Focus environment explicitly frames its bounds.
Existing terrain coverage is unchanged.

    python3 -m tools.unreal.assembly_preview audit /path/to/authorized-report.json --authorized
    python3 -m tools.unreal.assembly_preview gallery /path/to/authorized-glbs /new/gallery.json --origin 0 0 0 --authorized

The audit reports visual-layer transform blockers; --paths prints unique exact
visual mesh references. The gallery shows supplied AI3D GLBs in an explicitly
diagnostic layout, retaining local geometry and scale, not source placements.
It rejects manifests exceeding existing viewer budgets.

## EQ-007H: targeted visual instance-buffer probe

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-assembly-instances /path/to/authorized/paks GAME_UE5_2 /path/to/assembly-report.json /new/instances.json --authorized

Reads only selected visual dependencies and verifies export identities against
an existing assembly report. Probes the parser's public PerInstanceSMData and
TransformData members; missing or empty buffers, invalid transforms and failed
packages remain explicit. Reports parser-derived local transforms, not raw
matrix equivalence, template inheritance, attachment or world placement.
Exit 3 indicates unresolved probes. Optional final mappings.usmap.

## EQ-008A: geographic coverage discovery beyond the original grid

    python3 -m tools.unreal.terrain_coverage native_landscapes.json environment007a.json new_coverage.json --paths new_paths.txt --authorized
    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-landscape-packages /path/to/authorized/paks GAME_UE5_2 new_paths.txt new_landscapes.json --authorized

The first command compares existing exact package reports without reopening
containers. It retains VistaTiles and other terrain candidates and distinguishes
native components from mesh and name-only candidates. The second reads only
selected paths; it records section metadata without assigning fabricated grid
coordinates. Its separate schema is intentionally not accepted by the existing
rectangular heightmap audit. Additional coverage, overlap, scale, and source
registration must be verified before decoding/combining the new terrain.

## EQ-008B: sparse native terrain preview

Combine complete native and additional landscape reports using merge_landscapes;
signed package-name coordinates are candidates only. The heightmap audit accepts
the sparse inspection schema; the native adapter independently checks root
locations against the original (0,0) origin, common scale, and component layout
before publishing a sparse atlas manifest. It fails closed on incompatible data.
Spatial audit and the viewer accept sparse signed coordinates, preserving holes
and the original grid origin. Terrain normalization is disabled for sparse grids.
Sparse manifests are not accepted by the existing rectangular EQG stitcher.

## EQ-008C: explicitly unregistered geographic coverage preview

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- prepare-native-heightfields-coverage-preview /path/to/authorized/paks GAME_UE5_2 /path/to/sparse-heightmap-audit.json /new/preview-atlases --authorized

The strict native adapter remains unchanged for normal commands. This opt-in
preview permits root translation mismatches only for VistaTiles in sparse
reports. Package XY is provisional; source root coordinates are recorded and
local root Z relative to the original origin is retained, without inferring
parent Z. All scale, component layout, reference and mip checks still apply.
Spatial audit and viewer apply the per-tile Z offsets to samples, profiles,
geometry and seam comparisons. The preview is explicitly unregistered and is
not a source world placement or a valid input to the rectangular EQG compiler.

## EQ-009A: all observed standard content-block definitions

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-block-definitions /path/to/authorized/paks GAME_UE5_2 /path/to/blocks.json /new/definitions --authorized

Mounts once; deduplicates exact standard definition references in the selected
world report. Emits one bounded metadata report per definition and an index
with complete, partial and failed outcomes. Does not resolve assembly geometry,
placement, event activation or world coverage beyond the input report.

## EQ-009B: batch assembly dependency metadata

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-assemblies /path/to/authorized/paks GAME_UE5_2 /path/to/definitions /path/to/indexed-maps.txt /new/assemblies --authorized

Reads the definition batch index, retains definition-to-package links and roles,
records unresolved and unclassified indexed map references, and inspects each
unique matched package once. Includes LOD and collision metadata without treating
these as active art. Index reports component and unique mesh reference counts;
no geometry export, recursive traversal, runtime activation or placement.

### Instance quaternion precision

Near-unit finite parser-derived quaternions (absolute magnitude error at most
0.005) are normalized in double precision. Original quaternion and magnitude
are retained per accepted instance. Larger deviations, nonfinite values and
zero scales remain rejected. No component or world placement is inferred.
Run `test-assembly-instances` for a numeric regression and invalid inputs.

## EQ-009E: batch local instance decoding

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-world-instances /path/to/authorized/paks GAME_UE5_2 /path/to/assemblies /new/instances --authorized

Uses the validated assembly index and individual package reports. Skips packages
with no ISM/HISM/foliage candidates, checks export identity, and applies the
same bounded quaternion normalization as the single assembly inspector.
Writes separate instance reports and an aggregate index, retains source roles,
and applies a 100,000 instance inspection budget per package. Unavailable,
invalid, inherited and over-budget buffers remain unresolved. All roles are
inventory candidates, not active world geometry. No source world placement,
attachment resolution, or mesh conversion is claimed.

## EQ-010A: component transform provenance

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-component-transform-sources /path/to/authorized/paks GAME_UE5_2 /indexed/level.umap /new/report.json --authorized

Inspects a selected level’s scene components and bounded template chains.
Retains first explicitly serialized transform and attachment properties with
source path/depth, separate public parser fields, and unresolved template
status. No default substitution, template attachment remapping, socket,
streaming, runtime activation or world transform resolution is claimed.

## EQ-010B: provisional assembly-local composition

`python3 -m tools.unreal.assembly_local <assembly.json> <sources.json> <instances.json> <new.json> --allow-parser-defaults --authorized`

Only matching visual packages are considered. Explicit transform values must
agree with parser fields; absent properties are allowed only when the observed
single-object template chain ended and parser values equal standard defaults.
Checks actor roots and parent links, rejects sockets, absolute flags, nonpositive
scales and potential shear. Results are provisional assembly-local metres, not
world registration or runtime activation. Test with `python3 -m unittest discover -s tests -p test_assembly_local.py`.

## EQ-010C: assembly-local geometry preview

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- export-assembly-preview-meshes /path/to/authorized/paks GAME_UE5_2 /path/to/assembly-local.json 0 /new/mesh-library --authorized
    python3 -m tools.unreal.assembly_render /path/to/assembly-local.json /path/to/mesh-library /new/preview.json --origin 0 0 0 --authorized

Exports each distinct authorized conventional mesh once at the explicitly chosen
LOD. Records failures in the library index; partial previews require explicit
`--allow-partial`. Uses the existing viewer mesh, instance and JSON budgets.
A single manual origin translates the assembly without changing internal
placements. Terrain registration, materials, runtime variants and collision are
not resolved. Load with terrain_viewer.py --environment, turn terrain off and
focus the environment to examine the assembly in isolation.

## EQ-010D: provisional geographic block placement

`python3 -m tools.unreal.world_block_preview catalog <blocks.json> <new-catalog.json> --terrain-origin-cm X Y Z --provisional --authorized`

`python3 -m tools.unreal.world_block_preview render <catalog.json> <assembly.json> <zero-origin-preview.json> <new-preview.json> --provisional --authorized`

Catalogs all standard block roots and links exact definition references. The
preview reuses an existing unshifted assembly mesh library at matching block
roots, subject to viewer budgets. It explicitly hypothesizes a shared primary
terrain frame and identity assembly streaming transform. Missing root fields
are preview defaults only for roots without template references. Unsupported
roots are reported, not silently placed. Runtime activation and registration
remain unverified. Viewer automatically loads supplied environment at startup.

## EQ-010E: world-block root provenance

`inspect-world-root-sources` reads only the indexed standard block roots, validates
export identity and follows the same bounded component template chain. Pass the
new report to `world_block_preview catalog --root-sources report.json`. A complete
chain can supply inherited values; missing transform/parent fields require
matching parser defaults. Missing absolute flags remain provisional standard
defaults; attached or socket roots are rejected. Streaming and activation are
still unverified. No geometry re-export is needed.

## EQ-011A: batch component provenance and assembly composition

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-world-component-sources /path/to/authorized/paks GAME_UE5_2 /path/to/assemblies /new/sources --authorized
    python3 -m tools.unreal.assembly_local_batch /path/to/assemblies /path/to/sources /path/to/instances /new/local --allow-parser-defaults --authorized

Processes mesh-bearing base, visual and unclassified candidate packages separately.
Packages exclusively classified as collision or LOD remain indexed but are not
composed here. Reuses decoded local instance buffers; ordinary static components
can be composed without an instance buffer. Completed template chains may supply
inherited local fields; parent remapping, sockets, nonpositive scales and shear
remain review cases. Outputs per-package reports and deduplicated mesh references,
not an active world scene. Unclassified variants are never automatically activated.

## EQ-011B: global authorized geometry library and root spatial index

    dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- export-world-preview-meshes /path/to/authorized/paks GAME_UE5_2 /path/to/local/index.json 0 /new/library --authorized
    python3 -m tools.unreal.world_scene_index /path/to/root-catalog.json /path/to/local/index.json /path/to/library/index.json /new/scene-index.json --cell-m 1016 --provisional --authorized

Exports each distinct mesh referenced by composed package reports once, up to
10,000 candidates, with the existing per-mesh conventional LOD validation.
Failures remain in the library index. No automatic alternate LOD fallback.
The spatial index groups provisional roots into signed cells and links their
reusable package metadata without duplicating geometry or instance arrays.
Primary base/visual candidates remain distinct from unclassified and conflicting
roles. Counts are candidate placements before mesh availability filtering, not
verified active objects. Root cells are not geometry bounds. This index is not
yet a viewer streaming implementation. Test with `python3 -m unittest discover -s tests -p test_world_scene_index.py`.

## EQ-011C: bounded world geometry pages

    python3 -m tools.unreal.world_scene_pages /path/to/scene.json /path/to/local /path/to/library /new/pages --provisional --authorized
    python3 tools/unreal/terrain_viewer.py --manifest /path/to/atlases.json --audit /path/to/spatial.json --world-pages /path/to/pages --authorized

Composes available primary candidate geometry at provisional world roots. Stores
each mesh once; splits root cells into detail pages with explicit geometry, JSON,
instance and draw-triangle budgets. The overview uses a round-robin selection of
large actual meshes from root cells, not fabricated proxies. No guarantee that
all cells fit in the overview; all accepted detail placements are retained in
pages. Select a cell/page to load its geometry; automatic continuous camera
streaming, source streaming offsets, active variants and missing assets are not
resolved. Test with `python3 -m unittest discover -s tests -p test_world_scene_pages.py`.

## Landscape visibility allocation audit

`audit-visibility-weightmaps <authorized-paks> <EGame> <heightmap-audit.json> <new-report.json> --authorized [mappings.usmap]`

Recognizes the exact Unreal EditorLandscapeResources/DataLayer visibility reference
(documented in Epic UE-93414). Verifies allocation index/channel against the
previous audit, reads only supported full-resolution BGRA8 channels, and records
histograms and component mapping metadata. Histograms describe the whole texture
channel, not a resolved component mask. No geometry is modified or texture data
written. `test-visibility-weightmaps` checks synthetic channel ordering.

## EQ-012E: component visibility candidate diagnostics

`decode-visibility-components` accepts the same arguments as `audit-visibility-weightmaps`.
It requires explicit texel-centre scale/bias, a single subsection and matching
heightmap rectangle topology; unresolved mappings are reported rather than guessed.
The report contains local raw channel values as base64. For the existing 8x8
component / 128x128 stored-sample terrain format, use
`python3 -m tools.unreal.visibility_diagnostics report.json new-dir --authorized`
to produce grayscale diagnostic images and shared-edge comparisons. Images retain
duplicate borders and source row order. Missing/failed masks display black with
failures reported; not valid for terrain clipping. No mask threshold or terrain
triangle removal is implemented.

## EQ-012F: non-destructive visibility preview

Launch the viewer with `--visibility /path/to/component-report.json`.
Requires complete decoded candidate masks; rejects individual tiles with inconsistent
component borders, reports cross-tile discrepancies, preserves source row order
and uses the explicit provisional rule >=128 and at least half of native samples
in a displayed quad. A toggle compares masked and original terrain with no height
changes. This is a coarse visualization approximation, not source material or
collision equivalence; camera picking and diagnostic profiles remain raw terrain.
Test with `python3 -m unittest discover -s tests -p test_visibility_preview.py`.

## EQ-013A: landscape opening / assembly spatial audit

`python3 -m tools.unreal.underground_audit --scene SCENE.json --local LOCAL_DIR
--world-pages PAGES_DIR --visibility MASKS.json --manifest ATLASES.json
--audit SPATIAL.json --metadata HEIGHTMAPS.json --output NEW.json --provisional --authorized`

Uses the existing mesh library and provisional root/instance transforms. Reports
conservative world AABB overlap with occupied 16 m mask bins, separately for
primary packages and name-matched underground candidates. Preserves exact
definition dependency fields for activation investigation. A match is a spatial
lead, not a confirmed dungeon, collision mesh, or runtime activation. No original
terrain, geometry, or page library is changed. 

## EQ-013B/C: isolated underground candidate pages

`python3 -m tools.unreal.underground_pages --audit AUDIT.json --scene SCENE.json --local LOCAL_DIR --definitions DEFINITION_DIR --world-pages PRIMARY_DIR --output NEW_DIR --provisional --authorized`

Uses the same structural filename filter as EQ-013B and preserves exact actor and dependency identities. The new directory hardlinks original primary geometry/page files (treat both libraries as immutable; same filesystem required), adds independent package pages within existing root-cell choices, and records serialized field sibling context in `candidate_report.json`. Candidate pages are individually selected, never automatically activated or combined with alternative variants. Field contexts may contain opaque values; runtime activation remains unresolved. Whole selected package placements are paged, not only the overlapping subset. No new source extraction is required.

## EQ-013D: bounded automatic multi-page preview and free camera pivot

Automatic geometry streaming selects nearby root cells as the camera pans and zooms, with at most 8 resident pages, 24 million instanced triangles, 60,000 placements and 384 page-mesh groups. Distant views use the existing overview subset; nearby views replace it with bounded detail pages (no duplicate overview instances). The optional underground candidate checkbox is a diagnostic overlay of unresolved candidate pages, not an activation decision. Manual cell/page selection stops automatic mode. Free pivot disables terrain snapping on orbit, permits negative pitch, and supports Shift+wheel, PageUp/PageDown on the canvas, vertical buttons or direct Z entry. These are orthographic navigation controls, not first-person physics. Root-cell selection is not true frustum culling or full-world simultaneous detail. No geometry or heights modified.

## EQ-014A: facility candidates

Add `--facilities` to the underground_pages builder (use the original primary library as input). Includes name-matched caves, tunnels, mining galleries, Ecolabs and testing/research stations even if they did not overlap an opening. Groups by actor, facility identifier and exact serialized version prefix; flagged variants and ambiguous links are isolated. `facility_report.json` includes unavailable packages. The facility selector displays isolated candidate pages within existing GPU budgets, not proven complete or active interiors. Primary package copies are only reachable through facility selection, avoiding duplicate automatic world instances. No source data is modified; no new extraction.

## EQ-014B: first-person diagnostic walker

Use Walk on surface (view centre) or Walk from pivot (current free-view XYZ). WASD, mouse look, Shift sprint, Escape pauses pointer lock; click the canvas to resume. Exit walking restores orthographic view. Respawn returns to initial feet. Perspective uses 70-degree vertical field of view; eye height 1.7 m. Gravity and floor rays follow current displayed terrain triangles including visibility clipping and optional currently resident mesh triangles; local mesh BVHs are lazy. Three-height wall ray probes are approximate, not swept capsule collision, and no ceiling/jump or native Unreal collision validation is implemented. Physics pauses during planned page loading and without mouse lock. Runaway falls are reported instead of hidden by a safety plane. Terrain detail, registration, streaming omissions, and unresolved variants limit all results; this is not a validated EQEmulator collision export.

## EQ-014D: local bounds streaming and world probe

Build a local index with `python3 -m tools.unreal.local_world_probe PAGE_DIR NEW_INDEX.json --authorized`. Start the viewer with `--spatial-index NEW_INDEX.json --scene-index SCENE.json` alongside the existing terrain, visibility and page inputs. The index is tied to the page index SHA-256; it uses transformed mesh AABBs and 128 m XY occupancy bins. Oversized bounds use conservative page-level fallback. Local streaming selects nearby actual page bounds, retaining existing draw/memory budgets and explicit candidate opt-in. Distant overview and isolated facility mode are unchanged. Inspect current position or press P while walking; export JSON after releasing mouse lock. The probe compares native nearest sample and raw visibility value, lists nearby page bounds and resident/selected status, and inventories nearby root dependencies separately. Manual page residency is not inferred. No full-resolution local terrain, exact mesh picking, automatic activation, new geometry export or terrain modification is implemented.

## EQ-015A: geometry completeness audit

`python3 -m tools.unreal.geometry_completeness --assemblies ASSEMBLIES --sources SOURCES --instances INSTANCES --local LOCAL --mesh-library LIBRARY --scene SCENE.json --focus X Y --radius 1536 --output NEW.json --authorized`

Replays the unchanged transform acceptance logic against previous local summaries, records exact component failures, mesh library errors and geometry-like non-static-mesh exports. Root-proximity and geological name filters are leads, not verified overlap or runtime activation. No extraction, geometry alteration or new transform acceptance. All diagnostic reports stay local.

## EQ-015C: block-local landscape height audit

`audit-block-heightmaps <authorized-paks> <EGame> <landscape-package-inspection.json> <new-report.json> --authorized [mappings.usmap]`

Uses the existing atlas rectangle and Heightfield.Decode checks for one- and two-subsection components, without assigning artificial world-grid coordinates. Reports actual native sample ranges, root transform properties, parser and serialized section bases and exact DataLayer allocation counts. Duplicate subsection height disagreement, unsupported texture layout and missing payloads are reported. No raw asset payload is written; no runtime registration, inter-component seams or visibility masks are verified. Original grid input retains its previous semantics.

## EQ-015D: block landscape section and seam validation

Rerun `audit-block-heightmaps` to a new report path. Each block-local component is checked against its declared root and parser section base. Explicit relative translations must agree; omitted zero translations remain labelled provisional. Adjacent equal-resolution components under the same root are compared using their decoded edge heights, without averaging or modifying them. Duplicate section keys are reported and excluded from edge pairing. This is a diagnostic of parser section coordinates, not proof that every expected neighbor or runtime variant is present; `shared_heights_validated` remains false pending full topology/registration validation. Existing grid audit results retain their original meaning.

## EQ-015E: block-local visibility candidates

`decode-block-visibility <authorized-paks> <EGame> <block-heightmap-audit.json> <new-report.json> --authorized [mappings.usmap]`

Reads only exact DataLayer allocations with existing BGRA8 checks. Two-subsection masks require the serialized UV stride to match the stored subsection dimension, and duplicate mask edges must agree before collapse. Output retains exact component path and section base, not atlas-derived world cells. The original world-grid decoder remains single-subsection only. No triangle omission, world registration, threshold verification or cross-component mask seam verification is performed. A failed mask is reported rather than substituted.

## EQ-016A: provisional block landscape registration plan

Run `python3 -m tools.unreal.block_landscape_registration --audit SEAMS.json --visibility MASKS.json --scene SCENE.json --focus X Y --radius 512 --output NEW.json --authorized`. Matches exact package dependencies, validates component/root transforms and mask identities, calculates conservative bounds in the existing provisional viewer coordinates. Incomplete templates withheld entirely; nonprimary links are separate candidates. No geometry exported or rendered, no runtime activation resolved.

## EQ-016B: focused block landscape preview

`prepare-block-height-samples <authorized-paks> <EGame> <landscape-package-inspection.json> <new-local-samples.json> --authorized [mappings.usmap]` retains decoded row-major little-endian 16-bit elevation samples in the local report. Do not commit source samples or generated page libraries. `python3 -m tools.unreal.block_landscape_pages --samples SAMPLES.json --visibility MASKS.json --registration REGISTRATION.json --world-pages EXISTING --output NEW --authorized` adds primary landscape candidates from the registration focus only, as opt-in candidate pages, preserving existing pages by hardlink. `--all-primary` expands to all accepted primary instances. Coarse step 3 (step 1 for 32-sample components), threshold 128 with any-sample omission are provisional preview choices. The base terrain is unchanged, so overlapping terrain can remain; runtime activation, native collision and mask threshold are not verified. Rebuild the local spatial index for the new library before viewing.

## EQ-016D: full primary landscape coverage

Rebuild from the original `world014a_pages` using `block_landscape_pages --all-primary --step 3` with the existing sample, visibility and registration reports. Do not append to the focused landscape page library. The coverage inventory reconciles all selected components against emitted and fully masked instances, records withheld variants/invalid templates, and rejects incomplete primary selection. Landscape streaming defaults on and exposes the nearby budget omission count. Far overview remains a subset; full detail streams locally. Runtime activation, four incomplete templates, alternate variants, mask threshold and native physics remain unresolved. Keep generated assets local and use only material you have permission to convert.

## EQ-016E: root-relative landscape section origin preview

Pass `--metadata ORIGINAL_INSPECTION.json --root-relative-preview` to the registration planner to test quarantined section-origin differences. Validates every component under each affected root against a uniform section-minus-relative-translation offset. When the actor has a serialized `LandscapeSectionOffset`, it must agree; absent offsets remain explicitly provisional, especially single-component omitted-zero cases. Uses root-relative positions directly, without shifting height samples or inventing translations. The page builder replays the same evidence from the registration report. Rebuild from original world pages and regenerate the spatial index. Existing strict mode is unchanged.

## EQ-017A: world points of interest

`python3 -m tools.unreal.world_poi_catalog --scene SCENE.json --assemblies ASSEMBLY_DIRECTORY --world-pages CURRENT_WORLD_LIBRARY --output NEW.json --authorized` scans existing assembly metadata (including resource packages without composed meshes), and computes facility centers from exact candidate page geometry bounds. Resource actors require explicit serialized root translation, direct ownership, no attachment or inherited template; unresolved records and named resource package class inventories are retained. Resource names are heuristic and runtime activation remains unknown. Start terrain viewer with `--poi-index NEW.json` and the same world library; filter facilities or resource actors and navigate to candidate locations. No geometry changes or spawn inference.

## EQ-017B: resource marker and system export inventory

Re-run `world_poi_catalog` with a new output path. It recognizes resource markers and StaticMeshActor candidates in explicitly SaguaroSeeds resource packages; the latter must have exact root mesh references, and all placement checks remain unchanged. Resource named package records now retain the full loaded export-type inventory, and broad resource/spawn/foliage/procedural class matches across scanned linked maps are listed in `resource_system_export_classes` and `resource_system_packages`. These are metadata discovery leads only, not verified resource type or runtime spawn positions. Unresolved candidates retain actor/root property names and serialized mesh evidence. No new source export is required.

## EQ-017C: typed resource data metadata inspection

`dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- inspect-resource-data "$PAKS" GAME_DuneAwakening POI017B.json NEW.json --authorized` selects exact ResourceNodeData-bearing map packages from EQ-017B and checks observed counts against the prior inventory. Reads tagged properties of ResourceNodeData and four related world classes with the bounded metadata walker; typed vectors, transforms and finite numeric values are retained, arrays are sampled at the existing 512-item limit, and opaque/truncated data is explicit. No raw payload extraction, recursive reference traversal, position inference or runtime resource availability claims. An object with zero tagged properties may contain unsupported native serialization; it is not evidence of zero resources. Keep reports local.

## EQ-017D: resource zone map inspection

Re-run `inspect-resource-data` with a fresh report filename. The typed metadata walker now traverses parsed `UScriptMap.Properties` key/value entries and `UScriptSet.Properties` elements, preserving parser types, counts, nested paths and the existing per-container and object traversal budgets. Strings are bounded previews. The original definition inspection remains unchanged. The report describes parser-visible entries, not guaranteed effective runtime maps (removed/inherited entries or unsupported fields may not be represented). No raw serialization or automatic resource placement inference.

## EQ-017E: compact resource point decoder

`dotnet run --project tools/unreal/UnrealInterchange.csproj --no-build -- decode-resource-points "$PAKS" GAME_DuneAwakening POI017B.json NEW.json --authorized` follows the observed m_Zones/Groups/Clusters/Points structure directly, without the generic walker depth or item limits. Exact parsed name keys, center vectors, cluster scores, point locations, enum names and quaternion components are retained. Safety limits reject oversized objects rather than silently truncating; a failed object emits no partial points and includes an error. One zero-tagged-property object remains unresolved. Coordinates stay in the serialized native frame until registration is established. The report is local authorized data, not a runtime spawn registry.

## EQ-017F: resource registration audit and opt-in cluster navigation

Run `python3 -m tools.unreal.resource_registration --resources RESOURCES017E.json --scene SCENE.json --local LOCAL_ASSEMBLY_DIRECTORY --output NEW_AUDIT.json --authorized`. Compares centimeter and meter interpretations against exact package composed mesh origin bounds (XY, 25m margin), validates counts and retains exact root links with candidate transformed samples. To also generate an opt-in POI preview, pass `--base-poi POI017B.json --preview-poi NEW_POI.json`. Only primary candidate links and one actual source point per nonempty cluster are included in navigation, not all individual points; no additional coordinate offsets, resource type mapping, mesh spawning or runtime activation is inferred. Launch the viewer with the new POI file and its original page library. The provisional resource cluster filter shows the closest 250 matches when refreshed.

## EQ-018A: layered terrain surface walking

Walk on surface waits for the walking-focus stream selection, then casts a vertical ray from above the actual base and resident block landscape bounds. It selects the topmost actual triangle (rejects steep or absent surfaces) and ignores ordinary meshes for initial spawn. Landscape pages are classified as terrain colliders even if optional prop mesh collision is off. Respawn repeats the surface query for surface walks. Walk from pivot and ordinary gravity/step physics stay unchanged, preserving underground exploration. This does not resolve overlapping landscape ownership, missing geometry, or terrain pages omitted by budget.

## EQ-018B: vertical missing-geometry probe and facility inspection

The saved local probe now includes a full-height XY column of conservative indexed page bounds, including nonresident pages far below the current altitude, and actual highest triangle hits per resident mesh instance (up to 100 hits, with explicit truncation and mesh/page identities). Masked base terrain is reported separately. The POI facility selector offers an isolated geometry inspection at its recovered bounds center. Restart the viewer to load new server and client code; existing page and spatial indexes are unchanged. This is a diagnostic, not a claim that all underlying facility geometry or variants have been recovered.

## EQ-018C: default facility and underground streaming

Candidate geometry is enabled by default. At local zoom and walking scale, indexed candidate detail receives an independent budget (12 pages, 12 million draw triangles, 30,000 placements, 384 mesh groups). Selection uses XY distance, not a vertical cutoff, and attempts to stream all indexed pages of a nearby facility group together. Oversized groups remain partial with explicit omission counters. Primary geometry and block landscapes retain their existing separate budgets. No duplicate facility-only primary copies are introduced. Runtime variant activation is still unverified; this is a completeness-oriented local preview, not proof of final geometry completeness. Restart the viewer and hard refresh; no page regeneration is needed.

## EQ-018D: supplemental composed world geometry

Build a fresh library from the current world pages with `python3 -m tools.unreal.supplemental_pages --scene SCENE.json --local LOCAL_DIR --world-pages OLD_DIR --output NEW_DIR --authorized`. Includes composed nonprimary base/visual/unclassified links with positive placement counts, excluding explicit collision/LOD roles and already paged assemblies; preserves original pages and mesh files by hardlink. Every selected source placement is accounted for as paged, missing mesh, rejected transform or budget omission. Additional geometry is partitioned by 256m placement-origin bins. Optional `--base-poi OLD.json --output-poi NEW.json` validates and rebinds POIs to the new library while preserving the existing facility pages. Regenerate the spatial index. Additional assemblies and vegetation have separate bounded streaming pools; omissions are reported. Variants can overlap and skipped packages/failed component decoding remain unresolved. Keep generated data local.

## EQ-018E: structural spawn fallback and reversible mesh inspection

When no visible terrain intersects the spawn XY, Walk on surface may use an actual structural triangle between 2m above and 50m below the pivot (mesh collision enabled). Failed or steep spawns exit walking and restore the camera. The local probe lists intersecting mesh references and can temporarily hide a selected page/mesh group (all its instances) from rendering, collision and subsequent probes. Restore all meshes reverses this; no generated geometry or source data changes. Use to identify suspect caps/closure variants before choosing a permanent reconstruction rule. Existing libraries do not need rebuilding.

## EQ-018F: stationary perspective free look

Ctrl+left drag retains map orbit. Ctrl+right drag enters a persistent perspective camera at the current view-center/pivot plane position, then changes yaw and pitch without moving the eye. No gravity or collision is applied in this inspection mode. Wheel moves forward/back along the view direction, Shift+wheel moves vertically (finer steps), plain drag translates the eye. Ctrl+left or the Return to orbit view button exits perspective. Probes and local streaming use the actual eye position; walking can start at the eye minus 1.7m. Existing geometry is unchanged. Restart the viewer and hard refresh.

## EQ-018G: open Ecolab exploration preview

Supplemental pages explicitly named `BlockedEcolab` are excluded by default from automatic selection, rendering and walking collision. They remain in the immutable page library and can be enabled via Include blocked Ecolab variants. This is an open-station inspection preference, not a resolved source activation rule. It does not remove tarps, add missing geometry or establish which station variant is active in the original world. Restart the viewer and hard refresh; no regeneration needed.

## EQ-019C: mounted map inventory

`index-mounted-maps <authorized-paks> <EGame> <new-index.txt> --authorized` writes only actual mounted `.umap` paths, without loading map exports or extracting geometry. Use this index with `inspect-assemblies` for nested definitions rather than a biome-only list. Counts reflect mounted entries only, not inaccessible containers or runtime activation. Keep the generated inventory local. `test-mounted-map-index` verifies filtering and path normalization.

## EQ-019F: nested registration audit

`python3 -m tools.unreal.nested_registration --scene SCENE.json --blocks NESTED_BLOCKS.json --root-sources NESTED_ROOTS.json --local NESTED_LOCAL --output NEW.json --provisional --authorized` registers candidate child roots through exact parent package links, using zero origin for local nested roots and existing world-space top roots. It excludes explicit LOD/collision roles, reports cycles, rejected transforms, missing definition links and unreached actors. Variants and identity level-streaming transforms are unverified. Traversal is limited to supplied nested inspection; inspect further packages before claiming closure. No new pages or geometry are generated. Test: `python3 -m unittest discover -s tests -p test_nested_registration.py`.

## EQ-019G: isolated geological interior pages

`python3 -m tools.unreal.nested_interior_pages --registration NESTED.json --local NESTED_LOCAL --mesh-library NEW_MESHES --world-pages BASE --output NEW --authorized` adds separately selectable Geological 060/071/142 candidates with exact duplicate root transforms collapsed within a top actor and full provenance retained. Art, numbered art, cave, standard props and foliage layers only; no faction, gameplay or LOD layers. Existing pages and meshes are preserved by hardlink; new meshes get new IDs. New interior pages are facility-only, never added to world cells. Select Nested Geological in the facility dropdown. Existing viewer page budget applies; not a complete runtime scene. Optional `--base-poi OLD --output-poi NEW` rebinds existing POIs; regenerate spatial index. No automatic activation. Test: `python3 -m unittest discover -s tests -p test_nested_interior_pages.py`.

## EQ-019H: isolated facility-local streaming

`python3 -m tools.unreal.local_world_probe WORLD NEW_SPATIAL.json --base-spatial EXISTING_SPATIAL.json --authorized` reuses a hash-matched world index and adds a separate `facility_pages` bounds table for nested geological previews. Without `--base-spatial`, builds both indexes. Normal world bins remain unchanged. Facility pages are ranked from the current camera pivot, free-look eye or walking feet using transformed instance AABBs grouped into 8 m centre cells; 2 m focus quantization reduces churn, and nearby architecture precedes dressing in the same distance band. Existing page/triangle/mesh limits and variant isolation remain. Other facilities use available world bounds or original order; missing bounds are reported. Restart viewer with the new spatial index. No page regeneration. This is page-level locality, not guaranteed full nearby collision coverage or runtime activation.

## EQ-019I: isolated facility probe

The local probe includes the selected facility ID and reports all its pages, conservative region distances, column overlap and exact repeated mesh/transform groups (quaternion sign normalized). The browser annotates resident/planned/omitted page states. No duplicate geometry is automatically removed; near-coplanar overlaps and actual triangle gaps require further investigation. No rebuild required; restart viewer.

## EQ-019J: opt-in mirrored local composition

`assembly_local_batch ... --allow-parser-defaults --allow-mirrored --authorized` preserves nonzero signed component and instance scales, reports zero scales separately and retains the conservative nonuniform-parent rotation rejection. Existing default outputs remain unchanged. Signed local reports are provisional and must not be passed to legacy positive-scale-only page builders as if fully supported. Inspect actual instance-buffer status separately; missing or empty buffers must never be replaced with synthetic identity instances. Test: `python3 -m unittest discover -s tests -p test_assembly_local.py`.

## EQ-019K: mirrored interior pages

Re-register signed local composition with `nested_registration` before building pages so package counts match. `nested_interior_pages` now preserves nonzero signed scales in the geometry by reusing reflected local mesh variants and positive instance scales. Odd reflections reverse triangle winding. Metadata records the original mesh ID and reflection axes. The original library is immutable; existing renderer, collision and spatial index use the same positive-scale format. Optional repeatable `--extra-mesh-library` supplies newly required exports. Rebuild against the pre-interior base world and regenerate spatial/POI indexes. Empty instance buffers remain unresolved; activation remains provisional.

## EQ-019L: architecture-first isolated interior streaming

Nested `_Art`, numbered `_Art_NN`, and `_Cave_NN` pages within 64 m of the quantized XYZ focus are considered before props, foliage and other pages. The existing 8-page, 24-million drawn-triangle, 60,000-placement and 384-mesh-group limits are unchanged. Remaining pages use the existing distance ordering; unindexed pages retain fallback order. This is package-level classification, not a semantic guarantee that every mesh is structural. Only pages in the explicitly selected facility are eligible.

The facility status displays selected/nearby priority structure counts. The local probe's `viewer.facility_selection` records selection order, per-page distance and costs, priority flags, budget rejection reasons, and aggregate used/limit counts. Compare planned and resident IDs to distinguish budget omissions from loading issues. A selected page can still fail to load; a conservative bounds overlap does not prove a floor triangle exists. The vertical column still reports the highest hit per mesh instance. If structural pages themselves exhaust the budget, consider smaller spatially partitioned pages rather than raising limits.

Restart the viewer and hard refresh using the existing world019k library and spatial index. No extraction, page regeneration, geometry changes or variant activation changes are required. Run `node --test tests/test_terrain_stream.cjs tests/test_terrain_walk.cjs` and `python3 -m unittest discover -s tests -p 'test_local_world_probe*.py'`. Compare a fresh probe at the previous position; importer gaps and depth artifacts remain separate unresolved questions.

## EQ-019L: architecture-first isolated facility streaming

For nested Geological previews, the base geological layer, Art (including numbered layers) and Cave layers whose conservative XYZ region bounds are within 64 m of the quantized focus are considered before dressing. The shared hard limits remain 8 pages, 24 million drawn triangles, 60,000 placements and 384 mesh groups. A structural page that cannot fit is skipped with explicit budget reasons; the remaining budget can serve smaller pages. Unindexed pages keep their original fallback order, and other facilities retain their existing distance-based selection. This is not a guarantee that all structural pages fit, nor proof of triangle coverage.

The isolated facility status reports nearby priority structure resident and selected counts. Save a probe to inspect `viewer.facility_selection` (page priority, region distance, selection, budget reasons, limits and usage) alongside the resident page IDs and actual resident triangle intersections. The probe snapshots the facility selection before its HTTP request to avoid mixing a later camera plan with the captured page IDs. If nearby structural pages are omitted, distinguish streaming limits from missing imported geometry before revisiting importer transforms. Conservative bounds alone do not establish a floor intersection. No geometry is fabricated, no variant activation is changed, and no page or spatial-index rebuild is required. Restart the viewer and hard refresh. Tests: `node --test tests/test_terrain_stream.cjs tests/test_terrain_walk.cjs`.

## EQ-019M: full facility floor audit

Select an isolated facility and use **Find floor (all facility pages)**. This explicitly requests the local probe with `floor=1`; it reads every page in that facility, including omitted pages, processes unique mesh files individually and intersects a downward world-Z ray with actual transformed triangles at the probe XY. Bounds reject irrelevant instances; a nonuniform-scale inverse ray preserves distances in metres. Results include total hits and slope candidate counts, the closest 64 of each, page/mesh/placement/triangle IDs, signed world normal Z and per-page statistics. The browser annotates residency and hidden mesh groups. Unlike the older column probe, multiple intersections in one mesh instance are retained.

The slope threshold is absolute normal Z >= 0.65; two-sided hits can be ceilings, props or unsuitable surfaces, not proven walkable floor. The optional **View nearest floor candidate** control moves only the free-look camera to 1.7 m above the sampled candidate, not the walking character. It does not force page residency. No result at one XY does not prove the entire facility lacks floor geometry; imported meshes only, no terrain or unimported sources. This explicit local request can take longer than a regular probe. Save probe JSON after completion. No geometry rebuild or budget increase. Restart viewer and hard refresh. Test: `python3 -m unittest discover -s tests -p 'test_facility_floor_audit.py'`.

## EQ-019O: nearby named floor surface search

Run from the repository root:

```bash
python3 -m tools.unreal.nearby_floor_search outputs/unreal/world019k_pages nested_geo_0002 --position 1948.345 540.019 59.332 --radius 24 --step 1 --vertical 20 --authorized
```

This local diagnostic scans floor/stairs/platform/walkway/plateau-named mesh placements in the selected isolated facility, regardless of rendering residency. It filters instance bounds, projects upward-facing triangles onto a local XY grid and calculates exact triangle elevations at the sampled points. The closest sampled surface per placement is ranked by distance to the original camera minus 1.7 m. Candidate camera positions are 1.7 m above the surface. Not a guarantee of clearance, walkability, activation, or complete floor inventory; no geometry or camera state is changed. Grid spacing can miss narrow surfaces. Regression tests: `python3 -m unittest discover -s tests -p 'test_nearby_floor_search.py'`.

## EQ-019Q: isolated placement render comparison

Select the facility, jump to the candidate camera coordinates, enter its page ID and zero-based page placement index, and click **Isolate instance**. **Look straight down** points the free-look camera along negative Z. Isolation fetches only the requested page and uploads the selected placement twice: original local vertices and instance transform, and CPU-transformed world vertices with an identity instance transform. Switch between GPU instance transform and CPU baked vertices without moving the camera. Both render orange, with normal terrain and other meshes excluded. Normal scene mode restores ordinary draws; Exit isolation releases the diagnostic buffers. Status gives mesh identity, residency/hidden state at load, center-pixel RGBA and GL error code. A center pixel is only a sampled pixel, not proof of complete rasterization. The comparison still shares projection, shader and WebGL draw code; it isolates the nonidentity instance transform and surrounding scene, not every possible GPU issue. No changes to source geometry, page budgets or collision. Browser runtime verification is required.

## EQ-019U: all linked geological landscapes and indoor walking

Collect only non-LOD/non-collision geological geometry-layer packages with LandscapeComponent exports from the local assembly inventory and the nested registration graph. Inspect the exact package paths with `inspect-landscape-packages`, then run `prepare-block-height-samples` and `decode-block-visibility`. Use `python3 -m tools.unreal.nested_landscape_pages --samples SAMPLES.json --visibility MASKS.json --registration NESTED.json --world-pages PRE_LANDSCAPE_WORLD --output NEW_WORLD --all-facilities --base-poi OLD_POI.json --output-poi NEW_POI.json --authorized`. The builder matches actor, definition and root position, reuses each decoded component mesh across linked facility roots, and keeps facility pages isolated. Facilities without linked reports are listed as skipped; invalid templates stop the build rather than generating guessed terrain. Rebuild the spatial index against the new library. Existing static geometry is unchanged.

The isolated viewer now reserves a separate bounded nested landscape pool (12 pages, 2 million draw triangles, 1,024 placements, 192 mesh groups); architecture retains its previous 8-page/24-million/60,000/384 limits. The facility status reports native landscape residency separately. `Walk on surface` in isolated facility mode searches a 12 m downward segment from approximately the current eye position for slope-compatible resident terrain or structural triangles, never the exterior world surface. Nested landscape remains collidable with optional mesh colliders disabled. This is diagnostic walking, not verified native physics; clearance, activation, rendering artifacts and any remaining streaming omissions require local validation. Tests: `python3 -m unittest discover -s tests -p test_nested_landscape_pages.py` and `node --test tests/test_terrain_stream.cjs tests/test_terrain_walk.cjs`.

## EQ-019W: facility destinations and automatic nearby interiors

Find destination / Facilities now merges the current world facility index with the optional POI catalog. Nested facilities missing from older POI catalogs are included; current page IDs override stale POI lists. Visit destination selects the available interior candidate in free-look at its catalog position; Go to world location returns to normal streaming at the registered root. Neither is a verified native entrance or a guaranteed walking spawn. Empty facilities remain labeled location only.

Normal world streaming can include one nearby nested interior using actual 3D indexed page regions (12 m entry / 32 m retention). Competing nearby candidates are withheld rather than automatically combined. This is a provisional additional local streaming pool, not runtime variant activation. Existing facility isolation remains available for diagnostics. Explicit indoor surface walking uses the selected facility page set. No new source geometry is imported by this viewer change.

Audit remaining registered name-matched facility links locally using `python3 -m tools.unreal.facility_coverage --scene SCENE.json --registration NESTED.json --world-pages WORLD --output NEW.json --authorized`. The audit lists exact registered package links with no indexed facility pages. Page presence does not prove every package mesh was imported; names are discovery leads, not an exhaustive inventory of native entrances. Keep all reports local. Restart the viewer and hard refresh; no page regeneration required. Run `node --test tests/test_terrain_stream.cjs tests/test_terrain_walk.cjs`.
