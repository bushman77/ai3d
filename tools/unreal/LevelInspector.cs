using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Actor;
using CUE4Parse.UE4.Assets.Exports.Component;
using CUE4Parse.UE4.Assets.Exports.Component.StaticMesh;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.Engine;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Versions;

internal static class LevelInspector
{
    private static double[] Vec(FVector v) => [v.X, v.Y, v.Z];
    private static object Rot(FRotator r) => new { pitch=r.Pitch, yaw=r.Yaw, roll=r.Roll };
    private static object Transform(FTransform t) => new {
        translation_cm=Vec(t.Translation),
        rotation_xyzw=new double[]{t.Rotation.X,t.Rotation.Y,t.Rotation.Z,t.Rotation.W},
        scale=Vec(t.Scale3D)
    };
    private static object? Ref(FPackageIndex? index)
    {
        if (index is null || index.IsNull) return null;
        string? path=null, error=null;
        try { path=index.ResolvedObject?.GetPathName(); }
        catch(Exception ex) { error=ex.Message; }
        return new { index=index.Index, path, resolution_error=error };
    }
    private static object? Property<T>(UObject obj,string name,Func<T,object?> format)
    {
        // Do not silently substitute default values or resolve a template.
        if (!obj.Properties.Any(p=>p.Name.Text==name)) return null;
        return obj.TryGetValue<T>(out var value,name)
            ? new { serialized=true, decoded=true, value=format(value) }
            : new { serialized=true, decoded=false, value=(object?)null };
    }
    private static object? Reference(UObject o,string name) =>
        Property<FPackageIndex>(o,name,v=>Ref(v));
    private static object? Flag(UObject o,string name) =>
        Property<bool>(o,name,v=>v);

