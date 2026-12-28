using Amazon.EC2.Model;
using Amazon.Runtime;
using Demiglace.Cloud;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Demiglace.AwsPoc;

internal sealed record LaunchIntent(Plan Plan, string Account, string Subnet, string SecurityGroup,
    DateTimeOffset Submitted, string ClientToken);

internal enum Submission { Held, Reconcile }

internal static class LaunchSubmission
{
    static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        Converters={new JsonStringEnumConverter()}
    };

    public static async Task<Submission> OnceAsync(string directory, LaunchInput input,
        Func<CancellationToken,Task<LaunchInput?>> current,
        Func<CancellationToken,Task<SessionAWSCredentials>> preflight,
        Func<Guid,ReadOnlyMemory<byte>,CancellationToken,Task<string?>> reserve,
        Func<RunInstancesRequest,CancellationToken,Task> submit,
        CancellationToken cancellation, TimeProvider? time=null, Func<HttpMessageHandler>? handler=null)
    {
        var clock = time ?? TimeProvider.System;
        var plan = input.Request.Plan;
        var path = Path.Combine(directory,$"{plan.Key.Id:N}.intent");
        if (File.Exists(path)) return Submission.Reconcile;
        var start = clock.GetTimestamp();
        var began = clock.GetUtcNow();
        using var timer = new CancellationTokenSource(Recovery.Poll,clock);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(timer.Token,cancellation);
        var token = linked.Token;
        var draft = await LaunchCatalog.DraftAsync(input,current,preflight,token,clock,handler);
        var at = clock.GetUtcNow();
        if (at<began || at>=plan.Deadline-Recovery.Reserve) return Submission.Held;
        var intent = new LaunchIntent(plan,input.Target.Account,input.Target.Subnet,
            input.Target.SecurityGroup,at,draft.ClientToken);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(intent,Json);
        var digest = Convert.ToHexString(SHA256.HashData(bytes));
        try
        {
            using var claim = new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None);
            claim.Write(bytes);
            claim.Flush(true);
        }
        catch (IOException) when (File.Exists(path)) { return Submission.Reconcile; }

        // The independent monitor owns the durable reservation. A local restore must not grant another send.
        try
        {
            var ack = await reserve(plan.Key.Id,bytes,token).WaitAsync(token);
            if (ack!=digest || await current(token).WaitAsync(token)!=input) return Submission.Held;
            var now = clock.GetUtcNow();
            if (now<at || now-began>=Recovery.Poll || clock.GetElapsedTime(start)>=Recovery.Poll ||
                now>=plan.Deadline-Recovery.Reserve ||
                !SHA256.HashData(File.ReadAllBytes(path)).AsSpan().SequenceEqual(Convert.FromHexString(digest)))
                return Submission.Held;
            LaunchCheck.ValidateInput(input,now);
            token.ThrowIfCancellationRequested();
        }
        catch (Exception e) when (e is not OutOfMemoryException) { return Submission.Held; }

        // RunInstances can return before the disk and primary interface can be verified.
        try { await submit(draft,token).WaitAsync(token); }
        catch (Exception e) when (e is not OutOfMemoryException) { return Submission.Reconcile; }
        return Submission.Reconcile;
    }
}
