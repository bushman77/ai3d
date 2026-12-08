"""Visualize candidate component visibility masks, without altering terrain.

PNG is authored from raw source values (white=255), not a thresholded hole mask.
Component positions use validated heightmap atlas rectangles. Texture row order
and shared component edges remain diagnostic until independently checked.
"""
import argparse
import base64
import json
from pathlib import Path
import struct
import zlib

def chunk(tag,data):
    return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)

def png(path,width,height,rows):
    data=b"".join(b"\0"+r for r in rows)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,0,0,0,0))+
                     chunk(b"IDAT",zlib.compress(data))+chunk(b"IEND",b""))

def build(report,out):
    if report["schema"]!="ai3d.visibility-component-candidates.v1":
        raise ValueError("Expected component mask candidates")
    out.mkdir()
    summaries=[]
    for level in report["levels"]:
        masks={};failed=0
        for c in level["components"]:
            m=c.get("local_mask") or {}
            if m.get("status")!="decoded_component_candidate":
                failed+=1;continue
            x,y=m["component_cell"];w=m["width"]
            data=base64.b64decode(m["values_base64"],validate=True)
            if not(0<=x<8 and 0<=y<8 and w==128 and m["height"]==w and len(data)==w*w) or (x,y) in masks:
                raise ValueError("Unexpected component layout")
            masks[x,y]=data
        # No-allocation components are black for diagnostic display; failed
        # components are separately reported and not treated as resolved.
        empty=bytes(128*128)
        rows=[b"".join(masks.get((cx,cy),empty)[ry*128:(ry+1)*128] for cx in range(8))
              for cy in range(8) for ry in range(128)]
        mismatches=0;compared=0
        for y in range(8):
            for x in range(8):
                a=masks.get((x,y),empty)
                for dx,dy in ((1,0),(0,1)):
                    if x+dx>=8 or y+dy>=8:continue
                    b=masks.get((x+dx,y+dy),empty)
                    for i in range(128):
                        av,bv=(a[i*128+127],b[i*128]) if dx else (a[127*128+i],b[i])
                        compared+=1;mismatches+=av!=bv
        name=f"visibility_{level['x']}_{level['y']}.png"
        png(out/name,1024,1024,rows)
        summary=dict(x=level["x"],y=level["y"],file=name,decoded=len(masks),failed=failed,
                     nonzero=sum(sum(v!=0 for v in a) for a in masks.values()),
                     full=sum(a.count(255) for a in masks.values()),edge_samples=compared,edge_mismatches=mismatches)
        summaries.append(summary)
        print(json.dumps(summary))
    (out/"index.json").write_text(json.dumps(dict(schema="ai3d.visibility-diagnostic-images.v1",
        visibility_resolved=False,tiles=summaries),indent=2))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args();build(json.loads(a.report.read_text()),a.output)
if __name__=="__main__":main()
