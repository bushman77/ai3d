"""Read-only landscape visibility preview. Native heights are never changed."""
import base64
import json
from pathlib import Path

def require(ok,msg):
    if not ok:raise ValueError(msg)

def stitch(masks,c=8,q=127):
    """Validate duplicated component borders and collapse to native samples."""
    side=q+1;n=c*q+1;empty=bytes(side*side)
    require(all(0<=x<c and 0<=y<c and len(b)==side*side for (x,y),b in masks.items()),"Invalid mask grid")
    for y in range(c):
        for x in range(c):
            a=masks.get((x,y),empty)
            if x+1<c:
                b=masks.get((x+1,y),empty)
                require(a[q::side]==b[0::side],"Visibility X edge mismatch")
            if y+1<c:
                b=masks.get((x,y+1),empty)
                require(a[q*side:]==b[:side],"Visibility Y edge mismatch")
    out=bytearray(n*n)
    for (x,y),a in masks.items():
        for ry in range(side):
            start=(y*q+ry)*n+x*q
            out[start:start+side]=a[ry*side:(ry+1)*side]
    return bytes(out)

def hidden_quads(field,n,axis,threshold=128):
    """Preview: hide a coarse quad if >= half its inclusive native samples are >= threshold."""
    require(len(field)==n*n and len(axis)>=2 and axis[0]==0 and axis[-1]==n-1 and
            all(type(v) is int and 0<=v<n for v in axis) and
            all(a<b for a,b in zip(axis,axis[1:])),"Invalid visibility sampling axis")
    binary=field.translate(bytes(int(v>=threshold) for v in range(256)))
    result=[]
    for y0,y1 in zip(axis,axis[1:]):
        for x0,x1 in zip(axis,axis[1:]):
            count=sum(binary.count(1,y*n+x0,y*n+x1+1) for y in range(y0,y1+1))
            result.append(int(2*count>=(y1-y0+1)*(x1-x0+1)))
    return result

class VisibilityPreview:
    def __init__(self,path,terrain):
        report=json.loads(Path(path).read_text())
        require(report["schema"]=="ai3d.visibility-component-candidates.v1" and
                report["source_layer"]=="/Engine/EditorLandscapeResources/DataLayer.DataLayer",
                "Invalid visibility source")
        s=report["summary"]
        require(s["component_rectangles_resolved"] and s["failed"]==0 and
                s["component_mask_failures"]==0,"Incomplete visibility decode")
        require(terrain.n==1017,"Unsupported native terrain topology")
        self.fields={};self.errors={};seen=set();count=0
        for level in report["levels"]:
            key=(level["x"],level["y"])
            require(key in terrain.paths and key not in seen,"Unknown or duplicate mask tile")
            seen.add(key);masks={}
            for record in level["components"]:
                m=record["local_mask"];require(m["status"]=="decoded_component_candidate","Unresolved component mask")
                x,y=m["component_cell"]
                require(m["width"]==128 and m["height"]==128 and (x,y) not in masks,"Invalid mask rectangle")
                masks[x,y]=base64.b64decode(m["values_base64"],validate=True)
                count+=1
            try:self.fields[key]=stitch(masks)
            except ValueError as exc:self.errors[key]=str(exc)
        require(count==s["decoded_component_masks"]==s["components_with_candidates"],"Mask count mismatch")
        # Count cross-tile discrepancies separately: native tile registration
        # is still provisional, so do not silently reconcile them.
        self.cross_edge_mismatches=0
        n=terrain.n;zero=bytes(n)
        for x,y in terrain.paths:
            if (x,y) in self.errors:continue
            a=self.fields.get((x,y))
            for dx,dy in ((1,0),(0,1)):
                k=(x+dx,y+dy)
                if k not in terrain.paths or k in self.errors:continue
                b=self.fields.get(k)
                ea=(a[n-1::n] if dx else a[-n:]) if a is not None else zero
                eb=(b[0::n] if dx else b[:n]) if b is not None else zero
                self.cross_edge_mismatches+=sum(i!=j for i,j in zip(ea,eb))
        print(f"Visibility preview: {len(self.fields)} mask tiles; {len(self.errors)} rejected; {self.cross_edge_mismatches} cross-tile edge sample mismatches",flush=True)
    def info(self):
        return dict(mask_tiles=len(self.fields),rejected_tiles=[dict(tile=list(k),error=v) for k,v in self.errors.items()],
                    cross_tile_edge_mismatches=self.cross_edge_mismatches,
                    threshold=128,coverage_rule="half_or_more_native_samples",orientation="source_row_order_unverified")
    def apply(self,d):
        k=tuple(d["tile"])
        if k in self.fields:
            d["hidden_quads"]=hidden_quads(self.fields[k],1017,d["axis"])
        if k in self.errors:d["visibility_error"]=self.errors[k]
        return d
