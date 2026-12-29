using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Actor;
using CUE4Parse.UE4.Assets.Exports.Component;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.Engine;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Versions;

internal static class WorldCompositionInspector
{
    public static int Run(string[] args)
    {
        if (args.Length is not (6 or 7))
            throw new ArgumentException("inspect-world-composition <paks-dir> <EGame> <level.umap> <report.json> --authorized [mappings.usmap]");
        if (!Directory.Exists(args[1])) throw new DirectoryNotFoundException(args[1]);
        if (!Enum.TryParse<EGame>(args[2], out var game) || !Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if (string.IsNullOrWhiteSpace(args[3]) || !args[3].StartsWith('/'))
            throw new ArgumentException("Expected an absolute asset path (e.g. /Game/...)");
        if (!args[4].EndsWith(".json", StringComparison.OrdinalIgnoreCase) || File.Exists(args[4]))
            throw new ArgumentException("Expected a new .json output");
        if (args[5] != "--authorized")
            throw new ArgumentException("Missing --authorized flag");
        if (args.Length == 7 && !File.Exists(args[6]))
            throw new FileNotFoundException("Mappings file missing", args[6]);

        using var provider = new DefaultFileProvider(args[1], SearchOption.TopDirectoryOnly, true, new VersionContainer(game));
        if (args.Length == 7) provider.MappingsContainer = new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();
        provider.Mount();

        var package = provider.LoadPackage(args[3]);

        static double[] Vec(FVector v) => [v.X, v.Y, v.Z];
        static object Rot(FRotator r) => new { pitch = r.Pitch, yaw = r.Yaw, roll = r.Roll };
        static object? Ref(FPackageIndex? index)
        {
            if (index is null || index.IsNull) return null;
            string? path = null, error = null;
            try { path = index.ResolvedObject?.GetPathName(); }
            catch (Exception ex) { error = ex.Message; }
            return new { index = index.Index, path, resolution_error = error };
        }

        UObject? ResolveExport(FPackageIndex index)
        {
            if (index.IsNull || index.Index <= 0 || index.Index > package.ExportsLazy.Length)
                return null;
            return package.ExportsLazy[index.Index - 1].Value;
        }

        object DumpProperty(UObject obj, string name)
        {
            var tag = obj.Properties.FirstOrDefault(p => p.Name.Text == name);
            if (tag == null) return new { name, found = false };

            var info = new Dictionary<string, object?>
            {
                ["name"] = name,
                ["found"] = true,
            };

            var probes = new List<string>();
            bool found = false;

            void Probe<T>(string kind, Func<T, object?> formatter)
            {
                if (found) return;
                try
                {
                    if (obj.TryGetValue<T>(out var value, name))
                    {
                        info["kind"] = kind;
                        info["value"] = formatter(value);
                        found = true;
                    }
                }
                catch (Exception ex) { probes.Add(kind + ": " + ex.GetType().Name); }
            }

            void ProbeArray<T>(string kind, Func<T, object?> formatter)
            {
                if (found) return;
                try
                {
                    if (obj.TryGetValue<List<T>>(out var value, name))
                    {
                        info["kind"] = kind;
                        info["array_count"] = value.Count;
                        info["elements_sample"] = value.Take(10).Select(formatter).ToArray();
                        found = true;
                    }
                }
                catch (Exception ex) { probes.Add(kind + ": " + ex.GetType().Name); }
            }

            Probe<FPackageIndex>("object_reference", v => Ref(v));
            Probe<FVector>("vector", v => Vec(v));
            Probe<FRotator>("rotator", v => Rot(v));
            Probe<FTransform>("transform", v => new
            {
                translation_cm = Vec(v.Translation),
                rotation_xyzw = new double[] { v.Rotation.X, v.Rotation.Y, v.Rotation.Z, v.Rotation.W },
                scale = Vec(v.Scale3D)
            });
            Probe<FSoftObjectPath>("soft_object_path", v => v.ToString());
            Probe<FName>("name", v => v.Text);
            Probe<string>("string", v => v);
            Probe<int>("int", v => v);
            Probe<float>("float", v => v);
            Probe<bool>("bool", v => v);

            ProbeArray<FPackageIndex>("array_object_reference", v => Ref(v));
            ProbeArray<FSoftObjectPath>("array_soft_object_path", v => v.ToString());
            ProbeArray<FName>("array_name", v => v.Text);
            ProbeArray<string>("array_string", v => v);
            ProbeArray<int>("array_int", v => v);
            ProbeArray<float>("array_float", v => v);

            if (probes.Count > 0) info["probe_errors"] = probes;
            if (!found) info["kind"] = "unknown";

            return info;
        }

        object DumpObject(UObject obj)
        {
            var propNames = obj.Properties.Select(p => p.Name.Text).Distinct().Order().ToArray();
            return new
            {
                name = obj.Name,
                type = obj.ExportType,
                path = obj.GetPathName(),
                property_names = propNames,
                properties = propNames.Select(name => DumpProperty(obj, name)).ToArray()
            };
        }

        UObject? worldObj = null;
        for (int i = 0; i < package.ExportsLazy.Length; i++)
        {
            var obj = package.ExportsLazy[i].Value;
            if (obj is UWorld) { worldObj = obj; break; }
        }
        if (worldObj == null) throw new Exception("No UWorld export found");

        var report = new Dictionary<string, object?>();

        report["world"] = new
        {
            name = worldObj.Name,
            path = worldObj.GetPathName(),
            property_names = worldObj.Properties.Select(p => p.Name.Text).Distinct().Order().ToArray()
        };

        if (!worldObj.TryGetValue<FPackageIndex>(out var wcIndex, "WorldComposition"))
        {
            report["error"] = "No WorldComposition property on UWorld";
            WriteReport(args[4], report);
            return 3;
        }

        var wcObj = ResolveExport(wcIndex);
        if (wcObj == null)
        {
            report["error"] = "Could not resolve WorldComposition reference (may be an import)";
            report["world_composition_ref"] = Ref(wcIndex);
            WriteReport(args[4], report);
            return 3;
        }

        report["world_composition"] = DumpObject(wcObj);

        UObject? tlmObj = null;
        string? tlmPropName = null;

        foreach (var prop in wcObj.Properties)
        {
            if (prop.Name.Text.Contains("TiledLandscape", StringComparison.OrdinalIgnoreCase) ||
                prop.Name.Text.Contains("LandscapeManager", StringComparison.OrdinalIgnoreCase))
            {
                if (wcObj.TryGetValue<FPackageIndex>(out var tlmIndex, prop.Name.Text))
                {
                    tlmObj = ResolveExport(tlmIndex);
                    tlmPropName = prop.Name.Text;
                    if (tlmObj != null) break;
                }
            }
        }

        if (tlmObj == null)
        {
            for (int i = 0; i < package.ExportsLazy.Length; i++)
            {
                var obj = package.ExportsLazy[i].Value;
                if (obj.ExportType.Contains("TiledLandscapeManager", StringComparison.OrdinalIgnoreCase))
                {
                    tlmObj = obj;
                    tlmPropName = "(direct export)";
                    break;
                }
            }
        }

        if (tlmObj != null)
        {
            report["tiled_landscape_manager"] = DumpObject(tlmObj);
            report["tiled_landscape_manager_source"] = tlmPropName;
        }
        else
        {
            report["tiled_landscape_manager"] = null;
            report["tiled_landscape_manager_error"] = "Not found as property or direct export";
        }

        // Dump all exports to find where tile data lives
        var allExports = new List<object>();
        for (int i = 0; i < package.ExportsLazy.Length; i++)
        {
            var obj = package.ExportsLazy[i].Value;
            allExports.Add(new
            {
                index = i + 1,
                name = obj.Name,
                type = obj.ExportType,
                property_count = obj.Properties.Count,
                property_names = obj.Properties.Select(p => p.Name.Text).Distinct().Order().ToArray()
            });
        }
        report["all_exports"] = allExports;

        WriteReport(args[4], report);
        Console.WriteLine($"Report: {args[4]}");
        return 0;
    }

    private static void WriteReport(string path, object report)
    {
        var options = new JsonSerializerOptions { WriteIndented = true };
        using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write);
        JsonSerializer.Serialize(output, report, options);
    }
}
