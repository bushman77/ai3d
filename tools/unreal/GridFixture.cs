using System.Numerics;
using System.Text.Json;

internal static class GridFixture
{
    public static void Generate(string folder)
    {
        const int width=8, height=8, segments=8;
        const float size=100;
        if (Directory.Exists(folder) || File.Exists(folder))
            throw new IOException("Fixture output must be a new directory");
        Directory.CreateDirectory(folder);
        var tiles = new List<object>();
        for(int y=0; y<height; y++)
        for(int x=0; x<width; x++)
        {
            var p=new List<Vector3>();
            var n=new List<Vector3>();
            var uv=new List<Vector2>();
            var indices=new List<uint>();
            for(int j=0;j<=segments;j++)
            for(int i=0;i<=segments;i++)
            {
                float lx=size*i/segments, ly=size*j/segments;
                double wx=x*size+lx, wy=y*size+ly;
                double h=20+12*Math.Sin(wx/130)*Math.Cos(wy/150);
                double dx=12.0/130*Math.Cos(wx/130)*Math.Cos(wy/150);
                double dy=-12.0/150*Math.Sin(wx/130)*Math.Sin(wy/150);
                p.Add(new(lx*100,ly*100,(float)(h*100)));
                n.Add(Vector3.Normalize(new((float)-dx,(float)-dy,1)));
                uv.Add(new((float)i/segments,(float)j/segments));
            }
            for(int j=0;j<segments;j++)
            for(int i=0;i<segments;i++)
            {
                uint a=(uint)(j*(segments+1)+i), b=a+1, c=a+(uint)(segments+1), d=c+1;
                indices.AddRange([a,d,b,a,c,d]);
            }
            string file=$"tile_{x}_{y}.glb";
            Glb.Write(Path.Combine(folder,file),p.ToArray(),n.ToArray(),uv.ToArray(),indices.ToArray());
            tiles.Add(new { x,y,file,translation_m=new[]{x*size,-y*size,0f},
                rotation_deg=new[]{0,0,0},scale=new[]{1,1,1} });
        }
        var manifest=new { schema="ai3d.terrain-grid.v1", coordinate_space="blender_z_up_m",
            width,height,tile_size_m=size,origin_m=new[]{0,0},tolerance_m=0.001,tiles };
        File.WriteAllText(Path.Combine(folder,"manifest.json"),JsonSerializer.Serialize(manifest,new JsonSerializerOptions{WriteIndented=true}));
        Console.WriteLine("Grid fixture: 64 tiles, 8192 triangles, 800 x 800 metres");
    }
}
