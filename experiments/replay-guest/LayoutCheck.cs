using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace Demiglace.Replay;

internal static class LayoutCheck
{
    const int Width = 552, Height = 300;
    static readonly string Root = AppContext.BaseDirectory;

    public static int Run(StackPanel layout)
    {
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        app.DispatcherUnhandledException += (_, e) => { e.Handled = true; app.Shutdown(3); };
        app.Startup += async (_, _) =>
        {
            try
            {
                await Check(layout);
                app.Shutdown(0);
            }
            catch (Exception)
            {
                app.Shutdown(4);
            }
        };
        return app.Run();
    }

    static IInvokeProvider FindButton(Panel panel, string automationId)
    {
        var button = panel.Children.OfType<Button>().Single(x => AutomationProperties.GetAutomationId(x) == automationId);
        var peer = new ButtonAutomationPeer(button);
        return peer.GetAutomationId() == automationId && peer.IsEnabled()
            && peer.GetPattern(PatternInterface.Invoke) is IInvokeProvider provider
                ? provider : throw new InvalidDataException();
    }

    static void Capture(UIElement view, int number)
    {
        view.Measure(new Size(Width, Height));
        view.Arrange(new Rect(0, 0, Width, Height));
        view.UpdateLayout();
        var bitmap = new RenderTargetBitmap(Width, Height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(view);
        var image = new PngBitmapEncoder();
        image.Frames.Add(BitmapFrame.Create(bitmap));
        using var stream = File.Open(Path.Combine(Root, $"frame{number:D2}.png"), FileMode.CreateNew, FileAccess.Write);
        image.Save(stream);
    }

    static async Task Check(StackPanel layout)
    {
        var lines = File.ReadAllLines(Path.Combine(Root, "trial.txt"));
        if (lines is not [var raw, "Original" or "Fixed"] || !Guid.TryParseExact(raw, "D", out var attempt)
            || attempt == Guid.Empty) throw new InvalidDataException();
        var result = Path.Combine(Root, attempt.ToString("N") + ".txt");
        if (File.Exists(result)) throw new InvalidDataException();

        // Never capture the operator's desktop or create an interactive window during a tool check.
        var banner = new TextBlock {
            Text = "Windows Kit  /  動作確認    ·    画面外描画", FontSize = 15,
            Padding = new Thickness(30, 10, 0, 10), Foreground = Brushes.White,
            Background = new SolidColorBrush(Color.FromRgb(16, 46, 48))
        };
        var surface = new StackPanel { Background = Brushes.White, Children = { banner, layout } };
        var controls = layout.Children.OfType<DockPanel>().Single();
        var status = layout.Children.OfType<TextBlock>().Single(x => AutomationProperties.GetAutomationId(x) == "Outcome");
        var progress = layout.Children.OfType<ProgressBar>().Single();
        FindButton(controls, "ResetFixture").Invoke();
        await Dispatcher.Yield(DispatcherPriority.Background);
        if (status.Text != "保存待ち" || progress.Value != 0) throw new InvalidDataException();
        Capture(surface, 0);
        var epoch = DateTimeOffset.UtcNow;
        var clock = Stopwatch.StartNew();
        var times = new List<long> { 0 };
        await Task.Delay(350);
        var save = FindButton(controls, "SaveFixture");
        void Snapshot()
        {
            if (progress.Value != (times.Count - 1) * 10 || status.Text != "下書きを保存中…")
                throw new InvalidDataException();
            var elapsed = clock.ElapsedMilliseconds;
            Capture(surface, times.Count);
            times.Add(elapsed);
        }
        controls.AddHandler(Button.ClickEvent, new RoutedEventHandler((_, _) => Snapshot()));
        // ValueChanged fires before the indicator has been resized.
        DependencyPropertyDescriptor.FromProperty(ProgressBar.ValueProperty, typeof(ProgressBar))
            .AddValueChanged(progress, (_, _) => Snapshot());
        save.Invoke();
        while (!File.Exists(result) && clock.ElapsedMilliseconds < 8000)
            await Task.Delay(20);
        var observed = clock.ElapsedMilliseconds;
        var expected = lines[1] == "Original" ? "保存失敗  ·  Draft title is empty." : "保存完了  ·  無題";
        if (times.Count != 12 || progress.Value != 100 || status.Text != expected ||
            File.ReadAllLines(result) is not [var outcome, _] || status.Text != outcome ||
            Application.Current.Windows.Count != 0) throw new InvalidDataException();
        Capture(surface, times.Count);
        times.Add(observed);
        using var file = File.Open(Path.Combine(Root, "layout.json"), FileMode.CreateNew, FileAccess.Write);
        JsonSerializer.Serialize(file, new {
            attempt, variant = lines[1], mode = "offscreen", actions = new[] { "ResetFixture", "SaveFixture" },
            epoch, invoked = times[1], observed, times, outcome
        });
    }
}
