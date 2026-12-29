using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Texture;
using CUE4Parse.UE4.Assets.Exports.Component.Landscape;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Versions;

internal static class HeightmapAudit
{
    private sealed record AtlasRect(int X,int Y,int Size);
    private static AtlasRect Rectangle(int width,int height,double[] bias,int q,int sections)
    {
        if(width<=0||height<=0||q<1||q>255||(q&(q+1))!=0||sections is not (1 or 2)||
           bias.Length!=4||bias.Any(v=>!double.IsFinite(v)))
            throw new InvalidDataException("Invalid atlas metadata");
        if(Math.Abs(bias[0]*width-1)>1e-5||Math.Abs(bias[1]*height-1)>1e-5)
            throw new InvalidDataException("Atlas scale does not match mip dimensions");
        double x=bias[2]*width,y=bias[3]*height;
        if(x<0||y<0||x>width||y>height||Math.Abs(x-Math.Round(x))>1e-4||Math.Abs(y-Math.Round(y))>1e-4)
            throw new InvalidDataException("Nonintegral or invalid atlas offsets");
        int ix=(int)Math.Round(x),iy=(int)Math.Round(y),size=(q+1)*sections;
        if((long)ix+size>width||(long)iy+size>height)throw new InvalidDataException("Component exceeds atlas");
        return new(ix,iy,size);
    }
    private static bool Overlap(AtlasRect a,AtlasRect b)=>
        a.X<b.X+b.Size&&b.X<a.X+a.Size&&a.Y<b.Y+b.Size&&b.Y<a.Y+a.Size;
    private static (int Samples,int Mismatches,int MaxDifference) Edge(ushort[,] a,ushort[,] b,bool alongX)
    {
        int n=a.GetLength(0);
        if(n<2||a.GetLength(1)!=n||b.GetLength(0)!=n||b.GetLength(1)!=n)
            throw new InvalidDataException("Mismatched heightfield dimensions");
        int mismatches=0,max=0;
        for(int i=0;i<n;i++)
        {
            int d=alongX?Math.Abs(a[i,n-1]-b[i,0]):Math.Abs(a[n-1,i]-b[0,i]);
            if(d!=0)mismatches++;
            max=Math.Max(max,d);
        }
        return(n,mismatches,max);
    }
    // Block-local section coordinates are candidates until the attachment and
    // serialized component translation independently agree. A missing zero
    // translation is explicitly labelled as a provisional default.
    private static string SectionStatus(int x,int y,int quads,double[]? location,string? parent,HashSet<string> roots)
    {
        if(parent is null||!roots.Contains(parent))return "root_attachment_unresolved";
        if(quads<=0||x%quads!=0||y%quads!=0)return "section_grid_mismatch";
        if(location is null)return x==0&&y==0?"provisional_zero_translation":"missing_nonzero_translation";
        if(location.Length!=3||!location.All(double.IsFinite)||Math.Abs(location[0]-x)>1e-5||
           Math.Abs(location[1]-y)>1e-5||Math.Abs(location[2])>1e-5)return "section_translation_mismatch";
        return "serialized_translation_matches_section";
    }
    private static object? Property<T>(UObject o,string name,Func<T,object?> format)
    {
        if(!o.Properties.Any(p=>p.Name.Text==name))return null;
        return o.TryGetValue<T>(out var value,name)
            ?new{serialized=true,decoded=true,value=format(value)}
            :new{serialized=true,decoded=false,value=(object?)null};
    }
    private static object? Ref(FPackageIndex? p)=>p is null||p.IsNull?null:new{index=p.Index,path=p.ResolvedObject?.GetPathName()};
    private static object Transform(UObject o)=>new{
        path=o.GetPathName(),template=o.Template?.GetPathName(),
        relative_location_cm=Property<FVector>(o,"RelativeLocation",v=>new double[]{v.X,v.Y,v.Z}),
        relative_rotation_deg=Property<FRotator>(o,"RelativeRotation",v=>new{pitch=v.Pitch,yaw=v.Yaw,roll=v.Roll}),
        relative_scale=Property<FVector>(o,"RelativeScale3D",v=>new double[]{v.X,v.Y,v.Z}),
        attach_parent=Property<FPackageIndex>(o,"AttachParent",Ref),
        absolute_location=Property<bool>(o,"bAbsoluteLocation",v=>v),
        absolute_rotation=Property<bool>(o,"bAbsoluteRotation",v=>v),
        absolute_scale=Property<bool>(o,"bAbsoluteScale",v=>v)
    };
    private static string ReferencePath(JsonElement record,string key)=>
        record.GetProperty(key).GetProperty("value").GetProperty("path").GetString()
        ??throw new InvalidDataException("Missing reference path");
    private static int RequiredInt(JsonElement record,string key)
    {
        var p=record.GetProperty(key);
        if(p.GetProperty("decoded").GetBoolean()!=true)throw new InvalidDataException("Undecoded "+key);
        return p.GetProperty("value").GetInt32();
    }
    private sealed record TextureInfo(int Width,int Height,string Format,int FirstMip,int MipCount,bool FullSizeMip);
    private static TextureInfo Describe(UTexture2D t)
    {
        var p=t.PlatformData;
        return new(p.SizeX,p.SizeY,t.Format.ToString(),p.FirstMipToSerialize,p.Mips.Length,
            p.FirstMipToSerialize==0&&p.Mips.Length>0&&p.Mips[0].SizeX==p.SizeX&&p.Mips[0].SizeY==p.SizeY);
    }
    public static int Run(string[] args)
    {
        bool exportSamples=args[0]=="prepare-block-height-samples";
        bool localBlocks=exportSamples||args[0]=="audit-block-heightmaps";
        if(localBlocks ? (args.Length is not (6 or 7)||args[5]!="--authorized") : (args.Length is not (6 or 7)||args[5]!="--authorized"))
            throw new ArgumentException("audit-heightmaps <authorized-paks> <EGame> <landscape-inspection.json> <new-report.json> --authorized [mappings.usmap] OR audit-block-heightmaps <authorized-paks> <EGame> <landscape-package-inspection.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[4]))throw new ArgumentException("Expected new report.json");
        string? mappings=localBlocks?(args.Length==7?args[6]:null):(args.Length==7?args[6]:null);
        if(mappings!=null&&!File.Exists(mappings))throw new FileNotFoundException("Mappings missing",mappings);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var source=input.RootElement;
        bool sparse=source.GetProperty("schema").GetString()=="ai3d.unreal-landscape-sparse-inspection.v1";
        if((localBlocks?source.GetProperty("schema").GetString()!="ai3d.unreal-landscape-package-inspection.v1":(!sparse&&source.GetProperty("schema").GetString()!="ai3d.unreal-landscape-inspection.v1"))||
           source.GetProperty("engine").GetString()!=game.ToString()||
           source.GetProperty("summary").GetProperty("status").GetString()!="native_component_references_found")
            throw new InvalidDataException("Expected complete EQ-005A report for selected engine");
        int width=localBlocks?0:source.GetProperty("width").GetInt32(),height=localBlocks?0:source.GetProperty("height").GetInt32();
        var levels=source.GetProperty("levels").EnumerateArray().Where(l=>!localBlocks||l.GetProperty("landscape_components").GetInt32()>0).ToArray();
        int minX=sparse?source.GetProperty("min_x").GetInt32():0,minY=sparse?source.GetProperty("min_y").GetInt32():0;
        if(localBlocks ? levels.Length is <1 or >4096 : (width<1||height<1||(long)width*height>4096||levels.Length<1||levels.Length>(long)width*height||(!sparse&&levels.Length!=width*height)))throw new InvalidDataException("Invalid inventory");
        var coords=new HashSet<(int,int)>();var packagePaths=new HashSet<string>(StringComparer.Ordinal);
        foreach(var l in levels)
        {
            if(localBlocks){if(!l.GetProperty("complete").GetBoolean()||!packagePaths.Add(l.GetProperty("package").GetString()!))throw new InvalidDataException("Invalid package row");continue;}
            int x=l.GetProperty("x").GetInt32(),y=l.GetProperty("y").GetInt32();
            if(x<minX||x>=minX+width||y<minY||y>=minY+height||!coords.Add((x,y))||!l.GetProperty("complete").GetBoolean())throw new InvalidDataException("Invalid level row");
        }
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(mappings!=null)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(mappings);
        provider.Initialize();provider.Mount();
        var rows=new List<object>();
        var textures=new Dictionary<string,TextureInfo>(StringComparer.Ordinal);
        int total=0,rectOk=0,roots=0,layerRecords=0,visibilityCandidates=0,failed=0,overlapPairs=0,decoded=0,decodeFailures=0,expectedRoots=0;
        int seamPairs=0,seamMismatchPairs=0,seamSamples=0,seamMismatches=0,sectionVerified=0,sectionDefaults=0,sectionReview=0,duplicateSections=0;
        foreach(var l in levels)
        {
            int? x=localBlocks?null:l.GetProperty("x").GetInt32(),y=localBlocks?null:l.GetProperty("y").GetInt32();
            var path=l.GetProperty("package").GetString()!;
            var errors=new List<string>();var components=new List<object>();var rootRows=new List<object>();
            var rectangles=new Dictionary<string,List<AtlasRect>>();
            var records=l.GetProperty("records").EnumerateArray().ToArray();
            var expected=records.Where(r=>r.GetProperty("class").GetString()=="LandscapeComponent").ToArray();
            total+=expected.Length;
            expectedRoots+=records.Count(r=>r.TryGetProperty("root_component",out _));
            var payloads=new Dictionary<string,byte[]>(StringComparer.Ordinal);
            var rootPaths=new HashSet<string>(StringComparer.Ordinal);
            var fields=new Dictionary<(string Root,int X,int Y,int Quads),(string Component,ushort[,] Data)>();
            var seamRows=new List<object>();
            var sectionRows=new List<object>();
            var duplicateKeys=new HashSet<(string Root,int X,int Y,int Quads)>();
            try
            {
                var package=provider.LoadPackage(path);
                // All references are looked up in the owning level, including
                // nested texture exports, without constructing filenames.
                var objects=package.GetExports().ToDictionary(o=>o.GetPathName(),StringComparer.Ordinal);
                foreach(var actor in records.Where(r=>r.TryGetProperty("root_component",out _)))
                {
                    try
                    {
                        string rootPath=ReferencePath(actor,"root_component");
                        var root=objects[rootPath];
                        rootRows.Add(Transform(root));rootPaths.Add(rootPath);roots++;
                    }
                    catch(Exception e){errors.Add("Root: "+e.Message);}
                }
                foreach(var r in expected)
                {
                    try
                    {
                        string componentPath=r.GetProperty("path").GetString()!;
                        string texturePath=ReferencePath(r,"heightmap_texture");
                        var component=(ULandscapeComponent)objects[componentPath];
                        if(!textures.TryGetValue(texturePath,out var tex))
                        {
                            var texture=objects.TryGetValue(texturePath,out var local)?local as UTexture2D:
                                provider.LoadPackageObject(texturePath) as UTexture2D;
                            if(texture is null)throw new InvalidDataException("Reference is not Texture2D");
                            tex=Describe(texture);textures.Add(texturePath,tex);
                        }
                        int q=RequiredInt(r,"subsection_size_quads"),n=RequiredInt(r,"num_subsections");
                        if(RequiredInt(r,"component_size_quads")!=q*n)throw new InvalidDataException("Component size mismatch");
                        var bias=r.GetProperty("heightmap_scale_bias").GetProperty("value").EnumerateArray().Select(v=>v.GetDouble()).ToArray();
                        var rect=Rectangle(tex.Width,tex.Height,bias,q,n);
                        if(!rectangles.TryGetValue(texturePath,out var list)){list=[];rectangles.Add(texturePath,list);}
                        int overlaps=list.Count(other=>Overlap(rect,other));overlapPairs+=overlaps;list.Add(rect);
                        if(overlaps==0)rectOk++;
                        var allocations=component.GetWeightmapLayerAllocations();
                        var layers=allocations.Select(a=>new{
                            name=a.GetLayerName(),reference=Ref(a.LayerInfo),texture_index=a.WeightmapTextureIndex,channel=a.WeightmapTextureChannel
                        }).ToArray();
                        if(layers.Length>0)layerRecords++;
                        int candidates=localBlocks?allocations.Count(a=>a.LayerInfo.ResolvedObject?.GetPathName()=="/Engine/EditorLandscapeResources/DataLayer.DataLayer"):layers.Count(a=>a.name.Contains("Visibility",StringComparison.OrdinalIgnoreCase));
                        visibilityCandidates+=candidates;
                        object? sampleAudit=null;
                        if(localBlocks)
                        {
                            try
                            {
                                if(!payloads.TryGetValue(texturePath,out var bytes))
                                {
                                    var texture=objects.TryGetValue(texturePath,out var localTexture)?localTexture as UTexture2D:provider.LoadPackageObject(texturePath) as UTexture2D;
                                    if(texture is null||tex.Format!="PF_B8G8R8A8"||!tex.FullSizeMip||texture.PlatformData.VTData!=null||(long)tex.Width*tex.Height>16777216)throw new InvalidDataException("Unsupported native mip layout");
                                    var mip=texture.GetMip(0)??throw new InvalidDataException("Mip zero unavailable");
                                    if(mip.SizeX!=tex.Width||mip.SizeY!=tex.Height||mip.SizeZ!=1)throw new InvalidDataException("Mip dimensions mismatch");
                                    bytes=mip.BulkData?.Data??throw new InvalidDataException("Mip payload unavailable");
                                    if(bytes.Length!=4L*tex.Width*tex.Height)throw new InvalidDataException("BGRA payload length mismatch");
                                    payloads.Add(texturePath,bytes);
                                }
                                var field=Heightfield.Decode(bytes,tex.Width,tex.Height,rect.X,rect.Y,q,n);
                                ushort min=ushort.MaxValue,max=ushort.MinValue;
                                foreach(ushort v in field){min=Math.Min(min,v);max=Math.Max(max,v);}
                                string? encoded=null;
                                if(exportSamples)
                                {
                                    byte[] packed=new byte[field.Length*2];int offset=0;
                                    foreach(ushort v in field){packed[offset++]=(byte)(v&255);packed[offset++]=(byte)(v>>8);}
                                    encoded=Convert.ToBase64String(packed);
                                }
                                sampleAudit=new{status="decoded",logical_side=field.GetLength(0),min_encoded=min,max_encoded=max,
                                    samples_u16le_base64=encoded,
                                    min_local_height=Heightfield.LocalHeight(min),max_local_height=Heightfield.LocalHeight(max),
                                    duplicated_subsection_edges_validated=n==2};
                                decoded++;
                                int sx=component.SectionBaseX,sy=component.SectionBaseY;
                                bool explicitLocation=component.Properties.Any(p=>p.Name.Text=="RelativeLocation");
                                double[]? location=component.TryGetValue<FVector>(out var loc,"RelativeLocation")&&explicitLocation
                                    ?new double[]{loc.X,loc.Y,loc.Z}:null;
                                string? parent=component.TryGetValue<FPackageIndex>(out var par,"AttachParent")?par.ResolvedObject?.GetPathName():null;
                                string sectionStatus=SectionStatus(sx,sy,q*n,location,parent,rootPaths);
                                if(explicitLocation&&location is null)sectionStatus="undecoded_translation";
                                if(component.Template is not null)sectionStatus="template_requires_review";
                                if(sectionStatus=="serialized_translation_matches_section")sectionVerified++;
                                else if(sectionStatus=="provisional_zero_translation")sectionDefaults++;
                                else sectionReview++;
                                sectionRows.Add(new{component=componentPath,root=parent,section_x=sx,section_y=sy,
                                    component_quads=q*n,serialized_location=location,section_status=sectionStatus});
                                if(parent is not null&&rootPaths.Contains(parent))
                                {
                                    var key=(parent,sx,sy,q*n);
                                    if(!fields.TryAdd(key,(componentPath,field))){duplicateSections++;duplicateKeys.Add(key);}
                                }
                            }
                            catch(Exception ex){decodeFailures++;sampleAudit=new{status="review_required",error=ex.GetType().Name+": "+ex.Message};}
                        }
                        components.Add(new{component=componentPath,heightmap=texturePath,atlas_rectangle=rect,
                            overlap_with_prior_rectangles=overlaps,transform=Transform(component),layer_allocations=layers,
                            visibility_name_candidates=candidates,subsection_size_quads=q,num_subsections=n,
                            parser_section_base=localBlocks?new[]{component.SectionBaseX,component.SectionBaseY}:null,
                            serialized_section_base_x=localBlocks?Property<int>(component,"SectionBaseX",v=>v):null,
                            serialized_section_base_y=localBlocks?Property<int>(component,"SectionBaseY",v=>v):null,
                            sample_audit=sampleAudit});
                    }
                    catch(Exception e){errors.Add(r.GetProperty("path").GetString()+": "+e.Message);}
                }
            }
            catch(Exception e){errors.Add("Package: "+e.Message);}
            foreach(var kv in fields)
            {
                var k=kv.Key;
                if(duplicateKeys.Contains(k))continue;
                foreach(bool alongX in new[]{true,false})
                {
                    var neighbor=(k.Root,k.X+(alongX?k.Quads:0),k.Y+(alongX?0:k.Quads),k.Quads);
                    if(duplicateKeys.Contains(neighbor)||!fields.TryGetValue(neighbor,out var other))continue;
                    var edge=Edge(kv.Value.Data,other.Data,alongX);
                    seamPairs++;seamSamples+=edge.Samples;seamMismatches+=edge.Mismatches;
                    if(edge.Mismatches>0)seamMismatchPairs++;
                    seamRows.Add(new{a=kv.Value.Component,b=other.Component,axis=alongX?"x":"y",
                        samples=edge.Samples,mismatches=edge.Mismatches,max_encoded_difference=edge.MaxDifference});
                }
            }
            if(errors.Count>0||expected.Length!=l.GetProperty("landscape_components").GetInt32())failed++;
            rows.Add(new{x,y,package=path,expected_components=expected.Length,roots=rootRows,components,errors,
                section_checks=sectionRows,neighbor_edge_checks=seamRows});
            Console.WriteLine($"[{(localBlocks?path:$"{x},{y}")}] components={components.Count}/{expected.Length}, roots={rootRows.Count}, errors={errors.Count}, decoded_total={decoded}");
        }
        int suitable=textures.Values.Count(t=>t.Format=="PF_B8G8R8A8"&&t.FullSizeMip);
        var summary=new{status=failed==0&&total>0&&rectOk==total&&textures.Count>0&&suitable==textures.Count&&roots==(localBlocks?expectedRoots:levels.Length)&&(!localBlocks||decoded==total)?
            "heightmap_metadata_compatible":"heightmap_metadata_review_required",
            levels=levels.Length,levels_with_errors=failed,components=total,atlas_rectangles_nonoverlapping_with_prior=rectOk,
            atlas_overlap_pairs=overlapPairs,unique_heightmap_textures=textures.Count,bgra8_full_size_mip_textures=suitable,
            root_transforms_reported=roots,components_with_layer_allocations=layerRecords,visibility_name_candidates=visibilityCandidates,
            mounted_containers=provider.MountedVfs.Count,height_data_decoded=localBlocks&&decoded==total&&total>0,decoded_components=decoded,decode_failures=decodeFailures,section_serialized_matches=sectionVerified,section_provisional_zero_defaults=sectionDefaults,section_review_required=sectionReview,duplicate_section_keys=duplicateSections,neighbor_edges_checked=seamPairs,neighbor_edges_with_mismatch=seamMismatchPairs,neighbor_edge_samples=seamSamples,neighbor_edge_sample_mismatches=seamMismatches,shared_heights_validated=false,visibility_resolved=false,placement_resolved=false};
        var report=new{schema=localBlocks?"ai3d.block-heightmap-audit.v1":"ai3d.heightmap-metadata-audit.v1",engine=game.ToString(),source_report=args[3],sparse_grid=sparse,samples_included=exportSamples,summary,
            caveats=new[]{exportSamples?"Authorized local component samples are row-major little-endian uint16; no world registration implied.":localBlocks?"Native sample ranges are in landscape-local units; no geometry or raw texture payload is exported.":"Mip metadata does not prove bulk payload availability or linear layout; no bulk data explicitly read.",
                "Atlas bounds and overlap checks are per owning level; pixel values and shared component heights remain untested on source.",
                "Visibility-name matches are candidates, not verified visibility masks. Root transforms are serialized local properties only."},
            textures=textures.Select(kv=>new{path=kv.Key,metadata=kv.Value}),levels=rows};
        var options=new JsonSerializerOptions{WriteIndented=true,PropertyNamingPolicy=JsonNamingPolicy.SnakeCaseLower};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))JsonSerializer.Serialize(output,report,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));Console.WriteLine($"Report: {args[4]}");
        return summary.status=="heightmap_metadata_compatible"?0:3;
    }
    public static int SelfTest()
    {
        var a=Rectangle(16,16,[1.0/16,1.0/16,0.25,0.5],3,1);
        if(a!=new AtlasRect(4,8,4))throw new Exception("Atlas offset");
        if(Overlap(a,new(8,8,4))||!Overlap(a,new(7,8,4)))throw new Exception("Overlap");
        try{Rectangle(16,16,[1.0/16,1.0/16,0.9,0],3,1);throw new Exception("Invalid offset accepted");}catch(InvalidDataException){}
        try{Rectangle(16,16,[1.0/8,1.0/16,0,0],3,1);throw new Exception("Invalid scale accepted");}catch(InvalidDataException){}
        // Two original decoded heightfields, one shared edge on each axis.
        ushort[,] Field(int ox,int oy)
        {
            var pixels=new byte[4*4*4];
            for(int y=0;y<4;y++)for(int x=0;x<4;x++)
            {
                int v=32768+ox+x+10*(oy+y),i=(y*4+x)*4;
                pixels[i+1]=(byte)(v&255);pixels[i+2]=(byte)(v>>8);
            }
            return Heightfield.Decode(pixels,4,4,0,0,3,1);
        }
        var f=Field(0,0);var east=Field(3,0);var south=Field(0,3);
        if(Edge(f,east,true)!=(4,0,0)||Edge(f,south,false)!=(4,0,0))throw new Exception("Shared edge");
        east[2,0]+=7;
        if(Edge(f,east,true)!=(4,1,7))throw new Exception("Mismatch");
        var roots=new HashSet<string>{"root"};
        if(SectionStatus(126,0,126,[126,0,0],"root",roots)!="serialized_translation_matches_section"||
           SectionStatus(0,0,126,null,"root",roots)!="provisional_zero_translation"||
           SectionStatus(126,0,126,null,"root",roots)!="missing_nonzero_translation"||
           SectionStatus(126,0,126,[0,0,0],"root",roots)!="section_translation_mismatch"||
           SectionStatus(0,0,126,null,"other",roots)!="root_attachment_unresolved"||
           SectionStatus(1,0,126,[1,0,0],"root",roots)!="section_grid_mismatch")
            throw new Exception("Section validation");
        Console.WriteLine("Heightmap audit self-test: 12 checks passed");
        return 0;
    }
}