    public static int Run(string[] args)
    {
        if (args.Length is not (5 or 6))
            throw new ArgumentException("inspect-level <paks-dir> <EGame> <level.umap> <report.json> [mappings.usmap]");
        if (!Directory.Exists(args[1])) throw new DirectoryNotFoundException(args[1]);
        if (!Enum.TryParse<EGame>(args[2],out var game) || !Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if (!args[3].EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Expected an indexed .umap path");
        if (!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase) ||
            File.Exists(args[4])) throw new ArgumentException("Expected a new .json output");
        if (args.Length==6 && !File.Exists(args[5])) throw new FileNotFoundException("Mappings file missing",args[5]);

        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==6) provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[5]);
        provider.Initialize();
        provider.Mount();
        var result=Inspect(provider,game,args[3],args.Length==6);
        var options=new JsonSerializerOptions { WriteIndented=true };
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,result.Report,options);
        Console.WriteLine(JsonSerializer.Serialize(result.Summary,options));
        Console.WriteLine($"Report: {args[4]}");
        return result.Status=="serialized_metadata_read" ? 0 : 3;
    }

    internal static (object Report, object Summary, string Status) Inspect(
        DefaultFileProvider provider,EGame game,string path,bool mappingsSupplied,bool inspectBlocks=false)
    {
        var records=new List<Dictionary<string,object?>>();
        var errors=new List<object>();
        var types=new Dictionary<string,int>();
        int count=0, loaded=0, worlds=0, levels=0, components=0, meshComponents=0, streaming=0;
        string? flags=null, packageError=null;
        try
        {
            var package=provider.LoadPackage(path);
            flags=package.Summary.PackageFlags.ToString();
            count=package.ExportsLazy.Length;
            for(int i=0;i<count;i++)
            {
                try
                {
                    var obj=package.ExportsLazy[i].Value;
                    loaded++;
                    var type=obj.ExportType;
                    types[type]=types.GetValueOrDefault(type)+1;
                    var meshKind=EnvironmentInspector.MeshKind(type,obj.GetType().Name);
                    bool scene=meshKind!=null || obj is USceneComponent ||
                        obj.Properties.Any(p=>p.Name.Text is "RelativeLocation" or "RelativeRotation" or "RelativeScale3D" or "StaticMesh");
                    var blockKind=inspectBlocks?ContentBlockInspector.Kind(type):null;
                    bool actor=obj is AActor || obj.Properties.Any(p=>p.Name.Text=="RootComponent") ||
                        blockKind is "standard" or "event";
                    bool stream=obj is ULevelStreaming || obj.Properties.Any(p=>p.Name.Text is "LevelTransform" or "WorldAsset");
                    if (blockKind==null && !scene && !actor && !stream && obj is not UWorld && obj is not ULevel &&
                        !type.Contains("WorldComposition",StringComparison.OrdinalIgnoreCase) &&
                        !type.Contains("WorldPartition",StringComparison.OrdinalIgnoreCase)) continue;

                    var row=new Dictionary<string,object?> {
                        ["export_index"]=i+1, ["name"]=obj.Name, ["class"]=type,
                        ["runtime_type"]=obj.GetType().Name, ["path"]=obj.GetPathName(),
                        ["outer"]=obj.Outer?.GetPathName(), ["template"]=obj.Template?.GetPathName(),
                        ["property_names"]=obj.Properties.Select(p=>p.Name.Text).Distinct().Order().ToArray()
                    };
                    if(blockKind!=null)
                    {
                        row["block_kind"]=blockKind;
                        var properties=new Dictionary<string,object?>();
                        foreach(var name in obj.Properties.Select(p=>p.Name.Text).Distinct())
                        {
                            if(!ContentBlockInspector.RelevantProperty(name))continue;
                            // A failed typed probe must not drop the whole export.
                            var decoded=new Dictionary<string,object?>();
                            var probeErrors=new List<string>();
                            void Probe<T>(string kind,Func<T,object?> formatter)
                            {
                                try
                                {
                                    if(obj.TryGetValue<T>(out var value,name))
                                        decoded[kind]=formatter(value);
                                }
                                catch(Exception ex){probeErrors.Add(kind+": "+ex.GetType().Name);}
                            }
                            Probe<FPackageIndex>("object_reference",v=>Ref(v));
                            Probe<FSoftObjectPath>("soft_object_path",v=>v.ToString());
                            Probe<FName>("name",v=>v.Text);
                            Probe<FVector>("vector",v=>Vec(v));
                            Probe<FRotator>("rotator",v=>Rot(v));
                            Probe<FTransform>("transform",v=>Transform(v));
                            // Keep complex or unknown structures opaque; no raw payloads.
                            properties[name]=new { decoded=decoded.Count>0, interpretations=decoded, probe_errors=probeErrors };
                        }
                        row["block_property_probes"]=properties;
                    }
                    if(obj is UWorld world)
                    {
                        worlds++;
                        row["persistent_level"]=Ref(world.PersistentLevel);
                        row["streaming_levels"]=world.StreamingLevels?.Select(Ref).ToArray();
                        row["world_composition"]=Reference(obj,"WorldComposition");
                        row["world_partition"]=Reference(obj,"WorldPartition");
                        row["origin_location"]=Property<FVector>(obj,"OriginLocation",v=>Vec(v));
                    }
                    if(obj is ULevel level)
                    {
                        levels++;
                        row["actor_references"]=level.Actors?.Select(Ref).ToArray();
                        row["world_settings"]=Reference(obj,"WorldSettings");
                    }
                    if(actor) row["root_component"]=Reference(obj,"RootComponent");
                    if(scene)
                    {
                        components++;
                        row["relative_location_cm"]=Property<FVector>(obj,"RelativeLocation",v=>Vec(v));
                        row["relative_rotation_deg"]=Property<FRotator>(obj,"RelativeRotation",v=>Rot(v));
                        row["relative_scale"]=Property<FVector>(obj,"RelativeScale3D",v=>Vec(v));
                        row["attach_parent"]=Reference(obj,"AttachParent");
                        row["absolute_location"]=Flag(obj,"bAbsoluteLocation");
                        row["absolute_rotation"]=Flag(obj,"bAbsoluteRotation");
                        row["absolute_scale"]=Flag(obj,"bAbsoluteScale");
                        if(meshKind!=null || obj is UStaticMeshComponent || obj.Properties.Any(p=>p.Name.Text=="StaticMesh"))
                        {
                            meshComponents++;
                            row["static_mesh"]=Reference(obj,"StaticMesh");
                            row["mesh_kind"]=meshKind??"static_mesh_candidate";
                            if(meshKind is "ism" or "hism" or "foliage")
                            {
                                row["instance_placement_resolved"]=false;
                                row["instance_property_names"]=obj.Properties.Select(p=>p.Name.Text)
                                    .Where(p=>p.Contains("Instance",StringComparison.OrdinalIgnoreCase) ||
                                              p.Contains("Cluster",StringComparison.OrdinalIgnoreCase))
                                    .Distinct().Order().ToArray();
                                row["serialized_instance_count"]=Property<int>(obj,"InstanceCount",v=>v);
                            }
                        }
                    }
                    if(stream)
                    {
                        streaming++;
                        row["level_transform"]=Property<FTransform>(obj,"LevelTransform",v=>Transform(v));
                        row["world_asset"]=Property<FSoftObjectPath>(obj,"WorldAsset",v=>v.ToString());
                        row["package_name"]=Property<FName>(obj,"PackageName",v=>v.Text);
                    }
                    records.Add(row);
                }
                catch(Exception ex)
                {
                    errors.Add(new { export_index=i+1, error=ex.GetType().Name, message=ex.Message });
                }
            }
        }
        catch(Exception ex) { packageError=ex.GetType().Name+": "+ex.Message; }

        var status=packageError!=null ? "package_failed" :
            errors.Count>0 || worlds==0 || levels==0 ? "partial" : "serialized_metadata_read";
        var summary=new {
            status, package=path, engine=game.ToString(), package_flags=flags,
            mappings_supplied=mappingsSupplied, mounted_containers=provider.MountedVfs.Count,
            exports=count, exports_loaded=loaded, world_exports=worlds, level_exports=levels,
            scene_component_candidates=components, static_mesh_component_candidates=meshComponents,
            streaming_candidates=streaming, export_errors=errors.Count, package_error=packageError
        };
        var report=new {
            schema="ai3d.unreal-level-inspection.v1", summary,
            coordinate_space="unreal_native_cm",
            placement_resolved=false,
            caveats=new[]{
                "Null means not explicitly decoded, not identity or zero.",
                "Relative properties are not world transforms; template inheritance, attachments, absolute flags, streaming offsets and world origin must be resolved separately.",
                "Instance component candidates are identified; instance buffers, world partition cells and template inheritance are not resolved by this single-package inspector.",
                "No geometry extraction, mesh export or automatic manifest generation."
            },
            export_types=types, records, errors
        };
        return (report,summary,status);
    }
}
