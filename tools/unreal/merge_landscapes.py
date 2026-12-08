"""Combine inspected landscape metadata using signed package-name candidates.
The native adapter must independently validate root placement against tile indices.
"""
import argparse
import json
import re
from pathlib import Path


def merge(native, extra):
    if native["schema"]!="ai3d.unreal-landscape-inspection.v1" or extra["schema"]!="ai3d.unreal-landscape-package-inspection.v1":
        raise ValueError("Unexpected landscape inspection schemas")
    if native["engine"]!=extra["engine"]:
        raise ValueError("Engine mismatch")
    levels=[]
    seen=set()
    for report in (native,extra):
        if report["summary"]["status"]!="native_component_references_found":
            raise ValueError("Incomplete landscape report")
        for row in report["levels"]:
            if not row["complete"] or not row["landscape_components"] or row["heightmap_references_resolved"]!=row["landscape_components"]:
                raise ValueError("Incomplete tile: "+row["package"])
            match=re.search(r"_x(-?\d+)_y(-?\d+)\.umap$",row["package"],re.I)
            if not match:
                raise ValueError("No signed tile coordinate in "+row["package"])
            x,y=map(int,match.groups())
            if report is native and (x,y)!=(row["x"],row["y"]):
                raise ValueError("Original tile coordinate mismatch")
            if (x,y) in seen:
                raise ValueError("Duplicate tile coordinate")
            seen.add((x,y))
            levels.append(dict(row,x=x,y=y))
    lo_x=min(x for x,y in seen);lo_y=min(y for x,y in seen)
    w=max(x for x,y in seen)-lo_x+1;h=max(y for x,y in seen)-lo_y+1
    if (0,0) not in seen or w*h>256:
        raise ValueError("Unsupported sparse grid")
    return dict(schema="ai3d.unreal-landscape-sparse-inspection.v1",engine=native["engine"],
        width=w,height=h,min_x=lo_x,min_y=lo_y,levels=levels,
        summary=dict(status="native_component_references_found",expected_levels=len(levels)),
        coordinate_status="package_name_candidates_not_verified_root_registration")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("native",type=Path);p.add_argument("extra",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args()
    data=merge(json.loads(a.native.read_text()),json.loads(a.extra.read_text()))
    with a.output.open("x") as f:json.dump(data,f,indent=2)
    print(f"{len(data['levels'])} tiles; bounding grid {data['width']} x {data['height']}; root registration pending")


if __name__=="__main__":main()
