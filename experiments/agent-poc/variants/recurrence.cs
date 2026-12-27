using System;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;

namespace Demiglace.Fixture;

internal static class Program
{
    [STAThread]
    public static void Main()
    {
        System.Windows.Media.RenderOptions.ProcessRenderMode = System.Windows.Interop.RenderMode.SoftwareOnly;
        var save = new Button { Content = "保存", Margin = new Thickness(32) };
        AutomationProperties.SetAutomationId(save, "SaveFixture");
        save.Click += (_, _) => BeginSave(save);
        new Application().Run(new Window
        {
            Title = "Demiglace · 保存テスト",
            Width = 360,
            Height = 180,
            Content = save
        });
    }
    private static void SaveDraft(string title)
    {
        if (string.IsNullOrWhiteSpace(title))
            throw new InvalidOperationException("Draft title is empty.");
    }

    private static void BeginSave(Button save)
    {
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
        {
            if (e.IsTerminating && e.ExceptionObject is InvalidOperationException { Message: "Draft title is empty." })
                Environment.Exit(70);
        };
        save.Content = "保存中";
        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
        timer.Tick += (_, _) =>
        {
            timer.Stop();
            SaveDraft("");
            save.Content = "保存済み";
        };
        timer.Start();
    }
}
