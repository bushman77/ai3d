# IE-001 — Industrial Equipment designer

Status: first implementation, local preview only. Open an existing game project
(e.g. SpaceNova), then choose **Industrial Equipment** in Studio. Create a design,
choose refinery, research bench, fabricator, equipment locker or Territorial Claim, edit its
dimensions, colour and front interaction anchor, save, and generate a local GLB.
The viewport uses orbit controls and shows the conservative collider in amber
and interaction point/range in green. The deterministic primitive models are
blockouts, not finished production art.

## Data boundary

Project-local `industrial/<id>.json` uses schema
`ai3d.industrial_design.v1`. Design and runtime identifiers are stable,
facility kind is immutable after creation, paths are constrained to the active
project and writes are atomic. No SpaceNova-specific project is hardcoded.

Coordinates are metres, X width, Y up, Z depth, floor-centre origin, front +Z.
The first collider is a box covering the full model envelope. Interaction
position and radius are authoring metadata, not permission to operate a machine.

Generate produces `<id>.preview.glb` plus `<id>.preview-manifest.json`.
The frontend reimports the GLB and checks its bounds against the envelope;
native code checks the GLB header and records SHA-256, byte length, design
digest, facility kind, collider and interaction anchor. The manifest is explicitly
uncommissioned. The two files are individually atomic; readers must verify
digests against the current design and bytes, never trust file existence.

SpaceNova owns recipes, power, skill, technology, permissions, world collision
commissioning and gameplay settlement. AI3D owns geometry and local metadata.
No publishing, game registry or SpaceNova runtime code is changed here.

## Next slices

- Modular kit component assembly and asset library filtering for industrial roles.
- Multiple interaction anchors, explicit collider editing and animation states.
- Preview reopen/currency inspection, native artifact revalidation and export
  budgets using the established runtime-manifest approach.
- World placement into a compiled Continental Gateway scene, server collision
  and route verification; then a separately approved publishing contract.
- Personal equipment and natural resource designers.

## Verification

Run `npm run build` and `cargo test --manifest-path src-tauri/Cargo.toml`
from apps/studio. Test create/save/reopen, orbit, edits, invalid anchors,
duplicate runtime IDs and GLB generation. Confirm the generated manifest
is uncommissioned and the GLB opens in Blender. Verify existing spacecraft
and project views are unchanged. Native tests accompany the persistence
layer; local UI and native build execution are pending.

## IE-002 — Territorial Claim (Deed) preset

Choose **+ Territorial Claim** from the design list or choose **Territorial Claim (Deed)** as the equipment type on a new design. Changing an unsaved type loads that type's preset, replacing the previous draft settings. Existing saved types remain immutable. The dedicated preset is a 0.65 × 1.25 × 0.55 m outdoor pedestal with a bolted ground mount, narrow service column, status strip and angled rugged touchscreen. It is a weather-sealed *visual design*, not a tested physical weatherproofing standard. Use **Update preview** for unsaved dimensional/colour changes. The green ring describes player interaction range, not the land claim boundary. Claim size, ownership, permissions and placement validation remain server-owned and unimplemented by this change. The manifest continues to use the existing facility_kind field with value territorial_claim. No publication or runtime commissioning.

## IE-003 — Standalone asset export

From any industrial design, select **Export GLB + metadata…**. Saving is optional for export. Studio
builds and reimports the model at its authored scale, checks the envelope, opens
a native folder chooser and writes a new asset folder inside the selected
location. The existing **Generate local GLB** button remains a project-local
preview operation and is not required before export. Cancelling the folder picker
writes nothing. Existing export folders are preserved; repeated exports create
numbered sibling folders. No target game, repository, executable or game registry
is required or modified.

The standalone folder contains `<runtime-id>.glb` and `<runtime-id>.asset.json`
(schema `ai3d.asset_export.v1`). The latter records the model filename, name,
asset ID, equipment classification, format, byte size, SHA-256, source design
digest, metre/axis convention, box collider and interaction anchor. It contains
no project storage path or game-specific configuration. The metadata is written
last; an incomplete folder without it is not a completed export. GLB resources
must be self-contained. World placement remains unvalidated.

This is the first format adapter. GLB is appropriate for standalone equipment;
EQG remains a compiled world/zone format in the World Editor. OBJ, FBX, separate
glTF, a centralized multi-format Export Center, and prompt-driven industrial
generation remain future work. Native tests cover export, repeated exports, unsaved drafts, invalid designs, external URIs and metadata. Desktop acceptance: select a custom
folder, inspect both files, open the GLB in an independent viewer, cancel an
export, repeat the export and confirm previous bytes are unchanged.

## UI-011 — Simplified workflow

