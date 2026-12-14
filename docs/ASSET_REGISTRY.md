# AL-001 — Central asset registry (initial increment)

Register an individual grouped model from Asset library / Imported assets / model inspector using Register shared asset. Registered assets lists explicitly registered entries and opens their existing source inspector. Source kits and project output assignments are unchanged.

Local metadata: assets/registry.json, schema ai3d.asset_registry.v1. IDs derive from the kit ID and sorted source paths; registration is idempotent for the same source group. Overlapping source variants cannot be registered under another identity. Entries have an initial revision of 1, shared scope, inferred category and review_required license status. These are metadata references, not immutable published revisions or proof of redistribution rights.

## Acceptance
- Build and run Studio; open Asset library and verify imported kits and pipeline outputs still work.
- Inspect a model, register it, and verify it appears in Registered assets.
- Register the same model again; count and identity should remain unchanged.
- Open Inspect source and restart Studio to confirm persistence.
- Verify source files remain unchanged and no upload occurs.
- Run native tests and TypeScript build before marking accepted.

## Boundaries
Project-scoped ownership, generated output registration, editable metadata, materials and animations, dependency graph, immutable revision storage, prefab composition and publishing are subsequent increments. No asset is approved or published by registration. Back up registry and source kits together. Desktop acceptance pending.
