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

    private static object? Describe(FTransform t,out string reason)
    {
        double[] p = [t.Translation.X, t.Translation.Y, t.Translation.Z];
        double[] q = [t.Rotation.X, t.Rotation.Y, t.Rotation.Z, t.Rotation.W];
        double[] s = [t.Scale3D.X, t.Scale3D.Y, t.Scale3D.Z];
        if (!p.Concat(q).Concat(s).All(double.IsFinite)) {reason="nonfinite_transform";return null;}
        var normalized=NormalizeNearUnit(q,out double norm);
        if (normalized==null) {reason="quaternion_not_unit";return null;}
        if (s.Any(v=>v==0)) {reason="zero_scale";return null;}
        reason=Math.Abs(norm-1)>1e-8?"valid_normalized":"valid";
        return new { translation_cm=p, rotation_xyzw=normalized, scale=s,
            source_rotation_xyzw=q, source_quaternion_norm=norm };
    }

    // Preserve source values. Only correct a small magnitude deviation,
    // not an arbitrary or degenerate rotation.
    internal static double[]? NormalizeNearUnit(double[] q,out double norm)
    {
        norm=Math.Sqrt(q.Sum(v=>v*v));
        if(q.Length!=4||!double.IsFinite(norm)||Math.Abs(norm-1)>0.005)return null;
        double length=norm;
        return q.Select(v=>v/length).ToArray();
    }

    public static int SelfTest()
    {
        double[] q=[0.019814793,-0.13465671,0.7829108,0.60427034];
        var normalized=NormalizeNearUnit(q,out double norm);
        if(normalized==null||Math.Abs(norm-0.9983070770709845)>1e-10||
            Math.Abs(normalized.Sum(v=>v*v)-1)>1e-12||
            Math.Abs(normalized[2]/normalized[3]-q[2]/q[3])>1e-12)
            throw new Exception("Near-unit quaternion correction failed");
        if(NormalizeNearUnit([0,0,0,0],out _)!=null||
            NormalizeNearUnit([0,0,0,0.98],out _)!=null||
            NormalizeNearUnit([0,0,0,double.NaN],out _)!=null||
            NormalizeNearUnit([1,0,0],out _)!=null)
            throw new Exception("Invalid quaternion accepted");
        Console.WriteLine("Instance transform self-test: bounded normalization and invalid quaternion rejection passed");
        return 0;
    }

    // Describe the actual installed parser's public API. Never infer a
    // transform from an undocumented member or treat a missing value as identity.
    private static object Shape(object? item,object? value)
    {
        var members=item?.GetType().GetMembers(BindingFlags.Public|BindingFlags.Instance)
            .Where(m=>m is FieldInfo or PropertyInfo)
            .Select(m=>new{name=m.Name,type=m is FieldInfo f?f.FieldType.FullName:((PropertyInfo)m).PropertyType.FullName})
            .OrderBy(m=>m.name).ToArray();
        object? sample=null;
        if(value is FTransform t)
        {
            sample=new{
                translation_cm=new[]{t.Translation.X.ToString("R"),t.Translation.Y.ToString("R"),t.Translation.Z.ToString("R")},
                rotation_xyzw=new[]{t.Rotation.X.ToString("R"),t.Rotation.Y.ToString("R"),t.Rotation.Z.ToString("R"),t.Rotation.W.ToString("R")},
                scale=new[]{t.Scale3D.X.ToString("R"),t.Scale3D.Y.ToString("R"),t.Scale3D.Z.ToString("R")}
            };
        }
        return new{instance_type=item?.GetType().FullName,parser_assembly=item?.GetType().Assembly.FullName,
            public_members=members,transform_data_type=value?.GetType().FullName,sample};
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
        var reasons=new Dictionary<string,int>(StringComparer.Ordinal);
        var examples=new Dictionary<string,object>(StringComparer.Ordinal);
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
                            object? member=item==null?null:Member(item,"TransformData");
                            string reason=member==null?"transform_data_missing":"unexpected_transform_data_type";
                            object? value=member is FTransform t?Describe(t,out reason):null;
                            reasons[reason]=reasons.GetValueOrDefault(reason)+1;
                            if(!examples.ContainsKey(reason))examples.Add(reason,Shape(item,member));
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
            unresolved_components=unresolved, failed_packages=packagesFailed, transform_validation_counts=reasons,
            transform_validation_examples=examples, placement_resolved=false };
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
