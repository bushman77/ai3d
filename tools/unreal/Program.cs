using System.Numerics;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Versions;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;

try
{
    if (args.Length > 0 && args[0] == "export-world-preview-meshes")
        return PreviewMeshExporter.RunWorldBatch(args);
    if (args.Length > 0 && args[0] == "export-assembly-preview-meshes")
        return PreviewMeshExporter.RunAssemblyBatch(args);
    if (args.Length > 0 && args[0] == "export-preview-mesh")
        return PreviewMeshExporter.Run(args);
    if (args.Length == 1 && args[0] == "test-preview-mesh-exporter")
        return PreviewMeshExporter.SelfTest();
    if (args.Length > 0 && args[0] == "test-assembly-instances")
        return AssemblyInstanceInspector.SelfTest();
    if (args.Length > 0 && args[0] == "decode-resource-points")
        return ResourceDataInspector.Run(args);
    if (args.Length > 0 && args[0] == "inspect-resource-data")
        return ResourceDataInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-resource-data")
        return ResourceDataInspector.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-world-root-sources")
        return ComponentTransformSources.RunWorldRoots(args);
    if (args.Length > 0 && args[0] == "inspect-world-component-sources")
        return ComponentTransformSources.RunBatch(args);
    if (args.Length > 0 && args[0] == "inspect-component-transform-sources")
        return ComponentTransformSources.Run(args);
    if (args.Length > 0 && args[0] == "inspect-world-instances")
        return AssemblyInstanceInspector.RunBatch(args);
    if (args.Length > 0 && args[0] == "inspect-assembly-instances")
        return AssemblyInstanceInspector.Run(args);
    if (args.Length > 0 && args[0] == "index-mounted-maps")
        return MountedMapIndex.Run(args);
    if (args.Length == 1 && args[0] == "test-mounted-map-index")
        return MountedMapIndex.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-assemblies")
        return AssemblyInspector.RunBatch(args);
    if (args.Length > 0 && args[0] == "inspect-assembly")
        return AssemblyInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-assembly-inspector")
        return AssemblyInspector.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-block-definitions")
        return BlockDefinitionInspector.RunBatch(args);
    if (args.Length > 0 && args[0] == "inspect-block-definition")
        return BlockDefinitionInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-block-definition-inspector")
        return BlockDefinitionInspector.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-content-blocks")
        return ContentBlockInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-content-block-inspector")
        return ContentBlockInspector.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-environment")
        return EnvironmentInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-environment-inspector")
        return EnvironmentInspector.SelfTest();
    if (args.Length == 8 && args[0] == "audit-spatial" && args[7] == "--authorized")
        return SpatialAudit.Run(args[1],args[2],int.Parse(args[3]),int.Parse(args[4]),
            double.Parse(args[5],System.Globalization.CultureInfo.InvariantCulture),
            double.Parse(args[6],System.Globalization.CultureInfo.InvariantCulture));
    if (args.Length == 1 && args[0] == "test-spatial-audit")
        return SpatialAudit.SelfTest();
    if (args.Length > 0 && (args[0] == "prepare-native-heightfields" || args[0] == "prepare-native-heightfields-coverage-preview"))
        return NativeHeightfieldAdapter.Run(args);
    if (args.Length == 2 && args[0] == "heightfield-fixture")
    {
        HeightfieldGrid.Fixture(args[1]);
        return 0;
    }
    if (args.Length == 8 && args[0] == "preview-heightfields" && args[7] == "--authorized")
        return HeightfieldGrid.Run(args[1],args[2],int.Parse(args[3],System.Globalization.CultureInfo.InvariantCulture),
            (int.Parse(args[5]),int.Parse(args[6])),double.Parse(args[4],System.Globalization.CultureInfo.InvariantCulture));
    if (args.Length == 1 && args[0] == "test-heightfield-preview")
        return HeightfieldGrid.PreviewSelfTest();
    if (args.Length == 5 && args[0] == "stitch-heightfields" && args[4] == "--authorized")
        return HeightfieldGrid.Run(args[1],args[2],int.Parse(args[3],System.Globalization.CultureInfo.InvariantCulture));
    if (args.Length == 1 && args[0] == "test-heightfield-grid")
        return HeightfieldGrid.SelfTest();
    if (args.Length > 0 && (args[0] == "decode-visibility-components" || args[0] == "decode-block-visibility"))
        return VisibilityWeightmapAudit.Run(args);
    if (args.Length > 0 && args[0] == "audit-visibility-weightmaps")
        return VisibilityWeightmapAudit.Run(args);
    if (args.Length > 0 && args[0] == "test-visibility-weightmaps")
        return VisibilityWeightmapAudit.SelfTest();
    if (args.Length > 0 && (args[0] == "audit-heightmaps" || args[0] == "audit-block-heightmaps" || args[0] == "prepare-block-height-samples"))
        return HeightmapAudit.Run(args);
    if (args.Length == 1 && args[0] == "test-heightmap-audit")
        return HeightmapAudit.SelfTest();
    if (args.Length > 0 && (args[0] == "inspect-landscapes" || args[0] == "inspect-landscape-packages"))
        return LandscapeInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-heightfield")
        return Heightfield.SelfTest();
    if (args.Length > 0 && args[0] == "audit-grid-topology")
        return TopologyAudit.Run(args);
    if (args.Length == 1 && args[0] == "test-topology-audit")
        return TopologyAudit.SelfTest();
    if (args.Length > 0 && args[0] == "audit-grid-meshes")
        return MeshAudit.Run(args);
    if (args.Length == 1 && args[0] == "test-mesh-audit")
        return MeshAudit.SelfTest();
    if (args.Length > 0 && args[0] == "inspect-grid")
        return GridInspector.Run(args);
    if (args.Length == 1 && args[0] == "test-grid-inspector")
        return GridInspector.SelfTest();
   if (args.Length > 0 && args[0] == "inspect-level")
        return LevelInspector.Run(args);
    if (args.Length > 0 && args[0] == "inspect-world-composition")
        return WorldCompositionInspector.Run(args); 
    if (args.Length == 2 && args[0] == "fixture")
    {
        // Two original 100m square tiles, duplicate shared-edge vertices.
        Vector3[] p = [
            new(0,0,0), new(10000,0,0), new(10000,10000,1000), new(0,10000,1000),
            new(10000,0,0), new(20000,0,0), new(20000,10000,1000), new(10000,10000,1000)
        ];
        var n = Enumerable.Repeat(Vector3.Normalize(new Vector3(0,-0.1f,1)), p.Length).ToArray();
        Vector2[] uv = [new(0,0),new(1,0),new(1,1),new(0,1),new(0,0),new(1,0),new(1,1),new(0,1)];
        uint[] indices = [0,2,1,0,3,2,4,6,5,4,7,6];
        Glb.Write(args[1], p, n, uv, indices);
    }
    else if (args.Length == 2 && args[0] == "grid-fixture")
    {
        GridFixture.Generate(args[1]);
    }
    else if (args.Length == 6 && args[0] == "export" && args[5] == "--authorized")
    {
        if (!Directory.Exists(args[1])) throw new ArgumentException("Container directory not found");
        if (!Enum.TryParse<EGame>(args[2], out var game) || !Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        using var provider = new DefaultFileProvider(args[1], SearchOption.TopDirectoryOnly, true, new VersionContainer(game));
        provider.Initialize();
        provider.Mount();
        var mesh = provider.LoadPackage(args[3]).GetExports().OfType<UStaticMesh>().Single();
        var lod = mesh.RenderData?.LODs?.FirstOrDefault(l => !l.SkipLod)
            ?? throw new InvalidDataException("No usable conventional mesh LOD");
        var verts = lod.PositionVertexBuffer!.Verts;
        var uvItems = lod.VertexBuffer!.UV;
        var buffer = lod.IndexBuffer!.Buffer!;
        if (verts.Length != uvItems.Length || uvItems.Any(v => v.UV.Length == 0 || v.Normal.Length < 3))
            throw new InvalidDataException("Missing or mismatched UV0/normal data");
        if (lod.Sections.Length != 1 || lod.Sections[0].FirstIndex != 0 ||
            (long)lod.Sections[0].NumTriangles * 3 != buffer.Length)
            throw new InvalidDataException("This milestone supports one full-buffer material section only");
        var positions = verts.Select(v => new Vector3(v.X,v.Y,v.Z)).ToArray();
        var normals = uvItems.Select(v => new Vector3(v.Normal[2].X,v.Normal[2].Y,v.Normal[2].Z)).ToArray();
        var uv = uvItems.Select(v => new Vector2(v.UV[0].U,v.UV[0].V)).ToArray();
        Glb.Write(args[4], positions, normals, uv, buffer);
    }
    else
    {
        Console.Error.WriteLine("Usage: export-preview-mesh <authorized-paks> <EGame> <exact-object-path> <lod-index> <new.glb> --authorized [mappings.usmap] | test-preview-mesh-exporter | inspect-assembly <authorized-paks> <EGame> <definition-report.json> <indexed-path-list.txt> <new-report.json> --authorized [mappings.usmap] | test-assembly-inspector | inspect-block-definition <authorized-paks> <EGame> <block-report.json> <exact-block-name> <new-report.json> --authorized [mappings.usmap] | test-block-definition-inspector | inspect-content-blocks <authorized-paks> <EGame> <environment-report.json> <new-report.json> --authorized [mappings.usmap] | test-content-block-inspector | inspect-environment <authorized-paks> <EGame> <indexed-path-list.txt> <world-root-prefix> <new-report.json> --authorized [mappings.usmap] | test-environment-inspector | audit-spatial <atlas-manifest.json> <new-report.json> <suspect-x> <suspect-y> <seam-tolerance-m> <steep-rise-run> --authorized | test-spatial-audit | preview-heightfields <atlas-manifest.json> <new-dir> <step> <max-seam-m> <exclude-x> <exclude-y> --authorized | test-heightfield-preview | prepare-native-heightfields (see docs/UNREAL_INTERCHANGE.md) | heightfield-fixture <new-dir> | stitch-heightfields <atlas-manifest.json> <new-dir> <sample-step> --authorized | test-heightfield-grid | audit-heightmaps (see docs/UNREAL_INTERCHANGE.md) | test-heightmap-audit | inspect-landscapes (see docs/UNREAL_INTERCHANGE.md) | test-heightfield | audit-grid-topology (see docs/UNREAL_INTERCHANGE.md) | audit-grid-meshes (see docs/UNREAL_INTERCHANGE.md) | inspect-grid (see docs/UNREAL_INTERCHANGE.md) | inspect-level <paks-dir> <EGame> <level.umap> <report.json> [mappings.usmap] | inspect-world-composition <paks-dir> <EGame> <level.umap> <report.json> [mappings.usmap] | fixture <out.glb> | grid-fixture <new-directory> | export <paks-dir> <EGame> <asset-path> <out.glb> --authorized");
        return 2;
    }
    return 0;
}
catch (Exception e)
{
    Console.Error.WriteLine(e);
    return 1;
}
