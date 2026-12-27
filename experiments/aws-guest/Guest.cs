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
            throw new InvalidOperationException("Lost target");
    }

    public byte[] Frame(int index)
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
        using var stream = new FileStream($"{index}.png", FileMode.CreateNew);
        encoder.Save(stream);
        var pixels = new byte[360*180*4];
        bitmap.CopyPixels(new Int32Rect(0,0,360,180), pixels, 360*4, 0);
        return pixels;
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
    static int result = 1;

    [STAThread]
    public static int Main()
    {
        Dispatcher.CurrentDispatcher.InvokeAsync(Exercise, DispatcherPriority.ApplicationIdle);
        Demiglace.Fixture.Program.Main();
        return result;
    }

    static async void Exercise()
    {
        var app = Application.Current;
        try
        {
            var window = app.MainWindow;
            var button = (Button)window.Content;
            var target = new Target(window, button);
            var clock = Stopwatch.StartNew();
            var baseline = target.Frame(0);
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
            if (!baseline.AsSpan().SequenceEqual(target.Frame(1)))
                throw new InvalidOperationException("Overlay changed the recorded content");
            other.Close();
            button.Focus();
            await System.Threading.Tasks.Task.Delay(180);
            var before = clock.ElapsedMilliseconds;
            target.Frame(2);
            await System.Threading.Tasks.Task.Delay(220);
            bool matched = false;
            app.DispatcherUnhandledException += (_, e) => {
                if (e.Exception is InvalidOperationException { Message: "Draft title is empty." } &&
                    e.Exception.StackTrace?.Contains("Demiglace.Fixture.Program.SaveDraft") == true)
                {
                    e.Handled = true;
                    matched = true;
                }
            };
            var invoked = clock.ElapsedMilliseconds;
            target.Invoke();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            if (!matched) throw new InvalidOperationException("Unexpected outcome");
            var observed = clock.ElapsedMilliseconds;
            target.Frame(3);
            window.Title = "Other";
            try { target.Frame(4); }
            catch (InvalidOperationException e) when (e.Message == "Lost target")
            {
                File.WriteAllText("steps.json", System.Text.Json.JsonSerializer.Serialize(new {
                    covered, before, invoked, observed, end = clock.ElapsedMilliseconds
                }));
                result = 0;
            }
        }
        catch (Exception e) { Console.Error.WriteLine(e.GetType().Name + " " + e.Message); }
        finally { app.Shutdown(); }
    }
}
