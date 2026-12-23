"""Rebuild only the head colour of a finished AI3D character, on its existing UVs."""
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import import_glb, join_meshes, reset_scene, script_args, select_only
from project import project
from retopo_bake import dilate_images, new_image


def main():
    home, output, *front = map(Path, script_args())
    reset_scene()
    high = join_meshes(import_glb(home / "05_painted.glb"), "Source")
    dilate_images(high)
    low = join_meshes(import_glb(home / "06_game.glb"), "Game")
    uv = low.data.uv_layers.active.name
    mat = low.active_material
    shader = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    original = shader.inputs["Base Color"].links[0].from_node.image
    size = original.size[0]
    if not size or size != original.size[1]:
        raise RuntimeError("Expected a square AI3D base color texture")

    # Bake back onto the exact atlas shared by 06 and 07. A new QuadriFlow
    # pass would change the topology and invalidate the existing skin.
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    bake = scene.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = .012 * max(high.dimensions)
    bake.max_ray_distance = 4 * bake.cage_extrusion
    bake.margin = max(16, size // 64)
    target = new_image("head_repair", size, (.5, .5, .5, 1.), False)
    nodes = mat.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = target
    nodes.active = tex
    select_only([high, low], active=low)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    views = [("front", front[0])] if front else []
    profile = front[1] if len(front) > 1 else None
    stats = project(low, views, target, uv, original_body=original, profile=profile)
    print("Head projection:", stats, flush=True)
    if front and not stats[0].get("head_detail_vertices"):
        raise RuntimeError("Cannot align the front view. Try --source paint.")
    target.filepath_raw = str(output)
    target.file_format = "PNG"
    target.save()


if __name__ == "__main__":
    main()
