using System.Numerics;
using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Versions;

internal static class TopologyAudit
{
    private const int Samples=64, SeamSamples=128;
    private const double BinCm=0.1, HeightToleranceCm=1.0;
    private const double BarycentricTolerance=1e-9;
    private sealed record Surface(Vector3[] P,uint[] I);
    private sealed record Hit(int Faces,int InteriorFaces,double? MinZ,double? MaxZ)
    {
        public bool Covered=>Faces>0;
        public bool MultipleHeights=>Covered&&MaxZ!.Value-MinZ!.Value>HeightToleranceCm;
    }
    private sealed record Stats(int Vertices,int Triangles,int QuantizedVertices,
        int IndexBoundaryEdges,int QuantizedBoundaryEdges,int QuantizedNonManifoldEdges,
        int QuantizedCollapsedTriangles,int ZeroProjectedAreaTriangles,
        int Samples,int CoveredSamples,int UncoveredSamples,int OverlappingInteriorSamples,
        int MultipleHeightSamples,double SampledCoverageFraction);
    private sealed record Seam(int X,int Y,int NeighborX,int NeighborY,string Axis,
        int Samples,int BothCovered,int OnlyOneCovered,int NeitherCovered,int AmbiguousHeightSamples,
        int ComparableSamples,int HeightMismatchSamples,double? MaxHeightDifferenceCm,
        double? MeanHeightDifferenceCm);

