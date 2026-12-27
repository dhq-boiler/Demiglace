using System.Text.Json;
using Kata.Mcp;

using Kata.Core.Sessions;

if (SessionHandshake.TryRead() != null)
    throw new InvalidOperationException("A Kata session is active");
using var session = new KataSession();
if (session.IsProCurrent || session.AllowHeadlessApply)
    throw new InvalidOperationException("Expected an unprivileged session");
var tools = new KataTools(session, new AiTaskQueue(), new NarrowAccessTaskQueue());
var ct = CancellationToken.None;
var loaded = await tools.LoadSolution(args[0], ct);
if (SessionHandshake.TryRead() != null) throw new InvalidOperationException("Kata session changed");
var types = await tools.ListTypes(ct);
var findings = JsonSerializer.SerializeToElement(await tools.ListSmells(null, null, "LongParameterList", ct));
object? context = null, proposal = null, apply = null;
if (args[1] == "before" && findings.GetArrayLength() == 1)
{
    var type = findings[0].GetProperty("typeFullName").GetString()!;
    var signature = findings[0].GetProperty("memberSignature").GetString()!;
    context = await tools.GetSmellContext(type, signature, ct);
    proposal = await tools.ProposeIntroduceParameterObject(type, signature, "Charges", ct);
    apply = await tools.ApplyChangeSet(Guid.NewGuid().ToString(), ct);
}
if (session.RequireLoaded().FilePath != args[0] || SessionHandshake.TryRead() != null)
    throw new InvalidOperationException("Unexpected solution");
Console.WriteLine("A04 " + JsonSerializer.Serialize(new {
    loaded, types, findings, context, proposal, apply, pending = tools.ListPendingChanges()
}));
