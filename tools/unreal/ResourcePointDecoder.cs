using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;

internal static class ResourcePointDecoder
{
    // Exact hierarchy observed in EQ-017D. Do not infer coordinates from
    // generic vectors elsewhere in the object, or assign runtime activation.
    private static object? Unwrap(object? v)=>v is FScriptStruct s?s.StructType:v;
    private static T As<T>(object? v,string field)
    {
        if(Unwrap(v) is T t)return t;
        throw new InvalidDataException("Unexpected type: "+field);
    }
    private static object? Field(IEnumerable<FPropertyTag> props,string name)
    {
        var matches=props.Where(p=>p.Name.Text==name).ToArray();
        if(matches.Length!=1)throw new InvalidDataException("Expected one field: "+name);
        return matches[0].Tag?.GenericValue;
    }
    private static object? Field(object? value,string name)=>
        Field(As<FStructFallback>(value,name).Properties,name);
    private static UScriptArray ArrayField(object? value,string name)=>As<UScriptArray>(Field(value,name),name);
    private static double[] Vector(object? value,string field)
    {
        var v=As<FVector>(value,field);
        double[] a=[v.X,v.Y,v.Z];
        if(!a.All(double.IsFinite))throw new InvalidDataException("Nonfinite vector: "+field);
        return a;
    }
    private static double[] Quat(object? value)
    {
        var q=As<FQuat>(value,"Rotation");
        double[] a=[q.X,q.Y,q.Z,q.W];
        if(!a.All(double.IsFinite))throw new InvalidDataException("Nonfinite rotation");
        // Preserve source components even if not normalized.
        return a;
    }
    private static double Score(object? value)
    {
        double d=value switch {float f=>f,double x=>x,_=>throw new InvalidDataException("Unexpected Score type")};
        if(!double.IsFinite(d))throw new InvalidDataException("Nonfinite Score");
        return d;
    }
    private static string Name(object? value,string field)=>As<FName>(value,field).Text;
    internal sealed record Result(object Report,long Zones,long Groups,long Clusters,long Points,bool Complete);
    internal static Result Decode(UObject obj,int index)
    {
        long zones=0,groups=0,clusters=0,points=0;
        var output=new List<object>();
        string? error=null;
        try
        {
            var za=As<UScriptArray>(Field(obj.Properties,"m_Zones"),"m_Zones");
            if(za.Properties.Count>100000)throw new InvalidDataException("Zone count safety limit");
            foreach(var z in za.Properties)
            {
                var map=As<UScriptMap>(Field(z?.GenericValue,"Groups"),"Groups");
                var groupRows=new List<object>();
                var keys=new HashSet<string>(StringComparer.Ordinal);
                foreach(var entry in map.Properties)
                {
                    if(++groups>100000)throw new InvalidDataException("Group count safety limit");
                    var key=Name(entry.Key.GenericValue,"Groups key");
                    if(!keys.Add(key))throw new InvalidDataException("Duplicate group name");
                    var g=entry.Value?.GenericValue;
                    var center=Vector(Field(g,"CenterPoint"),"CenterPoint");
                    var ca=ArrayField(g,"Clusters");
                    var clusterRows=new List<object>();
                    foreach(var c in ca.Properties)
                    {
                        if(++clusters>500000)throw new InvalidDataException("Cluster count safety limit");
                        var v=c?.GenericValue;
                        var score=Score(Field(v,"Score"));
                        var pa=ArrayField(v,"Points");
                        var pointRows=new List<object>();
                        foreach(var point in pa.Properties)
                        {
                            if(points>=2000000)throw new InvalidDataException("Point count safety limit");
                            var pv=point?.GenericValue;
                            pointRows.Add(new{location_native=Vector(Field(pv,"Location"),"Location"),
                                point_type=Name(Field(pv,"Type"),"Type"),rotation_xyzw=Quat(Field(pv,"Rotation"))});
                            points++;
                        }
                        clusterRows.Add(new{score,point_count=pa.Properties.Count,points=pointRows});
                    }
                    groupRows.Add(new{resource_name=key,center_native=center,cluster_count=ca.Properties.Count,clusters=clusterRows});
                }
                output.Add(new{zone_index=zones,group_count=map.Properties.Count,groups=groupRows});
                zones++;
            }
        }
        catch(Exception e)
        {
            error=e.GetType().Name+": "+e.Message;
            // A partial object is not suitable for placement. Do not expose
            // its prefix as a complete decoded resource collection.
            output.Clear();zones=groups=clusters=points=0;
        }
        var complete=error is null;
        return new Result(new{export_index=index,export_class=obj.ExportType,path=obj.GetPathName(),
            outer=obj.Outer?.GetPathName(),template=obj.Template?.GetPathName(),
            property_count=obj.Properties.Count,status=complete?"decoded":"review_required",error,
            coordinate_frame="unverified_serialized_native",zone_count=zones,group_count=groups,
            cluster_count=clusters,point_count=points,zones=output},zones,groups,clusters,points,complete);
    }
    internal static void SelfTest()
    {
        if(Score(1.25f)!=1.25)throw new Exception("Score decoding failed");
        bool rejected=false;
        try{Score(float.NaN);}catch(InvalidDataException){rejected=true;}
        if(!rejected)throw new Exception("Nonfinite score accepted");
        rejected=false;
        try{As<UScriptArray>(new UScriptMap(),"fixture");}catch(InvalidDataException){rejected=true;}
        if(!rejected)throw new Exception("Wrong collection type accepted");
    }
}
