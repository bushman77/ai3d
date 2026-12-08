"""Name-based facility grouping for explicitly provisional inspection."""
from collections import defaultdict
from pathlib import Path
import re

# Prefer the last concrete facility identifier over a parent biome name.
PATTERN=re.compile(r"(?:mining[_ ]?gallery|testing[_ ]?station|research[_ ]?station|ecolab|cave|tunnel|laboratory|dungeon|shaft)[_-]*\d+[a-z]?(?=_|$)",re.I)
GENERIC=re.compile(r"(?:^|_)(testing[_ ]?station|research[_ ]?station|ecolab|cave|tunnel|laboratory|dungeon|mining[_ ]?gallery)(?=_|$)",re.I)
EXCLUDED=re.compile(r"(?:^|_)(?:foliage|lighting|light|audio|vfx|gameplay|contract|closed|encounters?|lod\d*|collision)(?:_|$)",re.I)
VARIANT=re.compile(r"(?:^|_)(?:deepdesert|closed|forgottenlab|deserters|sandflies|altarclosed|alt|variant\d*)(?:_|$)",re.I)
VERSION=re.compile(r"^(.*?\.Versions\[\d+\]\[\d+\])\.SubLevels\[\d+\]\[\d+\]\.Level\[\d+\]$")

def family(path):
    name=Path(path).stem
    if EXCLUDED.search(name):return None
    hits=list(PATTERN.finditer(name))
    if hits:return re.sub(r"[_ -]","",hits[-1].group()).lower()
    # A generic biome label alone is not a facility identity.
    hits=list(GENERIC.finditer(name))
    if hits and not re.search(r"_M_\d+|_S_\d+|_SD_\d+",name[hits[-1].end():],re.I):
        return re.sub(r"[_ -]","",hits[-1].group(1)).lower()
    return None

def catalog(scene,local):
    links=defaultdict(list)
    for link in local["links"]:
        if link["status"]=="unique_index_match" and len(link["indexed_matches"])==1:
            links[link["definition"],link["indexed_matches"][0]].append(dict(role=link["role"],fields=link["fields"],object_path=link["object_path"]))
    rows=[];groups={}
    for cell in scene["cells"]:
        for root in cell["roots"]:
            for dep in scene["definitions"].get(root["definition"],{}).get("packages",[]):
                key=family(dep["package"])
                if not key or not set(dep["roles"])<= {"base","visual","unclassified"}:continue
                refs=links[root["definition"],dep["package"]]
                versions={m[1] for link in refs for field in link["fields"] if (m:=VERSION.fullmatch(field))}
                # Ambiguous or non-version links are inspectable individually.
                isolated=len(versions)!=1 or VARIANT.search(Path(dep["package"]).stem) is not None
                version=next(iter(versions)) if len(versions)==1 else "unresolved"
                groupkey=(root["actor"],key,version,dep["package"] if isolated else "")
                if groupkey not in groups:
                    ident=f"f{len(groups)+1:04}"
                    groups[groupkey]=dict(id=ident,label=f"{key} · ({cell['x']},{cell['y']})"+(" · isolated variant" if isolated else ""),
                        root_position_m=root["position_m"],root_cell=[cell["x"],cell["y"]],version_field=version,
                        actor=root["actor"],definition=root["definition"],packages=[],page_ids=[],activation_resolved=False)
                g=groups[groupkey];g["packages"].append(dict(package=dep["package"],placements=dep["placements"],status=dep["status"]))
                rows.append(dict(actor=root["actor"],definition=root["definition"],root_position_m=root["position_m"],
                    package=dep["package"],local_file=dep["local_file"],dependency_links=refs,
                    facility_id=g["id"],primary_candidate=dep["primary_candidate"]))
    return rows,list(groups.values())
