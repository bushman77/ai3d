using System.Text.Json;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports.Component.Landscape;
using CUE4Parse.UE4.Versions;

internal static class VisibilityWeightmapAudit
{
    private const string VisibilityPath="/Engine/EditorLandscapeResources/DataLayer.DataLayer";
    private static void Require(bool ok,string message)
    {
        if(!ok)throw new InvalidDataException(message);
    }
    private static int[] Histogram(byte[] data,int channel)
    {
        Require(channel>=0&&channel<4&&data.Length%4==0,"Invalid BGRA channel or payload");
        int[] offsets=[2,1,0,3]; // Unreal RGBA allocation index -> BGRA storage.
        int[] bins=new int[256];
        for(int i=offsets[channel];i<data.Length;i+=4)bins[data[i]]++;
        return bins;
    }
    public static int SelfTest()
    {
        byte[] pixels=[10,20,30,40,50,60,70,80];
        for(int c=0;c<4;c++)
        {
            var h=Histogram(pixels,c);
            int[] expected=[30,20,10,40];
            Require(h.Sum()==2&&h[expected[c]]==1&&h[expected[c]+40]==1,"Channel ordering regression");
        }
        Console.WriteLine("Visibility weightmap self-test: BGRA channel mapping passed");
        return 0;
    }
    public static int Run(string[] args)
    {
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("audit-visibility-weightmaps <authorized-paks> <EGame> <heightmap-audit.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        Require(!File.Exists(args[4])&&args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase),"Expected new JSON report");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var report=input.RootElement;
        Require(report.GetProperty("schema").GetString()=="ai3d.heightmap-metadata-audit.v1"&&
                report.GetProperty("engine").GetString()==game.ToString(),"Audit schema or engine mismatch");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        var rows=new List<object>();
        int candidates=0,read=0,failed=0,levels=0,nonzero=0;
        foreach(var level in report.GetProperty("levels").EnumerateArray())
        {
            string path=level.GetProperty("package").GetString()!;
            int x=level.GetProperty("x").GetInt32(),y=level.GetProperty("y").GetInt32();
            var selected=level.GetProperty("components").EnumerateArray().Where(c=>
                c.GetProperty("layer_allocations").EnumerateArray().Any(a=>
                    a.GetProperty("reference").ValueKind==JsonValueKind.Object&&
                    a.GetProperty("reference").GetProperty("path").GetString()==VisibilityPath)).ToArray();
            if(selected.Length==0)continue;
            candidates+=selected.Length;levels++;
            var details=new List<object>();
            try
            {
                var package=provider.LoadPackage(path);
                var objects=package.GetExports().OfType<ULandscapeComponent>().ToDictionary(o=>o.GetPathName(),StringComparer.Ordinal);
                var cache=new Dictionary<(string,int),(int Width,int Height,int[] Histogram)>();
                foreach(var c in selected)
                {
                    string componentPath=c.GetProperty("component").GetString()!;
                    try
                    {
                        var component=objects[componentPath];
                        var allocation=component.GetWeightmapLayerAllocations().Where(a=>
                            a.LayerInfo.ResolvedObject?.GetPathName()==VisibilityPath).ToArray();
                        Require(allocation.Length==1,"Expected exactly one matching visibility allocation");
                        int index=allocation[0].WeightmapTextureIndex,channel=allocation[0].WeightmapTextureChannel;
                        var expected=c.GetProperty("layer_allocations").EnumerateArray().Single(a=>
                            a.GetProperty("reference").ValueKind==JsonValueKind.Object&&
                            a.GetProperty("reference").GetProperty("path").GetString()==VisibilityPath);
                        Require(expected.GetProperty("texture_index").GetInt32()==index&&expected.GetProperty("channel").GetInt32()==channel,"Allocation changed");
                        var textures=component.GetWeightmapTextures();
                        Require(index>=0&&index<textures.Length&&channel>=0&&channel<4,"Invalid weightmap allocation");
                        var texture=textures[index]??throw new InvalidDataException("Weightmap texture unavailable");
                        string texturePath=texture.GetPathName();
                        if(!cache.TryGetValue((texturePath,channel),out var stats))
                        {
                            var p=texture.PlatformData;
                            Require(texture.Format.ToString()=="PF_B8G8R8A8"&&p.FirstMipToSerialize==0&&p.VTData==null,
                                "Unsupported weightmap format or mip layout: "+texture.Format);
                            int w=p.SizeX,h=p.SizeY;
                            Require(w>0&&h>0&&(long)w*h<=16777216,"Weightmap size exceeds budget");
                            var mip=texture.GetMip(0)??throw new InvalidDataException("Mip zero unavailable");
                            Require(mip.SizeX==w&&mip.SizeY==h&&mip.SizeZ==1,"Unexpected mip dimensions");
                            var bytes=mip.BulkData?.Data??throw new InvalidDataException("Weightmap payload unavailable");
                            Require(bytes.Length==4L*w*h,"Invalid BGRA8 payload length");
                            stats=(w,h,Histogram(bytes,channel));cache.Add((texturePath,channel),stats);
                        }
                        var b=component.WeightmapScaleBias;
                        int count=stats.Histogram.Sum(),zero=stats.Histogram[0],full=stats.Histogram[255];
                        if(zero<count)nonzero++;
                        details.Add(new{component=componentPath,status="channel_read",texture=texturePath,
                            texture_index=index,channel,width=stats.Width,height=stats.Height,
                            section_base=new[]{component.SectionBaseX,component.SectionBaseY},
                            component_size_quads=component.ComponentSizeQuads,subsection_size_quads=component.SubsectionSizeQuads,
                            num_subsections=component.NumSubsections,
                            weightmap_scale_bias=new double[]{b.X,b.Y,b.Z,b.W},
                            weightmap_subsection_offset=component.WeightmapSubsectionOffset,
                            sample_count=count,zero,full,intermediate=count-zero-full,
                            histogram=stats.Histogram,statistics_scope="entire_texture_channel_not_component_rectangle"});
                        read++;
                    }
                    catch(Exception ex){failed++;details.Add(new{component=componentPath,status="review_required",error=ex.GetType().Name+": "+ex.Message});}
                }
            }
            catch(Exception ex){failed+=selected.Length;details.Add(new{status="package_failed",error=ex.GetType().Name+": "+ex.Message});}
            rows.Add(new{x,y,package=path,components=details});
            Console.WriteLine($"[{x},{y}] visibility allocation candidates={selected.Length}; total channels read={read}");
        }
        var summary=new{levels_with_candidates=levels,components_with_candidates=candidates,channels_read=read,
            nonzero_channel_candidates=nonzero,failed,component_rectangles_resolved=false,visibility_resolved=false};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,new{schema="ai3d.visibility-weightmap-audit.v1",engine=game.ToString(),
                source_layer=VisibilityPath,summary,levels=rows,caveats=new[]{
                    "Histograms are for complete texture channels, not component-local rectangles.",
                    "Only uncompressed full-size BGRA8 mips are supported. No mask threshold or orientation is assumed.",
                    "No raw texture output, triangle omission, or terrain modification."}},
                new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        return failed>0?3:0;
    }
}
