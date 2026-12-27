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
        save.Click += (_, _) => SaveDraft("");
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
}
