using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Assets.Objects.Properties;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Versions;

// Bounded metadata walk. Never follow referenced assets or emit raw buffers.
internal static class BlockDefinitionInspector
{
    private static JsonElement Field(JsonElement e,string name)=>
        e.ValueKind==JsonValueKind.Object && e.TryGetProperty(name,out var v)?v:default;
    private static string? Str(JsonElement e,string name)
    {
        var v=Field(e,name);
        return v.ValueKind==JsonValueKind.String?v.GetString():null;
    }
    internal static (string Path,int References) Select(JsonElement report,string name)
    {
        if(Str(report,"schema")!="ai3d.unreal-content-block-inspection.v1")
            throw new InvalidDataException("Expected content-block inspection v1");
        if(string.IsNullOrWhiteSpace(name)||name.Contains('/')||name.Contains('.'))
            throw new ArgumentException("Supply an exact short block asset name");
        var refs=new Dictionary<string,int>(StringComparer.Ordinal);
        foreach(var package in report.GetProperty("packages").EnumerateArray())
        foreach(var block in package.GetProperty("blocks").EnumerateArray())
        {
            if(Str(block,"kind")!="standard")continue;
            var probe=Field(Field(Field(block,"actor"),"block_property_probes"),"m_TerrainBlockAsset");
            var path=Str(Field(Field(probe,"interpretations"),"object_reference"),"path");
            if(path==null||!path.StartsWith("/Game/",StringComparison.Ordinal))continue;
            if(!string.Equals(path[(path.LastIndexOf('.')+1)..],name,StringComparison.Ordinal))continue;
            refs[path]=refs.GetValueOrDefault(path)+1;
        }
        if(refs.Count!=1)throw new InvalidDataException($"Expected one exact asset path for {name}; found {refs.Count}");
        var r=refs.Single();return(r.Key,r.Value);
    }

