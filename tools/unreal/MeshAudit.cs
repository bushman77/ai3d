using System.Numerics;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Versions;

internal static class MeshAudit
{
    private const double ToleranceCm=0.1;
    private static bool Finite(Vector3 v)=>float.IsFinite(v.X)&&float.IsFinite(v.Y)&&float.IsFinite(v.Z);
    private static bool Finite(Vector2 v)=>float.IsFinite(v.X)&&float.IsFinite(v.Y);
    internal sealed record Result(int Vertices,int Indices,int Triangles,int InvalidIndices,
        int DegenerateTriangles,int InvalidPositions,int InvalidNormals,int InvalidUVs,
        double[]? LocalMinCm,double[]? LocalMaxCm,double? FootprintErrorCm,
        bool BuffersValid,bool NominalFootprintMatches,string[] Issues);

    internal static Result Check(Vector3[] p,Vector3[] n,Vector2[] uv,uint[] indices,
        bool singleSection,double spacing)
    {
        var issues=new List<string>();
        int badP=p.Count(v=>!Finite(v));
        int badN=n.Count(v=>!Finite(v)||v.LengthSquared()<1e-12f);
        int badUV=uv.Count(v=>!Finite(v));
        int badI=indices.Count(i=>i>=(uint)p.Length),degenerate=0;
        for(int i=0;i+2<indices.Length;i+=3)
        {
            uint a=indices[i],b=indices[i+1],c=indices[i+2];
            if(a>=p.Length||b>=p.Length||c>=p.Length) continue;
            if(a==b||b==c||c==a||Vector3.Cross(p[b]-p[a],p[c]-p[a]).LengthSquared()<=1e-12f)
                degenerate++;
        }
        if(p.Length==0||indices.Length==0||indices.Length%3!=0) issues.Add("Empty or malformed triangle buffers");
        if(n.Length!=p.Length||uv.Length!=p.Length) issues.Add("Attribute count mismatch");
        if(badP>0||badN>0||badUV>0) issues.Add("Nonfinite attributes or zero normals");
        if(badI>0) issues.Add("Index outside vertex buffer");
        if(degenerate>0) issues.Add("Degenerate triangles");
        if(!singleSection) issues.Add("Not one complete material section (current GLB exporter limitation)");
        bool buffers=issues.Count==0;
        double[]? lo=null,hi=null;
        double? error=null;
        if(p.Length>0&&badP==0)
        {
            lo=[p.Min(v=>v.X),p.Min(v=>v.Y),p.Min(v=>v.Z)];
            hi=[p.Max(v=>v.X),p.Max(v=>v.Y),p.Max(v=>v.Z)];
            // Local rectangle expected by the existing strict grid assembler.
            // This is an AABB diagnostic only, not a boundary topology test.
            error=new[]{Math.Abs(lo[0]),Math.Abs(lo[1]),Math.Abs(hi[0]-spacing),Math.Abs(hi[1]-spacing)}.Max();
        }
        bool footprint=error.HasValue&&error.Value<=ToleranceCm;
        if(!footprint) issues.Add("Local XY bounds differ from nominal rectangle");
        return new(p.Length,indices.Length,indices.Length/3,badI,degenerate,badP,badN,badUV,
            lo,hi,error,buffers,footprint,issues.ToArray());
    }

    internal static (string Path,int X,int Y)[] ReadGrid(JsonElement grid,EGame game,out double spacing)
    {
        if(grid.GetProperty("schema").GetString()!="ai3d.unreal-grid-inspection.v1"||
           grid.GetProperty("engine").GetString()!=game.ToString()||
           grid.GetProperty("coordinate_space").GetString()!="unreal_native_cm"||
           grid.GetProperty("summary").GetProperty("status").GetString()!="serialized_grid_consistent")
            throw new InvalidDataException("Expected a consistent EQ-004B report for this engine");
        int w=grid.GetProperty("width").GetInt32(),h=grid.GetProperty("height").GetInt32();
        spacing=grid.GetProperty("expected_spacing_cm").GetDouble();
        if(w<1||h<1||(long)w*h>4096||!double.IsFinite(spacing)||spacing<=0)
            throw new InvalidDataException("Invalid grid dimensions or spacing");
        var rows=new List<(string Path,int X,int Y)>();
        var coords=new HashSet<(int,int)>();
        var paths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(var tile in grid.GetProperty("tiles").EnumerateArray())
        {
            int x=tile.GetProperty("x").GetInt32(),y=tile.GetProperty("y").GetInt32();
            string? path=tile.GetProperty("mesh_path").GetString();
            if(x<0||x>=w||y<0||y>=h||!coords.Add((x,y))||
               string.IsNullOrWhiteSpace(path)||!paths.Add(path)||
               tile.GetProperty("issues").GetArrayLength()!=0)
                throw new InvalidDataException("Invalid, duplicate or unresolved grid row");
            rows.Add((path,x,y));
        }
        if(rows.Count!=w*h) throw new InvalidDataException("Incomplete grid");
        return rows.ToArray();
    }

