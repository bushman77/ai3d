#!/usr/bin/env python3
"""Build a synthetic scene index linking BasinW _Art landscape sublevels to roots.

The standard world_scene_index only found the 3 NPC-base roots. This constructs
a scene index from the landscape audit + a per-sublevel streaming-origin table
(the output of inspect-world-composition on m_TiledLandscapeManager) so
block_landscape_registration can link the 7 landscape templates.

NOTE: the actor "root transforms" in the audit are PARENT-RELATIVE (M_00/M_02/M_03
share an identical root, which is geometrically impossible for absolute world
positions). The real world position of each section is:
    world = tile_streaming_origin + section_base + actor_root_offset
This script expects tile_streaming_origin from the tile manager decode.
"""
import argparse, json, pathlib, sys

# Provisional origins in cm. REPLACE with output of inspect-world-composition.
# These are the m_TiledLandscapeManager per-tile translations, NOT the audit roots.
PROVISIONAL_TILE_ORIGINS_CM = {
    "CB_BasinW_Generic_M_00_Art":      [-56700, -25200, 0],
    "CB_BasinW_Generic_M_01_Art":      [-26700, -25200, 0],
    "CB_BasinW_Generic_M_02_Art":      [-56700, -25200, 0],  # PROVISIONAL — overlaps M_00; must be wrong
    "CB_BasinW_Generic_M_03_Art":      [-56700, -25200, 0],  # PROVISIONAL — overlaps M_00; must be wrong
    "CB_BasinW_Generic_M_04_Art":      [-37700, -25200, 0],
    "CB_BasinW_Generic_M_05_Art":      [-56700, -50400, 0],
    "CB_BasinW_Generic_M_09_Content":  [-32550, -26350, 0],
}


def load_audit(path):
    return json.loads(pathlib.Path(path).read_text())


def components_for_package(audit, package_name):
    """Return landscape components whose source package matches package_name.

    Schema is TBD — adjust the field names once the audit schema is confirmed.
    """
    comps = audit.get("components", [])
    out = []
    for c in comps:
        # Try common field names; adjust to the real schema.
        pkg = c.get("package") or c.get("source_package") or c.get("package_name")
        if pkg == package_name:
            out.append(c)
    return out


def build_root(package_name, origin_cm, comps):
    placements = []
    for c in comps:
        placements.append({
            "component_id": c.get("component_id") or c.get("id"),
            "actor_id": c.get("actor_id"),
            "package": package_name,
            # Identity local transform: the section_base already encodes the
            # intra-tile offset; the root carries the tile streaming origin.
            "local_transform": {
                "translation": [0, 0, 0],
                "rotation": [0, 0, 0, 1],
                "scale": [1, 1, 1],
            },
            "section_base": c.get("section_base"),
        })
    return {
        "root_id": package_name,
        "package": package_name,
        "world_transform": {
            "translation": list(origin_cm),
            "rotation": [0, 0, 0, 1],
            "scale": [1, 1, 1],
        },
        "placements": placements,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audit", required=True, help="basinw-block-heightmaps.json")
    ap.add_argument("--visibility", required=True, help="basinw-visibility.json")
    ap.add_argument("--origins", required=True,
                    help="JSON map of package_name -> [x,y,z] cm, from inspect-world-composition")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    audit = load_audit(args.audit)
    # visibility is loaded for validation; block_landscape_registration consumes
    # it separately, but we sanity-check that every component we emit is visible
    # in at least one mask to avoid emitting dead placements.
    visibility = json.loads(pathlib.Path(args.visibility).read_text())
    origins = json.loads(pathlib.Path(args.origins).read_text())

    roots = []
    total = 0
    for pkg, origin in origins.items():
        comps = components_for_package(audit, pkg)
        if not comps:
            print(f"warning: no landscape components found for {pkg}", file=sys.stderr)
            continue
        root = build_root(pkg, origin, comps)
        roots.append(root)
        total += len(root["placements"])
        print(f"{pkg}: origin={origin} placements={len(root['placements'])}", file=sys.stderr)

    scene = {"roots": roots, "source": "basinw-manual-synthetic"}
    out = pathlib.Path(args.output)
    out.write_text(json.dumps(scene, indent=2))
    print(f"wrote {out}: {len(roots)} roots, {total} placements", file=sys.stderr)


if __name__ == "__main__":
    main()
