using System;
using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;

// The isolated desktop need not have Media Foundation or a third-party codec.
// Only this guest's in-memory, opaque WPF visual is accepted, never a screen handle.
sealed class Film
{
    const int Width = 360, Height = 216, Count = 8;
    readonly byte[][] samples = new byte[Count][];
    readonly long[] times = new long[Count + 1];
    int used;

    public void Sample(long at, byte[] pixels)
    {
        if (used >= Count || pixels.Length != Width * Height * 4 ||
            (used == 0 ? at != 0 : at <= times[used - 1]))
            throw new InvalidDataException();
        times[used] = at;
        samples[used++] = pixels;
    }

    static void WriteSlice(Stream output, byte[] bgra, ReadOnlySpan<byte> idr, int size)
    {
        Span<byte> length = stackalloc byte[4];
        BinaryPrimitives.WriteInt32BigEndian(length, size - 4);
        output.Write(length);
        output.Write(idr);
        Span<byte> block = stackalloc byte[384];
        for (int top = 0; top < Height; top += 16)
        for (int left = 0; left < Width; left += 16)
        {
            // The first I_PCM macroblock header ends in the IDR prefix.
            if (top != 0 || left != 0) output.Write([0x0d, 0]);
            for (int y = 0; y < 16; y++)
            for (int x = 0; x < 16; x++)
            {
                int offset = 4 * (Math.Min(top+y, Height-1)*Width + Math.Min(left+x, Width-1));
                int b = bgra[offset], g = bgra[offset+1], r = bgra[offset+2];
                if (bgra[offset+3] != 255) throw new InvalidDataException();
                block[y*16+x] = (byte)(16 + ((66*r + 129*g + 25*b + 128) >> 8));
                if (((x|y)&1) == 0)
                {
                    int c = y/2*8 + x/2;
                    block[256+c] = (byte)(128 + ((-38*r - 74*g + 112*b + 128) >> 8));
                    block[320+c] = (byte)(128 + ((112*r - 94*g - 18*b + 128) >> 8));
                }
            }
            output.Write(block);
        }
        output.WriteByte(128);
    }

    public void Save(Stream file, long end)
    {
        if (used != Count || end <= times[Count-1] || end > 30000) throw new InvalidDataException();
        times[Count] = end;
        // The same fixed MP4 layout is embedded at kit publication and checked by the guardian.
        using var resource = typeof(Film).Assembly.GetManifestResourceStream("WpfMovie") ?? throw new InvalidDataException();
        using var reader = new StreamReader(resource);
        using var profile = new MemoryStream(Convert.FromBase64String(reader.ReadToEnd()));
        var fields = new byte[34];
        profile.ReadExactly(fields);
        int Field(int index) => BinaryPrimitives.ReadInt32BigEndian(fields.AsSpan(index*4));
        var header = new byte[Field(5)];
        profile.ReadExactly(header);
        for (int i = 0; i < 3; i++)
            BinaryPrimitives.WriteInt32BigEndian(header.AsSpan(Field(i)), (int)end);
        for (int i = 0; i < Count; i++)
            BinaryPrimitives.WriteInt32BigEndian(header.AsSpan(Field(3) + i*8), (int)(times[i+1]-times[i]));
        using var compressed = new GZipStream(file, CompressionLevel.Optimal, leaveOpen: true);
        compressed.Write(header);
        for (int i = 0; i < Count; i++)
            WriteSlice(compressed, samples[i], fields.AsSpan(24 + (i%2)*5, 5), Field(4));
    }
}
