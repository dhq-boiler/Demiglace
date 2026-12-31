using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

namespace Demiglace.Replay;

internal static class SaveObservation
{
    public static void Record(Guid attempt, InvalidOperationException error)
    {
        var frame = new StackTrace(error, true).GetFrame(0);
        var method = frame?.GetMethod();
        if (attempt == Guid.Empty || error.GetType() != typeof(InvalidOperationException) ||
            method?.DeclaringType != typeof(Original.Draft) || method.Name != nameof(Original.Draft.Save) ||
            frame!.GetFileName() != "/fixture/replay-poc/Original/Draft.cs" || frame.GetFileLineNumber() <= 0)
            throw new InvalidDataException("Unverified save location");

        // Exception text, other frames and local paths can contain session data.
        var dll = typeof(SaveObservation).Assembly.Location;
        var evidence = new {
            attempt, type = nameof(InvalidOperationException), method = "Original.Draft.Save",
            line = frame.GetFileLineNumber(), build = Digest(dll), symbols = Digest(Path.ChangeExtension(dll, ".pdb"))
        };
        var output = Path.Combine(Path.GetDirectoryName(dll)!, attempt.ToString("N") + ".trace.json");
        using (var stream = new FileStream(output + ".tmp", FileMode.CreateNew, FileAccess.Write, FileShare.None))
            JsonSerializer.Serialize(stream, evidence);
        File.Move(output + ".tmp", output);
    }

    static string Digest(string file)
    {
        using var input = File.OpenRead(file);
        return Convert.ToHexStringLower(SHA256.HashData(input));
    }
}
