using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.Texture;
using CUE4Parse.UE4.Assets.Exports.Component.Landscape;
using CUE4Parse.UE4.Versions;

internal static class NativeHeightfieldAdapter
{
    private static void Require(bool ok,string message)
    {
        if(!ok)throw new InvalidDataException(message);
    }
    private static double[] Vec(JsonElement o,string key,double[]? fallback=null)
    {
        var p=o.GetProperty(key);
        if(p.ValueKind==JsonValueKind.Null&&fallback!=null)return fallback;
        Require(p.ValueKind==JsonValueKind.Object&&p.GetProperty("decoded").GetBoolean(),"Undecoded "+key);
        var v=p.GetProperty("value").EnumerateArray().Select(a=>a.GetDouble()).ToArray();
        Require(v.Length==3&&v.All(double.IsFinite),"Invalid "+key);
        return v;
    }
    private static bool Near(double a,double b)=>Math.Abs(a-b)<1e-5;
    private static void CheckTransform(JsonElement t)
    {
        Require(t.GetProperty("template").ValueKind==JsonValueKind.Null,"Template inheritance unsupported");
        var rot=t.GetProperty("relative_rotation_deg");
        if(rot.ValueKind!=JsonValueKind.Null)
        {
            Require(rot.GetProperty("decoded").GetBoolean(),"Undecoded rotation");
            var r=rot.GetProperty("value");
            Require(new[]{"pitch","yaw","roll"}.All(k=>Near(r.GetProperty(k).GetDouble(),0)),"Nonidentity rotation unsupported");
        }
        foreach(var key in new[]{"absolute_location","absolute_rotation","absolute_scale"})
        {
            var flag=t.GetProperty(key);
            Require(flag.ValueKind==JsonValueKind.Null||(flag.GetProperty("decoded").GetBoolean()&&!flag.GetProperty("value").GetBoolean()),"Absolute transform unsupported");
        }
    }
    private static string Str(JsonElement o,string key)=>o.GetProperty(key).GetString()??throw new InvalidDataException("Missing "+key);
    private static void WriteJson(string path,object o)=>File.WriteAllText(path,JsonSerializer.Serialize(o,new JsonSerializerOptions{WriteIndented=true}));
    public static int Run(string[] args)
    {
        bool preview=args[0]=="prepare-native-heightfields-coverage-preview";
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("prepare-native-heightfields <authorized-paks> <EGame> <heightmap_audit.json> <new-directory> --authorized [mappings.usmap]");
        Require(Directory.Exists(args[1]),"Missing container directory");
        Require(Enum.TryParse<EGame>(args[2],out var game)&&Enum.IsDefined(game),"Unknown engine profile");
        if(args.Length==7)Require(File.Exists(args[6]),"Missing mappings file");
        string output=Path.GetFullPath(args[4]);
        Require(!Directory.Exists(output)&&!File.Exists(output),"Output must be a new directory");
        using var doc=JsonDocument.Parse(File.ReadAllText(args[3]));
        var input=doc.RootElement;
        Require(Str(input,"schema")=="ai3d.heightmap-metadata-audit.v1"&&Str(input,"engine")==game.ToString()&&
            Str(input.GetProperty("summary"),"status")=="heightmap_metadata_compatible","Expected successful EQ-005B metadata report");
        var levels=input.GetProperty("levels").EnumerateArray().ToArray();
        Require(levels.Length is >0 and <=256,"Unsupported grid size");
        bool sparse=input.TryGetProperty("sparse_grid",out var sparseFlag)&&sparseFlag.GetBoolean();
        Require(!preview||sparse,"Coverage preview requires a sparse inspection");
        int minX=levels.Min(l=>l.GetProperty("x").GetInt32()),minY=levels.Min(l=>l.GetProperty("y").GetInt32());
        int w=levels.Max(l=>l.GetProperty("x").GetInt32())-minX+1,h=levels.Max(l=>l.GetProperty("y").GetInt32())-minY+1;
        Require(w>0&&h>0&&(long)w*h<=256&&(sparse||(minX==0&&minY==0&&(long)w*h==levels.Length)),"Invalid rectangular or sparse grid");
        var origin=levels.Single(l=>l.GetProperty("x").GetInt32()==0&&l.GetProperty("y").GetInt32()==0);
        var root0=origin.GetProperty("roots").EnumerateArray().Single();
        var originCm=Vec(root0,"relative_location_cm");
        var scale=Vec(root0,"relative_scale");
        Require(scale.All(v=>v>0)&&Near(scale[0],scale[1]),"Expected positive square horizontal scale");
        var first=origin.GetProperty("components").EnumerateArray().ToArray();
        int c=(int)Math.Sqrt(first.Length),stored=first[0].GetProperty("atlas_rectangle").GetProperty("size").GetInt32(),q=stored-1;
        Require(c is >=1 and <=16&&c*c==first.Length&&q is >=1 and <=255&&(q&(q+1))==0,"Unsupported component arrangement");
        int side=c*stored,quads=c*q;
        Require((long)levels.Length*(quads+1)*(quads+1)<=100_000_000,"Grid exceeds stitcher memory budget");
        var coords=new HashSet<(int,int)>();
        var texturePaths=new HashSet<string>(StringComparer.Ordinal);
        var tiles=new List<object>();
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        string stage=output+".partial-"+Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(stage);
        try
        {
            foreach(var level in levels)
            {
                int x=level.GetProperty("x").GetInt32(),y=level.GetProperty("y").GetInt32();
                Require(x>=minX&&x<minX+w&&y>=minY&&y<minY+h&&coords.Add((x,y)),"Duplicate or invalid tile coordinate");
                Require(level.GetProperty("errors").GetArrayLength()==0,"Prior audit errors");
                var root=level.GetProperty("roots").EnumerateArray().Single();
                CheckTransform(root);
                Require(root.GetProperty("attach_parent").ValueKind==JsonValueKind.Null,"Attached landscape root unsupported");
                var loc=Vec(root,"relative_location_cm",[0,0,0]);var s=Vec(root,"relative_scale"); 
                bool registered=Near(loc[0],originCm[0]+x*quads*scale[0])&&Near(loc[1],originCm[1]+y*quads*scale[1])&&Near(loc[2],originCm[2]);
                Require(s.Zip(scale).All(a=>Near(a.First,a.Second))&&(registered||(preview&&Str(level,"package").Contains("/VistaTiles/",StringComparison.OrdinalIgnoreCase))),$"Root placement or scale mismatch at ({x},{y}): loc={string.Join(",",loc)} scale={string.Join(",",s)} expected loc={originCm[0]+x*quads*scale[0]},{originCm[1]+y*quads*scale[1]},{originCm[2]} scale={string.Join(",",scale)}");
                string rootPath=Str(root,"path");
                var rows=level.GetProperty("components").EnumerateArray().ToArray();
                Require(rows.Length==c*c,"Incomplete component grid");
                string texturePath=Str(rows[0],"heightmap");
                Require(texturePaths.Add(texturePath),"Shared atlas across tiles unsupported");
                var cells=new HashSet<(int,int)>();
                var package=provider.LoadPackage(Str(level,"package"));
                var objects=package.GetExports().ToDictionary(o=>o.GetPathName(),StringComparer.Ordinal);
                Require(objects.ContainsKey(rootPath),"Root missing in current package");
                foreach(var row in rows)
                {
                    Require(Str(row,"heightmap")==texturePath,"Multiple atlases in tile unsupported");
                    var rect=row.GetProperty("atlas_rectangle");
                    int px=rect.GetProperty("x").GetInt32(),py=rect.GetProperty("y").GetInt32();
                    Require(rect.GetProperty("size").GetInt32()==stored&&px>=0&&py>=0&&px%stored==0&&py%stored==0&&
                        px<side&&py<side&&cells.Add((px/stored,py/stored)),"Invalid atlas rectangle");
                    var t=row.GetProperty("transform");CheckTransform(t);
                    var rel=Vec(t,"relative_location_cm",[0,0,0]);var rs=Vec(t,"relative_scale",[1,1,1]);
                    Require(Near(rel[0],px/stored*q)&&Near(rel[1],py/stored*q)&&Near(rel[2],0)&&rs.All(v=>Near(v,1)),"Component placement mismatch");
                    var attach=t.GetProperty("attach_parent");
                    Require(attach.ValueKind==JsonValueKind.Object&&attach.GetProperty("decoded").GetBoolean()&&
                        Str(attach.GetProperty("value"),"path")==rootPath,"Component not attached to root");
                    var comp=objects[Str(row,"component")] as ULandscapeComponent;
                    Require(comp!=null,"Component missing in current package");
                    Require(comp!.ComponentSizeQuads==q&&comp.SubsectionSizeQuads==q&&comp.NumSubsections==1,
                        "Only one-subsection components supported");
                    Require(comp.GetHeightmap()?.GetPathName()==texturePath,"Current heightmap reference differs");
                    var bias=comp.HeightmapScaleBias;
                    Require(Near(bias.X*side,1)&&Near(bias.Y*side,1)&&Near(bias.Z*side,px)&&Near(bias.W*side,py),"Current atlas mapping differs");
                    Require(!comp.Properties.Any(p=>p.Name.Text=="XYOffsetmapTexture"),"XY offsets unsupported");
                }
                var texture=objects.TryGetValue(texturePath,out var local)?local as UTexture2D:provider.LoadPackageObject(texturePath) as UTexture2D;
                Require(texture!=null,"Texture not found");
                var p=texture!.PlatformData;
                Require(texture.Format.ToString()=="PF_B8G8R8A8"&&p.FirstMipToSerialize==0&&p.SizeX==side&&p.SizeY==side&&p.VTData==null,"Unsupported texture format or dimensions");
                // Use the library's normal mip-loading path; do not bypass access controls
                // or substitute lower-resolution mips, image conversions or fabricated data.
                var mip=texture.GetMip(0)??throw new InvalidDataException("Mip zero unavailable");
                Require(mip.SizeX==side&&mip.SizeY==side&&mip.SizeZ==1,"Unexpected mip dimensions");
                var bytes=mip.BulkData?.Data??throw new InvalidDataException("Mip payload unavailable");
                Require(bytes.Length==4L*side*side,"Unexpected BGRA8 payload length");
                string file=$"atlas_{x}_{y}.bgra";
                File.WriteAllBytes(Path.Combine(stage,file),bytes);
                double zOffset=preview?(loc[2]-originCm[2])/100:0;
                tiles.Add(new{x,y,file,z_offset_m=zOffset,source_root_cm=loc,registration_status=registered?"matches_original_root_grid":"unregistered_package_coordinate_preview"});
                if(!registered)Console.WriteLine($"[{x},{y}] UNREGISTERED: provisional package XY, local Z offset {zOffset:F3} m");
                Console.WriteLine($"[{x},{y}] native mip zero: {side} x {side}, {bytes.Length} bytes");
            }
            WriteJson(Path.Combine(stage,"atlases.json"),new{schema=sparse?"ai3d.heightfield-atlas-sparse-grid.v1":"ai3d.heightfield-atlas-grid.v1",width=w,height=h,min_x=minX,min_y=minY,components_per_axis=c,
                subsection_quads=q,sample_spacing_m=scale[0]/100,height_unit_m=scale[2]/100,
                placement_status=preview?"provisional_package_xy_local_root_z":"regular_root_grid",tiles});
            WriteJson(Path.Combine(stage,"source_report.json"),new{source="native_unreal_heightmap_mip_zero",engine=game.ToString(),
                atlas_count=tiles.Count,atlas_side=side,bytes_written=4L*side*side*tiles.Count,source_origin_cm=originCm,source_scale=scale,
                placement=preview?"UNREGISTERED coverage preview: package XY with serialized local root Z, parent transforms unresolved":"rebased regular grid; omitted translations/rotations/scales treated as standard defaults",
                source_height_seams_validated=false,visibility_mask_applied=false,runtime_offsets_resolved=false,
                caveat="Desktop linear BGRA8 assumed; exact height continuity must be checked by stitch-heightfields. Unmasked preview, not authoritative collision."});
            Directory.Move(stage,output);
            Console.WriteLine($"Native atlas manifest: {Path.Combine(output,"atlases.json")}");
        }
        catch
        {
            if(Directory.Exists(stage))Directory.Delete(stage,true);
            throw;
        }
        return 0;
    }
}
