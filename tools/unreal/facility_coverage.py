"""Audit registered facility-like package links against locally indexed facility pages.

Names identify discovery candidates only. No activation or entrance inference.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from .facility_catalog import family
from .nested_registration import eligible
from .world_scene_pages import load, require, write

def audit(scene,registration,index):
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1","Invalid scene")
    require(registration["schema"]=="ai3d.nested-world-registration.v1","Invalid registration")
    require(index["schema"]=="ai3d.world-preview-pages.v1","Invalid page index")
    groups=index.get("facilities",[])
    pages=index["pages"]
    records=[]
    def inspect(row,deps,scope):
        matching=[g for g in groups if g["actor"]==row["actor"] and g["definition"]==row["definition"] and g["root_position_m"]==row["position_m"]]
        for dep in deps:
            name=family(dep["package"])
            if not name or not eligible(dep["roles"]):continue
            linked=[g for g in matching if any(p["package"]==dep["package"] for p in g["packages"])]
            ids=sorted({pid for g in linked for pid in g["page_ids"] if pid in pages})
            status="facility_has_pages" if ids else "no_facility_pages"
            records.append(dict(scope=scope,family=name,actor=row["actor"],definition=row["definition"],position_m=row["position_m"],package=dep["package"],source_placements=dep.get("placements",0),local_report_available=bool(dep.get("local_file")),facility_ids=[g["id"] for g in linked],status=status))
    for cell in scene["cells"]:
        for row in cell["roots"]:
            inspect(row,scene["definitions"].get(row["definition"],{}).get("packages",[]),"world")
    for row in registration["records"]:inspect(row,row["packages"],"nested")
    unique={json.dumps(r,sort_keys=True):r for r in records}
    records=list(unique.values())
    summary=dict(indexed_facilities=len(groups),facilities_with_pages=sum(bool(g["page_ids"]) for g in groups),
        facilities_without_pages=sum(not g["page_ids"] for g in groups),named_package_links=len(records),
        by_status=dict(Counter(r["status"] for r in records)),missing_packages=sorted({r["package"] for r in records if r["status"]=="no_facility_pages"}))
    return dict(schema="ai3d.facility-coverage.v1",summary=summary,records=records,
        caveats=["Name-based discovery candidates only.","Facility page presence is not proof of package completeness, native entrance connectivity or runtime activation."])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("scene","registration","world-pages","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args();result=audit(load(a.scene),load(a.registration),load(a.world_pages/"index.json"))
    write(a.output,result);print(json.dumps(result["summary"],indent=2))
if __name__=="__main__":main()