The primary sidebar has six destinations: Home, Projects, Create, Library,
Export and System. Existing designer screens remain reachable via their group
landing pages. Equipment (the existing industrial designer) is under Create. The editor's main action
bar appears above the viewport; the local preview cache is an advanced option.
Export directly from a valid draft without creating or updating a project design.
The native command checks the active project and validates the supplied design
and bytes, independently of saved state. Browser generation has a 45-second
failure timeout; native folder selection has no timeout. Progress and errors
are visible beside the top toolbar. This change does not add AI prompt-based
geometry generation. Desktop dialog and end-to-end export still require manual
verification.

## UI-012 — Generalized creation categories

Create now offers Characters, Vehicles, Equipment, Structures and Worlds.
Vehicles contains the existing Spacecraft editor; Structures contains the
existing Architecture and Stations editors. Equipment is the user-visible
name of the existing industrial editor. Its project storage, schemas, native
commands and export format are unchanged. Territorial Claim is a selectable
preset within Create New rather than a dedicated creation shortcut. New asset
types belong inside a suitable workflow, not in the primary navigation.
Prompt-based equipment generation and additional vehicle workflows are not
implemented by this change. Navigation tests cover the category hierarchy,
editor reachability and breadcrumbs. Native GUI verification remains pending.

## IE-004 — Prompt-driven Equipment

Create New starts with an empty custom design, not a refinery. Enter a natural-language object description and click Generate 3D model. The assigned local reasoning model in Model Hub produces a bounded list of colored, positioned, rotated primitives (box, cylinder, sphere, cone). Native validation rejects invalid or out-of-envelope parts; no generated code is executed. Successful plans update the viewport and can be saved or exported as standalone GLB and metadata. Existing presets remain optional and legacy saved designs deserialize unchanged. Refinement sends the existing generated plan and the new instruction. Model failures are visible and never silently replaced by a preset. This first prompt pipeline is procedural blockout generation, not image-to-3D, textured mesh generation, rigging, or modular library assembly. Model output and GUI end-to-end verification remain pending.

### IE-004A — Geometry fitting

Before validating a generated plan, calculate the conservative rotated bounds of every part. Translate the entire assembly to the floor-centred origin and uniformly shrink only when necessary to fit its declared dimensions. Relative positions, proportions and rotations are preserved; the collision envelope remains the requested size. Invalid parts and fits requiring more than a 4:1 reduction are rejected. Saved designs and export validation still enforce the same bounds. The requested dimensions are an envelope, not a guarantee that the visible model fills every axis. Regression tests cover the pedestal-height overflow, rotated touchscreen, and invalid or extreme assemblies.

## IE-005 — Reviewed image-to-mesh equipment generation

The primary Equipment workflow is now Generate concept image (assigned Qwen Image recipe), review the image, and Build 3D mesh (assigned Hunyuan3D-2mini recipe, background cutout and Blender prepaint reduction to 40,000 target triangles). Both stages use the existing Linux systemd resource governor and workspace generation lock; they are mutually exclusive with managed character and reasoning operations. The first implementation is single-view, untextured geometry, not a fully textured game asset. Use the physical dimension fields to define the maximum envelope; the reconstructed geometry is uniformly scaled and floor-centred without stretching. The original concept and reduced mesh are stored by SHA-256 within project-local industrial/media, and a saved design references these immutable files. Existing blockout designs remain supported. Export uses the generated mesh rather than regenerating primitives, with the existing folder picker and metadata. The optional reasoning blockout workflow remains under Advanced. Linux only; the existing character Job Manager does not display these direct operations, and manual cancellation from the equipment editor is not implemented. End-to-end local inference still requires verification.

## IE-006 — Concept-guided equipment texturing

Open an existing saved image-to-mesh design, or reconstruct a new one, then
select **Apply textures**. The worker uses the exact concept and original
reduced mesh referenced by that design (not a newly generated concept or a
previous painted result). It cuts out the background and runs the existing
Paint3D texture backend with its prop preset, fast quality, two views and
1024-pixel textures. It does not rerun Qwen or Hunyuan shape inference. The
existing resource governor and workspace inference lock are used. Paint3D and
cutout runtimes must already be configured; no automatic installation or model
assignment is performed (the Paint3D recipe is runtime-managed).

The result is validated for embedded UV/base-colour textures and stored as
a new immutable media file. The original concept and mesh stay unchanged.
The design's optional textured_mesh_sha256 selects the painted result.
Reopening a saved design restores its textured mesh. Export reimports the
GLB and checks that textures survive; it retains the existing folder picker
and asset metadata. Regenerating geometry clears the painted-result reference;
repainting always starts from the original geometry. Existing saved designs
without this new field remain compatible. Save before upgrading Studio to
retain the current unsaved draft. The first pass provides base-colour
appearance; faithful unseen surfaces, PBR roughness/metallic/normal/emissive
maps, and final mesh optimization are not guaranteed. The 16 MiB GLB limit
still applies. Linux local Paint3D generation requires end-to-end testing.
