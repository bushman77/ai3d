using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Versions;

internal static class MountedMapIndex
{
    internal static string[] Select(IEnumerable<string> paths) =>
        paths.Select(p=>p.Replace('\\','/'))
            .Where(p=>p.EndsWith(".umap",StringComparison.OrdinalIgnoreCase))
            .Distinct(StringComparer.Ordinal)
            .OrderBy(p=>p,StringComparer.Ordinal).ToArray();

    public static int Run(string[] args)
    {
        if(args.Length!=5||args[4]!="--authorized")
            throw new ArgumentException("index-mounted-maps <authorized-paks> <EGame> <new-index.txt> --authorized");
        if(!Directory.Exists(args[1]))throw new DirectoryNotFoundException(args[1]);
        if(!Enum.TryParse<EGame>(args[2],out var game)||!Enum.IsDefined(game))
            throw new ArgumentException("Unknown engine profile");
        if(!args[3].EndsWith(".txt",StringComparison.OrdinalIgnoreCase)||File.Exists(args[3]))
            throw new ArgumentException("Expected a new .txt path");
        using var provider=new DefaultFileProvider(args[1],SearchOption.TopDirectoryOnly,true,new VersionContainer(game));
        provider.Initialize();provider.Mount();
        // Use mounted file records, not fabricated paths derived from soft references.
        var maps=Select(provider.Files.Values.Select(f=>f.Path));
        if(maps.Length==0)throw new InvalidDataException("No mounted maps");
        using(var stream=new FileStream(args[3],FileMode.CreateNew,FileAccess.Write))
        using(var writer=new StreamWriter(stream))
            foreach(var map in maps)writer.WriteLine(map);
        Console.WriteLine($"Mounted containers: {provider.MountedVfs.Count}");
        Console.WriteLine($"Indexed maps: {maps.Length}");
        Console.WriteLine($"Dungeon maps: {maps.Count(p=>p.Contains("/Maps/Dungeons/",StringComparison.OrdinalIgnoreCase))}");
        Console.WriteLine($"Geological Ecolab maps: {maps.Count(p=>p.Contains("/Maps/Dungeons/Ecolabs/Geological/",StringComparison.OrdinalIgnoreCase))}");
        Console.WriteLine($"Index: {args[3]}");
        return 0;
    }
    public static int SelfTest()
    {
        var paths=Select(new[]{"A\\B.umap","A/B.umap","C.UMAP","D.uasset","E.umap.uexp"});
        if(!paths.SequenceEqual(new[]{"A/B.umap","C.UMAP"}))
            throw new Exception("Map index selection failed");
        Console.WriteLine("Mounted map index self-test passed");
        return 0;
    }
}
