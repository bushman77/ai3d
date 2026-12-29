using System.Globalization;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Versions;

internal static class LandscapeInspector
{
    private static object? Property<T>(UObject o,string name,Func<T,object?> format)
    {
        if(!o.Properties.Any(p=>p.Name.Text==name)) return null;
        return o.TryGetValue<T>(out var value,name)
            ? new {serialized=true,decoded=true,value=format(value)}
            : new {serialized=true,decoded=false,value=(object?)null};
    }
    private static object? Ref(FPackageIndex? i)
    {
        if(i is null||i.IsNull)return null;
        try{return new{index=i.Index,path=i.ResolvedObject?.GetPathName(),error=(string?)null};}
        catch(Exception e){return new{index=i.Index,path=(string?)null,error=e.Message};}
    }
    private static object? Reference(UObject o,string key)=>Property<FPackageIndex>(o,key,Ref);
    private static object? References(UObject o,string key)=>Property<FPackageIndex[]>(o,key,a=>a?.Select(Ref).ToArray());
    private static object? Int(UObject o,string key)=>Property<int>(o,key,v=>v);
    private static object? Vec(UObject o,string key)=>Property<FVector>(o,key,v=>new double[]{v.X,v.Y,v.Z});
    private static object? Vec4(UObject o,string key)=>Property<FVector4>(o,key,v=>new double[]{v.X,v.Y,v.Z,v.W});
    private static bool Has(UObject o,string key)=>o.Properties.Any(p=>p.Name.Text==key);
    public static int Run(string[] args)
    {
        bool selected=args[0]=="inspect-landscape-packages";
        if(selected ? (args.Length is not (6 or 7)||args[5]!="--authorized") : (args.Length is not (8 or 9)||args[7]!="--authorized"))
            throw new ArgumentException("inspect-landscapes <paks> <EGame> <level-pattern> <width> <height> <new-report.json> --authorized [mappings.usmap] OR inspect-landscape-packages <authorized-paks> <EGame> <exact-paths.txt> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        string? pattern=selected?null:args[3];
        int? w=null,h=null;
        var jobs=new List<(int? x,int? y,string path)>();
        if(selected)
        {
            foreach(var path in File.ReadLines(args[3]).Select(s=>s.Trim()).Where(s=>s.Length>0).Distinct(StringComparer.OrdinalIgnoreCase))
            {
                if(!path.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("Expected exact indexed .umap paths");
                jobs.Add((null,null,path));
            }
        }
        else
        {
            if(!pattern!.Contains("{x}")||!pattern.Contains("{y}")||!pattern.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Expected .umap pattern containing {x} and {y}");
            w=int.Parse(args[4],CultureInfo.InvariantCulture);h=int.Parse(args[5],CultureInfo.InvariantCulture);
            if(w<1||h<1||(long)w*h>4096)throw new ArgumentException("Invalid grid dimensions");
            for(int y=0;y<h;y++)for(int x=0;x<w;x++)
                jobs.Add((x,y,pattern.Replace("{x}",x.ToString(CultureInfo.InvariantCulture)).Replace("{y}",y.ToString(CultureInfo.InvariantCulture))));
        }
        if(jobs.Count is <1 or >4096)throw new ArgumentException("Expected 1–4096 packages");
        string output=args[selected?4:6];
        string? mappings=selected?(args.Length==7?args[6]:null):(args.Length==9?args[8]:null);
        if(!output.EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(output))throw new ArgumentException("Expected new report.json");
        if(mappings!=null&&!File.Exists(mappings))throw new FileNotFoundException("Mappings missing",mappings);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(mappings!=null)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(mappings);
        provider.Initialize();provider.Mount();
        var levels=new List<object>();
        int complete=0,actorTotal=0,componentTotal=0,collisionTotal=0,heightmapTotal=0,heightmapResolvedTotal=0,xyOffsetTotal=0,errorsTotal=0;
        foreach(var (x,y,path) in jobs)
        {
            var records=new List<object>();var errors=new List<object>();var types=new Dictionary<string,int>();
            int actors=0,components=0,collision=0,heights=0,resolvedHeights=0,offsets=0,count=0,loaded=0;
            string? packageError=null;
            try
            {
                var package=provider.LoadPackage(path);
                count=package.ExportsLazy.Length;
                for(int i=0;i<count;i++)
                {
                    try
                    {
                        var o=package.ExportsLazy[i].Value;
                        loaded++;
                        var type=o.ExportType;
                        types[type]=types.GetValueOrDefault(type)+1;
                        bool actor=type is "Landscape" or "LandscapeStreamingProxy" or "LandscapeProxy" || Has(o,"LandscapeComponents");
                        bool component=type=="LandscapeComponent" || (Has(o,"HeightmapTexture")&&Has(o,"SectionBaseX"));
                        bool coll=type.Contains("Landscape",StringComparison.OrdinalIgnoreCase)&&type.Contains("CollisionComponent",StringComparison.OrdinalIgnoreCase);
                        if(!actor&&!component&&!coll)continue;
                        var row=new Dictionary<string,object?>{
                            ["export_index"]=i+1,["class"]=type,["runtime_type"]=o.GetType().Name,["path"]=o.GetPathName(),
                            ["outer"]=o.Outer?.GetPathName(),["template"]=o.Template?.GetPathName(),
                            ["property_names"]=o.Properties.Select(p=>p.Name.Text).Distinct().Order().ToArray(),
                            ["component_size_quads"]=Int(o,"ComponentSizeQuads"),
                            ["subsection_size_quads"]=Int(o,"SubsectionSizeQuads"),
                            ["num_subsections"]=Int(o,"NumSubsections"),
                            ["relative_location_cm"]=Vec(o,"RelativeLocation"),
                            ["relative_scale"]=Vec(o,"RelativeScale3D"),
                            ["attach_parent"]=Reference(o,"AttachParent")
                        };
                        if(actor)
                        {
                            actors++;
                            row["landscape_components"]=References(o,"LandscapeComponents");
                            row["collision_components"]=References(o,"CollisionComponents");
                            row["root_component"]=Reference(o,"RootComponent");
                            row["landscape_actor"]=Reference(o,"LandscapeActor");
                            row["landscape_section_offset"]=Property<FIntPoint>(o,"LandscapeSectionOffset",v=>new[]{v.X,v.Y});
                        }
                        if(component||coll)
                        {
                            row["section_base_x"]=Int(o,"SectionBaseX");
                            row["section_base_y"]=Int(o,"SectionBaseY");
                        }
                        if(component)
                        {
                            components++;
                            if(Has(o,"HeightmapTexture"))heights++;
                            if(o.TryGetValue<FPackageIndex>(out var tex,"HeightmapTexture")&&tex is not null&&!tex.IsNull)
                            {
                                try{if(!string.IsNullOrWhiteSpace(tex.ResolvedObject?.GetPathName()))resolvedHeights++;}
                                catch{ /* the reference record retains the resolution error */ }
                            }
                            if(Has(o,"XYOffsetmapTexture"))offsets++;
                            row["heightmap_texture"]=Reference(o,"HeightmapTexture");
                            row["heightmap_scale_bias"]=Vec4(o,"HeightmapScaleBias");
                            row["xy_offsetmap_texture"]=Reference(o,"XYOffsetmapTexture");
                            row["weightmap_textures"]=References(o,"WeightmapTextures");
                            row["weightmap_scale_bias"]=Vec4(o,"WeightmapScaleBias");
                            row["weightmap_layer_allocations_present"]=Has(o,"WeightmapLayerAllocations");
                            row["visibility_resolved"]=false;
                        }
                        if(coll){collision++;row["collision_size_quads"]=Int(o,"CollisionSizeQuads");}
                        records.Add(row);
                    }
                    catch(Exception ex){errors.Add(new{export_index=i+1,error=ex.GetType().Name,message=ex.Message});}
                }
            }
            catch(Exception ex){packageError=ex.GetType().Name+": "+ex.Message;}
            bool ok=packageError==null&&errors.Count==0&&count>0&&loaded==count;
            if(ok)complete++;
            actorTotal+=actors;componentTotal+=components;collisionTotal+=collision;heightmapTotal+=heights;heightmapResolvedTotal+=resolvedHeights;xyOffsetTotal+=offsets;errorsTotal+=errors.Count;
            levels.Add(new{x,y,package=path,complete=ok,exports=count,exports_loaded=loaded,landscape_actors=actors,
                landscape_components=components,collision_components=collision,heightmap_properties=heights,heightmap_references_resolved=resolvedHeights,
                xy_offset_properties=offsets,package_error=packageError,export_types=types,records,errors});
            Console.WriteLine($"[{path}] actors={actors}, components={components}, heightmap_refs={resolvedHeights}, collision={collision}, complete={ok}");
        }
        var summary=new{status=complete!=jobs.Count?"inspection_incomplete":componentTotal==0?"no_native_components_found":heightmapResolvedTotal!=componentTotal?"heightmap_reference_review_required":"native_component_references_found",
            expected_levels=jobs.Count,complete_levels=complete,landscape_actors=actorTotal,landscape_components=componentTotal,
            collision_components=collisionTotal,heightmap_properties=heightmapTotal,heightmap_references_resolved=heightmapResolvedTotal,
            xy_offset_properties=xyOffsetTotal,export_errors=errorsTotal,mounted_containers=provider.MountedVfs.Count,
            height_data_decoded=false,visibility_resolved=false,placement_resolved=false};
        var report=new{schema=selected?"ai3d.unreal-landscape-package-inspection.v1":"ai3d.unreal-landscape-inspection.v1",engine=game.ToString(),pattern,width=w,height=h,summary,
            caveats=new[]{"References only; texture pixels and collision payloads are not decoded or exported.",
                "Absent serialized properties are not proven defaults; component ownership, XY offsets, visibility and transforms require further validation.",
                "No native components in the inspected packages does not establish their absence in other packages."},levels};
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var stream=new FileStream(output,FileMode.CreateNew,FileAccess.Write))JsonSerializer.Serialize(stream,report,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));Console.WriteLine($"Report: {output}");
        return complete==jobs.Count&&componentTotal>0&&heightmapResolvedTotal==componentTotal?0:3;
    }
}
