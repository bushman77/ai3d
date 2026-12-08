using System.Reflection;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Versions;

// Inspect only explicitly selected visual components. Parser-derived local
// transforms are not component, assembly or world placements.
internal static class AssemblyInstanceInspector
{
    private static object? Member(object obj, string name)
    {
        const BindingFlags flags = BindingFlags.Public | BindingFlags.Instance;
        var t = obj.GetType();
        var field = t.GetField(name, flags);
        if (field != null) return field.GetValue(obj);
        var prop = t.GetProperty(name, flags);
        if (prop != null && prop.GetIndexParameters().Length == 0) return prop.GetValue(obj);
        return null;
    }

    private static object? Describe(FTransform t)
    {
        double[] p = [t.Translation.X, t.Translation.Y, t.Translation.Z];
        double[] q = [t.Rotation.X, t.Rotation.Y, t.Rotation.Z, t.Rotation.W];
        double[] s = [t.Scale3D.X, t.Scale3D.Y, t.Scale3D.Z];
        if (!p.Concat(q).Concat(s).All(double.IsFinite)) return null;
        double norm = Math.Sqrt(q.Sum(v => v*v));
        if (Math.Abs(norm-1)>1e-3 || s.Any(v=>v==0)) return null;
        return new { translation_cm=p, rotation_xyzw=q, scale=s };
    }

    public static int Run(string[] args)
    {
        if (args.Length is not (6 or 7) || args[5]!="--authorized")
            throw new ArgumentException("inspect-assembly-instances <authorized-paks> <EGame> <assembly-report.json> <new-report.json> --authorized [mappings.usmap]");
        if (!Directory.Exists(args[1])) throw new DirectoryNotFoundException(args[1]);
        if (!Enum.TryParse<EGame>(args[2],out var game) || !Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if (!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase) || File.Exists(args[4]))
            throw new ArgumentException("Expected a new JSON report");
        if (args.Length==7 && !File.Exists(args[6])) throw new FileNotFoundException("Mappings missing",args[6]);
        using var doc=JsonDocument.Parse(File.ReadAllText(args[3]));
        var report=doc.RootElement;
        if (report.GetProperty("schema").GetString()!="ai3d.unreal-assembly-inspection.v1" ||
            report.GetProperty("engine").GetString()!=game.ToString())
            throw new InvalidDataException("Assembly schema or engine mismatch");
        var deps=report.GetProperty("dependencies").EnumerateArray()
            .Where(d=>d.GetProperty("role").GetString()=="visual").ToArray();
        if (deps.Length==0) throw new InvalidDataException("No visual dependencies");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if (args.Length==7) provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        var records=new List<Dictionary<string,object?>>();
        int buffers=0, instances=0, valid=0, unresolved=0, invalid=0, packagesFailed=0;
        foreach (var dep in deps)
        {
            if(dep.GetProperty("status").GetString()!="serialized_metadata_read")
                throw new InvalidDataException("Visual dependency incomplete");
            string path=dep.GetProperty("indexed_matches").EnumerateArray().Single().GetString()!;
            var expected=dep.GetProperty("mesh_hierarchy_audit").EnumerateArray()
                .ToDictionary(r=>r.GetProperty("component_path").GetString()!,StringComparer.Ordinal);
            var candidates=dep.GetProperty("level_report").GetProperty("records").EnumerateArray()
                .Where(r=>expected.ContainsKey(r.GetProperty("path").GetString()!)).ToArray();
            if(candidates.Length!=expected.Count) throw new InvalidDataException("Component inventory mismatch");
            try
            {
                var package=provider.LoadPackage(path);
                foreach(var row in candidates)
                {
                    var name=row.GetProperty("path").GetString()!;
                    var result=new Dictionary<string,object?> {
                        ["package"]=path,["component_path"]=name,
                        ["mesh_path"]=expected[name].GetProperty("mesh_path").GetString(),
                        ["placement_resolved"]=false
                    };
                    records.Add(result);
                    try
                    {
                        int i=row.GetProperty("export_index").GetInt32()-1;
                        var obj=package.ExportsLazy[i].Value;
                        if(obj.GetPathName()!=name) throw new InvalidDataException("Export identity mismatch");
                        result["runtime_type"]=obj.GetType().FullName;
                        result["template"]=obj.Template?.GetPathName();
                        if(Member(obj,"PerInstanceSMData") is not Array data)
                        {
                            result["status"]="local_instance_buffer_unavailable";
                            unresolved++;continue;
                        }
                        buffers++;instances+=data.Length;
                        result["instance_count"]=data.Length;
                        if(data.Length==0)
                        {
                            result["status"]="empty_local_buffer_inheritance_unresolved";
                            unresolved++;continue;
                        }
                        if(instances>100000)
                        {
                            result["status"]="instance_budget_exceeded";
                            unresolved++;continue;
                        }
                        var transforms=new List<object?>(data.Length);
                        int bad=0;
                        foreach(var item in data)
                        {
                            object? value=item!=null && Member(item,"TransformData") is FTransform t ? Describe(t) : null;
                            if(value==null)bad++;
                            transforms.Add(value);
                        }
                        invalid+=bad;valid+=data.Length-bad;
                        result["instances"]=transforms;
                        result["status"]=bad==0?"decoded_local_instances":"invalid_or_unavailable_transforms";
                        if(bad>0)unresolved++;
                    }
                    catch(Exception e)
                    {
                        result["status"]="component_probe_failed";result["error"]=e.GetType().Name+": "+e.Message;
                        unresolved++;
                    }
                }
            }
            catch(Exception e)
            {
                packagesFailed++;
                records.Add(new(){["package"]=path,["status"]="package_probe_failed",["error"]=e.GetType().Name+": "+e.Message});
            }
        }
        var summary=new { buffers, instances, valid_local_transforms=valid, invalid_transforms=invalid,
            unresolved_components=unresolved, failed_packages=packagesFailed, placement_resolved=false };
        var output=new { schema="ai3d.unreal-assembly-instance-inspection.v1",
            coordinate_space="parser_derived_unreal_component_local_cm",
            placement_resolved=false, summary, records };
        var options=new JsonSerializerOptions{WriteIndented=true};
        using(var stream=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(stream,output,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        return unresolved>0 || packagesFailed>0 ? 3 : 0;
    }
}
