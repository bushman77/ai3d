"""Run with Blender --background --python-exit-code 1 --python ... -- input.glb output.blend."""
import sys
from pathlib import Path
import bpy

src, dst = map(lambda x: Path(x).expanduser().resolve(), sys.argv[sys.argv.index("--")+1:])
if not src.is_file() or src.suffix.lower() != ".glb":
    raise ValueError("Expected existing GLB")
if dst.exists() or dst.suffix.lower() != ".blend":
    raise ValueError("Expected new .blend path")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.unit_settings.system = "METRIC"
bpy.context.scene.unit_settings.scale_length = 1
bpy.ops.import_scene.gltf(filepath=str(src))
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not meshes:
    raise RuntimeError("No imported mesh")
points = [o.matrix_world @ v.co for o in meshes for v in o.data.vertices]
for o in meshes:
    o.data.calc_loop_triangles()
print("Imported mesh objects:", len(meshes))
print("Triangles:", sum(len(o.data.loop_triangles) for o in meshes))
print("Blender metre bounds:", [min(v[i] for v in points) for i in range(3)],
      [max(v[i] for v in points) for i in range(3)])
bpy.ops.wm.save_as_mainfile(filepath=str(dst))
