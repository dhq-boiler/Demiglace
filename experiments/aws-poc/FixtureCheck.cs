using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Security.Cryptography;

namespace Demiglace.AwsPoc;

internal static class FixtureCheck
{
    public static void Verify(string path)
    {
        using var dll = File.OpenRead(Path.Combine(path,"Fixture.dll"));
        using var pdb = File.OpenRead(Path.Combine(path,"Fixture.pdb"));
        using var pe = new PEReader(dll);
        var entry = pe.ReadDebugDirectory().Single(x => x.Type == DebugDirectoryEntryType.CodeView);
        var cv = pe.ReadCodeViewDebugDirectoryData(entry);
        using var provider = MetadataReaderProvider.FromPortablePdbStream(pdb);
        var reader = provider.GetMetadataReader();
        if (new BlobContentId(reader.DebugMetadataHeader!.Id).Guid != cv.Guid ||
            !cv.Path.StartsWith("/fixture/",StringComparison.Ordinal))
            throw new InvalidDataException("Symbol path or ID mismatch");
        var documents = reader.Documents.Select(d => reader.GetString(reader.GetDocument(d).Name)).ToArray();
        if (!documents.Contains("/fixture/Program.cs") ||
            documents.Any(d => !d.StartsWith("/fixture/",StringComparison.Ordinal)))
            throw new InvalidDataException("Unexpected source path");
        foreach (var h in reader.CustomDebugInformation)
        {
            var kind = reader.GetGuid(reader.GetCustomDebugInformation(h).Kind);
            if (kind == new Guid("0E8A571B-6926-466E-B4AD-8AB04611F5FE") ||
                kind == new Guid("CC110556-A091-4D38-9FEC-25AB9A351A6A"))
                throw new InvalidDataException("Embedded source or Source Link");
        }
        foreach (var file in new[]{"Fixture.dll","Fixture.pdb","Fixture.runtimeconfig.json","Fixture.deps.json"})
        {
            var bytes = File.ReadAllBytes(Path.Combine(path,file));
            Console.WriteLine($"{file} {Convert.ToHexString(SHA256.HashData(bytes))}");
        }
        Console.WriteLine($"PASS {documents.Length} mapped documents and matching PDB");
    }
}
