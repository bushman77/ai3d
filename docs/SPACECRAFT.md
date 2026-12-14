# SC-001 spacecraft design workspace

Project-owned JSON specifications in the active project's spacecraft directory. Create New prefills SunRacer for an empty SpaceNova project; runtime ID spacenova is retained. Save explicitly, reopen and edit. Components uses the shared imported inventory; Generators is a clearly marked future integration. No mesh, AI plan, generator execution or publishing yet.

Acceptance: npm run build; cargo test spacecraft; open SpaceNova, create and save SunRacer, restart, reopen and edit; verify project isolation and duplicate rejection.

## SC-002D — native scout preview

Open a saved design, choose Generate preview. Original Three.js loft, swept wings, canopy, configurable engines, named sockets and PBR materials are exported as a local GLB beside the design. The interactive view regenerates the same deterministic geometry. No third-party source assets, AI inference, collision certification, material baking, LODs or publishing. Preview may be overwritten explicitly by regeneration. Test build, save, generate, orbit, verify GLB in Blender. Engine count currently 1–16.

## Delete an old spacecraft design

In Spacecraft → Designs, use Delete design on the selected card and confirm permanent deletion. Studio removes only the active project's exact design JSON and optional generated preview GLB. Shared component kits, other designs and installed/published runtime artifacts remain untouched. The operation validates project ownership and design identity, rejects unsafe preview paths, and is serialized with design and preview saves. A missing preview is allowed. The freed design and runtime IDs may be reused. If deletion fails after removing the regenerable preview, the design remains available for regeneration. This is not an unpublish action or a recoverable archive.
