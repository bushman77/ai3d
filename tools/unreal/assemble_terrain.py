"""Blender background terrain assembler; validates before saving."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from terrain_manifest import load_manifest, boundaries, validate_seams, require


def main():
    args=sys.argv[sys.argv.index("--")+1:]
    require(len(args)==2 or (len(args)==3 and args[2]=="--preview"),"Expected manifest output [--preview]")
    manifest, dst = [Path(p).expanduser().resolve() for p in args[:2]]
    preview=len(args)==3
    report_path=dst.with_suffix(".json")
    require(dst.suffix==".blend" and not dst.exists() and not report_path.exists(),
            "Expected new .blend and report paths")
    tiles,w,h,tol=load_manifest(manifest,allow_preview=preview)
    excluded={(x,y) for y in range(h) for x in range(w)}-set(tiles)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system="METRIC"
    bpy.context.scene.unit_settings.scale_length=1
    sides={}
    count=verts=0
    lo=[float("inf")]*3
    hi=[-float("inf")]*3
    details=[]
    for (x,y),t in sorted(tiles.items()):
        before=set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(t["file"]))
        new=set(bpy.data.objects)-before
        meshes=[o for o in new if o.type=="MESH"]
        require(len(meshes)==1 and all(o.type in ("MESH","EMPTY") for o in new),
                f"Tile {(x,y)} must contain one static mesh")
        obj=meshes[0]
        bpy.context.view_layer.update()
        local=obj.matrix_world.copy()
        matrix=(Matrix.Translation(Vector(t["translation"])) @
                Euler(tuple(map(math.radians,t["rotation"])),"XYZ").to_matrix().to_4x4() @
                Matrix.Diagonal((*t["scale"],1)))
        obj.parent=None
        obj.matrix_world=matrix @ local
        obj.name=f"terrain_{x}_{y}"
        for empty in new-{obj}:
            bpy.data.objects.remove(empty,do_unlink=True)
        bpy.context.view_layer.update()
        obj.data.calc_loop_triangles()
        points=[tuple(obj.matrix_world @ v.co) for v in obj.data.vertices]
        tris=[tuple(t.vertices) for t in obj.data.loop_triangles]
        try:
            sides[x,y]=boundaries(points,tris,t["bounds"],tol)
        except ValueError as exc:
            raise ValueError(f"Tile {(x,y)}: {exc}") from exc
        count+=len(tris)
        verts+=len(points)
        for p in points:
            for i,v in enumerate(p):
                lo[i]=min(lo[i],v)
                hi[i]=max(hi[i],v)
        details.append({"x":x,"y":y,"vertices":len(points),"triangles":len(tris)})
    seams=validate_seams(sides,w,h,tol,excluded)
    report={"status":"partial_preview_seams_validated" if excluded else "seams_validated",
            "excluded_tiles":[{"x":x,"y":y} for x,y in sorted(excluded)],
            "tiles":len(tiles),"vertices":verts,"triangles":count,
            "bounds_min_m":lo,"bounds_max_m":hi,**seams,"tile_inventory":details}
    # Preserve separate tile objects; no welding, simplification or implicit offset.
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    with report_path.open("x") as f:
        json.dump(report,f,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k!="tile_inventory"},indent=2))


if __name__=="__main__":
    main()