    internal sealed class Walker(bool typedValues=false)
    {
        private const int MaxDepth=12,MaxNodes=20000,MaxItems=512;
        public int Nodes, Opaque, Truncated;
        public readonly List<object> References=[];
        public readonly List<object> Errors=[];
        private static string? TypeName(object? value)=>value?.GetType().Name;
        public object? Tag(FPropertyTag p,string field,int depth)
        {
            return new {name=p.Name.Text,property_type=p.PropertyType.Text,
                parser_type=TypeName(p.Tag),data=Walk(p.Tag?.GenericValue,field,depth)};
        }
        internal object? Walk(object? value,string field,int depth)
        {
            if(depth>MaxDepth||Nodes>=MaxNodes){Truncated++;return new{status="budget_limit"};}
            Nodes++;
            try
            {
                switch(value)
                {
                    case null: return new{status="null_or_undecoded"};
                    case FPackageIndex index:
                    {
                        if(index.IsNull)return new{status="null_reference"};
                        string? path=index.ResolvedObject?.GetPathName();
                        References.Add(new{field,kind="object",path,index=index.Index});
                        return new{status=path==null?"unresolved_reference":"reference",path,index=index.Index};
                    }
                    case FSoftObjectPath soft:
                    {
                        var path=soft.ToString();
                        References.Add(new{field,kind="soft_object",path});
                        return new{status="soft_reference_candidate",path};
                    }
                    case FName name:
                        return new{status="name",value=name.Text};
                    case FScriptStruct script:
                        return new{status="struct",struct_type=TypeName(script.StructType),
                            data=Walk(script.StructType,field,depth+1)};
                    case FStructFallback fallback:
                    {
                        var properties=fallback.Properties.Take(MaxItems).ToArray();
                        if(fallback.Properties.Count>properties.Length)Truncated++;
                        return new{status="struct_fields",count=fallback.Properties.Count,
                            fields=properties.Select((p,i)=>Tag(p,$"{field}.{p.Name.Text}[{i}]",depth+1)).ToArray()};
                    }
                    case UScriptArray array:
                    {
                        var items=array.Properties.Take(MaxItems).ToArray();
                        if(array.Properties.Count>items.Length)Truncated++;
                        return new{status="array",count=array.Properties.Count,
                            items=items.Select((p,i)=>Walk(p?.GenericValue,$"{field}[{i}]",depth+1)).ToArray()};
                    }
                    case UScriptMap map when typedValues:
                    {
                        var items=map.Properties.Take(MaxItems).ToArray();
                        if(map.Properties.Count>items.Length)Truncated++;
                        return new{status="map",count=map.Properties.Count,
                            entries=items.Select((p,i)=>new{
                                key_parser_type=TypeName(p.Key),value_parser_type=TypeName(p.Value),
                                key=Walk(p.Key.GenericValue,$"{field}.key[{i}]",depth+1),
                                value=Walk(p.Value?.GenericValue,$"{field}.value[{i}]",depth+1)
                            }).ToArray()};
                    }
                    case UScriptSet set when typedValues:
                    {
                        var items=set.Properties.Take(MaxItems).ToArray();
                        if(set.Properties.Count>items.Length)Truncated++;
                        return new{status="set",count=set.Properties.Count,
                            items=items.Select((p,i)=>Walk(p?.GenericValue,$"{field}[{i}]",depth+1)).ToArray()};
                    }
                    case string s when typedValues:
                        if(s.Length>1024){Truncated++;return new{status="string_preview",length=s.Length,value=s[..1024]};}
                        return new{status="string",value=s};
                    case FVector v when typedValues:
                        return new{status="vector",value=new double[]{v.X,v.Y,v.Z}};
                    case FRotator r when typedValues:
                        return new{status="rotator",value=new{pitch=r.Pitch,yaw=r.Yaw,roll=r.Roll}};
                    case FTransform t when typedValues:
                        return new{status="transform",translation_cm=new double[]{t.Translation.X,t.Translation.Y,t.Translation.Z},
                            rotation_xyzw=new double[]{t.Rotation.X,t.Rotation.Y,t.Rotation.Z,t.Rotation.W},
                            scale=new double[]{t.Scale3D.X,t.Scale3D.Y,t.Scale3D.Z}};
                    case bool or byte or sbyte or short or ushort or int or uint or long or ulong when typedValues:
                        return new{status="scalar",value};
                    case float f when typedValues && float.IsFinite(f):
                        return new{status="scalar",value=f};
                    case double d when typedValues && double.IsFinite(d):
                        return new{status="scalar",value=d};
                    // Unknown native structs and binary payloads remain opaque.
                    default: Opaque++;return new{status="opaque",runtime_type=TypeName(value)};
                }
            }
            catch(Exception ex)
            {
                Errors.Add(new{field,error=ex.GetType().Name,message=ex.Message});
                return new{status="probe_failed"};
            }
        }
    }
    public static int Run(string[] args)
    {
        if(args.Length is not (7 or 8)||args[6]!="--authorized")
            throw new ArgumentException("inspect-block-definition <authorized-paks> <EGame> <block-report.json> <exact-block-name> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!args[5].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[5]))
            throw new ArgumentException("Expected a new .json report");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings missing",args[7]);
        (string Path,int References) target;
        using(var input=File.OpenRead(args[3]))
        using(var report=JsonDocument.Parse(input))
            target=Select(report.RootElement,args[4]);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();provider.Mount();
        return Inspect(provider,game,target,args[5]);
    }

    // Exact paths already observed in the selected world report. No guessing
    // or short-name matching in batch mode.
    internal static Dictionary<string,int> AllStandard(JsonElement report)
    {
        if(Str(report,"schema")!="ai3d.unreal-content-block-inspection.v1")
            throw new InvalidDataException("Expected content-block inspection v1");
        var refs=new Dictionary<string,int>(StringComparer.Ordinal);
        int unresolved=0;
        foreach(var package in report.GetProperty("packages").EnumerateArray())
        foreach(var block in package.GetProperty("blocks").EnumerateArray())
        {
            if(Str(block,"kind")!="standard")continue;
            var probe=Field(Field(Field(block,"actor"),"block_property_probes"),"m_TerrainBlockAsset");
            var path=Str(Field(Field(probe,"interpretations"),"object_reference"),"path");
            if(path==null||!path.StartsWith("/Game/",StringComparison.Ordinal)){unresolved++;continue;}
            refs[path]=refs.GetValueOrDefault(path)+1;
        }
        if(unresolved>0)throw new InvalidDataException($"Unresolved standard definition references: {unresolved}");
        return refs;
    }

    internal static int RunBatch(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-block-definitions <authorized-paks> <EGame> <block-report.json> <new-directory> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        if(Directory.Exists(args[4])||File.Exists(args[4]))throw new ArgumentException("Expected new output directory");
        using var report=JsonDocument.Parse(File.ReadAllText(args[3]));
        var targets=AllStandard(report.RootElement);
        if(targets.Count is <1 or >4096)throw new InvalidDataException("Invalid definition count");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        Directory.CreateDirectory(args[4]);
        var rows=new List<object>();
        int n=0,ok=0;
        foreach(var target in targets.OrderBy(x=>x.Key,StringComparer.Ordinal))
        {
            string file=$"definition_{++n:D4}.json";
            string status;
            string? error=null;
            try
            {
                status=Inspect(provider,game,(target.Key,target.Value),Path.Combine(args[4],file))==0?"read":"review_required";
                if(status=="read")ok++;
            }
            catch(Exception ex){status="failed";error=ex.GetType().Name+": "+ex.Message;}
            rows.Add(new{asset_path=target.Key,standard_actor_references=target.Value,file,status,error});
            Console.WriteLine($"[{n}/{targets.Count}] {status}: {target.Key}");
        }
        var index=new{schema="ai3d.unreal-block-definition-batch.v1",engine=game.ToString(),
            definitions=targets.Count,standard_actor_references=targets.Values.Sum(),
            complete_definitions=ok,review_or_failed=targets.Count-ok,placement_resolved=false,records=rows};
        using(var output=new FileStream(Path.Combine(args[4],"index.json"),FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,index,new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine($"Definitions: {ok}/{targets.Count} read; {targets.Values.Sum()} standard actor references");
        return ok==targets.Count?0:3;
    }

    private static int Inspect(DefaultFileProvider provider,EGame game,(string Path,int References) target,string outputPath)
    {
        var obj=provider.LoadPackageObject(target.Path)
            ??throw new InvalidDataException("Selected definition could not be loaded");
        if(!string.Equals(obj.GetPathName(),target.Path,StringComparison.Ordinal))
            throw new InvalidDataException("Loaded object does not match the selected definition");
        var walker=new Walker();
        var properties=obj.Properties.Take(512).ToArray();
        if(obj.Properties.Count>properties.Length)walker.Truncated++;
        var fields=properties.Select((p,i)=>walker.Tag(p,$"{p.Name.Text}[{i}]",0)).ToArray();
        var summary=new{status=walker.Errors.Count>0||walker.Truncated>0?"metadata_review_required":"bounded_metadata_read",
            asset_path=target.Path,standard_actor_references=target.References,export_class=obj.ExportType,
            serialized_properties=obj.Properties.Count,visited_nodes=walker.Nodes,
            reference_candidates=walker.References.Count,opaque_nodes=walker.Opaque,
            truncation_count=walker.Truncated,probe_errors=walker.Errors.Count,
            dependency_graph_resolved=false,placement_resolved=false};
        var result=new{schema="ai3d.unreal-block-definition-inspection.v1",engine=game.ToString(),
            summary,properties=fields,references=walker.References,errors=walker.Errors,
            caveats=new[]{"Only the selected object is inspected; references are not recursively opened.",
                "Null or opaque fields are not evidence of empty data. Maps, sets and unknown native structures are not interpreted.",
                "Reference candidates do not establish runtime dependency semantics or placement.",
                "No geometry or binary payload exported. Use only authorized sources."}};
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var output=new FileStream(outputPath,FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,result,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        Console.WriteLine($"Report: {outputPath}");
        return walker.Errors.Count>0||walker.Truncated>0?3:0;
    }
    public static int SelfTest()
    {
        using var report=JsonDocument.Parse("""
        {"schema":"ai3d.unreal-content-block-inspection.v1","packages":[{"blocks":[
          {"kind":"standard","actor":{"block_property_probes":{"m_TerrainBlockAsset":{"interpretations":{"object_reference":{"path":"/Game/Test/Block.Block"}}}}}},
          {"kind":"standard","actor":{"block_property_probes":{"m_TerrainBlockAsset":{"interpretations":{"object_reference":{"path":"/Game/Test/Block.Block"}}}}}},
          {"kind":"event","actor":{"block_property_probes":{"m_TerrainBlockAsset":{"interpretations":{"object_reference":{"path":"/Game/Test/Block.Block"}}}}}}
        ]}]}
        """);
        if(AllStandard(report.RootElement).Count!=1||AllStandard(report.RootElement)["/Game/Test/Block.Block"]!=2)
            throw new Exception("Batch reference selection failed");
        if(Select(report.RootElement,"Block")!=("/Game/Test/Block.Block",2))
            throw new Exception("Exact standard reference selection failed");
        bool rejected=false;
        try{Select(report.RootElement,"Bloc");}catch(InvalidDataException){rejected=true;}
        if(!rejected)throw new Exception("Partial asset name accepted");
        var walker=new Walker();
        var prop=new FPropertyTag{Name=new FName("Fixture")};
        walker.Tag(prop,"Fixture",0);
        walker.Tag(prop,"Fixture",13);
        if(walker.Nodes!=1||walker.Truncated!=1)throw new Exception("Walk depth budget failed");
        Console.WriteLine("Block definition inspector self-test: exact selection, event exclusion and depth budget passed");
        return 0;
    }
}
