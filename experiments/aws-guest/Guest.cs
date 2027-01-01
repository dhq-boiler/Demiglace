using System;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

sealed class TargetLost : InvalidOperationException { }

sealed class Target(Window window, Button button)
{
    readonly IntPtr handle = new WindowInteropHelper(window).Handle;

    public void Check()
    {
        if (handle == IntPtr.Zero || new WindowInteropHelper(window).Handle != handle ||
            !ReferenceEquals(Application.Current.MainWindow, window) ||
            !ReferenceEquals(window.Content, button) || Window.GetWindow(button) != window ||
            !window.IsVisible || window.WindowState == WindowState.Minimized ||
            !button.IsVisible || !button.IsEnabled || window.Title != "Demiglace · 保存テスト" ||
            AutomationProperties.GetAutomationId(button) != "SaveFixture" ||
            button.Content is not "保存" || button.GetType() != typeof(Button))
            throw new TargetLost();
    }

    public (byte[] Pixels, byte[] Png) Render(int index)
    {
        Check();
        // Screen coordinates and window-title fallback can pick up unrelated pixels.
        var bitmap = new RenderTargetBitmap(360, 216, 96, 96, PixelFormats.Pbgra32);
        var visual = new DrawingVisual();
        using (var dc = visual.RenderOpen())
        {
            dc.DrawRectangle(Brushes.White, null, new Rect(0,0,360,180));
            var width = button.ActualWidth;
            var height = button.ActualHeight;
            if (width <= 0 || width > 360 || height <= 0 || height > 180)
                throw new InvalidOperationException("Unexpected bounds");
            dc.DrawRectangle(new VisualBrush(button), null,
                new Rect((360-width)/2, (180-height)/2, width, height));
            dc.DrawRectangle(Brushes.MidnightBlue, null, new Rect(0,180,360,36));
            var label = index switch {
                0 => "検体起動", 1 => "別ウィンドウを重ねて収録",
                2 => "保存操作の直前", 3 => "例外を検出  ·  InvalidOperationException",
                _ => throw new InvalidOperationException("Unexpected step")
            };
            dc.DrawText(new FormattedText(label, System.Globalization.CultureInfo.InvariantCulture,
                FlowDirection.LeftToRight, new Typeface("Yu Gothic UI"), 15, Brushes.White, 1), new Point(12,186));
        }
        bitmap.Render(visual);
        Check();
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var stream = new MemoryStream();
        encoder.Save(stream);
        var pixels = new byte[360*180*4];
        bitmap.CopyPixels(new Int32Rect(0,0,360,180), pixels, 360*4, 0);
        return (pixels, stream.ToArray());
    }

    public void Invoke()
    {
        Check();
        var peer = new ButtonAutomationPeer(button);
        ((IInvokeProvider)peer.GetPattern(PatternInterface.Invoke)!).Invoke();
    }
}

static class Guest
{
    // A failed output directory cannot carry a diagnostic file. Only guest.ps1 interprets these codes.
    enum Stage
    {
        Start = 0x445001, Target = 0x445002, Render = 0x445003, Overlay = 0x445004,
        Isolation = 0x445005, Save = 0x445006, Exception = 0x445007, Guard = 0x445008,
        FrameWrite = 0x445009, ReceiptWrite = 0x44500A, OutputExists = 0x44500B,
        OutputDenied = 0x44500C, Shutdown = 0x44500D
    }

    static Stage stage = Stage.Start;
    static int? result;

    [STAThread]
    public static int Main()
    {
        try
        {
            Dispatcher.CurrentDispatcher.InvokeAsync(Exercise, DispatcherPriority.ApplicationIdle);
            Demiglace.Fixture.Program.Main();
            return result ?? (int)stage;
        }
        catch (Exception) { return (int)stage; }
    }

    static FileStream Output(string name, Stage writing)
    {
        stage = writing;
        try { return new FileStream(name, FileMode.CreateNew, FileAccess.Write, FileShare.None); }
        catch (IOException) when (File.Exists(name)) { stage = Stage.OutputExists; throw; }
        catch (UnauthorizedAccessException) { stage = Stage.OutputDenied; throw; }
    }

    static byte[] Frame(Target target, int index)
    {
        stage = Stage.Render;
        var (pixels, png) = target.Render(index);
        using var stream = Output($"{index}.png", Stage.FrameWrite);
        stream.Write(png);
        return pixels;
    }

    static async void Exercise()
    {
        var app = Application.Current;
        try
        {
            stage = Stage.Target;
            var window = app.MainWindow;
            var button = (Button)window.Content;
            var target = new Target(window, button);
            var clock = Stopwatch.StartNew();
            var baseline = Frame(target, 0);
            stage = Stage.Overlay;
            var other = new Window {
                Title = window.Title, Background = Brushes.Magenta, WindowStyle = WindowStyle.None,
                Left = window.Left, Top = window.Top, Width = window.ActualWidth,
                Height = window.ActualHeight, Owner = window, ShowInTaskbar = false
            };
            other.Show();
            await System.Threading.Tasks.Task.Delay(220);
            if (!other.IsVisible || other.Title != window.Title ||
                !new Rect(other.Left,other.Top,other.ActualWidth,other.ActualHeight)
                    .IntersectsWith(new Rect(window.Left,window.Top,window.ActualWidth,window.ActualHeight)))
                throw new InvalidOperationException("Overlay missing");
            var covered = clock.ElapsedMilliseconds;
            var overlay = Frame(target, 1);
            stage = Stage.Isolation;
            if (!baseline.AsSpan().SequenceEqual(overlay))
                throw new InvalidOperationException("Overlay changed the recorded content");
            stage = Stage.Overlay;
            other.Close();
            stage = Stage.Target;
            button.Focus();
            await System.Threading.Tasks.Task.Delay(180);
            var before = clock.ElapsedMilliseconds;
            Frame(target, 2);
            stage = Stage.Save;
            await System.Threading.Tasks.Task.Delay(220);
            int exceptions = 0;
            bool matched = false;
            void Observe(object sender, DispatcherUnhandledExceptionEventArgs e)
            {
                exceptions++;
                matched = e.Exception is InvalidOperationException { Message: "Draft title is empty." } &&
                    e.Exception.StackTrace?.Contains("Demiglace.Fixture.Program.SaveDraft") == true;
                e.Handled = true;
            }
            app.DispatcherUnhandledException += Observe;
            var invoked = clock.ElapsedMilliseconds;
            try
            {
                target.Invoke();
                stage = Stage.Exception;
                await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            }
            finally { app.DispatcherUnhandledException -= Observe; }
            if (exceptions != 1 || !matched) throw new InvalidOperationException("Unexpected outcome");
            var observed = clock.ElapsedMilliseconds;
            Frame(target, 3);
            stage = Stage.Guard;
            window.Title = "Other";
            try
            {
                target.Render(4);
                throw new InvalidOperationException("Changed target accepted");
            }
            catch (TargetLost) { }
            using (var stream = Output("steps.json", Stage.ReceiptWrite))
                System.Text.Json.JsonSerializer.Serialize(stream, new {
                    covered, before, invoked, observed, end = clock.ElapsedMilliseconds
                });
            result = 0;
        }
        catch (Exception e) { result = (int)(e is TargetLost ? Stage.Target : stage); }
        finally
        {
            stage = Stage.Shutdown;
            app.Shutdown();
        }
    }
}
