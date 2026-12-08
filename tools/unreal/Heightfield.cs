// Standard Unreal landscape RG height encoding in an already decoded,
// linear, mip-zero BGRA8 atlas. No cooked texture extraction is performed.
internal static class Heightfield
{
    internal static double LocalHeight(ushort encoded)=>(encoded-32768)/128.0;
    internal static ushort[,] Decode(byte[] bgra,int width,int height,int ox,int oy,int q,int sections)
    {
        if(width<=0||height<=0||q<1||q>255||(q&(q+1))!=0||sections is not (1 or 2))
            throw new ArgumentException("Invalid atlas or subsection dimensions");
        if((long)width*height>int.MaxValue/4||bgra.Length!=(long)width*height*4)
            throw new ArgumentException("Expected tightly packed BGRA8 pixels");
        int stored=(q+1)*sections,logical=q*sections+1;
        if(ox<0||oy<0||(long)ox+stored>width||(long)oy+stored>height)
            throw new ArgumentException("Component exceeds atlas");
        ushort Read(int x,int y)
        {
            int i=((oy+y)*width+ox+x)*4;
            return (ushort)((bgra[i+2]<<8)|bgra[i+1]);
        }
        // Verify duplicated subsection edges before discarding the copies.
        if(sections==2)
            for(int i=0;i<stored;i++)
                if(Read(q,i)!=Read(q+1,i)||Read(i,q)!=Read(i,q+1))
                    throw new InvalidDataException("Duplicated subsection heights disagree");
        int Texel(int v)=>v<=q?v:v+1;
        var result=new ushort[logical,logical];
        for(int y=0;y<logical;y++)for(int x=0;x<logical;x++)
            result[y,x]=Read(Texel(x),Texel(y));
        return result;
    }
    public static int SelfTest()
    {
        if(LocalHeight(0)!=-256||LocalHeight(32768)!=0||LocalHeight(65535)!=255.9921875)
            throw new Exception("Height conversion failed");
        const int w=16,h=16,ox=2,oy=3,q=3;
        var pixels=new byte[w*h*4];
        void Set(int x,int y,ushort v)
        {
            int i=((oy+y)*w+ox+x)*4;
            pixels[i]=99;pixels[i+1]=(byte)(v&255);pixels[i+2]=(byte)(v>>8);pixels[i+3]=255;
        }
        int Logical(int a)=>a<=q?a:a-1;
        for(int y=0;y<8;y++)for(int x=0;x<8;x++)Set(x,y,(ushort)(32768+128*(Logical(x)+Logical(y)*10)));
        var decoded=Decode(pixels,w,h,ox,oy,q,2);
        if(decoded.GetLength(0)!=7||decoded.GetLength(1)!=7)throw new Exception("Wrong logical dimensions");
        for(int y=0;y<7;y++)for(int x=0;x<7;x++)
            if(LocalHeight(decoded[y,x])!=x+y*10)throw new Exception("Atlas/duplicate edge mapping failed");
        var single=Decode(pixels,w,h,ox,oy,q,1);
        if(single.GetLength(0)!=4||LocalHeight(single[3,3])!=33)throw new Exception("Single subsection failed");
        try{Decode(pixels,w,h,15,15,q,2);throw new Exception("Atlas bounds accepted");}catch(ArgumentException){}
        Set(4,0,1);
        try{Decode(pixels,w,h,ox,oy,q,2);throw new Exception("Disagreeing duplicate accepted");}catch(InvalidDataException){}
        Console.WriteLine("Heightfield self-test: 6 checks passed");
        return 0;
    }
}
