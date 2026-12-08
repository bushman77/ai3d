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
    // Weightmap UVs address texel centres. Do not infer offsets from filenames.
    private static (int X,int Y,byte[] Values) ComponentMask(byte[] pixels,int w,int h,int channel,
        int q,int sections,double[] bias,double subsectionOffset)
    {
        Require(sections is (1 or 2)&&q>=1&&q<=255&&(q&(q+1))==0,"Unsupported component topology");
        Require(bias.Length==4&&bias.All(double.IsFinite)&&double.IsFinite(subsectionOffset),"Invalid UV metadata");
        Require(w>0&&h>0&&pixels.Length==4L*w*h&&channel>=0&&channel<4,"Invalid channel payload");
        Require(Math.Abs(bias[0]*w-1)<1e-4&&Math.Abs(bias[1]*h-1)<1e-4,"Weightmap texel scale mismatch");
        double px=bias[2]*w-0.5,py=bias[3]*h-0.5;
        Require(Math.Abs(px-Math.Round(px))<1e-3&&Math.Abs(py-Math.Round(py))<1e-3,
            "Weightmap bias is not a texel-centre offset");
        int x=(int)Math.Round(px),y=(int)Math.Round(py),side=(q+1)*sections;
        Require(x>=0&&y>=0&&(long)x+side<=w&&(long)y+side<=h,"Weightmap rectangle outside texture");
        if(sections==2)Require(Math.Abs(subsectionOffset*w-(q+1))<1e-3&&Math.Abs(subsectionOffset*h-(q+1))<1e-3,"Subsection UV stride mismatch");
        // One subsection: subsectionOffset is recorded but not used.
        int[] offsets=[2,1,0,3];
        byte[] values=new byte[side*side];
        for(int row=0;row<side;row++)for(int col=0;col<side;col++)
            values[row*side+col]=pixels[4*((y+row)*w+x+col)+offsets[channel]];
        return(x,y,values);
    }
    private static (byte[] Values,int EdgeMismatches) CollapseMask(byte[] stored,int q,int sections)
    {
        int side=(q+1)*sections,logical=q*sections+1;
        Require(stored.Length==side*side&&sections is (1 or 2),"Invalid stored mask");
        if(sections==1)return(stored,0);
        int mismatch=0;
        for(int i=0;i<side;i++)
        {
            if(stored[i*side+q]!=stored[i*side+q+1])mismatch++;
            if(stored[q*side+i]!=stored[(q+1)*side+i])mismatch++;
        }
        if(mismatch>0)return(Array.Empty<byte>(),mismatch);
        int Texel(int v)=>v<=q?v:v+1;
        byte[] result=new byte[logical*logical];
        for(int y=0;y<logical;y++)for(int x=0;x<logical;x++)
            result[y*logical+x]=stored[Texel(y)*side+Texel(x)];
        return(result,0);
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
        byte[] fixture=new byte[4*4*4];
        for(int y=0;y<4;y++)for(int x=0;x<4;x++)fixture[4*(y*4+x)+1]=(byte)(10*y+x);
        var mask=ComponentMask(fixture,4,4,1,1,1,[.25,.25,.375,.375],.5);
        Require(mask.X==1&&mask.Y==1&&mask.Values.SequenceEqual(new byte[]{11,12,21,22}),"Mask rectangle regression");
        bool rejected=false;
        try{ComponentMask(fixture,4,4,1,1,1,[.25,.25,0,0],.5);}catch(InvalidDataException){rejected=true;}
        Require(rejected,"Unverified UV bias accepted");
        byte[] two=new byte[4*4*4];
        int Logical(int v)=>v<=1?v:v-1;
        for(int y=0;y<4;y++)for(int x=0;x<4;x++)two[4*(y*4+x)+1]=(byte)(10*Logical(y)+Logical(x));
        var raw=ComponentMask(two,4,4,1,1,2,[.25,.25,.125,.125],.5);
        var collapsed=CollapseMask(raw.Values,1,2);
        Require(collapsed.EdgeMismatches==0&&collapsed.Values.SequenceEqual(new byte[]{0,1,2,10,11,12,20,21,22}),"Two-subsection collapse regression");
        raw.Values[2]=99;
        Require(CollapseMask(raw.Values,1,2).EdgeMismatches>0,"Disagreeing mask edge accepted");
        rejected=false;
        try{ComponentMask(two,4,4,1,1,2,[.25,.25,.125,.125],.25);}catch(InvalidDataException){rejected=true;}
        Require(rejected,"Incorrect subsection stride accepted");
        Console.WriteLine("Visibility weightmap self-test: BGRA, texel-centre crop and two-subsection checks passed");
        return 0;
    }
    public static int Run(string[] args)
    {
        bool block=args[0]=="decode-block-visibility";
        bool decode=block||args[0]=="decode-visibility-components";
        if(args.Length is not (6 or 7)||args[5]!="--authorized")
            throw new ArgumentException("audit-visibility-weightmaps <authorized-paks> <EGame> <heightmap-audit.json> <new-report.json> --authorized [mappings.usmap]");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))throw new ArgumentException("Unknown engine profile");
        Require(!File.Exists(args[4])&&args[4].EndsWith(".json",StringComparison.OrdinalIgnoreCase),"Expected new JSON report");
        if(args.Length==7&&!File.Exists(args[6]))throw new FileNotFoundException("Mappings missing",args[6]);
        using var input=JsonDocument.Parse(File.ReadAllText(args[3]));
        var report=input.RootElement;
        Require(report.GetProperty("schema").GetString()==(block?"ai3d.block-heightmap-audit.v1":"ai3d.heightmap-metadata-audit.v1")&&
                report.GetProperty("engine").GetString()==game.ToString(),"Audit schema or engine mismatch");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        if(args.Length==7)provider.MappingsContainer=new FileUsmapTypeMappingsProvider(args[6]);
        provider.Initialize();provider.Mount();
        var rows=new List<object>();
        int candidates=0,read=0,failed=0,levels=0,nonzero=0,decoded=0,maskFailed=0;
        foreach(var level in report.GetProperty("levels").EnumerateArray())
        {
            string path=level.GetProperty("package").GetString()!;
            int? x=block?null:level.GetProperty("x").GetInt32(),y=block?null:level.GetProperty("y").GetInt32();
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
                        object? localMask=null;
                        if(decode)
                        {
                            try
                            {
                                var pixels=texture.GetMip(0)?.BulkData?.Data??throw new InvalidDataException("Weightmap payload unavailable");
                                var mask=ComponentMask(pixels,stats.Width,stats.Height,channel,component.SubsectionSizeQuads,
                                    component.NumSubsections,[b.X,b.Y,b.Z,b.W],component.WeightmapSubsectionOffset);
                                var rect=c.GetProperty("atlas_rectangle");
                                int side=component.ComponentSizeQuads+1;
                                int stored=(component.SubsectionSizeQuads+1)*component.NumSubsections;
                                Require((block||component.NumSubsections==1)&&side==component.SubsectionSizeQuads*component.NumSubsections+1&&rect.GetProperty("size").GetInt32()==stored,
                                    "Heightmap and weightmap component topology mismatch");
                                int hx=rect.GetProperty("x").GetInt32(),hy=rect.GetProperty("y").GetInt32();
                                Require(hx>=0&&hy>=0&&hx%stored==0&&hy%stored==0,"Unaligned heightmap rectangle");
                                var collapsed=CollapseMask(mask.Values,component.SubsectionSizeQuads,component.NumSubsections);
                                Require(collapsed.EdgeMismatches==0,$"Duplicated subsection mask values disagree: {collapsed.EdgeMismatches}");
                                var values=collapsed.Values;
                                int mz=values.Count(v=>v==0),mf=values.Count(v=>v==255);
                                localMask=new{status="decoded_component_candidate",width=side,height=side,
                                    component_cell=block?null:new[]{hx/stored,hy/stored},weightmap_rectangle=new[]{mask.X,mask.Y,stored,stored},
                                    zero=mz,full=mf,intermediate=values.Length-mz-mf,values_base64=Convert.ToBase64String(values)};
                                decoded++;
                            }
                            catch(Exception ex){maskFailed++;localMask=new{status="review_required",error=ex.GetType().Name+": "+ex.Message};}
                        }
                        details.Add(new{component=componentPath,status="channel_read",texture=texturePath,
                            texture_index=index,channel,width=stats.Width,height=stats.Height,
                            section_base=new[]{component.SectionBaseX,component.SectionBaseY},
                            component_size_quads=component.ComponentSizeQuads,subsection_size_quads=component.SubsectionSizeQuads,
                            num_subsections=component.NumSubsections,
                            weightmap_scale_bias=new double[]{b.X,b.Y,b.Z,b.W},
                            weightmap_subsection_offset=component.WeightmapSubsectionOffset,
                            sample_count=count,zero,full,intermediate=count-zero-full,
                            histogram=stats.Histogram,statistics_scope="entire_texture_channel_not_component_rectangle",local_mask=localMask});
                        read++;
                    }
                    catch(Exception ex){failed++;details.Add(new{component=componentPath,status="review_required",error=ex.GetType().Name+": "+ex.Message});}
                }
            }
            catch(Exception ex){failed+=selected.Length;details.Add(new{status="package_failed",error=ex.GetType().Name+": "+ex.Message});}
            rows.Add(new{x,y,package=path,components=details});
            Console.WriteLine($"[{(block?path:$"{x},{y}")}] visibility allocation candidates={selected.Length}; total channels read={read}; decoded={decoded}");
        }
        var summary=new{levels_with_candidates=levels,components_with_candidates=candidates,channels_read=read,
            nonzero_channel_candidates=nonzero,failed,decoded_component_masks=decoded,component_mask_failures=maskFailed,
            component_rectangles_resolved=decode&&decoded==candidates&&failed==0&&maskFailed==0,visibility_resolved=false};
        using(var output=new FileStream(args[4],FileMode.CreateNew,FileAccess.Write))
            JsonSerializer.Serialize(output,new{schema=block?"ai3d.block-visibility-component-candidates.v1":decode?"ai3d.visibility-component-candidates.v1":"ai3d.visibility-weightmap-audit.v1",engine=game.ToString(),
                source_layer=VisibilityPath,summary,levels=rows,caveats=new[]{
                    "Histograms are for complete texture channels, not component-local rectangles.",
                    "Only uncompressed full-size BGRA8 mips are supported. No mask threshold or orientation is assumed.",
                    "Optional component masks preserve raw channel values in texture row order; orientation, shared edges and threshold are not verified.",
                    "No terrain modification or triangle omission."}},
                new JsonSerializerOptions{WriteIndented=true});
        Console.WriteLine(JsonSerializer.Serialize(summary,new JsonSerializerOptions{WriteIndented=true}));
        return failed>0||maskFailed>0?3:0;
    }
}
