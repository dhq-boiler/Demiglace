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
    private static string SaveDraft(string title)
    {
        return string.IsNullOrWhiteSpace(title) ? "無題" : title;
    }

    private static void BeginSave(Button save)
    {
        save.Content = "保存中";
        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
        timer.Tick += (_, _) =>
        {
            timer.Stop();
            save.Content = SaveDraft("") == "無題" ? "保存済み" : "保存失敗";
        };
        timer.Start();
    }
}
