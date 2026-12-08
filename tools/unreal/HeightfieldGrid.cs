using System.Numerics;
using System.Text.Json;

internal static class HeightfieldGrid
{
    private static readonly JsonSerializerOptions Json=new(){WriteIndented=true,PropertyNamingPolicy=JsonNamingPolicy.SnakeCaseLower};
    private sealed record Atlas(int X,int Y,string File);
    private sealed record Input(string Schema,int Width,int Height,int ComponentsPerAxis,int SubsectionQuads,
        double SampleSpacingM,double HeightUnitM,Atlas[] Tiles);
    private static void NewDirectory(string path)
    {
        if(Directory.Exists(path)||File.Exists(path))throw new IOException("Output must be a new directory");
        Directory.CreateDirectory(path);
    }
    private static void WriteJson(string path,object value)
    {
        using var f=new FileStream(path,FileMode.CreateNew,FileAccess.Write);
        JsonSerializer.Serialize(f,value,Json);
    }
    // Original deterministic terrain; no proprietary source data.
    private static ushort OriginalHeight(int x,int y)
    {
        double h=40+24*Math.Sin(x/430.0)*Math.Cos(y/560.0)+
            12*Math.Sin((x+y)/175.0)+7*Math.Cos((x-2*y)/94.0);
        return checked((ushort)Math.Round(32768+128*h));
    }
    private static byte[] MakeAtlas(int tx,int ty,int c,int q,Func<int,int,ushort> height)
    {
        int side=c*(q+1),quads=c*q;
        var raw=new byte[checked(side*side*4)];
        for(int y=0;y<side;y++)for(int x=0;x<side;x++)
        {
            int gx=tx*quads+x/(q+1)*q+x%(q+1);
            int gy=ty*quads+y/(q+1)*q+y%(q+1);
            ushort v=height(gx,gy);
            int i=(y*side+x)*4;
            raw[i+1]=(byte)(v&255);raw[i+2]=(byte)(v>>8);raw[i+3]=255;
        }
        return raw;
    }
    public static void Fixture(string folder)
    {
        NewDirectory(folder);
        const int c=8,q=127,w=8,h=8;
        var tiles=new List<Atlas>();
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
        {
            string file=$"atlas_{x}_{y}.bgra";
            File.WriteAllBytes(Path.Combine(folder,file),MakeAtlas(x,y,c,q,OriginalHeight));
            tiles.Add(new(x,y,file));
        }
        WriteJson(Path.Combine(folder,"atlases.json"),new Input("ai3d.heightfield-atlas-grid.v1",w,h,c,q,1,1,tiles.ToArray()));
        Console.WriteLine("Original fixture: 64 BGRA8 atlases, 1024 x 1024 each, 256 MiB total");
    }
    private static ushort[,] Stitch(byte[] raw,int c,int q,out long duplicates)
    {
        int side=c*(q+1),n=c*q+1;
        var field=new ushort[n,n];var seen=new bool[n,n];
        duplicates=0;
        for(int cy=0;cy<c;cy++)for(int cx=0;cx<c;cx++)
        {
            var part=Heightfield.Decode(raw,side,side,cx*(q+1),cy*(q+1),q,1);
            for(int y=0;y<=q;y++)for(int x=0;x<=q;x++)
            {
                int gx=cx*q+x,gy=cy*q+y;
                ushort v=part[y,x];
                if(seen[gy,gx])
                {
                    duplicates++;
                    if(field[gy,gx]!=v)throw new InvalidDataException($"Component shared height mismatch at ({gx},{gy})");
                }
                else{seen[gy,gx]=true;field[gy,gx]=v;}
            }
        }
        return field;
    }
    private static long CheckNeighbors(Dictionary<(int,int),ushort[,]> fields,int w,int h,int quads)
    {
        long samples=0;
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
        {
            var a=fields[(x,y)];
            if(x+1<w)
            {
                var b=fields[(x+1,y)];
                for(int i=0;i<=quads;i++)
                {
                    samples++;
                    if(a[i,quads]!=b[i,0])throw new InvalidDataException($"Tile X seam mismatch ({x},{y}), sample {i}");
                }
            }
            if(y+1<h)
            {
                var b=fields[(x,y+1)];
                for(int i=0;i<=quads;i++)
                {
                    samples++;
                    if(a[quads,i]!=b[0,i])throw new InvalidDataException($"Tile Y seam mismatch ({x},{y}), sample {i}");
                }
            }
        }
        return samples;
    }
    private static int[] Axis(int quads,int step)
    {
        if(step<1||step>quads)throw new ArgumentException("Sample step must be within tile quad count");
        var result=new List<int>();
        for(int i=0;i<quads;i+=step)result.Add(i);
        result.Add(quads);
        return result.ToArray();
    }
    public static int Run(string manifest,string folder,int step)
    {
        var input=JsonSerializer.Deserialize<Input>(File.ReadAllText(manifest),Json)
            ??throw new InvalidDataException("Invalid atlas manifest");
        int w=input.Width,h=input.Height,c=input.ComponentsPerAxis,q=input.SubsectionQuads;
        if(input.Schema!="ai3d.heightfield-atlas-grid.v1"||w<1||h<1||(long)w*h>256||
           c<1||c>16||q<1||q>255||(q&(q+1))!=0||
           !double.IsFinite(input.SampleSpacingM)||input.SampleSpacingM<=0||
           !double.IsFinite(input.HeightUnitM)||input.HeightUnitM<=0||input.Tiles is null||input.Tiles.Length!=w*h)
            throw new InvalidDataException("Invalid atlas grid manifest");
        int quads=c*q,side=c*(q+1);
        long unique=(long)(w*quads+1)*(h*quads+1);
        if((long)w*h*(quads+1)*(quads+1)>100_000_000)throw new InvalidDataException("Decoded grid exceeds 100 million stored height samples");
        var axis=Axis(quads,step);
        long triangles=2L*w*h*(axis.Length-1)*(axis.Length-1);
        if(triangles>2_500_000)throw new InvalidDataException("Mesh exceeds 2.5 million triangle safety budget; increase sample step");
        double size=quads*input.SampleSpacingM;
        if(!double.IsFinite(size)||size*w>100_000||size*h>100_000||input.HeightUnitM>100)
            throw new InvalidDataException("Grid scale outside diagnostic range");
        if(Directory.Exists(folder)||File.Exists(folder))throw new IOException("Output must be a new directory");
        var fields=new Dictionary<(int,int),ushort[,]>();
        var names=new HashSet<string>(StringComparer.Ordinal);
        string dir=Path.GetDirectoryName(Path.GetFullPath(manifest))!;
        long duplicates=0;int min=65535,max=0;
        foreach(var t in input.Tiles)
        {
            if(t.X<0||t.X>=w||t.Y<0||t.Y>=h||fields.ContainsKey((t.X,t.Y))||
               string.IsNullOrWhiteSpace(t.File)||Path.GetFileName(t.File)!=t.File||
               !t.File.EndsWith(".bgra",StringComparison.OrdinalIgnoreCase)||!names.Add(t.File))
                throw new InvalidDataException("Invalid or duplicate atlas row");
            string path=Path.Combine(dir,t.File);
            var info=new FileInfo(path);
            if(info.LinkTarget is not null||info.Length!=4L*side*side)
                throw new InvalidDataException("Expected local tightly packed BGRA8 atlas");
            var f=Stitch(File.ReadAllBytes(path),c,q,out long d);
            duplicates+=d;fields.Add((t.X,t.Y),f);
            foreach(ushort v in f){min=Math.Min(min,v);max=Math.Max(max,v);}
        }
        long seamSamples=CheckNeighbors(fields,w,h,quads);
        Console.WriteLine($"Exact height validation: {duplicates} intra-tile duplicate samples, {seamSamples} inter-tile comparisons, zero mismatches");
        // Validate all native edges before creating any output. Mesh normals use
        // full-resolution neighboring heights, including across tile boundaries.
        double H(int gx,int gy)
        {
            gx=Math.Clamp(gx,0,w*quads);gy=Math.Clamp(gy,0,h*quads);
            int tx=Math.Min(gx/quads,w-1),ty=Math.Min(gy/quads,h-1);
            return Heightfield.LocalHeight(fields[(tx,ty)][gy-ty*quads,gx-tx*quads])*input.HeightUnitM;
        }
        NewDirectory(folder);
        var tiles=new List<object>();int n=axis.Length;
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)
        {
            var p=new Vector3[n*n];var normals=new Vector3[n*n];var uv=new Vector2[n*n];
            var indices=new List<uint>(6*(n-1)*(n-1));
            for(int j=0;j<n;j++)for(int i=0;i<n;i++)
            {
                int lx=axis[i],ly=axis[j],gx=x*quads+lx,gy=y*quads+ly,k=j*n+i;
                double dx=(H(gx+1,gy)-H(gx-1,gy))/(input.SampleSpacingM*(gx==0||gx==w*quads?1:2));
                double dy=(H(gx,gy+1)-H(gx,gy-1))/(input.SampleSpacingM*(gy==0||gy==h*quads?1:2));
                p[k]=new((float)(lx*input.SampleSpacingM*100),(float)(ly*input.SampleSpacingM*100),(float)(H(gx,gy)*100));
                normals[k]=Vector3.Normalize(new((float)-dx,(float)-dy,1));
                uv[k]=new((float)lx/quads,(float)ly/quads);
            }
            for(int j=0;j<n-1;j++)for(int i=0;i<n-1;i++)
            {
                uint a=(uint)(j*n+i),b=a+1,d=a+(uint)n+1,c0=d-1;
                indices.AddRange([a,d,b,a,c0,d]);
            }
            string file=$"tile_{x}_{y}.glb";
            Glb.Write(Path.Combine(folder,file),p,normals,uv,indices.ToArray());
            tiles.Add(new{x,y,file,translation_m=new[]{x*size,-y*size,0.0},rotation_deg=new[]{0,0,0},scale=new[]{1,1,1}});
        }
        WriteJson(Path.Combine(folder,"manifest.json"),new{schema="ai3d.terrain-grid.v1",coordinate_space="blender_z_up_m",
            width=w,height=h,tile_size_m=size,origin_m=new[]{0,0},tolerance_m=0.001,tiles});
        var report=new{status="exact_height_edges_validated",width=w,height=h,tiles=w*h,
            logical_width=w*quads+1,logical_height=h*quads+1,unique_height_samples=unique,
            intra_tile_duplicate_samples=duplicates,inter_tile_neighbor_pairs=(w-1)*h+(h-1)*w,
            inter_tile_height_comparisons=seamSamples,height_mismatches=0,min_encoded_height=min,max_encoded_height=max,
            min_elevation_m=Heightfield.LocalHeight((ushort)min)*input.HeightUnitM,max_elevation_m=Heightfield.LocalHeight((ushort)max)*input.HeightUnitM,
            sample_step=step,mesh_vertices=(long)w*h*n*n,mesh_triangles=triangles,
            sample_spacing_m=input.SampleSpacingM,tile_size_m=size,visibility_mask_applied=false};
        WriteJson(Path.Combine(folder,"heightfield_report.json"),report);
        Console.WriteLine(JsonSerializer.Serialize(report,Json));
        return 0;
    }
    public static int SelfTest()
    {
        ushort Test(int x,int y)=>(ushort)(32768+x+100*y);
        var raw=MakeAtlas(0,0,2,3,Test);
        var a=Stitch(raw,2,3,out long duplicates);
        if(a.GetLength(0)!=7||a.GetLength(1)!=7||duplicates!=15)throw new Exception("Stitched dimensions or duplicates");
        for(int y=0;y<7;y++)for(int x=0;x<7;x++)if(a[y,x]!=Test(x,y))throw new Exception("Stitched sample");
        raw[(4*4)+1]^=1;
        try{Stitch(raw,2,3,out _);throw new Exception("Bad component edge accepted");}catch(InvalidDataException){}
        var b=Stitch(MakeAtlas(1,0,2,3,Test),2,3,out _);
        var d=Stitch(MakeAtlas(0,1,2,3,Test),2,3,out _);
        var e=Stitch(MakeAtlas(1,1,2,3,Test),2,3,out _);
        var f=new Dictionary<(int,int),ushort[,]>{{(0,0),a},{(1,0),b},{(0,1),d},{(1,1),e}};
        if(CheckNeighbors(f,2,2,6)!=28)throw new Exception("Neighbor comparisons");
        b[2,0]++;
        try{CheckNeighbors(f,2,2,6);throw new Exception("Bad tile seam accepted");}catch(InvalidDataException){}
        if(!Axis(7,3).SequenceEqual(new[]{0,3,6,7}))throw new Exception("Missing terminal sample");
        Console.WriteLine("Heightfield grid self-test: 6 checks passed");
        return 0;
    }
}
