using System.Numerics;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Versions;

// Geometry-only diagnostic. Use a selected, authorized source object and
// conventional LOD, with no material, collision or placement inference.
internal static class PreviewMeshExporter
{
    internal static uint[] Sections(uint[] source,IEnumerable<(long First,long Triangles)> sections,int vertices)
    {
        if(vertices<1||vertices>300000||source.Length>1800000)
            throw new InvalidDataException("Mesh exceeds preview budget");
        var ranges=sections.OrderBy(s=>s.First).ToArray();
        if(ranges.Length==0)throw new InvalidDataException("No material sections");
        long end=0;
        var indices=new List<uint>();
        foreach(var (first,triangles) in ranges)
        {
            if(first<end||first<0||first%3!=0||triangles<=0||
                first>source.Length||triangles>(source.Length-first)/3)
                throw new InvalidDataException("Invalid or overlapping section range");
            end=first+triangles*3;
            for(long i=first;i<end;i+=3)
            {
                uint a=source[(int)i],b=source[(int)i+1],c=source[(int)i+2];
                if(a>=vertices||b>=vertices||c>=vertices)
                    throw new InvalidDataException("Index outside vertex buffer");
                // Degenerate triangles are not rendered. Omit and report them.
                if(a==b||b==c||c==a)continue;
                indices.Add(a);indices.Add(b);indices.Add(c);
            }
        }
        if(indices.Count==0)throw new InvalidDataException("No nondegenerate indexed triangles");
        return indices.ToArray();
    }
    internal static string ValidateObjectPath(string path)
    {
        if(string.IsNullOrWhiteSpace(path))
            throw new ArgumentException("Mesh reference is empty. Set AUTHORIZED_MESH_REFERENCE to an exact authorized object path.");
        var dot=path.LastIndexOf('.');
        var slash=path.LastIndexOf('/');
        if(path!=path.Trim()||!path.StartsWith("/")||slash<=0||dot<=slash+1||dot==path.Length-1||
           path.Contains(':')||path.Contains('\\')||path.Any(char.IsWhiteSpace)||
           path.Split('/').Skip(1).Any(p=>p is "" or "." or "..")||
           path.EndsWith(".uasset",StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Expected a full object reference, e.g. /Game/Models/SM_Rock.SM_Rock, not a package filename.");
        return path;
    }
    public static int Run(string[] args)
    {
        if(args.Length is not (7 or 8)||args[6]!="--authorized")
            throw new ArgumentException("export-preview-mesh <authorized-paks> <EGame> <exact-object-path> <lod-index> <new.glb> --authorized [mappings.usmap]");
        var objectPath=ValidateObjectPath(args[3]);
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!int.TryParse(args[4],out int level)||level<0||level>16)throw new ArgumentException("Invalid LOD index");
        if(!args[5].EndsWith(".glb",StringComparison.OrdinalIgnoreCase)||File.Exists(args[5]))throw new ArgumentException("Expected new GLB");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings missing",args[7]);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();provider.Mount();
        Export(provider,objectPath,level,args[5]);
        return 0;
    }

    private static void Export(DefaultFileProvider provider,string objectPath,int level,string outputPath)
    {
        var mesh=provider.LoadPackageObject(objectPath) as UStaticMesh
            ??throw new InvalidDataException("Selected object is not a readable static mesh");
        if(mesh.GetPathName()!=objectPath)throw new InvalidDataException("Selected object path mismatch");
        var lods=mesh.RenderData?.LODs??throw new InvalidDataException("No conventional LODs");
        if(level>=lods.Length||lods[level].SkipLod)throw new InvalidDataException("Selected conventional LOD unavailable");
        var lod=lods[level];
        var verts=lod.PositionVertexBuffer?.Verts??throw new InvalidDataException("Missing positions");
        var attrs=lod.VertexBuffer?.UV??throw new InvalidDataException("Missing attributes");
        var source=lod.IndexBuffer?.Buffer??throw new InvalidDataException("Missing indices");
        if(verts.Length!=attrs.Length||attrs.Any(v=>v.Normal.Length<3||v.UV.Length<1))
            throw new InvalidDataException("Missing or mismatched normals/UV0");
        var indices=Sections(source,lod.Sections.Select(s=>((long)s.FirstIndex,(long)s.NumTriangles)),verts.Length);
        long declared=lod.Sections.Sum(s=>(long)s.NumTriangles);
        Console.WriteLine($"Source: {mesh.GetPathName()}; conventional LOD={level}; sections={lod.Sections.Length}; source section triangles={declared}; omitted repeated-index triangles={declared-indices.Length/3}");
        Glb.Write(outputPath,verts.Select(v=>new Vector3(v.X,v.Y,v.Z)).ToArray(),
            attrs.Select(v=>new Vector3(v.Normal[2].X,v.Normal[2].Y,v.Normal[2].Z)).ToArray(),
            attrs.Select(v=>new Vector2(v.UV[0].U,v.UV[0].V)).ToArray(),indices);
        Console.WriteLine("Neutral geometry preview only; material sections merged, original local pivot retained.");
    }

    public static int RunAssemblyBatch(string[] args)=>RunLibraryBatch(args,false);
    public static int RunWorldBatch(string[] args)=>RunLibraryBatch(args,true);

    private static int RunLibraryBatch(string[] args,bool world)
    {
        if(args.Length is not (7 or 8)||args[6]!="--authorized")
            throw new ArgumentException((world?"export-world-preview-meshes":"export-assembly-preview-meshes")+
                " <authorized-paks> <EGame> <local-report-or-index.json> <lod-index> <new-directory> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!int.TryParse(args[4],out int level)||level<0||level>16)throw new ArgumentException("Invalid LOD index");
        if(File.Exists(args[5])||Directory.Exists(args[5]))throw new ArgumentException("Expected new output directory");
        if(args.Length==8&&!File.Exists(args[7]))throw new FileNotFoundException("Mappings missing",args[7]);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var report=input.RootElement;
        if(report.GetProperty("schema").GetString()!=(world?"ai3d.world-assembly-local-batch.v1":"ai3d.assembly-local-preview.v1"))
            throw new InvalidDataException("Unexpected local preview schema");
        if(world&&report.GetProperty("engine").GetString()!=game.ToString())
            throw new InvalidDataException("Engine profile mismatch");
        var paths=(world?report.GetProperty("mesh_paths").EnumerateArray().Select(r=>r.GetString()??""):
            report.GetProperty("placements").EnumerateArray().Select(r=>r.GetProperty("mesh_path").GetString()??""))
            .Distinct(StringComparer.Ordinal).OrderBy(p=>p,StringComparer.Ordinal).ToArray();
        if(paths.Length<1||paths.Length>(world?10000:128))throw new InvalidDataException("Mesh library count exceeds budget");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==8)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[7]);
        provider.Initialize();provider.Mount();
        Directory.CreateDirectory(args[5]);
        int n=0,ok=0;
        var records=new List<object>();
        foreach(var path in paths)
        {
            string file=$"mesh_{++n:D4}.glb";
            string outputPath=Path.Combine(args[5],file);
            string status;
            string? error=null;
            try{Export(provider,ValidateObjectPath(path),level,outputPath);status="exported";ok++;}
            catch(Exception ex){status="unavailable";error=ex.GetType().Name+": "+ex.Message;
                if(File.Exists(outputPath))File.Delete(outputPath);}
            records.Add(new{mesh_path=path,file,status,error});
            Console.WriteLine($"[{n}/{paths.Length}] {status}: {path}");
        }
        var index=new{schema=world?"ai3d.world-preview-mesh-library.v1":"ai3d.assembly-preview-mesh-library.v1",engine=game.ToString(),
            source_package=world?null:report.GetProperty("package").GetString(),lod=level,
            unique_meshes=paths.Length,exported=ok,unavailable=paths.Length-ok,records};
        using(var output=new FileStream(Path.Combine(args[5],"index.json"),FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,index,new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine($"Unique meshes exported: {ok}/{paths.Length}");
        return ok==paths.Length?0:3;
    }

    public static int SelfTest()
    {
        uint[] source=[0,1,2,0,2,3,0,0,1];
        if(!Sections(source,[(0L,1L),(3L,2L)],4).SequenceEqual(new uint[]{0,1,2,0,2,3}))
            throw new Exception("Section assembly failed");
        bool rejected=false;
        try{Sections(source,[(0L,2L),(3L,1L)],4);}catch(InvalidDataException){rejected=true;}
        if(!rejected)throw new Exception("Overlapping sections accepted");
        if(ValidateObjectPath("/Game/Test/SM_Rock.SM_Rock")!="/Game/Test/SM_Rock.SM_Rock")
            throw new Exception("Valid object path rejected");
        foreach(var bad in new[]{""," ","SM_Rock","/Game/Test/SM_Rock","/Game/Test/SM_Rock.uasset"})
        {
            bool invalid=false;
            try{ValidateObjectPath(bad);}catch(ArgumentException){invalid=true;}
            if(!invalid)throw new Exception("Invalid object path accepted: "+bad);
        }
        Console.WriteLine("Preview mesh exporter self-test: section assembly, degenerate filtering, overlap rejection and object path validation passed");
        return 0;
    }
}
