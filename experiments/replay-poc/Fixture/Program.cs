using System;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace Demiglace.Replay;

internal static class Program
{
    static readonly string Root = AppContext.BaseDirectory;
    static readonly TextBlock Version = new() { FontSize = 15, Foreground = Brushes.Teal };
    static readonly TextBlock Status = new() { FontSize = 17, Margin = new Thickness(0,18,0,16) };
    static readonly ProgressBar Progress = new() { Height = 6, Foreground = Brushes.Teal };
    static readonly Button Save = new() { Content = "下書きを保存", Height = 44, FontSize = 16 };
    static readonly Button Reset = new() { Content = "初期化", Width = 90, Margin = new Thickness(14,0,0,0) };
    static string id = "", version = "", title = "";

    [STAThread]
    static void Main()
    {
        RenderOptions.ProcessRenderMode = System.Windows.Interop.RenderMode.SoftwareOnly;
        AutomationProperties.SetAutomationId(Save, "SaveFixture");
        AutomationProperties.SetAutomationId(Reset, "ResetFixture");
        AutomationProperties.SetAutomationId(Status, "Outcome");
        Save.Click += async (_, _) => await Run();
        Reset.Click += (_, _) => Restore();
        Save.IsEnabled = false;
        var buttons = new DockPanel();
        DockPanel.SetDock(Reset, Dock.Right);
        buttons.Children.Add(Reset);
        buttons.Children.Add(Save);
        var layout = new StackPanel { Margin = new Thickness(30), Children =
        {
            Version,
            new TextBlock { Text = "タイトル未入力の下書き", FontSize = 23, FontWeight = FontWeights.SemiBold,
                Margin = new Thickness(0,16,0,18) },
            Progress, Status, buttons
        }};
#if GUEST_DIAGNOSTICS
        if (Environment.GetCommandLineArgs() is { Length: > 1 } args)
        {
            Environment.ExitCode = args is [_, "--check-layout"] ? LayoutCheck.Run(layout) : 2;
            return;
        }
#endif
        new Application().Run(new Window { Title = "Demiglace  /  Replay", Width = 530, Height = 304,
            Background = Brushes.White, Content = layout, ResizeMode = ResizeMode.NoResize });
    }

    static void Restore()
    {
        var fields = File.ReadAllLines(Path.Combine(Root, "trial.txt"));
        id = Guid.Parse(fields[0]).ToString("N");
        version = fields[1];
        title = "";
        Version.Text = "DEMIGLACE     /     SAVE     ·     " + version;
        Progress.Value = 0;
        Status.Foreground = Brushes.SlateGray;
        Status.Text = "保存待ち";
        Save.IsEnabled = true;
    }

    static async Task Run()
    {
        var watch = System.Diagnostics.Stopwatch.StartNew();
        Save.IsEnabled = Reset.IsEnabled = false;
        Status.Text = "下書きを保存中…";
        for (var i = 1; i <= 10; i++)
        {
            await Task.Delay(70);
            Progress.Value = i * 10;
        }
        if (version == "Exit") Environment.Exit(73);
        try
        {
            var saved = version switch
            {
                "Original" => Original.Draft.Save(title),
                "Fixed" => Fixed.Draft.Save(title),
                "Regression" => Regression.Draft.Save(title),
                "Intermittent" => int.Parse(File.ReadAllLines(Path.Combine(Root, "trial.txt"))[2]) % 3 == 1
                    ? Original.Draft.Save(title) : Fixed.Draft.Save(title),
                _ => throw new ArgumentException(version)
            };
            Status.Text = "保存完了  ·  " + saved;
            Status.Foreground = Brushes.Teal;
        }
        catch (InvalidOperationException e)
        {
#if GUEST_DIAGNOSTICS
            SaveObservation.Record(Guid.ParseExact(id, "N"), e);
#endif
            Status.Text = "保存失敗  ·  " + e.Message;
            Status.Foreground = Brushes.Firebrick;
        }
        Reset.IsEnabled = true;
        var path = Path.Combine(Root, id + ".txt");
        File.WriteAllLines(path + ".tmp", [Status.Text, watch.ElapsedMilliseconds.ToString()]);
        File.Move(path + ".tmp", path);
    }
}
