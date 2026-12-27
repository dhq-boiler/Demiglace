using System.Runtime.InteropServices;
using varaNativeLib;

namespace vara.Tests;

public class StreamLevels
{
    [Test]
    public void StereoMixAndDisconnect()
    {
        Assert.That(RuntimeInformation.ProcessArchitecture, Is.EqualTo(Architecture.X64));
        var format = new ManagedWaveFormatEx
        {
            wFormatTag = 0xFFFE, nChannels = 2, nSamplesPerSec = 48000, wBitsPerSample = 32,
            nBlockAlign = 8, nAvgBytesPerSec = 384000, cbSize = 22, dwChannelMask = 3,
            SubFormat = new Guid("00000003-0000-0010-8000-00aa00389b71")
        };
        var mixer = new AudioMixerBuffer("Demiglace-A05");
        mixer.SetOutputFormat(format);
        var a = Guid.NewGuid();
        var b = Guid.NewGuid();

        void Send(Guid source, ulong index, float left, float right)
        {
            var buffer = new AudioBuffer(480 * 8)
            {
                Format = format.Clone(), Frames = 480, SourceId = source
            };
            buffer.SetStartSamplePosition(480, index);
            for (int i = 0; i < 480; ++i)
            {
                int sign = i % 2 == 0 ? 1 : -1;
                BitConverter.GetBytes(sign * left).CopyTo(buffer.Data, 8 * i);
                BitConverter.GetBytes(sign * right).CopyTo(buffer.Data, 8 * i + 4);
            }
            mixer.AddBuffer(source, buffer);
        }

        void Check(int sources, float left, float right)
        {
            Assert.That(mixer.ConnectedSourceCount, Is.EqualTo(sources));
            var output = mixer.GetMixedBuffer();
            Assert.That(output, Is.Not.Null);
            Assert.That(output.Frames, Is.EqualTo(480));
            for (int ch = 0; ch < 2; ch++)
            {
                float expected = ch == 0 ? left : right;
                var samples = Enumerable.Range(0, 480)
                    .Select(i => BitConverter.ToSingle(output.Data, i * 8 + ch * 4)).ToArray();
                var peak = samples.Max(v => Math.Abs(v));
                var rms = Math.Sqrt(samples.Average(v => (double)v * v));
                TestContext.Out.WriteLine(FormattableString.Invariant(
                    $"x64 sources={sources} channel={ch} frames=480 peak={peak:F6} rms={rms:F6}"));
                Assert.That(peak, Is.EqualTo(expected).Within(0.001));
                Assert.That(rms, Is.EqualTo(expected).Within(0.001));
                for (int i = 0; i < samples.Length; i++)
                    Assert.That(samples[i], Is.EqualTo(i % 2 == 0 ? expected : -expected).Within(0.001));
            }
        }

        Assert.That(mixer.ConnectSource(a, format), Is.True);
        Assert.That(mixer.ConnectSource(b, format), Is.True);
        Send(a, 0, 0.6f, 0.1f);
        Send(b, 0, 0.2f, 0.3f);
        Check(2, 0.4f, 0.2f);
        Assert.That(mixer.DisconnectSource(b), Is.True);
        Send(a, 1, 0.6f, 0.1f);
        Check(1, 0.6f, 0.1f);
        Assert.That(mixer.DisconnectSource(a), Is.True);
        Assert.That(mixer.ConnectedSourceCount, Is.Zero);
    }
}
