// Federated catalogue: existing pipeline paths and registered kit IDs are the
// identities. No duplicate copy of either registry, and no guessed revisions.
export type CatalogOutput={path:string;name:string;kind:string;detail:string;modified:number};
export type CatalogReference={path:string;relative:string;name:string;kind:string;projectId:string;projectName:string};
export type CatalogKit={id:string;name:string;category:string;kit_id:string;paths:string[];revision:number;license_status:string};
export type CatalogRow={id:string;name:string;category:string;source:"output"|"kit";path:string|null;
  detail:string;revision:number|null;license:string;projectIds:string[];projectNames:string[];
  available:boolean;archived:boolean;modified:number|null};
export function buildWorkspaceCatalog(outputs:readonly CatalogOutput[],refs:readonly CatalogReference[],
  kits:readonly CatalogKit[],archived:ReadonlySet<string>,repository:string):CatalogRow[]{
  const byPath=new Map<string,CatalogReference[]>();
  for(const ref of refs){const group=byPath.get(ref.path)||[];group.push(ref);byPath.set(ref.path,group);}
  const rows=new Map<string,CatalogRow>();
  const root=repository.replaceAll("\\","/").replace(/\/+$/,"");
  const outputId=(path:string,relative?:string)=>{
    const normalized=path.replaceAll("\\","/");
    const prefix=normalized.startsWith("//?/UNC/")?"//"+normalized.slice(8):normalized.startsWith("//?/")?normalized.slice(4):normalized;
    const rootPath=root.startsWith("//?/UNC/")?"//"+root.slice(8):root.startsWith("//?/")?root.slice(4):root;
    return "output:"+(relative??(prefix.startsWith(rootPath+"/")?prefix.slice(rootPath.length+1):prefix));
  };
  for(const output of outputs){
    const group=byPath.get(output.path)||[];
    rows.set(output.path,{id:outputId(output.path,group[0]?.relative),name:output.name,category:output.kind,
      source:"output",path:output.path,detail:output.detail,revision:null,license:"Not reviewed",
      projectIds:group.map(r=>r.projectId),projectNames:group.map(r=>r.projectName),
      available:true,archived:archived.has(output.path),modified:output.modified});
  }
  for(const [path,group] of byPath){
    if(rows.has(path))continue;
    const a=group[0];
    rows.set(path,{id:outputId(path,a.relative),name:a.name,category:a.kind,source:"output",path,
      detail:"Source not discovered",revision:null,license:"Not reviewed",projectIds:group.map(r=>r.projectId),
      projectNames:group.map(r=>r.projectName),available:false,archived:archived.has(path),modified:null});
  }
  const result=[...rows.values()];
  for(const kit of kits)result.push({id:"kit:"+kit.id,name:kit.name,category:kit.category,source:"kit",path:null,
    detail:kit.paths.length+" source files",revision:kit.revision,license:kit.license_status,
    projectIds:[],projectNames:[],available:true,archived:false,modified:null});
  return result.sort((a,b)=>a.category.localeCompare(b.category)||a.name.localeCompare(b.name)||a.id.localeCompare(b.id));
}
