using System.Globalization;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Versions;

internal static class GridInspector
{
    private const double PositionToleranceCm=0.1;
    private const double IdentityTolerance=0.00001;
    private static JsonElement Field(JsonElement o,string key) =>
        o.ValueKind==JsonValueKind.Object && o.TryGetProperty(key,out var v) ? v : default;
    private static bool Missing(JsonElement v) => v.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined;
    private static bool True(JsonElement v) => v.ValueKind==JsonValueKind.True;
    private static JsonElement Decoded(JsonElement o,string key)
    {
        var p=Field(o,key);
        return True(Field(p,"serialized")) && True(Field(p,"decoded")) ? Field(p,"value") : default;
    }
    private static string? String(JsonElement o,string key)
    {
        var v=Field(o,key);
        return v.ValueKind==JsonValueKind.String ? v.GetString() : null;
    }
    private static double[]? Vector(JsonElement v)
    {
        if(v.ValueKind!=JsonValueKind.Array || v.GetArrayLength()!=3) return null;
        var a=new double[3];
        int i=0;
        foreach(var e in v.EnumerateArray())
        {
            if(e.ValueKind!=JsonValueKind.Number || !e.TryGetDouble(out var n) || !double.IsFinite(n)) return null;
            a[i++]=n;
        }
        return a;
    }

    internal sealed record Audit(double[]? Position,string? MeshPath,string RotationState,
        string ScaleState,string[] Issues,double? MaxPositionErrorCm);
    internal static Audit Check(JsonElement report,double[] expected)
    {
        var issues=new List<string>();
        var records=Field(report,"records");
        if(String(Field(report,"summary"),"status")!="serialized_metadata_read")
            issues.Add("Level inspection incomplete");
        if(records.ValueKind!=JsonValueKind.Array)
            return new(null,null,"unknown","unknown",["No record array"],null);
        // This milestone intentionally targets one terrain proxy component per level.
        var all=records.EnumerateArray().ToArray();
        var candidates=all.Where(r=>r.TryGetProperty("static_mesh",out _)).ToArray();
        if(candidates.Length!=1)
        {
            issues.Add($"Expected one static mesh component, found {candidates.Length}");
            return new(null,null,"unknown","unknown",issues.ToArray(),null);
        }
        var c=candidates[0];
        var position=Vector(Decoded(c,"relative_location_cm"));
        var mesh=String(Decoded(c,"static_mesh"),"path");
        if(string.IsNullOrWhiteSpace(mesh)) issues.Add("Static mesh reference unresolved");
        double? error=null;
        if(position is null) issues.Add("Location missing or undecoded");
        else
        {
            error=position.Zip(expected,(a,b)=>Math.Abs(a-b)).Max();
            if(error>PositionToleranceCm) issues.Add("Location differs from expected grid");
        }
        var path=String(c,"path");
        var outer=String(c,"outer");
        var root=all.Where(r=>String(r,"path")==outer &&
            String(Decoded(r,"root_component"),"path")==path && !string.IsNullOrEmpty(path)).ToArray();
        if(root.Length!=1) issues.Add("Component is not a uniquely linked actor root");
        if(!Missing(Field(c,"attach_parent")) &&
           (!True(Field(Field(c,"attach_parent"),"decoded")) || !Missing(Decoded(c,"attach_parent"))))
            issues.Add("Attachment present or undecoded");
        if(!Missing(Field(c,"template"))) issues.Add("Template inheritance requires resolution");
        foreach(var key in new[]{"absolute_location","absolute_rotation","absolute_scale"})
            if(!Missing(Field(c,key)) && Decoded(c,key).ValueKind!=JsonValueKind.False)
                issues.Add(key+" is true or undecoded");

        var rot=Decoded(c,"relative_rotation_deg");
        string rotation=Missing(Field(c,"relative_rotation_deg")) ? "not_serialized" : "undecoded";
        if(rot.ValueKind==JsonValueKind.Object)
        {
            var names=new[]{"pitch","yaw","roll"};
            if(names.All(k=>Field(rot,k).ValueKind==JsonValueKind.Number && double.IsFinite(Field(rot,k).GetDouble())))
                rotation=names.All(k=>Math.Abs(Field(rot,k).GetDouble())<=IdentityTolerance) ? "explicit_identity" : "explicit_nonidentity";
        }
        var scale=Vector(Decoded(c,"relative_scale"));
        string scaleState=Missing(Field(c,"relative_scale")) ? "not_serialized" :
            scale is null ? "undecoded" : scale.All(s=>Math.Abs(s-1)<=IdentityTolerance) ? "explicit_identity" : "explicit_nonidentity";
        if(rotation is "undecoded" or "explicit_nonidentity") issues.Add("Rotation requires resolution");
        if(scaleState is "undecoded" or "explicit_nonidentity") issues.Add("Scale requires resolution");
        return new(position,mesh,rotation,scaleState,issues.ToArray(),error);
    }

