using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Versions;

// Metadata only. An indexed package candidate is not proof of runtime
// world membership, and an instance component is not an instance transform.
internal static class EnvironmentInspector
{
    internal static string? MeshKind(string type,string runtime)
    {
        var s=type+" "+runtime;
        bool Has(string value)=>s.Contains(value,StringComparison.OrdinalIgnoreCase);
        if(Has("Foliage") && Has("Component") && Has("Mesh")) return "foliage";
        if(Has("HierarchicalInstancedStaticMeshComponent")) return "hism";
        if(Has("InstancedStaticMeshComponent")) return "ism";
        if(Has("StaticMeshComponent")) return "static";
        return null;
    }

    private static string Normalize(string path)=>path.Trim().Replace('\\','/').TrimStart('/');
    internal static string[] Candidates(IEnumerable<string> lines,string root)
    {
        root=Normalize(root).TrimEnd('/');
        if(root.Length==0 || root.Split('/').Any(p=>p is "." or ".." or ""))
            throw new ArgumentException("Expected an exact indexed world directory prefix");
        var prefix=root+"/";
        return lines.Select(Normalize)
            .Where(p=>p.StartsWith(prefix,StringComparison.OrdinalIgnoreCase) &&
                (p.EndsWith(".umap",StringComparison.OrdinalIgnoreCase) ||
                (p.EndsWith(".uasset",StringComparison.OrdinalIgnoreCase) &&
                 p.Split('/').Any(s=>s.Equals("__ExternalActors__",StringComparison.OrdinalIgnoreCase) ||
                                      s.Equals("__ExternalObjects__",StringComparison.OrdinalIgnoreCase)))))
            .Where(p=>!p.Split('/').Any(s=>s is "." or ".." or ""))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(p=>p,StringComparer.OrdinalIgnoreCase).ToArray();
    }

    private static JsonElement Field(JsonElement e,string name)=>
        e.ValueKind==JsonValueKind.Object && e.TryGetProperty(name,out var v)?v:default;
    private static string? Str(JsonElement e,string name)=>
        Field(e,name) is var v && v.ValueKind==JsonValueKind.String?v.GetString():null;
    private static string? MeshPath(JsonElement row)
    {
        var p=Field(row,"static_mesh");
        if(Field(p,"decoded").ValueKind!=JsonValueKind.True)return null;
        return Str(Field(p,"value"),"path");
    }
    private static string Group(string path)
    {
        if(path.Contains("/__ExternalActors__/",StringComparison.OrdinalIgnoreCase) ||
           path.Contains("/__ExternalObjects__/",StringComparison.OrdinalIgnoreCase))return "external_candidate";
        if(path.Contains("/Tiles/LOD/",StringComparison.OrdinalIgnoreCase))return "terrain_lod_candidate";
        if(path.Contains("/Tiles/",StringComparison.OrdinalIgnoreCase))return "tile_candidate";
        if(path.Contains("/SubLevels/",StringComparison.OrdinalIgnoreCase))return "sublevel_candidate";
        return "world_package_candidate";
    }

