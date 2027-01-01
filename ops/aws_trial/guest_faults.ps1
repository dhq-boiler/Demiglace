#requires -Version 7.5
param([Parameter(Mandatory)][ValidateSet('start','target','bounds','overlay','isolation','missing','wrong','type','origin','duplicate','guard','abrupt')][string]$Case)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# The packaged fixture must never contain a fault switch. Compile a test-only host around the same guest.
$film = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../../experiments/aws-guest/Film.cs') -Raw -Encoding UTF8
$guest = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../../experiments/aws-guest/Guest.cs') -Raw -Encoding UTF8
$fixture = @'
namespace Demiglace.Fixture
{
    public static class Program
    {
        static string scenario = "";
        public static int Run(string name)
        {
            scenario = name;
            return Guest.Main(new[] { new string('3', 32) });
        }

        public static void Main()
        {
            if (scenario == "start") throw new InvalidOperationException("private startup detail");
            RenderOptions.ProcessRenderMode = RenderMode.SoftwareOnly;
            var button = new Button { Content = "保存", Margin = new Thickness(32) };
            AutomationProperties.SetAutomationId(button, scenario == "target" ? "OtherButton" : "SaveFixture");
            if (scenario == "bounds") button.Width = 440;
            button.Click += (_, _) => {
                if (scenario == "abrupt") Environment.Exit(1);
                if (scenario == "origin") throw new InvalidOperationException("Draft title is empty.");
                if (scenario == "duplicate") button.Dispatcher.BeginInvoke(new Action(SaveDraft));
                if (scenario != "missing") SaveDraft();
            };
            var app = new Application();
            const string title = "Demiglace · 保存テスト";
            var window = new Window { Title = title, Width = 360, Height = 180, Content = button };
            // Queue after the guest's first idle callback, independent of OS focus and activation.
            app.Dispatcher.InvokeAsync(() => {
                if (scenario == "isolation") button.Background = Brushes.Red;
                if (scenario == "overlay")
                    foreach (Window other in app.Windows)
                        if (other != window) other.Title = "Other";
            }, DispatcherPriority.ApplicationIdle);
            if (scenario == "guard")
                System.ComponentModel.DependencyPropertyDescriptor.FromProperty(Window.TitleProperty, typeof(Window))
                    .AddValueChanged(window, (_, _) => window.Title = title);
            app.Run(window);
        }

        static void SaveDraft()
        {
            if (scenario == "type") throw new ArgumentException("Draft title is empty.");
            throw new InvalidOperationException(scenario == "wrong" ? "private exception detail" : "Draft title is empty.");
        }
    }
}
'@
$refs = (Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' |
    Where-Object Name -ne 'WindowsBase.dll').FullName
foreach ($lib in 'WindowsBase','PresentationCore','PresentationFramework','UIAutomationProvider','UIAutomationTypes','UIAutomationClient','System.Xaml') {
    $refs += Join-Path $PSHOME ($lib + '.dll')
}
Add-Type -TypeDefinition ("using FilmTest;" + $guest + [Environment]::NewLine + "namespace FilmTest {" + $film + "}" + $fixture) -ReferencedAssemblies $refs -CompilerOptions '/nullable:enable'
exit [Demiglace.Fixture.Program]::Run($Case)
