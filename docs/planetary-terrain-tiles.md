# Planetary terrain tile selection

The Earth globe's existing cube-sphere coordinates remain canonical. World → Adjacent tiles steps across shared edges (face-relative rows/columns, not compass directions). Selection switches to all terrain, centers the globe and allows Open selected zone. Zone → Register terrain tile verifies the selected source elevation pack and stores a separate draft under the imported world's zones/terrain_tiles directory. World → Saved terrain tiles reopens selections. Original Continental Gateway regional draft is unchanged.

Each tile draft stores body ID, terrain revision, cube face, level, row/column and source detail level. Re-registration is idempotent; stale revisions are reported, not overwritten. Drafts are not release manifests and do not grant player access.

The globe's geographic tile mesh is a coarse preview, including virtual subdivisions without extra detail. It is not equivalent to the 16 km regional DEM scene. Before SpaceNova commissions adjacent terrain, author/import high-resolution elevation data for a shared geographic frame, align boundaries and datum, validate traversable seams and resource distribution, and publish content through the existing versioned release pipeline. No SpaceNova terrain or collision changes are made in this increment.