    public static int Run(string[] args)
    {
        if(args.Length is not (7 or 8) || args[6]!="--authorized")
            throw new ArgumentException("inspect-environment <authorized-paks> <EGame> <indexed-path-list.txt> <world-root-prefix> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(!File.Exists(args[3]))throw new FileNotFoundException("Indexed path list missing",args[3]);
        if(!args[5].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[5]))
            throw new ArgumentException("Expected a new .json report");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings file missing",args[7]);
        var paths=Candidates(File.ReadLines(args[3]),args[4]);
        if(paths.Length==0 || paths.Length>4096)
            throw new ArgumentException("Expected 1–4096 indexed package candidates; narrow the prefix if needed");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();
        provider.Mount();
        var kinds=new Dictionary<string,int>();
        var groups=new Dictionary<string,int>();
        var meshes=new Dictionary<string,int>(StringComparer.OrdinalIgnoreCase);
        int read=0,partial=0,failed=0,components=0,unresolved=0,streaming=0,instanceCandidates=0;
        // Stream package reports rather than retaining the world export graph.
        using var output=new FileStream(args[5],FileMode.CreateNew,FileAccess.Write);
        using var writer=new Utf8JsonWriter(output,new JsonWriterOptions{Indented=true});
        writer.WriteStartObject();
        writer.WriteString("schema","ai3d.unreal-environment-inspection.v1");
        writer.WriteString("engine",game.ToString());
        writer.WriteString("world_root_prefix",args[4]);
        writer.WriteString("coordinate_space","unreal_native_cm");
        writer.WriteBoolean("placement_resolved",false);
        writer.WriteBoolean("world_membership_resolved",false);
        writer.WriteBoolean("instance_placement_resolved",false);
        writer.WritePropertyName("caveats");
        JsonSerializer.Serialize(writer,new[]{
            "Package candidates come from the supplied path inventory; streaming references are recorded, not recursively resolved.",
            "External actor/object paths are considered only if present below the supplied prefix in the inventory; world partition coverage is not established.",
            "Only explicit serialized local properties are reported. Missing mesh references can be inherited from templates.",
            "Instance buffers, attachment hierarchy, level transforms and world origin are not resolved. Counts are component counts, not instance counts.",
            "No geometry extraction or export. Use only authorized sources."
        });
        writer.WriteStartArray("packages");
        foreach(var path in paths)
        {
            var group=Group(path);
            groups[group]=groups.GetValueOrDefault(group)+1;
            var result=LevelInspector.Inspect(provider,game,path,args.Length==8);
            if(result.Status=="serialized_metadata_read")read++;
            else if(result.Status=="package_failed")failed++;
            else partial++;
            var report=JsonSerializer.SerializeToElement(result.Report);
            var records=Field(report,"records");
            var meshRows=new List<JsonElement>();
            var links=new List<JsonElement>();
            if(records.ValueKind==JsonValueKind.Array)
            foreach(var row in records.EnumerateArray())
            {
                if(row.TryGetProperty("static_mesh",out _))
                {
                    components++;
                    meshRows.Add(row);
                    var kind=Str(row,"mesh_kind")??"static_mesh_candidate";
                    kinds[kind]=kinds.GetValueOrDefault(kind)+1;
                    if(kind is "ism" or "hism" or "foliage")instanceCandidates++;
                    var mesh=MeshPath(row);
                    if(string.IsNullOrWhiteSpace(mesh))unresolved++;
                    else meshes[mesh]=meshes.GetValueOrDefault(mesh)+1;
                }
                if(row.TryGetProperty("streaming_levels",out _) ||
                   row.TryGetProperty("level_transform",out _) ||
                   (Str(row,"class")??"").Contains("WorldPartition",StringComparison.OrdinalIgnoreCase) ||
                   (Str(row,"class")??"").Contains("WorldComposition",StringComparison.OrdinalIgnoreCase))
                {
                    links.Add(row);
                    streaming++;
                }
            }
            writer.WriteStartObject();
            writer.WriteString("package",path);
            writer.WriteString("candidate_group",group);
            writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,result.Summary);
            writer.WritePropertyName("export_types");Field(report,"export_types").WriteTo(writer);
            writer.WritePropertyName("mesh_components");JsonSerializer.Serialize(writer,meshRows);
            writer.WritePropertyName("world_and_streaming_records");JsonSerializer.Serialize(writer,links);
            writer.WritePropertyName("errors");Field(report,"errors").WriteTo(writer);
            writer.WriteEndObject();writer.Flush();
            Console.WriteLine($"[{read+partial+failed}/{paths.Length}] {group}: {result.Status}; mesh components={meshRows.Count} {path}");
        }
        writer.WriteEndArray();
        var summary=new {
            status=failed>0||partial>0?"review_required":"candidate_scan_complete",
            candidate_packages=paths.Length, complete_level_reports=read, partial_reports=partial, failed_packages=failed,
            mesh_component_candidates=components, instance_component_candidates=instanceCandidates,
            unresolved_mesh_references=unresolved, unique_explicit_mesh_references=meshes.Count,
            world_and_streaming_records=streaming, package_groups=groups, component_kinds=kinds,
            mounted_containers=provider.MountedVfs.Count, placement_resolved=false, world_membership_resolved=false
        };
        writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,summary);
        writer.WritePropertyName("mesh_reference_counts");
        JsonSerializer.Serialize(writer,meshes.OrderByDescending(p=>p.Value).ThenBy(p=>p.Key)
            .Select(p=>new { mesh_path=p.Key, component_references=p.Value }));
        writer.WriteEndObject();writer.Flush();
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        Console.WriteLine($"Report: {args[5]}");
        return failed>0||partial>0?3:0;
    }

    public static int SelfTest()
    {
        var paths=Candidates([
            "Root/World/Persistent.umap","Root/World/SubLevels/A.umap",
            "Root/World/SubLevels/A.umap","Root/World2/Other.umap",
            "Root/World/__ExternalActors__/a.uasset","Root/World/Material.uasset",
            "Root/World/../Else.umap"
        ],"Root/World/");
        if(paths.Length!=3 || !paths.Contains("Root/World/__ExternalActors__/a.uasset"))
            throw new Exception("Candidate selection failed");
        if(MeshKind("HierarchicalInstancedStaticMeshComponent","UObject")!="hism" ||
           MeshKind("InstancedStaticMeshComponent","UObject")!="ism" ||
           MeshKind("FoliageInstancedStaticMeshComponent","UObject")!="foliage" ||
           MeshKind("Custom","UStaticMeshComponent")!="static" ||
           MeshKind("LandscapeComponent","UObject")!=null)
            throw new Exception("Component classification failed");
        using var d=JsonDocument.Parse("""{"static_mesh":{"decoded":true,"value":{"path":"mesh"}}}""");
        if(MeshPath(d.RootElement)!="mesh")throw new Exception("Mesh reference parsing failed");
        Console.WriteLine("Environment inspector self-test: candidate selection, component classification and reference parsing passed");
        return 0;
    }
}
