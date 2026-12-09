using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Versions;

// Inspect exact ResourceNodeData-bearing packages already identified in the local POI
// inventory. No reference traversal, raw data extraction or spawn inference.
internal static class ResourceDataInspector
{
    private static readonly HashSet<string> Related = new(StringComparer.Ordinal)
        {"ResourceNodeData","DuneWorldGenerator","DuneWorldPartitioner","ContentBlockWorldComponent","DuneWorldSettings"};
    internal static Dictionary<string,int> Select(JsonElement input)
    {
        if(input.GetProperty("schema").GetString()!="ai3d.world-poi-candidates.v1")
            throw new InvalidDataException("Expected world POI candidate index");
        var result=new Dictionary<string,int>(StringComparer.Ordinal);
        foreach(var row in input.GetProperty("resource_system_packages").EnumerateArray())
        {
            if(!row.GetProperty("export_classes").TryGetProperty("ResourceNodeData",out var count))continue;
            var path=row.GetProperty("package").GetString()??"";
            if(!path.EndsWith(".umap",StringComparison.OrdinalIgnoreCase) ||
               path.Contains('\\') || path.Split('/').Any(p=>p is "" or "." or ".."))
                throw new InvalidDataException("Invalid package path");
            if(count.GetInt32()<1 || !result.TryAdd(path,count.GetInt32()))
                throw new InvalidDataException("Invalid or duplicate ResourceNodeData package");
        }
        if(result.Count is <1 or >4096)throw new InvalidDataException("Unexpected package count");
        if(input.GetProperty("resource_system_export_classes").GetProperty("ResourceNodeData").GetInt32()!=result.Values.Sum())
            throw new InvalidDataException("ResourceNodeData count mismatch");
        return result;
    }
    private static object Inspect(UObject obj, int index)
    {
        var walker=new BlockDefinitionInspector.Walker(typedValues:true);
        var props=obj.Properties.Take(512).ToArray();
        if(props.Length!=obj.Properties.Count)walker.Truncated++;
        var fields=props.Select((p,i)=>walker.Tag(p,$"{p.Name.Text}[{i}]",0)).ToArray();
        return new{export_index=index,export_class=obj.ExportType,runtime_type=obj.GetType().Name,
            path=obj.GetPathName(),outer=obj.Outer?.GetPathName(),template=obj.Template?.GetPathName(),
            property_count=obj.Properties.Count,property_names=obj.Properties.Select(p=>p.Name.Text).ToArray(),
            visited_nodes=walker.Nodes,opaque_nodes=walker.Opaque,truncation_count=walker.Truncated,
            properties=fields,references=walker.References,errors=walker.Errors};
    }
    public static int Run(string[] args)
    {
        bool compact=args[0]=="decode-resource-points";
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-resource-data <authorized-paks> <EGame> <poi-index.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(File.Exists(args[4])||!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Expected new JSON output");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var targets=Select(input.RootElement);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        using var file=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write);
        using var writer=new Utf8JsonWriter(file);
        writer.WriteStartObject();writer.WriteString("schema",compact?"ai3d.resource-point-data.v1":"ai3d.resource-data-inspection.v1");
        writer.WriteString("engine",game.ToString());writer.WriteBoolean("placement_resolved",false);
        writer.WriteBoolean("runtime_activation_resolved",false);
        writer.WriteStartArray("packages");
        int matched=0,read=0,review=0,n=0,total=0,empty=0;
        long points=0,clusters=0,groups=0,zones=0;int complete=0;
        foreach(var target in targets.OrderBy(x=>x.Key,StringComparer.Ordinal))
        {
            var records=new List<object>();var errors=new List<object>();int actual=0;
            try
            {
                var package=provider.LoadPackage(target.Key);
                for(int i=0;i<package.ExportsLazy.Length;i++)
                {
                    try
                    {
                        var obj=package.ExportsLazy[i].Value;
                        if(!Related.Contains(obj.ExportType)||compact&&obj.ExportType!="ResourceNodeData")continue;
                        if(obj.ExportType=="ResourceNodeData")
                        {
                            actual++;
                            if(obj.Properties.Count==0)empty++;
                        }
                        if(compact)
                        {
                            var result=ResourcePointDecoder.Decode(obj,i+1);
                            records.Add(result.Report);
                            points+=result.Points;clusters+=result.Clusters;groups+=result.Groups;zones+=result.Zones;
                            if(result.Complete)complete++;
                            else if(obj.Properties.Count>0)errors.Add(new{export_index=i+1,error="resource_point_decode_incomplete"});
                        }
                        else records.Add(Inspect(obj,i+1));
                    }
                    catch(Exception e){errors.Add(new{export_index=i+1,error=e.GetType().Name,message=e.Message});}
                }
            }
            catch(Exception e){errors.Add(new{error=e.GetType().Name,message=e.Message});}
            var status=actual==target.Value&&errors.Count==0?"inventory_matched":"review_required";
            if(status=="inventory_matched")matched++;else review++;
            total+=actual;read+=records.Count;
            JsonSerializer.Serialize(writer,new{package=target.Key,expected_resource_data=target.Value,
                observed_resource_data=actual,status,records,errors});
            Console.WriteLine($"[{++n}/{targets.Count}] {status} ResourceNodeData={actual}/{target.Value}: {target.Key}");
        }
        writer.WriteEndArray();
        var summary=new{packages=targets.Count,inventory_matched=matched,review_packages=review,
            expected_resource_data=targets.Values.Sum(),observed_resource_data=total,
            resource_data_with_zero_tagged_properties=empty,related_records=read,
            compact_points=compact,complete_point_objects=complete,decoded_zones=zones,decoded_groups=groups,decoded_clusters=clusters,decoded_points=points,
            placement_resolved=false,runtime_activation_resolved=false};
        writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,summary);writer.WriteEndObject();writer.Flush();
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        return review==0?0:3;
    }
    public static int SelfTest()
    {
        using var d=JsonDocument.Parse("""
        {"schema":"ai3d.world-poi-candidates.v1","resource_system_export_classes":{"ResourceNodeData":3},
        "resource_system_packages":[{"package":"Game/A.umap","export_classes":{"ResourceNodeData":3}},
        {"package":"Game/B.umap","export_classes":{"TemporaryLootSpawner":2}}]}
        """);
        var rows=Select(d.RootElement);
        if(rows.Count!=1||rows["Game/A.umap"]!=3)throw new Exception("Resource selection failed");
        var walker=new BlockDefinitionInspector.Walker(typedValues:true);
        var map=new CUE4Parse.UE4.Assets.Objects.UScriptMap();
        using var result=JsonDocument.Parse(JsonSerializer.Serialize(walker.Walk(map,"fixture",0)));
        if(result.RootElement.GetProperty("status").GetString()!="map"||
           result.RootElement.GetProperty("count").GetInt32()!=0||
           result.RootElement.GetProperty("entries").GetArrayLength()!=0)
            throw new Exception("Typed map traversal failed");
        var strict=new BlockDefinitionInspector.Walker();
        using var opaque=JsonDocument.Parse(JsonSerializer.Serialize(strict.Walk(map,"fixture",0)));
        if(opaque.RootElement.GetProperty("status").GetString()!="opaque")
            throw new Exception("Strict metadata walker changed");
        ResourcePointDecoder.SelfTest();
        Console.WriteLine("Resource data inspector self-test: exact selection, count checks, typed map and strict-mode isolation passed");
        return 0;
    }
}
