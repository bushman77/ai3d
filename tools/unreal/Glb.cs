using System.Numerics;
using System.Text.Json;

internal static class Glb
{
    // CUE4Parse's glTF convention: swap Y/Z, metres, preserve UE index order.
    private static Vector3 Axis(Vector3 v) => new(v.X,v.Z,v.Y);
    private static bool Finite(Vector3 v) => float.IsFinite(v.X) && float.IsFinite(v.Y) && float.IsFinite(v.Z);

    public static void Write(string path, Vector3[] positions, Vector3[] normals, Vector2[] uv, uint[] indices)
    {
        if (positions.Length == 0 || positions.Length != normals.Length || positions.Length != uv.Length ||
            indices.Length == 0 || indices.Length % 3 != 0 ||
            indices.Any(i => i >= (uint)positions.Length))
            throw new InvalidDataException("Invalid mesh buffer sizes or indices");
        if (positions.Any(v => !Finite(v)) || normals.Any(v => !Finite(v) || v.LengthSquared() < 1e-12f) ||
            uv.Any(v => !float.IsFinite(v.X) || !float.IsFinite(v.Y)))
            throw new InvalidDataException("Nonfinite geometry or zero normal");

        var p = positions.Select(v => Axis(v) * 0.01f).ToArray();
        var n = normals.Select(v => Vector3.Normalize(Axis(v))).ToArray();
        using var bin = new MemoryStream();
        using var b = new BinaryWriter(bin);
        var views = new List<object>();
        var accessors = new List<object>();

        void View(int count, int componentType, string type, int target, Action write, float[]? min = null, float[]? max = null)
        {
            int offset = checked((int)bin.Position);
            write();
            int length = checked((int)bin.Position - offset);
            int index = views.Count;
            views.Add(new { buffer = 0, byteOffset = offset, byteLength = length, target });
            var a = new Dictionary<string,object> {
                ["bufferView"] = index, ["componentType"] = componentType, ["count"] = count, ["type"] = type
            };
            if (min != null) a["min"] = min;
            if (max != null) a["max"] = max;
            accessors.Add(a);
        }

        void Vectors(Vector3[] vs)
        {
            foreach (var v in vs) { b.Write(v.X); b.Write(v.Y); b.Write(v.Z); }
        }
        float[] lo = [p.Min(v=>v.X),p.Min(v=>v.Y),p.Min(v=>v.Z)];
        float[] hi = [p.Max(v=>v.X),p.Max(v=>v.Y),p.Max(v=>v.Z)];
        View(p.Length,5126,"VEC3",34962,()=>Vectors(p),lo,hi);
        View(n.Length,5126,"VEC3",34962,()=>Vectors(n));
        View(uv.Length,5126,"VEC2",34962,()=>{foreach(var v in uv){b.Write(v.X);b.Write(v.Y);}});
        View(indices.Length,5125,"SCALAR",34963,()=>{foreach(var i in indices)b.Write(i);});
        var doc = new {
            asset = new { version = "2.0", generator = "AI3D UnrealInterchange" },
            scene = 0, scenes = new[] { new { nodes = new[] {0} } },
            nodes = new[] { new { mesh = 0 } },
            meshes = new[] { new { primitives = new[] { new {
                attributes = new { POSITION=0, NORMAL=1, TEXCOORD_0=2 }, indices=3, mode=4, material=0
            } } } },
            materials = new[] { new { name="NeutralGeometryDiagnostic",
                pbrMetallicRoughness=new { baseColorFactor=new[]{0.65,0.5,0.3,1.0}, metallicFactor=0, roughnessFactor=1 } } },
            buffers = new[] { new { byteLength = checked((int)bin.Length) } },
            bufferViews = views, accessors
        };
        byte[] json = JsonSerializer.SerializeToUtf8Bytes(doc);
        int pad = (4-json.Length%4)%4;
        uint total = checked((uint)(12L+8+json.Length+pad+8+bin.Length));
        // CreateNew prevents replacing any existing file.
        using var fs = new FileStream(path,FileMode.CreateNew,FileAccess.Write);
        using var w = new BinaryWriter(fs);
        w.Write(0x46546C67u); w.Write(2u); w.Write(total);
        w.Write((uint)(json.Length+pad)); w.Write(0x4E4F534Au);
        w.Write(json);
        for(int i=0;i<pad;i++)w.Write((byte)0x20);
        w.Write((uint)bin.Length); w.Write(0x004E4942u); w.Write(bin.ToArray());
        Console.WriteLine($"GLB: {path}");
        Console.WriteLine($"Vertices: {p.Length}; triangles: {indices.Length/3}");
        Console.WriteLine($"glTF metres min: {string.Join(", ",lo)}; max: {string.Join(", ",hi)}");
    }
}
