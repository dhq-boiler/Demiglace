using System.Text.Json;
using Kata.Core;
using Kata.Core.Diff;
using Kata.Core.Model;
using Kata.Core.Sessions;
using Kata.Mcp;
using Kata.Roslyn;

const string TargetType = "A04.Invoice";
const string TargetMember = "Total";
const string Category = "LongParameterList";

var solutionPath = args[0];
var parameterCount = int.Parse(args[1]);
using var adapter = new CSharpLanguageAdapter();
using var session = new KataSession { Host = new FixtureHost(solutionPath, adapter) };
var tools = new KataTools(session, new AiTaskQueue(), new NarrowAccessTaskQueue());
var ct = CancellationToken.None;

await tools.LoadSolution(solutionPath, ct);
var model = session.RequireLoaded();
var types = model.Projects.Single().Types;
if (model.FilePath != solutionPath || types.Count != 2 ||
    !types.Any(type => type.Ref.FullyQualifiedName == "A04.Program"))
{
    throw new InvalidOperationException("Unexpected solution");
}

var invoice = types.Single(type => type.Ref.FullyQualifiedName == TargetType);
var total = invoice.Members.Single(member => member.Name == TargetMember);
if (total.Parameters.Count != parameterCount)
    throw new InvalidOperationException("Unexpected parameter count");

var findings = JsonSerializer.SerializeToElement(await tools.ListSmells(null, null, Category, ct));
var count = findings.GetArrayLength();
if (count != parameterCount - 5 ||
    findings.EnumerateArray().Any(finding =>
        finding.GetProperty("typeFullName").GetString() != TargetType ||
        finding.GetProperty("memberSignature").GetString() != total.Ref.Signature ||
        finding.GetProperty("category").GetString() != Category ||
        finding.GetProperty("severity").GetString() != "Warning" ||
        finding.GetProperty("message").GetString() != "6 parameters (>5)") ||
    session.ListPending().Count != 0)
{
    throw new InvalidOperationException("Unexpected findings or pending changes");
}

Console.WriteLine($"A04-READONLY {count}");

sealed class FixtureHost(string fixturePath, CSharpLanguageAdapter adapter) : ISolutionModelHost
{
    public SolutionModel? CurrentModel { get; private set; }
    public ILanguageAdapter Adapter => adapter;

    public async Task<SolutionModel> LoadAsync(string solutionPath, CancellationToken cancellationToken)
    {
        // KataSession can follow the desktop handshake between inspection calls.
        if (solutionPath != fixturePath)
            throw new InvalidOperationException("Unexpected solution");

        var model = await adapter.LoadSolutionAsync(solutionPath, cancellationToken);
        CurrentModel = model;
        ModelChanged?.Invoke(model);
        return model;
    }

    public Task<SolutionModel> ApplyChangeSetAsync(ChangeSet changeSet, CancellationToken cancellationToken)
        => throw new NotSupportedException();

    public event Action<SolutionModel>? ModelChanged;
}
