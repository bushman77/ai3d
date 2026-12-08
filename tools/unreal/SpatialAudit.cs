using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;

// Read-only audit of already decoded local height atlases. Retain only edge
// signatures and compact statistics; decode one tile at a time.
internal static class SpatialAudit
{
    private static readonly JsonSerializerOptions Json=new(){WriteIndented=true,PropertyNamingPolicy=JsonNamingPolicy.SnakeCaseLower};
    private sealed record Atlas(int X,int Y,string File,double ZOffsetM=0);
    private sealed record Input(string Schema,int Width,int Height,int ComponentsPerAxis,int SubsectionQuads,
        double SampleSpacingM,double HeightUnitM,Atlas[] Tiles,int MinX=0,int MinY=0);
    private sealed record EdgeStats(int Samples,int Exact,int OverTolerance,double MeanSignedM,double MaeM,
        double RmseM,double MaxAbsM,double OffsetRemovedRmseM,double OffsetRemovedMaxM,double ProfileStddevM);
    private sealed record Jump(int X,int Y,string Axis,double FromM,double ToM,double AbsDeltaM,bool NearComponentBoundary);
    private sealed record SlopeStats(long Samples,long OverThreshold,long NearComponentBoundarySamples,
        long NearComponentBoundaryOverThreshold,double MaxAbsDeltaM,double MeanAbsDeltaM,Jump[] Largest);
    private sealed record Tile(int X,int Y,string SourceSha256,long DuplicatedSamples,double MinM,double MaxM,
        SlopeStats Slopes,ushort[][] Edges,double ZOffsetM);
    private static readonly string[] Sides=["west","east","north","south"];
    private static readonly string[] Orientations=["identity","flip_x","flip_y","rotate_180","transpose",
        "rotate_90","rotate_270","anti_transpose"];
    private static void Require(bool ok,string message){if(!ok)throw new InvalidDataException(message);}
    private static ushort[][] Edges(ushort[,] f)
    {
        int q=f.GetLength(0)-1;
        return [Enumerable.Range(0,q+1).Select(i=>f[i,0]).ToArray(),
                Enumerable.Range(0,q+1).Select(i=>f[i,q]).ToArray(),
                Enumerable.Range(0,q+1).Select(i=>f[0,i]).ToArray(),
                Enumerable.Range(0,q+1).Select(i=>f[q,i]).ToArray()];
    }
    // Orientation transforms map candidate output coordinates to source coordinates.
    private static (int,int) Map(int x,int y,int q,int o)
    {
        return o switch {0=>(x,y),1=>(q-x,y),2=>(x,q-y),3=>(q-x,q-y),
            4=>(y,x),5=>(y,q-x),6=>(q-y,x),7=>(q-y,q-x),_=>throw new ArgumentException("Orientation")};
    }
    private static ushort[] Oriented(ushort[][] edges,int side,int orientation)
    {
        int q=edges[0].Length-1;
        var (x0,y0)=Map(side==1?q:0,side==3?q:0,q,orientation);
        var (x1,y1)=Map(side<2?(side==1?q:0):q,side<2?q:(side==3?q:0),q,orientation);
        int source=x0==x1?(x0==0?0:1):(y0==0?2:3);
        return (source<2?y0>y1:x0>x1)?edges[source].Reverse().ToArray():edges[source];
    }
    // a-b: signed offset to add to candidate b. No correction is ever applied.
    private static EdgeStats Compare(ushort[] a,ushort[] b,double unit,double tolerance,double offsetA=0,double offsetB=0)
    {
        Require(a.Length==b.Length&&a.Length>0,"Edge sample count mismatch");
        double factor=unit/128.0,sum=0,abs=0,sq=0,max=0,avg=0;
        int exact=0,over=0;
        for(int i=0;i<a.Length;i++)
        {
            double d=((int)a[i]-b[i])*factor+offsetA-offsetB;
            sum+=d;abs+=Math.Abs(d);sq+=d*d;max=Math.Max(max,Math.Abs(d));
            if(Math.Abs(d)<1e-9)exact++;
            if(Math.Abs(d)>tolerance)over++;
            avg+=a[i]*factor;
        }
        double mean=sum/a.Length,centered=0,centeredMax=0,variance=0;
        avg/=a.Length;
        for(int i=0;i<a.Length;i++)
        {
            double d=((int)a[i]-b[i])*factor+offsetA-offsetB-mean;
            centered+=d*d;centeredMax=Math.Max(centeredMax,Math.Abs(d));
            double v=a[i]*factor-avg;variance+=v*v;
        }
        return new(a.Length,exact,over,mean,abs/a.Length,Math.Sqrt(sq/a.Length),max,
            Math.Sqrt(centered/a.Length),centeredMax,Math.Sqrt(variance/a.Length));
    }
    private static SlopeStats Scan(ushort[,] f,int q,double unit,double threshold,double zOffset=0)
    {
        int n=f.GetLength(0);
        double factor=unit/128.0,max=0,sum=0;
        long count=0,over=0,near=0,nearOver=0;
        var largest=new PriorityQueue<Jump,double>();
        void Add(int x,int y,int dx,int dy)
        {
            double delta=Math.Abs((int)f[y+dy,x+dx]-f[y,x])*factor;
            int p=dx==1?x:y;
            bool boundary=(p>0&&p%q==0)||(p+1<n-1&&(p+1)%q==0);
            count++;sum+=delta;max=Math.Max(max,delta);
            if(boundary)near++;
            if(delta>threshold){over++;if(boundary)nearOver++;}
            if(delta>threshold&&(largest.Count<12||largest.TryPeek(out _,out double low)&&delta>low))
            {
                largest.Enqueue(new(x,y,dx==1?"x":"y",Heightfield.LocalHeight(f[y,x])*unit+zOffset,
                    Heightfield.LocalHeight(f[y+dy,x+dx])*unit+zOffset,delta,boundary),delta);
                if(largest.Count>12)largest.Dequeue();
            }
        }
        for(int y=0;y<n;y++)for(int x=0;x<n;x++)
        {
            if(x+1<n)Add(x,y,1,0);
            if(y+1<n)Add(x,y,0,1);
        }
        return new(count,over,near,nearOver,max,sum/count,largest.UnorderedItems.Select(v=>v.Element)
            .OrderByDescending(v=>v.AbsDeltaM).ToArray());
    }
    public static int Run(string manifest,string output,int suspectX,int suspectY,double tolerance,double slope)
    {
        Require(double.IsFinite(tolerance)&&tolerance>=0&&tolerance<=0.1&&double.IsFinite(slope)&&slope>0,
            "Expected seam tolerance 0..0.1 m and positive rise/run threshold");
        Require(!File.Exists(output)&&!Directory.Exists(output),"Output must be new");
        var input=JsonSerializer.Deserialize<Input>(File.ReadAllText(manifest),Json)
            ??throw new InvalidDataException("Invalid manifest");
        int w=input.Width,h=input.Height,c=input.ComponentsPerAxis,q=input.SubsectionQuads;
        bool sparse=input.Schema=="ai3d.heightfield-atlas-sparse-grid.v1";
        Require((sparse||input.Schema=="ai3d.heightfield-atlas-grid.v1")&&w>0&&h>0&&(long)w*h<=256&&
            c is >=1 and <=16&&q is >=1 and <=255&&(q&(q+1))==0&&
            input.Tiles!=null&&input.Tiles.Length>0&&input.Tiles.Length<=w*h&&(sparse||input.Tiles.Length==w*h)&&double.IsFinite(input.HeightUnitM)&&input.HeightUnitM>0&&input.HeightUnitM<=100&&
            double.IsFinite(input.SampleSpacingM)&&input.SampleSpacingM>0&&
            input.Tiles.Any(t=>t.X==suspectX&&t.Y==suspectY),"Invalid grid manifest or target");
        int side=c*(q+1);
        Require((long)side*side*4<=64*1024*1024,"One atlas exceeds 64 MiB audit budget");
        var started=Stopwatch.StartNew();
        var tiles=new Dictionary<(int,int),Tile>();
        var files=new HashSet<string>(StringComparer.Ordinal);
        string dir=Path.GetDirectoryName(Path.GetFullPath(manifest))!;
        foreach(var t in input.Tiles.OrderBy(t=>t.Y).ThenBy(t=>t.X))
        {
            Require(t.X>=input.MinX&&t.X<input.MinX+w&&t.Y>=input.MinY&&t.Y<input.MinY+h&&!tiles.ContainsKey((t.X,t.Y))&&
                double.IsFinite(t.ZOffsetM)&&Math.Abs(t.ZOffsetM)<=1e6&&(sparse||t.ZOffsetM==0)&&
                !string.IsNullOrWhiteSpace(t.File)&&Path.GetFileName(t.File)==t.File&&
                t.File.EndsWith(".bgra",StringComparison.OrdinalIgnoreCase)&&files.Add(t.File),"Invalid atlas row");
            string path=Path.Combine(dir,t.File);
            var file=new FileInfo(path);
            Require(file.LinkTarget==null&&file.Length==4L*side*side,"Invalid BGRA atlas");
            var raw=File.ReadAllBytes(path);
            string sha=Convert.ToHexString(SHA256.HashData(raw));
            var f=HeightfieldGrid.Stitch(raw,c,q,out long dup);
            ushort lo=65535,hi=0;
            foreach(ushort v in f){lo=Math.Min(lo,v);hi=Math.Max(hi,v);}
            var stats=Scan(f,q,input.HeightUnitM,slope*input.SampleSpacingM,t.ZOffsetM);
            tiles.Add((t.X,t.Y),new(t.X,t.Y,sha,dup,Heightfield.LocalHeight(lo)*input.HeightUnitM+t.ZOffsetM,
                Heightfield.LocalHeight(hi)*input.HeightUnitM+t.ZOffsetM,stats,Edges(f),t.ZOffsetM));
            Console.WriteLine($"[{tiles.Count}/{input.Tiles.Length}] tile ({t.X},{t.Y}): max native sample rise {stats.MaxAbsDeltaM:F3} m; steep samples {stats.OverThreshold}; component-adjacent {stats.NearComponentBoundaryOverThreshold}");
        }
        var seams=new List<object>();
        int exact=0,within=0,large=0;
        foreach(var (key,t) in tiles)
        foreach(var (neighbor,own,other) in new[]{((key.Item1+1,key.Item2),1,0),((key.Item1,key.Item2+1),3,2)})
        {
            if(!tiles.TryGetValue(neighbor,out var b))continue;
            var s=Compare(t.Edges[own],b.Edges[other],input.HeightUnitM,tolerance,t.ZOffsetM,b.ZOffsetM);
            if(s.Exact==s.Samples)exact++;else if(s.OverTolerance==0)within++;else
            {
                large++;
                Console.WriteLine($"Large seam ({t.X},{t.Y}) {Sides[own]} -> ({b.X},{b.Y}): max {s.MaxAbsM:F3} m; offset-removed RMSE {s.OffsetRemovedRmseM:F3} m");
            }
            seams.Add(new{a=new[]{t.X,t.Y},b=new[]{b.X,b.Y},side=Sides[own],stats=s});
        }
        var suspect=tiles[(suspectX,suspectY)];
        var adjacent=new[]{((suspectX-1,suspectY),0,1),((suspectX+1,suspectY),1,0),
            ((suspectX,suspectY-1),2,3),((suspectX,suspectY+1),3,2)}
            .Where(v=>tiles.ContainsKey(v.Item1)).ToArray();
        var orientations=Enumerable.Range(0,8).Select(o=>
        {
            var scores=adjacent.Select(v=>new{neighbor=new[]{v.Item1.Item1,v.Item1.Item2},side=Sides[v.Item2],
                stats=Compare(tiles[v.Item1].Edges[v.Item3],Oriented(suspect.Edges,v.Item2,o),input.HeightUnitM,tolerance,tiles[v.Item1].ZOffsetM,suspect.ZOffsetM)}).ToArray();
            return new{orientation=Orientations[o],neighbors=scores,
                max_abs_m=scores.Length==0?(double?)null:scores.Max(v=>v.stats.MaxAbsM),
                mean_rmse_m=scores.Length==0?(double?)null:scores.Average(v=>v.stats.RmseM)};
        }).OrderBy(v=>v.mean_rmse_m).ToArray();
        var candidates=new List<object>();
        for(int s=0;s<4;s++)
        {
            var matches=new List<(int x,int y,int side,bool reverse,EdgeStats stats)>();
            foreach(var t in tiles.Values)
            {
                if(t==suspect)continue;
                for(int e=0;e<4;e++)for(int rev=0;rev<2;rev++)
                {
                    var edge=rev==0?suspect.Edges[s]:suspect.Edges[s].Reverse().ToArray();
                    matches.Add((t.X,t.Y,e,rev==1,Compare(t.Edges[e],edge,input.HeightUnitM,tolerance,t.ZOffsetM,suspect.ZOffsetM)));
                }
            }
            object Row((int x,int y,int side,bool reverse,EdgeStats stats) v)=>
                new{tile=new[]{v.x,v.y},side=Sides[v.side],suspect_reversed=v.reverse,stats=v.stats};
            candidates.Add(new{suspect_side=Sides[s],best_absolute=matches.OrderBy(v=>v.stats.RmseM).Take(5).Select(Row).ToArray(),
                best_offset_removed=matches.Where(v=>v.stats.ProfileStddevM>=1).OrderBy(v=>v.stats.OffsetRemovedRmseM).Take(5).Select(Row).ToArray()});
        }
        var repeated=tiles.Values.GroupBy(t=>t.SourceSha256).Where(g=>g.Count()>1)
            .Select(g=>new{sha256=g.Key,tiles=g.Select(t=>new[]{t.X,t.Y}).ToArray()}).ToArray();
        var summary=new{status="read_only_spatial_audit",tiles=tiles.Count,seams=seams.Count,
            exact_seams=exact,small_mismatch_seams=within,large_mismatch_seams=large,
            steep_samples=tiles.Values.Sum(t=>t.Slopes.OverThreshold),
            component_adjacent_steep_samples=tiles.Values.Sum(t=>t.Slopes.NearComponentBoundaryOverThreshold),
            total_native_neighbor_samples=tiles.Values.Sum(t=>t.Slopes.Samples),
            component_adjacent_samples=tiles.Values.Sum(t=>t.Slopes.NearComponentBoundarySamples),
            duplicate_atlas_groups=repeated.Length,suspect=new[]{suspectX,suspectY},
            best_orientation=orientations[0].orientation,best_orientation_max_abs_m=orientations[0].max_abs_m,
            peak_working_set_mib=Math.Round(Process.GetCurrentProcess().PeakWorkingSet64/1048576.0,2),
            elapsed_seconds=Math.Round(started.Elapsed.TotalSeconds,3)};
        var report=new{schema="ai3d.heightfield-spatial-audit.v1",summary,
            sample_spacing_m=input.SampleSpacingM,height_unit_m=input.HeightUnitM,seam_tolerance_m=tolerance,
            steep_rise_run_threshold=slope,tiles=tiles.Values.Select(t=>new{t.X,t.Y,t.SourceSha256,t.DuplicatedSamples,t.MinM,t.MaxM,t.Slopes,t.ZOffsetM}),
            seams,suspect_orientations=orientations,suspect_edge_candidates=candidates,repeated_atlases=repeated,
            caveats=new[]{"North means native y=0, south means native y=max; not a geographic compass.",
                "Candidate matches and offset estimates are diagnostic only; similar edges do not prove adjacency.",
                "No shifts, smoothing or source modifications. Internal slopes can be authentic terrain.",
                "No runtime world transforms, visibility mask or independent mesh geometry validated."}};
        using(var stream=new FileStream(output,FileMode.CreateNew,FileAccess.Write))JsonSerializer.Serialize(stream,report,Json);
        Console.WriteLine(JsonSerializer.Serialize(summary,Json));
        return 0;
    }
    public static int SelfTest()
    {
        ushort[,] f={{100,101,102},{110,111,112},{120,121,122}};
        var e=Edges(f);
        Require(Oriented(e,1,1).SequenceEqual(e[0]),"Flip X");
        Require(Oriented(e,2,5).SequenceEqual(new ushort[]{120,110,100}),"Rotation");
        for(int o=0;o<8;o++)for(int side=0;side<4;side++)
        {
            ushort[] expected=Enumerable.Range(0,3).Select(i=>
            {
                var (x,y)=Map(side<2?(side==0?0:2):i,side<2?i:(side==2?0:2),2,o);
                return f[y,x];
            }).ToArray();
            Require(expected.SequenceEqual(Oriented(e,side,o)),"Oriented edge mapping");
        }
        var s=Compare(new ushort[]{128,256,512},new ushort[]{0,128,384},1,.1);
        Require(s.MeanSignedM==1&&s.OffsetRemovedRmseM==0&&s.OverTolerance==3,"Offset stats");
        var shifted=Compare(new ushort[]{128,256},new ushort[]{128,256},1,.1,0,1);
        Require(shifted.Exact==0&&shifted.MeanSignedM==-1&&shifted.OverTolerance==2,"Tile elevation offset stats");
        var stats=Scan(f,1,128,5);
        Require(stats.Samples==12&&stats.OverThreshold==6&&stats.MaxAbsDeltaM==10,"Slope statistics");
        Console.WriteLine("Spatial audit self-test: passed (8 orientations, offset and slope statistics)");
        return 0;
    }
}
