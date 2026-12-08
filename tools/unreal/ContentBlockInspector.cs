using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Versions;

// Candidate metadata only, not a runtime scene or geometry export.
internal static class ContentBlockInspector
{
    internal static string? Kind(string type)
    {
        if(type.Contains("TerrainBlockActor",StringComparison.OrdinalIgnoreCase))
            return type.Contains("MTXEvent",StringComparison.OrdinalIgnoreCase)?"event":"standard";
        if(type.Contains("ContentBlockWorldComponent",StringComparison.OrdinalIgnoreCase) ||
           type.Contains("WorldGenerator",StringComparison.OrdinalIgnoreCase) ||
           type.Contains("WorldPartitioner",StringComparison.OrdinalIgnoreCase))
            return "manager";
        return null;
    }
    internal static bool RelevantProperty(string name)=>
        new[]{"block","asset","level","world","root","transform","location","rotation",
              "scale","attach","template","reference","partition","generator","mesh","instance"}
            .Any(s=>name.Contains(s,StringComparison.OrdinalIgnoreCase));
    private static JsonElement F(JsonElement e,string name)=>
        e.ValueKind==JsonValueKind.Object && e.TryGetProperty(name,out var v)?v:default;
    private static string? S(JsonElement e,string name)
    {
        var v=F(e,name);
        return v.ValueKind==JsonValueKind.String?v.GetString():null;
    }
    private static string? RefPath(JsonElement row,string name)
    {
        var p=F(row,name);
        return F(p,"decoded").ValueKind==JsonValueKind.True?S(F(p,"value"),"path"):null;
    }
    internal static string[] SelectPackages(JsonElement report)
    {
        if(S(report,"schema")!="ai3d.unreal-environment-inspection.v1")
            throw new InvalidDataException("Expected environment inspection v1 report");
        return report.GetProperty("packages").EnumerateArray()
            .Where(p=>F(p,"export_types").ValueKind==JsonValueKind.Object &&
                F(p,"export_types").EnumerateObject().Any(t=>Kind(t.Name) is "standard" or "event"))
            .Select(p=>S(p,"package")??throw new InvalidDataException("Missing package path"))
            .Where(p=>p.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            .Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(p=>p,StringComparer.OrdinalIgnoreCase).ToArray();
    }
    internal static JsonElement? UniqueRoot(JsonElement actor,JsonElement[] rows)
    {
        var root=RefPath(actor,"root_component");
        if(string.IsNullOrWhiteSpace(root))return null;
        var found=rows.Where(r=>S(r,"path")==root && r.TryGetProperty("relative_location_cm",out _)).ToArray();
        return found.Length==1?found[0]:null;
    }
    public static int Run(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("inspect-content-blocks <authorized-paks> <EGame> <environment-report.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[4]))
            throw new ArgumentException("Expected a new .json report");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        string[] paths;
        using(var input=File.OpenRead(args[3]))
        using(var report=JsonDocument.Parse(input))
        {
            if(!string.Equals(S(report.RootElement,"engine"),game.ToString(),StringComparison.Ordinal))
                throw new InvalidDataException("Engine profile differs from inventory");
            paths=SelectPackages(report.RootElement);
        }
        if(paths.Length is <1 or >4096)throw new InvalidDataException("Expected 1–4096 candidate block packages");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        var counts=new Dictionary<string,int>();
        var names=new Dictionary<string,int>();
        int roots=0,locations=0,partial=0,done=0;
        using var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write);
        using var writer=new Utf8JsonWriter(output,new JsonWriterOptions{Indented=true});
        writer.WriteStartObject();
        writer.WriteString("schema","ai3d.unreal-content-block-inspection.v1");
        writer.WriteString("coordinate_space","unreal_native_cm");
        writer.WriteBoolean("placement_resolved",false);
        writer.WriteBoolean("world_membership_resolved",false);
        writer.WritePropertyName("caveats");
        JsonSerializer.Serialize(writer,new[]{
            "Only packages containing block class candidates in the supplied inventory are revisited.",
            "Typed property probes are candidates, not validated content-block semantics; unknown and nested structures remain unresolved.",
            "Root links and relative properties do not establish world transforms or runtime activation.",
            "Event block metadata is kept separate. No geometry, raw payload export or automatic placement."
        });
        writer.WriteStartArray("packages");
        foreach(var path in paths)
        {
            var result=LevelInspector.Inspect(provider,game,path,args.Length==7,inspectBlocks:true);
            if(result.Status!="serialized_metadata_read")partial++;
            var doc=JsonSerializer.SerializeToElement(result.Report);
            var rows=doc.GetProperty("records").EnumerateArray().ToArray();
            var blocks=new List<object>();
            var managers=new List<JsonElement>();
            foreach(var row in rows)
            {
                var kind=S(row,"block_kind");
                if(kind=="manager"){managers.Add(row);continue;}
                if(kind is not ("standard" or "event"))continue;
                counts[kind]=counts.GetValueOrDefault(kind)+1;
                var root=UniqueRoot(row,rows);
                if(root.HasValue)
                {
                    roots++;
                    if(F(F(root.Value,"relative_location_cm"),"decoded").ValueKind==JsonValueKind.True)
                        locations++;
                }
                var props=F(row,"block_property_probes");
                if(props.ValueKind==JsonValueKind.Object)
                    foreach(var p in props.EnumerateObject())names[p.Name]=names.GetValueOrDefault(p.Name)+1;
                blocks.Add(new {kind,actor=row,root_component_record=root,placement_resolved=false});
            }
            writer.WriteStartObject();writer.WriteString("package",path);
            writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,result.Summary);
            writer.WritePropertyName("blocks");JsonSerializer.Serialize(writer,blocks);
            writer.WritePropertyName("managers");JsonSerializer.Serialize(writer,managers);
            writer.WritePropertyName("errors");doc.GetProperty("errors").WriteTo(writer);
            writer.WriteEndObject();writer.Flush();
            Console.WriteLine($"[{++done}/{paths.Length}] {result.Status}; blocks={blocks.Count}, managers={managers.Count} {path}");
        }
        writer.WriteEndArray();
        var summary=new {candidate_packages=paths.Length,partial_packages=partial,
            standard_blocks=counts.GetValueOrDefault("standard"),event_blocks=counts.GetValueOrDefault("event"),
            uniquely_linked_roots=roots,roots_with_explicit_location=locations,
            placement_resolved=false,world_membership_resolved=false};
        writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,summary);
        writer.WritePropertyName("block_property_counts");
        JsonSerializer.Serialize(writer,names.OrderByDescending(p=>p.Value).ThenBy(p=>p.Key)
            .Select(p=>new {property=p.Key,actors=p.Value}));
        writer.WriteEndObject();writer.Flush();
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        Console.WriteLine($"Report: {args[4]}");
        return partial>0?3:0;
    }
    public static int SelfTest()
    {
        if(Kind("BP_TerrainBlockActor_C")!="standard"||Kind("BP_MTXEventTerrainBlockActor_C")!="event"||
           Kind("DuneWorldPartitioner")!="manager"||Kind("StaticMeshActor")!=null||
           !RelevantProperty("ContentBlockAsset")||RelevantProperty("Health"))
            throw new Exception("Classification failed");
        using var d=JsonDocument.Parse("""
        {"schema":"ai3d.unreal-environment-inspection.v1","packages":[
        {"package":"A.umap","export_types":{"BP_TerrainBlockActor_C":2}},
        {"package":"B.umap","export_types":{"DuneWorldGenerator":1}},
        {"package":"C.umap","export_types":{"BP_MTXEventTerrainBlockActor_C":1}}]}
        """);
        if(!SelectPackages(d.RootElement).SequenceEqual(new[]{"A.umap","C.umap"}))
            throw new Exception("Package selection failed");
        using var r=JsonDocument.Parse("""
        [{"root_component":{"decoded":true,"value":{"path":"A.Root"}}},
         {"path":"A.Root","relative_location_cm":null},
         {"path":"B.Root","relative_location_cm":null}]
        """);
        var rows=r.RootElement.EnumerateArray().ToArray();
        if(UniqueRoot(rows[0],rows)==null||UniqueRoot(rows[0],[rows[1],rows[1]])!=null)
            throw new Exception("Root link validation failed");
        Console.WriteLine("Content-block inspector self-test: classification, package selection and unique root links passed");
        return 0;
    }
}
