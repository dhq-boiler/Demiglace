using System.IO;
using System.Windows.Controls;
using Kudaki.App;
using Kudaki.App.Services;
using Kudaki.App.Services.Mcp;
using Kudaki.App.ViewModels;

internal static partial class FocusRegression
{
    private static string? FocusName() => System.Windows.Input.Keyboard.FocusedElement?.GetType().Name;

    private static async Task RejectAsync(MainWindow window, MainViewModel vm)
    {
        var path = Path.Combine(AppContext.BaseDirectory, "synthetic.yaml");
        const string original = "version: 2\ntasks:\n- id: sample\n  title: Before-A03\n";
        await File.WriteAllTextAsync(path, original);
        await vm.OpenInNewTabAsync(path);
        await Idle();
        var doc = vm.ActiveDocument.Value!;
        var tree = Descendants<TreeView>(window).Single();
        var overlay = (Grid)window.FindName("DiffOverlay");
        var before = doc.GetDocumentYamlSnapshot();
        void Check()
        {
            Require(ReferenceEquals(vm.ActiveDocument.Value, doc) && doc.HasFilePath.Value &&
                !doc.IsDirty.Value && doc.GetDocumentYamlSnapshot() == before &&
                File.ReadAllText(path) == original, "Document changed");
            var task = doc.RootTasks.Single();
            Require(task.Title == "Before-A03" && Descendants<TextBlock>(tree).Any(t =>
                t.IsVisible && ReferenceEquals(t.DataContext, task) && t.Text == task.Title),
                "Rendered title differs from file");
            Require(!overlay.IsVisible && !doc.HasPendingApproval.Value &&
                doc.CurrentPendingSet.Value == null && doc.PendingService.Pending.Count == 0,
                "Pending changes remain");
        }
        Check();
        var yaml = new YamlStorageService();
        var proposed = yaml.DeserializeFromString(before.Replace("Before-A03", "After-A03"));
        var set = new PendingChangeSet {
            Source = "Demiglace A03",
            Proposed = proposed,
            Changes = DiffCalculator.Compare(yaml.DeserializeFromString(before), proposed)
        };
        Require(set.Changes.Count == 1, "Unexpected diff");
        var pending = doc.PendingService.SubmitAsync(set, TimeSpan.FromSeconds(10));
        await Idle();
        Console.WriteLine($"Overlay={overlay.IsVisible}, pending={ReferenceEquals(doc.CurrentPendingSet.Value, set)}");
        var fields = Descendants<TextBlock>(overlay).Where(t => t.IsVisible)
            .Select(t => t.Inlines.OfType<System.Windows.Documents.Run>().Select(r => r.Text).ToArray());
        Require(overlay.IsVisible && ReferenceEquals(doc.CurrentPendingSet.Value, set) &&
            fields.Any(row => row.Contains("Before-A03") && row.Contains("After-A03")),
            "Proposal not visible");
        var reject = Descendants<Button>(overlay).Single(b =>
            ReferenceEquals(b.Command, doc.RejectCurrentPendingCommand));
        Require(reject.IsVisible && reject.IsEnabled, "Reject unavailable");
        reject.Command.Execute(reject.CommandParameter);
        Require(await pending == ApprovalResult.Rejected, "Proposal not rejected");
        await Idle();
        Check();
        Console.WriteLine("PASS: A03 rejected, overlay closed, original file, snapshot and title unchanged");
    }
}