    private static void Validate(Surface s)
    {
        if(s.P.Length==0||s.I.Length==0||s.I.Length%3!=0||
           s.P.Any(v=>!float.IsFinite(v.X)||!float.IsFinite(v.Y)||!float.IsFinite(v.Z))||
           s.I.Any(i=>i>=(uint)s.P.Length))
            throw new InvalidDataException("Invalid position/index buffers");
    }
    private static (long,long,long) Key(Vector3 v)=>
        (checked((long)Math.Round(v.X/BinCm)),checked((long)Math.Round(v.Y/BinCm)),checked((long)Math.Round(v.Z/BinCm)));
    private static Dictionary<(int,int),int> Edges(uint[] indices,int[]? mapping,out int collapsed)
    {
        var edges=new Dictionary<(int,int),int>();
        collapsed=0;
        void Add(int a,int b)
        {
            var key=a<b?(a,b):(b,a);
            edges[key]=edges.GetValueOrDefault(key)+1;
        }
        for(int i=0;i<indices.Length;i+=3)
        {
            int a=(int)indices[i],b=(int)indices[i+1],c=(int)indices[i+2];
            if(mapping!=null){a=mapping[a];b=mapping[b];c=mapping[c];}
            if(a==b||b==c||c==a){collapsed++;continue;}
            Add(a,b);Add(b,c);Add(c,a);
        }
        return edges;
    }
    // A vertical line intersecting projected triangles. Shared-edge hits are
    // not considered overlapping interiors. Vertical triangles have no XY area.
    private static Hit Sample(Surface s,double x,double y)
    {
        int faces=0,interiors=0;
        double lo=double.PositiveInfinity,hi=double.NegativeInfinity;
        for(int i=0;i<s.I.Length;i+=3)
        {
            var a=s.P[s.I[i]];var b=s.P[s.I[i+1]];var c=s.P[s.I[i+2]];
            if(x<Math.Min(a.X,Math.Min(b.X,c.X))-1e-5||x>Math.Max(a.X,Math.Max(b.X,c.X))+1e-5||
               y<Math.Min(a.Y,Math.Min(b.Y,c.Y))-1e-5||y>Math.Max(a.Y,Math.Max(b.Y,c.Y))+1e-5) continue;
            double bx=(double)b.X-a.X,by=(double)b.Y-a.Y,cx=(double)c.X-a.X,cy=(double)c.Y-a.Y;
            double det=bx*cy-by*cx;
            if(Math.Abs(det)<=1e-12) continue;
            double dx=x-a.X,dy=y-a.Y;
            double u=(dx*cy-dy*cx)/det,v=(bx*dy-by*dx)/det,w=1-u-v;
            if(u< -BarycentricTolerance||v< -BarycentricTolerance||w< -BarycentricTolerance) continue;
            double z=w*a.Z+u*b.Z+v*c.Z;
            faces++;
            if(u>BarycentricTolerance&&v>BarycentricTolerance&&w>BarycentricTolerance) interiors++;
            lo=Math.Min(lo,z);hi=Math.Max(hi,z);
        }
        return new(faces,interiors,faces==0?null:lo,faces==0?null:hi);
    }
    private static Stats Inspect(Surface s,double spacing)
    {
        Validate(s);
        var bins=new Dictionary<(long,long,long),int>();
        var map=new int[s.P.Length];
        for(int i=0;i<s.P.Length;i++)
        {
            var k=Key(s.P[i]);
            if(!bins.TryGetValue(k,out var id)){id=bins.Count;bins.Add(k,id);}
            map[i]=id;
        }
        var raw=Edges(s.I,null,out _);
        var quantized=Edges(s.I,map,out int collapsed);
        int zero=0;
        for(int i=0;i<s.I.Length;i+=3)
        {
            var a=s.P[s.I[i]];var b=s.P[s.I[i+1]];var c=s.P[s.I[i+2]];
            double det=((double)b.X-a.X)*((double)c.Y-a.Y)-((double)b.Y-a.Y)*((double)c.X-a.X);
            if(Math.Abs(det)<=1e-12) zero++;
        }
        int covered=0,overlap=0,multiple=0;
        for(int y=0;y<Samples;y++)
        for(int x=0;x<Samples;x++)
        {
            var hit=Sample(s,(x+0.5)*spacing/Samples,(y+0.5)*spacing/Samples);
            if(hit.Covered) covered++;
            if(hit.InteriorFaces>1) overlap++;
            if(hit.MultipleHeights) multiple++;
        }
        int count=Samples*Samples;
        return new(s.P.Length,s.I.Length/3,bins.Count,raw.Values.Count(v=>v==1),
            quantized.Values.Count(v=>v==1),quantized.Values.Count(v=>v>2),collapsed,zero,
            count,covered,count-covered,overlap,multiple,(double)covered/count);
    }
    private static Seam Compare(Surface a,Surface b,int x,int y,bool alongX,double spacing)
    {
        int both=0,one=0,neither=0,ambiguous=0,comparable=0,mismatch=0;
        double max=0,sum=0;
        for(int i=0;i<SeamSamples;i++)
        {
            double t=(i+0.5)*spacing/SeamSamples;
            var ha=alongX?Sample(a,spacing,t):Sample(a,t,spacing);
            var hb=alongX?Sample(b,0,t):Sample(b,t,0);
            if(!ha.Covered&&!hb.Covered){neither++;continue;}
            if(!ha.Covered||!hb.Covered){one++;continue;}
            both++;
            if(ha.MultipleHeights||hb.MultipleHeights){ambiguous++;continue;}
            double delta=Math.Abs((ha.MinZ!.Value+ha.MaxZ!.Value)/2-(hb.MinZ!.Value+hb.MaxZ!.Value)/2);
            comparable++;sum+=delta;max=Math.Max(max,delta);
            if(delta>HeightToleranceCm)mismatch++;
        }
        return new(x,y,x+(alongX?1:0),y+(alongX?0:1),alongX?"x":"y",
            SeamSamples,both,one,neither,ambiguous,comparable,mismatch,
            comparable==0?null:max,comparable==0?null:sum/comparable);
    }
    public static int Run(string[] args)
    {
        if(args.Length is not (5 or 6)) throw new ArgumentException(
            "audit-grid-topology <paks> <EGame> <grid.json> <new-report.json> [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        if(!args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase)||File.Exists(args[4]))
            throw new ArgumentException("Expected new report.json");
        if(args.Length==6&&!File.Exists(args[5]))throw new FileNotFoundException("Mappings missing",args[5]);
        using var grid=JsonDocument.Parse(File.ReadAllText(args[3]));
        var tiles=MeshAudit.ReadGrid(grid.RootElement,game,out var spacing);
        int width=grid.RootElement.GetProperty("width").GetInt32(),height=grid.RootElement.GetProperty("height").GetInt32();
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==6)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[5]);
        provider.Initialize();provider.Mount();
        var surfaces=new Dictionary<(int,int),Surface>();
        var rows=new List<object>();var seams=new List<Seam>();
        int partial=0,nonmanifold=0,overlap=0,multiple=0,collapsed=0;
        long covered=0,sampled=0;
        foreach(var tile in tiles)
        {
            try
            {
                var mesh=provider.LoadPackageObject(tile.Path) as UStaticMesh
                    ??throw new InvalidDataException("Not a static mesh");
                var lod=mesh.RenderData?.LODs?.FirstOrDefault(l=>!l.SkipLod)
                    ??throw new InvalidDataException("No conventional usable LOD");
                var p=lod.PositionVertexBuffer?.Verts??throw new InvalidDataException("No positions");
                var i=lod.IndexBuffer?.Buffer??throw new InvalidDataException("No indices");
                var s=new Surface(p.Select(v=>new Vector3(v.X,v.Y,v.Z)).ToArray(),i);
                var stat=Inspect(s,spacing);
                surfaces.Add((tile.X,tile.Y),s);
                covered+=stat.CoveredSamples;sampled+=stat.Samples;
                if(stat.UncoveredSamples>0)partial++;
                if(stat.QuantizedNonManifoldEdges>0)nonmanifold++;
                if(stat.OverlappingInteriorSamples>0)overlap++;
                if(stat.MultipleHeightSamples>0)multiple++;
                if(stat.QuantizedCollapsedTriangles>0)collapsed++;
                rows.Add(new{x=tile.X,y=tile.Y,mesh_path=tile.Path,topology=stat});
                Console.WriteLine($"[{tile.X},{tile.Y}] coverage={stat.SampledCoverageFraction:P2}, open_edges={stat.QuantizedBoundaryEdges}, nonmanifold={stat.QuantizedNonManifoldEdges}, overlap_samples={stat.OverlappingInteriorSamples}");
            }
            catch(Exception ex){rows.Add(new{x=tile.X,y=tile.Y,mesh_path=tile.Path,error=ex.GetType().Name,message=ex.Message});Console.WriteLine($"[{tile.X},{tile.Y}] {ex.Message}");}
        }
        foreach(var (key,a) in surfaces)
        {
            var (x,y)=key;
            if(surfaces.TryGetValue((x+1,y),out var b))seams.Add(Compare(a,b,x,y,true,spacing));
            if(surfaces.TryGetValue((x,y+1),out b))seams.Add(Compare(a,b,x,y,false,spacing));
        }
        int expectedSeams=(width-1)*height+(height-1)*width;
        int seamReview=seams.Count(s=>s.ComparableSamples!=s.Samples||s.HeightMismatchSamples>0);
        bool complete=surfaces.Count==tiles.Length&&seams.Count==expectedSeams;
        bool clear=complete&&partial==0&&nonmanifold==0&&overlap==0&&multiple==0&&collapsed==0&&seamReview==0;
        var summary=new{status=!complete?"audit_incomplete":clear?"sampled_checks_clear":"topology_review_required",
            expected_tiles=tiles.Length,tiles_read=surfaces.Count,tiles_with_uncovered_samples=partial,
            tiles_with_quantized_nonmanifold_edges=nonmanifold,tiles_with_quantized_collapsed_triangles=collapsed,
            tiles_with_overlapping_interior_samples=overlap,tiles_with_multiple_height_samples=multiple,
            coverage_samples=sampled,covered_samples=covered,sampled_coverage_fraction=sampled==0?(double?)null:(double)covered/sampled,
            expected_neighbor_pairs=expectedSeams,neighbor_pairs_sampled=seams.Count,neighbor_pairs_requiring_review=seamReview,
            seam_samples=seams.Sum(s=>s.Samples),seam_both_covered=seams.Sum(s=>s.BothCovered),
            seam_only_one_covered=seams.Sum(s=>s.OnlyOneCovered),seam_neither_covered=seams.Sum(s=>s.NeitherCovered),
            seam_ambiguous_height_samples=seams.Sum(s=>s.AmbiguousHeightSamples),
            seam_height_mismatch_samples=seams.Sum(s=>s.HeightMismatchSamples),
            max_comparable_height_difference_cm=seams.Select(s=>s.MaxHeightDifferenceCm).DefaultIfEmpty(null).Max(),
            placement_resolved=false,seams_validated=false};
        var report=new{schema="ai3d.unreal-topology-audit.v1",source_grid=args[3],engine=game.ToString(),
            nominal_spacing_cm=spacing,coverage_samples_per_axis=Samples,seam_samples_per_pair=SeamSamples,
            position_quantization_cm=BinCm,height_tolerance_cm=HeightToleranceCm,summary,
            caveats=new[]{"Samples estimate XY coverage, not exact area or hole topology. Open edges are not proof of intentional holes.",
                "Quantized edge counts use rounded XYZ bins, not distance-based welding; T-junctions may look open.",
                "Neighbor samples assume identity rotation/scale and regular-grid translations with no extra offsets; runtime placement is unresolved.",
                "Boundary samples on exact nominal lines can miss nearby edges; narrow gaps and overlaps may be missed by finite sampling.",
                "No geometry is exported or repaired; only aggregate statistics are written."},tiles=rows,neighbor_pairs=seams};
        var options=new JsonSerializerOptions{WriteIndented=true,PropertyNamingPolicy=JsonNamingPolicy.SnakeCaseLower};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))JsonSerializer.Serialize(output,report,options);
        Console.WriteLine(JsonSerializer.Serialize(summary,options));
        Console.WriteLine($"Report: {args[4]}");
        return clear?0:3;
    }
    public static int SelfTest()
    {
        Vector3[] p=[new(0,0,0),new(100,0,0),new(100,100,0),new(0,100,0)];
        uint[] i=[0,1,2,0,2,3];
        var a=new Surface(p,i);
        var stat=Inspect(a,100);
        if(stat.CoveredSamples!=4096||stat.QuantizedBoundaryEdges!=4||stat.OverlappingInteriorSamples!=0)throw new Exception("Square check");
        var hole=Inspect(new Surface(p,[0,1,2]),100);
        if(hole.UncoveredSamples==0)throw new Exception("Missing coverage check");
        var overlap=Inspect(new Surface(p,[0,1,2,0,2,3,0,1,2]),100);
        if(overlap.OverlappingInteriorSamples==0||overlap.QuantizedNonManifoldEdges==0)throw new Exception("Overlap check");
        var good=Compare(a,a,0,0,true,100);
        if(good.ComparableSamples!=128||good.HeightMismatchSamples!=0)throw new Exception("Matching neighbor check");
        var raised=new Surface(p.Select(v=>v+new Vector3(0,0,10)).ToArray(),i);
        if(Compare(a,raised,0,0,true,100).HeightMismatchSamples!=128)throw new Exception("Height mismatch check");
        var inset=new Surface(p.Select(v=>v+new Vector3(10,0,0)).ToArray(),i);
        if(Compare(a,inset,0,0,true,100).OnlyOneCovered!=128)throw new Exception("Missing neighbor check");
        Console.WriteLine("Topology audit self-test: 6 checks passed");
        return 0;
    }
}
