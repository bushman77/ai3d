using System.Text.Json;
using System.Text.RegularExpressions;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Versions;

// Explicitly selected definition dependencies; no recursive traversal or geometry export.
internal static class AssemblyInspector
{
    private static JsonElement F(JsonElement e,string name)=>
        e.ValueKind==JsonValueKind.Object && e.TryGetProperty(name,out var v)?v:default;
    private static string? S(JsonElement e,string name)
    {
        var v=F(e,name);
        return v.ValueKind==JsonValueKind.String?v.GetString():null;
    }
    private static string? RefPath(JsonElement e,string name)
    {
        var p=F(e,name);
        return F(p,"decoded").ValueKind==JsonValueKind.True?S(F(p,"value"),"path"):null;
    }
    private static string? MapSuffix(string path)
    {
        if(!path.StartsWith("/Game/",StringComparison.Ordinal) || path.Contains(':') ||
           path.Contains('\\'))return null;
        int dot=path.LastIndexOf('.');
        if(dot<6)return null;
        var package=path[..dot];
        if(package[(package.LastIndexOf('/')+1)..]!=path[(dot+1)..])return null;
        if(package.Split('/').Skip(1).Any(p=>p is "" or "." or ".."))return null;
        return "/Content/"+package[6..]+".umap";
    }
    internal static string Role(string field,string path)
    {
        // Only fields observed as level references, not nested actor or asset references.
        var last=path[(path.LastIndexOf('.')+1)..];
        if(Regex.IsMatch(field,@"\.LodLevel\[\d+\]$"))return "lod";
        if(Regex.IsMatch(field,@"\.BaseLevel\[\d+\]$"))return "base";
        if(!Regex.IsMatch(field,@"\.Level\[\d+\]$"))return "excluded";
        if(!field.Contains(".SubLevels[",StringComparison.Ordinal))return "base";
        if(last.EndsWith("_ArtCollision",StringComparison.OrdinalIgnoreCase))return "collision";
        if(last.EndsWith("_Art",StringComparison.OrdinalIgnoreCase))return "visual";
        return "excluded";
    }
    internal sealed record Dependency(string ObjectPath,string Role,string[] Fields,string[] IndexedMatches);
    internal static Dependency[] Select(JsonElement report,IEnumerable<string> paths)
    {
        if(S(report,"schema")!="ai3d.unreal-block-definition-inspection.v1")
            throw new InvalidDataException("Expected block definition inspection v1");
        var index=paths.Select(p=>p.Trim().Replace('\\','/'))
            .Where(p=>p.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            .Distinct(StringComparer.Ordinal).ToArray();
        var deps=new List<(string Path,string Role,string Field)>();
        foreach(var r in report.GetProperty("references").EnumerateArray())
        {
            var path=S(r,"path");var field=S(r,"field");
            if(path==null||field==null)continue;
            var role=Role(field,path);
            if(role!="excluded")deps.Add((path,role,field));
        }
        var result=deps.GroupBy(d=>(d.Path,d.Role)).Select(g=>{
            var suffix=MapSuffix(g.Key.Path);
            return new Dependency(g.Key.Path,g.Key.Role,g.Select(d=>d.Field).Distinct().ToArray(),
                suffix==null?[]:index.Where(p=>("/"+p.TrimStart('/')).EndsWith(suffix,StringComparison.OrdinalIgnoreCase)).ToArray());
        }).OrderBy(d=>d.Role,StringComparer.Ordinal).ThenBy(d=>d.ObjectPath,StringComparer.Ordinal).ToArray();
        if(result.Length is <1 or >64)throw new InvalidDataException("Expected 1–64 selected dependency candidates");
        return result;
    }

    internal static object AuditMesh(JsonElement row,JsonElement[] rows)
    {
        var path=S(row,"path");var owner=S(row,"outer");
        var matches=rows.Where(r=>owner!=null&&S(r,"path")==owner&&r.TryGetProperty("root_component",out _)).ToArray();
        var root=matches.Length==1?RefPath(matches[0],"root_component"):null;
        var parent=RefPath(row,"attach_parent");
        var issues=new List<string>();
        if(RefPath(row,"static_mesh")==null)issues.Add("mesh_reference_unresolved");
        if(matches.Length!=1)issues.Add("owner_not_uniquely_linked");
        if(root==null)issues.Add("actor_root_unresolved");
        if(root!=null&&root!=path)issues.Add("nonroot_component");
        if(parent!=null)issues.Add("attachment_requires_resolution");
        if(F(row,"attach_parent").ValueKind==JsonValueKind.Object&&
           F(F(row,"attach_parent"),"decoded").ValueKind!=JsonValueKind.True)issues.Add("attachment_undecoded");
        if(S(row,"template")!=null)issues.Add("template_inheritance_unresolved");
        foreach(var key in new[]{"relative_location_cm","relative_rotation_deg","relative_scale"})
            if(F(F(row,key),"decoded").ValueKind!=JsonValueKind.True)issues.Add(key+"_not_explicit");
        foreach(var key in new[]{"absolute_location","absolute_rotation","absolute_scale"})
            if(F(row,key).ValueKind==JsonValueKind.Object&&F(F(row,key),"value").ValueKind!=JsonValueKind.False)
                issues.Add(key+"_requires_review");
        if(S(row,"mesh_kind") is "ism" or "hism" or "foliage")issues.Add("instance_placement_unresolved");
        return new{component_path=path,mesh_path=RefPath(row,"static_mesh"),owner_path=owner,
            owner_uniquely_linked=matches.Length==1,actor_root_path=root,
            is_actor_root=root!=null&&root==path,attach_parent_path=parent,
            issues,placement_resolved=false};
    }

    public static int Run(string[] args)
    {
        if(args.Length is not (7 or 8)||args[6]!="--authorized")
            throw new ArgumentException("inspect-assembly <authorized-paks> <EGame> <definition-report.json> <indexed-path-list.txt> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!args[5].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[5]))
            throw new ArgumentException("Expected a new .json report");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings missing",args[7]);
        Dependency[] deps;string? definition;bool sourceIncomplete;
        using(var input=File.OpenRead(args[3]))
        using(var doc=JsonDocument.Parse(input))
        {
            var report=doc.RootElement;
            if(S(report,"engine")!=game.ToString())throw new InvalidDataException("Engine profile differs from definition report");
            definition=S(F(report,"summary"),"asset_path");
            sourceIncomplete=S(F(report,"summary"),"status")!="bounded_metadata_read";
            deps=Select(report,File.ReadLines(args[4]));
        }
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();provider.Mount();
        int read=0,partial=0,missing=0,components=0,refs=0,roots=0;
        var meshPaths=new Dictionary<string,int>(StringComparer.Ordinal);
        var roleCounts=new Dictionary<string,int>();
        using var output=new FileStream(args[5],FileMode.CreateNew,FileAccess.Write);
        using var writer=new Utf8JsonWriter(output,new JsonWriterOptions{Indented=true});
        writer.WriteStartObject();
        writer.WriteString("schema","ai3d.unreal-assembly-inspection.v1");
        writer.WriteString("engine",game.ToString());
        writer.WriteString("definition",definition);
        writer.WriteString("coordinate_space","unreal_native_cm");
        writer.WriteBoolean("placement_resolved",false);
        writer.WriteBoolean("runtime_activation_resolved",false);
        writer.WritePropertyName("caveats");
        JsonSerializer.Serialize(writer,new[]{
            "Roles are inferred from field paths and naming, not verified rendering or collision semantics.",
            "Only explicitly selected base, visual, LOD and collision candidate map references are inspected. Other and nested dependencies are excluded.",
            "Indexed map matching must be unique. The inventory may be incomplete.",
            "Local serialized transforms and ownership links are not a placement manifest. Template inheritance, attachments, streaming transforms, instance buffers and runtime activation remain unresolved.",
            "No geometry or binary payload exported. Use authorized sources only."
        });
        writer.WriteStartArray("dependencies");
        foreach(var dep in deps)
        {
            roleCounts[dep.Role]=roleCounts.GetValueOrDefault(dep.Role)+1;
            writer.WriteStartObject();
            writer.WriteString("object_path",dep.ObjectPath);writer.WriteString("role",dep.Role);
            writer.WritePropertyName("source_fields");JsonSerializer.Serialize(writer,dep.Fields);
            writer.WritePropertyName("indexed_matches");JsonSerializer.Serialize(writer,dep.IndexedMatches);
            if(dep.IndexedMatches.Length!=1)
            {
                missing++;
                writer.WriteString("status",dep.IndexedMatches.Length==0?"no_index_match":"ambiguous_index_match");
                writer.WriteEndObject();writer.Flush();
                Console.WriteLine($"{dep.Role}: unresolved indexed path {dep.ObjectPath}");
                continue;
            }
            var result=LevelInspector.Inspect(provider,game,dep.IndexedMatches[0],args.Length==8);
            if(result.Status=="serialized_metadata_read")read++;else partial++;
            var doc=JsonSerializer.SerializeToElement(result.Report);
            var rows=doc.GetProperty("records").EnumerateArray().ToArray();
            var meshes=rows.Where(r=>r.TryGetProperty("static_mesh",out _)).ToArray();
            components+=meshes.Length;
            foreach(var row in meshes)
            {
                var mesh=RefPath(row,"static_mesh");
                if(mesh!=null){refs++;meshPaths[mesh]=meshPaths.GetValueOrDefault(mesh)+1;}
                var p=S(row,"path");var owner=S(row,"outer");
                if(p!=null&&owner!=null&&rows.Count(r=>S(r,"path")==owner&&RefPath(r,"root_component")==p)==1)roots++;
            }
            writer.WriteString("status",result.Status);
            writer.WritePropertyName("mesh_hierarchy_audit");JsonSerializer.Serialize(writer,meshes.Select(r=>AuditMesh(r,rows)));
            writer.WritePropertyName("level_report");doc.WriteTo(writer);
            writer.WriteEndObject();writer.Flush();
            Console.WriteLine($"{dep.Role}: {result.Status}; mesh candidates={meshes.Length} {dep.IndexedMatches[0]}");
        }
        writer.WriteEndArray();
        var summary=new{status=sourceIncomplete||partial>0||missing>0?"review_required":"candidate_metadata_read",
            dependencies=deps.Length,complete_level_reports=read,partial_reports=partial,
            unresolved_index_matches=missing,definition_report_incomplete=sourceIncomplete,
            mesh_component_candidates=components,explicit_mesh_references=refs,
            unique_mesh_references=meshPaths.Count,root_link_candidates=roots,
            role_counts=roleCounts,placement_resolved=false,runtime_activation_resolved=false};
        writer.WritePropertyName("summary");JsonSerializer.Serialize(writer,summary);
        writer.WritePropertyName("mesh_reference_counts");
        JsonSerializer.Serialize(writer,meshPaths.OrderByDescending(p=>p.Value).ThenBy(p=>p.Key)
            .Select(p=>new{mesh_path=p.Key,component_references=p.Value}));
        writer.WriteEndObject();writer.Flush();
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        Console.WriteLine($"Report: {args[5]}");
        return sourceIncomplete||partial>0||missing>0?3:0;
    }
    // Batch uses the same proven role classifier, but keeps every other
    // exact indexed map reference visible as an unclassified candidate.
    public static int RunBatch(string[] args)
    {
        if(args.Length is not (7 or 8)||args[6]!="--authorized")
            throw new ArgumentException("inspect-assemblies <authorized-paks> <EGame> <definition-directory> <indexed-map-list.txt> <new-directory> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings missing",args[7]);
        if(Directory.Exists(args[5])||File.Exists(args[5]))throw new ArgumentException("Expected new output directory");
        using var indexDoc=JsonDocument.Parse(File.ReadAllText(Path.Combine(args[3],"index.json")));
        var index=indexDoc.RootElement;
        if(S(index,"schema")!="ai3d.unreal-block-definition-batch.v1"||S(index,"engine")!=game.ToString())
            throw new InvalidDataException("Definition index schema or engine mismatch");
        var maps=File.ReadLines(args[4]).Select(p=>p.Trim().Replace('\\','/'))
            .Where(p=>p.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            .Distinct(StringComparer.Ordinal).ToArray();
        if(maps.Length==0)throw new InvalidDataException("No indexed maps");
        var links=new List<object>();
        var selected=new Dictionary<string,HashSet<string>>(StringComparer.Ordinal);
        var definitions=new HashSet<string>(StringComparer.Ordinal);
        int unresolved=0,unread=0,unclassified=0;
        foreach(var entry in index.GetProperty("records").EnumerateArray())
        {
            string name=S(entry,"asset_path")??throw new InvalidDataException("Missing definition path");
            if(!definitions.Add(name))throw new InvalidDataException("Duplicate definition");
            string file=S(entry,"file")??"";
            if(Path.GetFileName(file)!=file||!Regex.IsMatch(file,@"^definition_\d+\.json$"))
                throw new InvalidDataException("Invalid definition filename");
            if(S(entry,"status")!="read"){unread++;continue;}
            using var d=JsonDocument.Parse(File.ReadAllText(Path.Combine(args[3],file)));
            var report=d.RootElement;
            if(S(report,"schema")!="ai3d.unreal-block-definition-inspection.v1"||S(report,"engine")!=game.ToString()||
               S(F(report,"summary"),"asset_path")!=name)throw new InvalidDataException("Definition identity mismatch");
            var candidates=new List<(string Path,string Role,string Field,string[] Matches)>();
            foreach(var reference in report.GetProperty("references").EnumerateArray())
            {
                string? path=S(reference,"path"),field=S(reference,"field");
                if(path==null||field==null)continue;
                string role=Role(field,path);
                string? suffix=MapSuffix(path);
                string[] matches=suffix==null?[]:maps.Where(p=>("/"+p.TrimStart('/')).EndsWith(suffix,StringComparison.OrdinalIgnoreCase)).ToArray();
                if(role=="excluded"&&matches.Length==0)continue;
                candidates.Add((path,role=="excluded"?"unclassified":role,field,matches));
            }
            foreach(var group in candidates.GroupBy(r=>(r.Path,r.Role)))
            {
                var matches=group.First().Matches;
                if(matches.Length!=1)unresolved++;
                if(group.Key.Role=="unclassified")unclassified++;
                links.Add(new{definition=name,object_path=group.Key.Path,role=group.Key.Role,
                    fields=group.Select(r=>r.Field).Distinct().ToArray(),indexed_matches=matches,
                    status=matches.Length==1?"unique_index_match":matches.Length==0?"no_index_match":"ambiguous_index_match"});
                if(matches.Length==1)
                {
                    if(!selected.TryGetValue(matches[0],out var roles)){roles=new(StringComparer.Ordinal);selected.Add(matches[0],roles);}
                    roles.Add(group.Key.Role);
                }
            }
        }
        if(selected.Count is <1 or >4096)throw new InvalidDataException("Expected 1–4096 unique candidate packages");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();provider.Mount();
        Directory.CreateDirectory(args[5]);
        var packages=new List<object>();
        var meshPaths=new HashSet<string>(StringComparer.Ordinal);
        int complete=0,components=0,refs=0,instances=0,n=0;
        foreach(var entry in selected.OrderBy(p=>p.Key,StringComparer.Ordinal))
        {
            string file=$"level_{++n:D4}.json";
            var result=LevelInspector.Inspect(provider,game,entry.Key,args.Length==8);
            var level=JsonSerializer.SerializeToElement(result.Report);
            var rows=level.GetProperty("records").EnumerateArray().ToArray();
            var meshes=rows.Where(r=>r.TryGetProperty("static_mesh",out _)).ToArray();
            components+=meshes.Length;
            foreach(var row in meshes)
            {
                var mesh=RefPath(row,"static_mesh");
                if(mesh!=null){refs++;meshPaths.Add(mesh);}
                if(S(row,"mesh_kind") is "ism" or "hism" or "foliage")instances++;
            }
            if(result.Status=="serialized_metadata_read")complete++;
            var detail=new{schema="ai3d.unreal-assembly-package.v1",package=entry.Key,roles=entry.Value.Order().ToArray(),
                status=result.Status,mesh_hierarchy_audit=meshes.Select(r=>AuditMesh(r,rows)).ToArray(),level_report=level};
            using(var stream=new FileStream(Path.Combine(args[5],file),FileMode.CreateNew,FileAccess.Write))
                JsonSerializer.Serialize(stream,detail);
            packages.Add(new{package=entry.Key,roles=entry.Value.Order().ToArray(),file,status=result.Status,mesh_components=meshes.Length});
            Console.WriteLine($"[{n}/{selected.Count}] {result.Status} meshes={meshes.Length}: {entry.Key}");
        }
        var summary=new{definitions=definitions.Count,unread_definitions=unread,dependency_links=links.Count,
            unresolved_links=unresolved,unclassified_links=unclassified,unique_packages=selected.Count,
            complete_packages=complete,mesh_components=components,explicit_mesh_references=refs,
            unique_mesh_references=meshPaths.Count,instance_component_candidates=instances,
            placement_resolved=false,runtime_activation_resolved=false};
        using(var stream=new FileStream(Path.Combine(args[5],"index.json"),FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(stream,new{schema="ai3d.unreal-assembly-batch.v1",engine=game.ToString(),summary,links,packages,
                mesh_paths=meshPaths.Order().ToArray()},new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        return unread>0||unresolved>0||complete!=selected.Count?3:0;
    }

    public static int SelfTest()
    {
        using var d=JsonDocument.Parse("""
        {"schema":"ai3d.unreal-block-definition-inspection.v1","references":[
          {"field":"m_Data[0].BaseLevel[0]","path":"/Game/Test/B.B"},
          {"field":"m_Data[0].Versions[1][0].Level[0]","path":"/Game/Test/B.B"},
          {"field":"m_Data[0].Versions[1][0].SubLevels[4][0].Level[0]","path":"/Game/Test/B_Art.B_Art"},
          {"field":"m_Data[0].Versions[1][0].SubLevels[4][0].LodsData[5][0].LodLevel[0]","path":"/Game/Test/B_Art_LOD1.B_Art_LOD1"},
          {"field":"m_Data[0].Versions[1][0].SubLevels[4][1].Level[0]","path":"/Game/Test/B_ArtCollision.B_ArtCollision"},
          {"field":"m_Data[0].Versions[1][0].SubLevels[4][2].Level[0]","path":"/Game/Test/B_Audio.B_Audio"},
          {"field":"m_Data[0].TerrainBlockAsset[0]","path":"/Game/Test/Nested.Nested"}
        ]}
        """);
        var deps=Select(d.RootElement,["Project/Content/Test/B.umap","Project/Content/Test/B_Art.umap",
            "Other/Content/Test/B_Art.umap","Project/Content/Test/B_ArtCollision.umap"]);
        if(deps.Length!=4||deps.Single(x=>x.Role=="base").Fields.Length!=2||
           deps.Single(x=>x.Role=="visual").IndexedMatches.Length!=2||
           deps.Single(x=>x.Role=="lod").IndexedMatches.Length!=0||
           deps.Single(x=>x.Role=="collision").IndexedMatches.Length!=1)
            throw new Exception("Dependency selection failed");
        if(MapSuffix("/Game/Test/B.B:PersistentLevel.Actor")!=null)throw new Exception("Actor reference accepted");
        using var rowsDoc=JsonDocument.Parse("""
        [{"path":"A","root_component":{"decoded":true,"value":{"path":"A.Root"}}},
         {"path":"A.Root","outer":"A","static_mesh":{"decoded":true,"value":{"path":"Mesh"}}}]
        """);
        var rows=rowsDoc.RootElement.EnumerateArray().ToArray();
        var audit=JsonSerializer.SerializeToElement(AuditMesh(rows[1],rows));
        if(!audit.GetProperty("is_actor_root").GetBoolean()||audit.GetProperty("placement_resolved").GetBoolean())
            throw new Exception("Root audit failed");
        Console.WriteLine("Assembly inspector self-test: role selection, deduplication, ambiguous/missing paths and root audit passed");
        return 0;
    }
}
