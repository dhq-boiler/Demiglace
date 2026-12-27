using System;
using System.Diagnostics;
using System.IO;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Threading.Tasks;
using Windows.Graphics.Capture;
using Windows.Graphics.DirectX;
using Windows.Graphics.DirectX.Direct3D11;
using Windows.Graphics.Imaging;
using WinRT;
using Vortice.Direct3D;
using Vortice.Direct3D11;
using Vortice.DXGI;

sealed class Capture(Process process, IntPtr hwnd, Stopwatch clock)
{
    public readonly Demiglace.ReplayDesktop Desktop = new();
    [ComImport, Guid("3628E81B-3CAC-4C60-B7F4-23CE0E0C3356"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IWindowFactory
    {
        IntPtr CreateForWindow(IntPtr handle, ref Guid iid);
    }

    [DllImport("d3d11.dll")]
    static extern int CreateDirect3D11DeviceFromDXGIDevice(IntPtr device, out IntPtr value);

    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr window);

    [DllImport("user32.dll")]
    static extern bool IsWindowVisible(IntPtr window);

    public const int MaxDurationMs = 8000;
    public readonly List<long> Times = [];
    public readonly TaskCompletionSource Ready = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public int Width, Height;
    volatile bool closed;
    public string Stage { get; private set; } = "startup";
    public readonly TaskCompletionSource Flushed = new(TaskCreationOptions.RunContinuationsAsynchronously);

    public bool Bound() => !closed && !process.HasExited &&
        GetWindowThreadProcessId(hwnd, out var pid) != 0 && pid == process.Id &&
        IsWindowVisible(hwnd) && !IsIconic(hwnd);

    static GraphicsCaptureItem Bind(IntPtr handle)
    {
        var factory = GraphicsCaptureItem.As<IWindowFactory>();
        var iid = new Guid("79C3F95B-31F7-4EC2-A464-632EF5D30760");
        var abi = factory.CreateForWindow(handle, ref iid);
        try { return GraphicsCaptureItem.FromAbi(abi); }
        finally { Marshal.Release(abi); }
    }

    public async Task Record()
    {
        Desktop.Check();
        if (!GraphicsCaptureSession.IsSupported() || !Bound()) throw new InvalidOperationException("No target");
        var item = Bind(hwnd);
        item.Closed += (_,_) => closed = true;
        if (!Bound()) throw new InvalidOperationException("Lost binding");
        var size = item.Size;
        Width = size.Width;
        Height = size.Height;
        if (Width is < 200 or > 1600 || Height is < 100 or > 1000)
            throw new InvalidOperationException("Unexpected bounds");

        FeatureLevel[] levels = [FeatureLevel.Level_11_0, FeatureLevel.Level_10_0];
        if (D3D11.D3D11CreateDevice(null, DriverType.Hardware, DeviceCreationFlags.BgraSupport,
                levels, out var native, out _, out var context).Failure)
            D3D11.D3D11CreateDevice(null, DriverType.Warp, DeviceCreationFlags.BgraSupport,
                levels, out native, out _, out context).CheckError();
        using var device = native!;
        using var commands = context!;
        using var dxgi = device.QueryInterface<IDXGIDevice>();
        Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(dxgi.NativePointer, out var ptr));
        IDirect3DDevice winrt;
        try { winrt = MarshalInterface<IDirect3DDevice>.FromAbi(ptr); }
        finally { Marshal.Release(ptr); }
        using var owned = winrt;
        using var pool = Direct3D11CaptureFramePool.CreateFreeThreaded(winrt,
            DirectXPixelFormat.B8G8R8A8UIntNormalized, 2, size);
        using var session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled = false;
        using var file = new FileStream("frames.bgra", FileMode.CreateNew, FileAccess.Write);
        var bytes = new byte[Width*Height*4];
        var buffer = bytes.AsBuffer();
        session.StartCapture();
        while (Bound())
        {
            Desktop.Check();
            if (clock.ElapsedMilliseconds > MaxDurationMs) throw new TimeoutException();
            Stage = "next frame";
            using var frame = pool.TryGetNextFrame();
            if (frame != null)
            {
                if (frame.ContentSize.Width != Width || frame.ContentSize.Height != Height)
                    throw new InvalidOperationException("Window resized");
                Stage = "surface copy";
                using var bitmap = await SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface);
                bitmap.CopyToBuffer(buffer);
                if (!Bound()) break;
                Desktop.Check();
                file.Write(bytes);
                Times.Add(clock.ElapsedMilliseconds);
                Ready.TrySetResult();
            }
            Stage = "poll";
            await Task.Delay(32);
        }
        file.Flush(true);
        file.Dispose();
        Stage = "teardown";
        Flushed.SetResult();
    }
}
