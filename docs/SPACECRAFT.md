# SC-001 spacecraft design workspace

Project-owned JSON specifications in the active project's spacecraft directory. Create New prefills SunRacer for an empty SpaceNova project; runtime ID spacenova is retained. Save explicitly, reopen and edit. Components uses the shared imported inventory; Generators is a clearly marked future integration. No mesh, AI plan, generator execution or publishing yet.

Acceptance: npm run build; cargo test spacecraft; open SpaceNova, create and save SunRacer, restart, reopen and edit; verify project isolation and duplicate rejection.

## SC-002D — native scout preview

Open a saved design, choose Generate preview. Original Three.js loft, swept wings, canopy, configurable engines, named sockets and PBR materials are exported as a local GLB beside the design. The interactive view regenerates the same deterministic geometry. No third-party source assets, AI inference, collision certification, material baking, LODs or publishing. Preview may be overwritten explicitly by regeneration. Test build, save, generate, orbit, verify GLB in Blender. Engine count currently 1–16.
