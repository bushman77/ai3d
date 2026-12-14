# EQEmulator zone pipeline (EQ-002A)

This first milestone wraps the original two-triangle checkerboard experiment.
It requires Python 3.12, and for compilation, Wine and an extracted EQGZI
release. No Blender or AI models are required. The tested manual installation
was EQGZI release v1.9.3 (executable reports v1.9.2) with Wine 9.0.

From the AI3D repository:

    python3 -m ai3d eqemu generate --zone ai3d_test --width 100 --length 100
    python3 -m ai3d eqemu inspect outputs/eqemu/ai3d_test/ai3d_test.eqg --zone ai3d_test

The compiler directory defaults to ~/opt/eqemu-tools/eqgzi. Override with
--compiler or AI3D_EQGZI. Use --source-only to generate original OBJ, MTL,
PNG and material definitions without Wine. Dimensions are EQ coordinate
units, not calibrated metres. Outputs are local under outputs/eqemu/<zone>/;
existing outputs are never intentionally overwritten. Use a new zone or
--output-root to repeat a run.

The compiler adapter copies the installed tool into a temporary workspace
and does not overwrite its cache or out folders. Compilation checks both
the success message and the PFS archive contents, including filenames,
decompression, CRCs of filenames, TER/ZON signatures and PNG signature.
This is structural validation, not a complete semantic EQG decoder.

    python3 -m unittest discover -s tests -p test_eqemu.py -v

The tests use synthetic archive entries and do not require Wine. Client
rendering, server map and navigation, Blender scene conversion, coordinate
calibration and licensed asset integration are separate milestones.

## EQ-002B: Blender geometry diagnostic

    python3 -m ai3d eqemu export --scene path/to/scene.blend --zone gateway_test \
        --blender /path/to/blender --checkerboard --source-only

Omit --source-only to compile with EQGZI. The diagnostic exporter intentionally
replaces all materials with the checkerboard and exports evaluated visible mesh
instances at frame 1 as static triangles. It applies world transforms, explicit
(-Y,X,Z) orientation, inverse-transpose normals, mirrored winding correction,
and active UVs (planar fallback when absent). Default scale is a provisional
2 EQ units per Blender unit; use --scale to override. Cameras and lights are not
geometry. Animated doors are frozen and not usable as doors. Do not deploy this
as a production zone. Source geometry must be appropriately licensed.

    AI3D_BLENDER=/path/to/blender python3 -m unittest discover -s tests -p 'test_eqemu*.py' -v

Real material conversion, semantic archive geometry validation, client testing
and server integration remain pending.

## EQ-002C: diffuse material translation

    python3 -m ai3d eqemu export --scene path/to/scene.blend --zone gateway_diffuse \
        --materials --blender /path/to/blender

Use --source-only to inspect generated materials first. Supports direct
Principled base-color images, solid colors, explicit UV maps and static
POINT mapping nodes. Packed PNGs are preserved and other images exported
as PNG; unsupported base-color node graphs fail with a diagnostic rather
than silently substituting a texture. Normal/roughness/metallic/emission
and alpha are not translated, and transparency is exported opaque.
No general baking yet. Original scene files are not edited.

Archive inspection with --zone now reports EQGT v2 counts; compilation
requires matching triangle and material counts and all expected textures.
These checks are not full semantic validation or client rendering tests.

## EQ-003B: opt-in EQ Sage white vertex lighting

Use a separate preview directory to avoid stale EQ Sage GLB caches:

    mkdir -p ~/EQSage-terrain-lit
    python3 -m ai3d eqemu light outputs/eqemu/terrain_fixture/terrain_fixture.eqg \
        --zone terrain_fixture --output ~/EQSage-terrain-lit/terrain_fixture.eqg

Or pass --white-lighting to eqemu generate/export for new archives.
The default unmodified EQGZI output is retained for compatibility.
Only single-terrain placeables with no regions or lights are supported.
Repacking preserves all named payloads except the ZON lighting fields.
Existing nonwhite lighting is rejected. The compiled TER vertex count determines
lighting count, not the source mesh count. This is an EQ Sage preview workaround,
not confirmation of EverQuest client compatibility or real lighting simulation.

    python3 -m unittest discover -s tests -p 'test_eqemu*.py' -v


## WI-004B: Studio native regional preview compiler

The desktop World Editor now has an independent Rust native implementation of the existing EQGT v2/EQGZ v1/PFS format contract. Use Export → EQG in an open zone. It writes multi-material diffuse PNG static geometry with indexed vertices and flattened building/vegetation instances, in east/north/up metres. The existing Python CLI compiler is unchanged. For independent archive structure inspection, run `python3 -m ai3d eqemu inspect /path/to/continental_gateway.eqg --zone continental_gateway` (match the actual filename stem). Studio performs its own bounded packet, material, index and PFS round-trip checks before saving. See apps/studio/README.md for visual fidelity limitations and unpublished status. Shader references are from https://docs.eqemu.dev/client/eqgzi/shader-list/ (opaque/chroma/alpha). This is not proof of EQ client compatibility, gameplay collision validity or publishability.