    public static int Run(string[] args)
    {
        if(args.Length is not (10 or 11))
            throw new ArgumentException("inspect-grid <paks> <EGame> <pattern> <width> <height> <origin-x-cm> <origin-y-cm> <spacing-cm> <new-report.json> [mappings.usmap]");
        if(!Directory.Exists(args[1])) throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game) || !Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        var pattern=args[3];
        if(!pattern.Contains("{x}") || !pattern.Contains("{y}") || !pattern.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Pattern must contain {x} and {y} and end in .umap");
        int width=int.Parse(args[4],CultureInfo.InvariantCulture),height=int.Parse(args[5],CultureInfo.InvariantCulture);
        if(width<1 || height<1 || (long)width*height>4096) throw new ArgumentException("Invalid grid dimensions");
        double ox=double.Parse(args[6],CultureInfo.InvariantCulture),oy=double.Parse(args[7],CultureInfo.InvariantCulture),
            step=double.Parse(args[8],CultureInfo.InvariantCulture);
        if(!double.IsFinite(ox)||!double.IsFinite(oy)||!double.IsFinite(step)||step<=0 ||
           !double.IsFinite(ox+width*step)||!double.IsFinite(oy+height*step))
            throw new ArgumentException("Invalid expected grid");
        if(!args[9].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[9]))
            throw new ArgumentException("Expected a new report.json");
        if(args.Length==11 && !File.Exists(args[10])) throw new FileNotFoundException("Mappings file missing",args[10]);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==11) provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[10]);
        provider.Initialize();
        provider.Mount();
        var rows=new List<object>();
        var seenMeshes=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        int matched=0,rotationMissing=0,scaleMissing=0,read=0,positionMatches=0;
        double maxError=0;
        for(int y=0;y<height;y++)
        for(int x=0;x<width;x++)
        {
            var path=pattern.Replace("{x}",x.ToString(CultureInfo.InvariantCulture)).Replace("{y}",y.ToString(CultureInfo.InvariantCulture));
            var expected=new[]{ox+x*step,oy+y*step,0.0};
            var r=LevelInspector.Inspect(provider,game,path,args.Length==11);
            var audit=Check(JsonSerializer.SerializeToElement(r.Report),expected);
            var issues=audit.Issues.ToList();
            if(audit.MeshPath is not null && !seenMeshes.Add(audit.MeshPath)) issues.Add("Repeated static mesh reference (review reuse)");
            if(r.Status=="serialized_metadata_read") read++;
            if(audit.MaxPositionErrorCm is double e)
            {
                maxError=Math.Max(maxError,e);
                if(e<=PositionToleranceCm) positionMatches++;
            }
            if(audit.RotationState=="not_serialized") rotationMissing++;
            if(audit.ScaleState=="not_serialized") scaleMissing++;
            if(issues.Count==0) matched++;
            rows.Add(new {x,y,package=path,expected_location_cm=expected,
                serialized_location_cm=audit.Position,mesh_path=audit.MeshPath,
                rotation_state=audit.RotationState,scale_state=audit.ScaleState,
                max_position_error_cm=audit.MaxPositionErrorCm,issues,level_report=r.Report});
            Console.WriteLine($"[{x},{y}] {r.Status}: {(issues.Count==0?"grid metadata consistent":string.Join("; ",issues))}");
        }
        var summary=new {
            status=matched==width*height?"serialized_grid_consistent":"grid_review_required",
            expected_tiles=width*height,level_reports_complete=read,position_matches=positionMatches,
            consistent_tiles=matched,unique_mesh_references=seenMeshes.Count,
            rotation_not_serialized=rotationMissing,scale_not_serialized=scaleMissing,
            max_observed_position_error_cm=positionMatches==0 && rows.Count>0 && maxError==0 ? (double?)null : maxError,
            position_tolerance_cm=PositionToleranceCm,mounted_containers=provider.MountedVfs.Count,
            placement_resolved=false
        };
        var report=new {schema="ai3d.unreal-grid-inspection.v1",coordinate_space="unreal_native_cm",
            engine=game.ToString(),pattern,width,height,expected_origin_cm=new[]{ox,oy,0.0},expected_spacing_cm=step,
            summary,caveats=new[]{"This is a test of explicitly serialized local component coordinates, not world transforms.",
            "Absent rotation, scale or parent properties are not proven defaults.",
            "Custom streaming offsets, world origin, geometry coverage and reuse authorization are unresolved."},tiles=rows};
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var output=new FileStream(args[9],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,report,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        Console.WriteLine($"Report: {args[9]}");
        return matched==width*height?0:3;
    }

    public static int SelfTest()
    {
        const string json="""
        {"summary":{"status":"serialized_metadata_read"},"records":[
          {"path":"actor","root_component":{"serialized":true,"decoded":true,"value":{"path":"actor.root"}}},
          {"path":"actor.root","outer":"actor","static_mesh":{"serialized":true,"decoded":true,"value":{"path":"mesh"}},
           "relative_location_cm":{"serialized":true,"decoded":true,"value":[10,20,0]},
           "relative_rotation_deg":null,"relative_scale":null,"attach_parent":null}
        ]}
        """;
        using var d=JsonDocument.Parse(json);
        var ok=Check(d.RootElement,[10,20,0]);
        if(ok.Issues.Length!=0 || ok.MaxPositionErrorCm!=0 || ok.RotationState!="not_serialized" || ok.ScaleState!="not_serialized")
            throw new Exception("Expected consistent serialized coordinates with unknown defaults");
        if(Check(d.RootElement,[11,20,0]).Issues.Length==0)
            throw new Exception("Expected offset mismatch");
        using var bad=JsonDocument.Parse(json.Replace("[10,20,0]","[10,20]"));
        if(Check(bad.RootElement,[10,20,0]).Issues.Length==0)
            throw new Exception("Expected invalid location rejection");
        using var rotated=JsonDocument.Parse(json.Replace("\"relative_rotation_deg\":null","\"relative_rotation_deg\":{\"serialized\":true,\"decoded\":true,\"value\":{\"pitch\":0,\"yaw\":90,\"roll\":0}}"));
        if(Check(rotated.RootElement,[10,20,0]).RotationState!="explicit_nonidentity" ||
           Check(rotated.RootElement,[10,20,0]).Issues.Length==0)
            throw new Exception("Expected explicit rotation warning");
        Console.WriteLine("Grid inspector self-test: 4 checks passed");
        return 0;
    }
}
