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

EQ scale is provisional, and the EQ Sage white-vertex-lighting workaround
is not yet automated. The generated fixture is original and can be reused.