    public static int Run(string[] args)
    {
        if(args.Length is not (5 or 6))
            throw new ArgumentException("audit-grid-meshes <paks> <EGame> <grid.json> <new-report.json> [mappings.usmap]");
        if(!Directory.Exists(args[1])) throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[4]))
            throw new ArgumentException("Expected new report.json");
        if(args.Length==6&&!File.Exists(args[5])) throw new FileNotFoundException("Mappings missing",args[5]);
        using var grid=JsonDocument.Parse(File.ReadAllText(args[3]));
        var tiles=ReadGrid(grid.RootElement,game,out var spacing);
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==6) provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[5]);
        provider.Initialize();
        provider.Mount();
        var rows=new List<object>();
        int read=0,buffersOk=0,footprintsOk=0,bothOk=0;
        long verts=0,tris=0;
        double? maxError=null;
        foreach(var tile in tiles)
        {
            try
            {
                var mesh=provider.LoadPackageObject(tile.Path) as UStaticMesh
                    ?? throw new InvalidDataException("Reference does not resolve to a static mesh");
                var lod=mesh.RenderData?.LODs?.FirstOrDefault(l=>!l.SkipLod)
                    ?? throw new InvalidDataException("No conventional usable LOD");
                var positions=lod.PositionVertexBuffer?.Verts??throw new InvalidDataException("No positions");
                var items=lod.VertexBuffer?.UV??throw new InvalidDataException("No vertex attributes");
                var indices=lod.IndexBuffer?.Buffer??throw new InvalidDataException("No indices");
                var p=positions.Select(v=>new Vector3(v.X,v.Y,v.Z)).ToArray();
                // Keep missing attributes visible as nonfinite values rather than inventing defaults.
                var n=items.Select(v=>v.Normal.Length>=3?new Vector3(v.Normal[2].X,v.Normal[2].Y,v.Normal[2].Z):new Vector3(float.NaN)).ToArray();
                var uv=items.Select(v=>v.UV.Length>=1?new Vector2(v.UV[0].U,v.UV[0].V):new Vector2(float.NaN)).ToArray();
                bool section=lod.Sections.Length==1&&lod.Sections[0].FirstIndex==0&&
                    (long)lod.Sections[0].NumTriangles*3==indices.Length;
                var result=Check(p,n,uv,indices,section,spacing);
                read++; verts+=result.Vertices; tris+=result.Triangles;
                if(result.BuffersValid) buffersOk++;
                if(result.NominalFootprintMatches) footprintsOk++;
                if(result.BuffersValid&&result.NominalFootprintMatches) bothOk++;
                if(result.FootprintErrorCm is double e) maxError=Math.Max(maxError??0,e);
                rows.Add(new {x=tile.X,y=tile.Y,mesh_path=tile.Path,sections=lod.Sections.Length,audit=result});
                Console.WriteLine($"[{tile.X},{tile.Y}] vertices={result.Vertices}, triangles={result.Triangles}, buffers={result.BuffersValid}, nominal_bounds={result.NominalFootprintMatches}");
            }
            catch(Exception ex)
            {
                rows.Add(new {x=tile.X,y=tile.Y,mesh_path=tile.Path,error=ex.GetType().Name,message=ex.Message});
                Console.WriteLine($"[{tile.X},{tile.Y}] {ex.GetType().Name}: {ex.Message}");
            }
        }
        var summary=new {
            status=bothOk==tiles.Length?"aggregate_checks_passed":"geometry_review_required",
            expected_meshes=tiles.Length,meshes_read=read,valid_buffers=buffersOk,nominal_bounds_match=footprintsOk,
            both_checks_passed=bothOk,total_vertices_read=verts,total_triangles_read=tris,
            max_local_footprint_error_cm=maxError,tolerance_cm=ToleranceCm,
            mounted_containers=provider.MountedVfs.Count,placement_resolved=false,seams_validated=false
        };
        var report=new {schema="ai3d.unreal-mesh-audit.v1",coordinate_space="unreal_mesh_local_cm",
            engine=game.ToString(),source_grid=args[3],nominal_spacing_cm=spacing,summary,
            caveats=new[]{"AABB agreement is not proof of a complete rectangular surface or compatible seams.",
            "Rotation, scale and runtime world offsets remain unresolved.",
            "No vertices, indices, textures or mesh files are written; only aggregate diagnostics.",
            "Use authorized sources; reuse authorization is not established by this audit."},tiles=rows};
        var options=new JsonSerializerOptions{WriteIndented=true,PropertyNamingPolicy=JsonNamingPolicy.SnakeCaseLower};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,report,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        Console.WriteLine($"Report: {args[4]}");
        return bothOk==tiles.Length?0:3;
    }

    public static int SelfTest()
    {
        Vector3[] p=[new(0,0,0),new(100,0,0),new(100,100,1),new(0,100,1)];
        Vector3[] n=Enumerable.Repeat(Vector3.UnitZ,4).ToArray();
        Vector2[] uv=[new(0,0),new(1,0),new(1,1),new(0,1)];
        uint[] i=[0,2,1,0,3,2];
        var ok=Check(p,n,uv,i,true,100);
        if(!ok.BuffersValid||!ok.NominalFootprintMatches||ok.Triangles!=2) throw new Exception("Valid fixture rejected");
        if(Check(p,n,uv,[0,1,99],true,100).InvalidIndices!=1) throw new Exception("Bad index missed");
        if(Check(p,n,uv,[0,0,1],true,100).DegenerateTriangles!=1) throw new Exception("Degenerate triangle missed");
        if(Check(p,n,uv,i,true,99).NominalFootprintMatches) throw new Exception("Footprint mismatch missed");
        if(Check(p,[Vector3.Zero],uv,i,true,100).BuffersValid) throw new Exception("Bad normals missed");
        if(Check(p,n,uv,i,false,100).BuffersValid) throw new Exception("Section limitation missed");
        Console.WriteLine("Mesh audit self-test: 6 checks passed");
        return 0;
    }
}
