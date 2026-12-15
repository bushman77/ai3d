# IE-001 — Industrial Equipment designer

Status: first implementation, local preview only. Open an existing game project
(e.g. SpaceNova), then choose **Industrial Equipment** in Studio. Create a design,
choose refinery, research bench, fabricator or equipment locker, edit its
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
