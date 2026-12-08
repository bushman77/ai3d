using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Component;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Versions;

// Source provenance for component-local properties, not a world transform.
internal static class ComponentTransformSources
{
    private static object? Value<T>(UObject obj,string name,Func<T,object?> encode)
    {
        if(!obj.Properties.Any(p=>p.Name.Text==name))return null;
        try
        {
            return obj.TryGetValue<T>(out var value,name)
                ? new {decoded=true,value=encode(value)}
                : new {decoded=false,value=(object?)null};
        }
        catch(Exception ex){return new{decoded=false,error=ex.GetType().Name+": "+ex.Message};}
    }
    private static object? Reference(FPackageIndex i)=>
        i==null||i.IsNull?null:new{index=i.Index,path=i.ResolvedObject?.GetPathName()};
    private static double[] Vector(FVector v)=>[v.X,v.Y,v.Z];
    private static object Rotation(FRotator r)=>new{pitch=r.Pitch,yaw=r.Yaw,roll=r.Roll};
    private static Dictionary<string,object?> Fields(UObject obj)=>new()
    {
        ["RelativeLocation"]=Value<FVector>(obj,"RelativeLocation",v=>Vector(v)),
        ["RelativeRotation"]=Value<FRotator>(obj,"RelativeRotation",v=>Rotation(v)),
        ["RelativeScale3D"]=Value<FVector>(obj,"RelativeScale3D",v=>Vector(v)),
        ["AttachParent"]=Value<FPackageIndex>(obj,"AttachParent",Reference),
        ["AttachSocketName"]=Value<FName>(obj,"AttachSocketName",v=>v.Text),
        ["bAbsoluteLocation"]=Value<bool>(obj,"bAbsoluteLocation",v=>v),
        ["bAbsoluteRotation"]=Value<bool>(obj,"bAbsoluteRotation",v=>v),
        ["bAbsoluteScale"]=Value<bool>(obj,"bAbsoluteScale",v=>v)
    };
    private static object Inspect(UObject obj)
    {
        var chain=new List<object>();
        var seen=new HashSet<string>(StringComparer.Ordinal);
        var effective=new Dictionary<string,object>();
        string status="template_chain_ended";
        UObject? current=obj;
        for(int depth=0;current!=null;depth++)
        {
            if(depth>=32){status="template_depth_limit";break;}
            string name=current.GetPathName();
            if(!seen.Add(name)){status="template_cycle";break;}
            var fields=Fields(current);
            foreach(var (key,value) in fields)
            {
                if(value!=null&&!effective.ContainsKey(key))
                    effective.Add(key,new{source=name,depth,property=value});
            }
            chain.Add(new{path=name,export_class=current.ExportType,runtime_type=current.GetType().FullName,
                template=current.Template?.GetPathName(),fields});
            if(current.Template==null)break;
            try
            {
                if(!current.Template.TryLoad(out var next)||next==null)
                {status="template_load_unavailable";break;}
                current=next;
            }
            catch(Exception ex){status="template_load_failed:"+ex.GetType().Name;break;}
        }
        object? parserFields=null;
        if(obj is USceneComponent)
        {
            object? Member(string key)
            {
                var f=obj.GetType().GetField(key,System.Reflection.BindingFlags.Public|System.Reflection.BindingFlags.Instance);
                return f?.GetValue(obj);
            }
            parserFields=new{
                translation_cm=Member("RelativeLocation") is FVector v?Vector(v):null,
                rotation_deg=Member("RelativeRotation") is FRotator r?Rotation(r):null,
                scale=Member("RelativeScale3D") is FVector s?Vector(s):null,
                attach_parent=Member("AttachParent") is FPackageIndex p?Reference(p):null,
                provenance="parser_component_fields_not_independently_verified"};
        }
        return new{path=obj.GetPathName(),outer=obj.Outer?.GetPathName(),export_class=obj.ExportType,
            template_status=status,source_chain=chain,first_serialized_properties=effective,
            parser_fields=parserFields,placement_resolved=false};
    }
    public static int RunWorldRoots(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-world-root-sources <authorized-paks> <EGame> <blocks.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(File.Exists(args[4])||!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase))throw new ArgumentException("Expected new JSON report");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var report=input.RootElement;
        if(report.GetProperty("schema").GetString()!="ai3d.unreal-content-block-inspection.v1")
            throw new InvalidDataException("Expected content block report");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        var records=new List<object>();
        var errors=new List<object>();
        var seen=new HashSet<string>(StringComparer.Ordinal);
        int candidates=0;
        foreach(var entry in report.GetProperty("packages").EnumerateArray())
        {
            string path=entry.GetProperty("package").GetString()!;
            var blocks=entry.GetProperty("blocks").EnumerateArray()
                .Where(b=>b.GetProperty("kind").GetString()=="standard").ToArray();
            if(blocks.Length==0)continue;
            candidates+=blocks.Length;
            try
            {
                var package=provider.LoadPackage(path);
                foreach(var block in blocks)
                {
                    string actor=block.GetProperty("actor").GetProperty("path").GetString()!;
                    try
                    {
                        var root=block.GetProperty("root_component_record");
                        string name=root.GetProperty("path").GetString()!;
                        int i=root.GetProperty("export_index").GetInt32()-1;
                        var obj=package.ExportsLazy[i].Value;
                        if(obj.GetPathName()!=name||obj.Outer?.GetPathName()!=actor)
                            throw new InvalidDataException("Root identity mismatch");
                        if(!seen.Add(name))throw new InvalidDataException("Duplicate root");
                        records.Add(new{package=path,actor,root=Inspect(obj)});
                    }
                    catch(Exception ex){errors.Add(new{package=path,actor,error=ex.GetType().Name+": "+ex.Message});}
                }
            }
            catch(Exception ex){errors.Add(new{package=path,error=ex.GetType().Name+": "+ex.Message});}
        }
        var summary=new{standard_blocks=candidates,roots_inspected=records.Count,errors=errors.Count,placement_resolved=false};
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,new{schema="ai3d.unreal-world-root-sources.v1",engine=game.ToString(),summary,records,errors},options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        return records.Count==candidates&&errors.Count==0?0:3;
    }

    public static int Run(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-component-transform-sources <authorized-paks> <EGame> <indexed-level.umap> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(!args[3].EndsWith(".umap",StringComparison.OrdinalIgnoreCase)||
           !args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[4]))
            throw new ArgumentException("Expected indexed level and new JSON report");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        return InspectLevel(provider,game,args[3],args[4]).Errors>0?3:0;
    }

    private static (int Components,int Errors) InspectLevel(DefaultFileProvider provider,EGame game,string path,string outputPath)
    {
        var package=provider.LoadPackage(path);
        var records=new List<object>();
        var errors=new List<object>();
        for(int i=0;i<package.ExportsLazy.Length;i++)
        {
            try
            {
                var obj=package.ExportsLazy[i].Value;
                if(obj is not USceneComponent&&!obj.Properties.Any(p=>p.Name.Text is "RelativeLocation" or
                    "RelativeRotation" or "RelativeScale3D" or "StaticMesh" or "AttachParent"))continue;
                records.Add(Inspect(obj));
            }
            catch(Exception ex){errors.Add(new{export_index=i+1,error=ex.GetType().Name,message=ex.Message});}
        }
        var summary=new{components=records.Count,export_errors=errors.Count,placement_resolved=false};
        var result=new{schema="ai3d.unreal-component-transform-sources.v1",engine=game.ToString(),package=path,
            summary,records,errors,caveats=new[]{
                "First serialized values are provenance candidates, not verified effective runtime values.",
                "Missing properties are not substituted with identity. Parser fields are recorded separately.",
                "Template attachment references may need instance remapping. Socket and absolute-transform semantics are unresolved.",
                "No geometry export or world placement."}};
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var output=new FileStream(outputPath,FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,result,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        return (records.Count,errors.Count);
    }

    public static int RunBatch(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-world-component-sources <authorized-paks> <EGame> <assembly-directory> <new-directory> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(Directory.Exists(args[4])||File.Exists(args[4]))throw new ArgumentException("Expected new directory");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var input=JsonDocument.Parse(File.ReadAllText(Path.Combine(args[3],"index.json")));
        var index=input.RootElement;
        if(index.GetProperty("schema").GetString()!="ai3d.unreal-assembly-batch.v1"||
            index.GetProperty("engine").GetString()!=game.ToString())throw new InvalidDataException("Assembly index mismatch");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        Directory.CreateDirectory(args[4]);
        var records=new List<object>();
        var seen=new HashSet<string>(StringComparer.Ordinal);
        int done=0,skipped=0,review=0,components=0,n=0;
        foreach(var entry in index.GetProperty("packages").EnumerateArray())
        {
            string path=entry.GetProperty("package").GetString()!;
            var roles=entry.GetProperty("roles").EnumerateArray().Select(r=>r.GetString()).ToArray();
            if(!seen.Add(path))throw new InvalidDataException("Duplicate package");
            string status;string? file=null,error=null;int count=0;
            n++;
            if(entry.GetProperty("mesh_components").GetInt32()==0||
                !roles.Any(r=>r is "base" or "visual" or "unclassified"))
            {status="skipped_no_primary_candidate_geometry";skipped++;}
            else
            {
                try
                {
                    if(entry.GetProperty("status").GetString()!="serialized_metadata_read")
                        throw new InvalidDataException("Incomplete assembly metadata");
                    string name=$"sources_{n:D4}.json";
                    var result=InspectLevel(provider,game,path,Path.Combine(args[4],name));
                    file=name;count=result.Components;components+=count;
                    status=result.Errors==0?"read":"review_required";
                    if(result.Errors==0)done++;else review++;
                }
                catch(Exception ex){status="failed";error=ex.GetType().Name+": "+ex.Message;review++;}
            }
            records.Add(new{package=path,roles,file,status,error,components=count});
            Console.WriteLine($"[{n}] {status} components={count}: {path}");
        }
        var summary=new{packages=n,read_packages=done,skipped_packages=skipped,review_packages=review,
            components,placement_resolved=false};
        using(var stream=new FileStream(Path.Combine(args[4],"index.json"),FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(stream,new{schema="ai3d.unreal-world-component-sources.v1",engine=game.ToString(),summary,records},
                new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        return review>0?3:0;
    }
}
