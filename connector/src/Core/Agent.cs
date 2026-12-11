namespace UniMisk.Tally;

/// <summary>The background loop: report health, fetch work, run it, deliver results.</summary>
public class Agent(ConfigStore store, Action<string> log)
{
    public static string Version =>
        typeof(Agent).Assembly.GetName().Version!.ToString(3);

    public async Task RunAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            var config = store.Load();
            if (config is null)
            {
                store.WriteStatus(new { state = "not_paired", updated = DateTimeOffset.UtcNow });
                await Delay(10, ct);
                continue;
            }
            try
            {
                await RunPairedAsync(config, ct);
            }
            catch (ConnectorRevokedException e)
            {
                log(e.Message);
                store.WriteStatus(new { state = "disconnected", message = e.Message, updated = DateTimeOffset.UtcNow });
                await Delay(60, ct);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                return;
            }
            catch (Exception e)
            {
                log($"Unexpected error: {e.Message}");
                await Delay(15, ct);
            }
        }
    }

    private async Task RunPairedAsync(ConnectorConfig config, CancellationToken ct)
    {
        using var backend = new Backend(config.ServerUrl, config.Token);
        var journal = new Journal(store.JournalDirectory);
        var tallyUrl = config.TallyUrl;
        TallyClient? tally = null;
        var lastHeartbeat = DateTimeOffset.MinValue;
        List<TallyCompany> companies = [];
        string? tallyMessage = null;
        var reachable = false;
        var online = true;

        try
        {
            while (!ct.IsCancellationRequested)
            {
                if (tally is null && (tallyUrl ??= await TallyClient.DetectAsync(ct)) is { } found)
                    tally = new TallyClient(found);

                try
                {
                    // Results from an earlier offline period go first.
                    foreach (var (jobId, result) in journal.Unsent().ToList())
                    {
                        await backend.ReportAsync(jobId, result, ct);
                        journal.Forget(jobId);
                    }

                    if (DateTimeOffset.UtcNow - lastHeartbeat > TimeSpan.FromSeconds(20))
                    {
                        (reachable, companies, tallyMessage) = await ProbeAsync(tally, ct);
                        await backend.HeartbeatAsync(new
                        {
                            version = Version,
                            tallyReachable = reachable,
                            tallyMessage,
                            companies,
                            queueDepth = journal.Unsent().Count(),
                        }, ct);
                        lastHeartbeat = DateTimeOffset.UtcNow;
                    }

                    // Work is only taken while Tally is available; otherwise it stays queued on the server.
                    if (reachable && tally is not null)
                    {
                        var processor = new JobProcessor(tally, journal);
                        foreach (var job in await backend.JobsAsync(ct))
                        {
                            var result = await processor.RunAsync(job, ct);
                            log($"{job.Kind} {job.Id}: {(result.Ok ? "ok" : result.ErrorCode)}");
                            if (result is { Ok: false, ErrorCode: "tally_unreachable" }) lastHeartbeat = default;
                            // A retryable failure keeps the "posting" note so the retry checks Tally first.
                            if (result.Retryable && journal.WasPosting(job.Id))
                            {
                                await backend.ReportAsync(job.Id, result, ct);
                                continue;
                            }
                            journal.Finished(job.Id, result);
                            await backend.ReportAsync(job.Id, result, ct);
                            journal.Forget(job.Id);
                        }
                    }
                    online = true;
                }
                catch (HttpRequestException e)
                {
                    if (online) log($"Cannot reach the server: {e.Message}");
                    online = false;
                }
                catch (TaskCanceledException) when (!ct.IsCancellationRequested)
                {
                    online = false;
                }

                store.WriteStatus(new
                {
                    state = online ? "connected" : "offline",
                    server = config.ServerUrl,
                    tallyReachable = reachable,
                    message = tallyMessage,
                    companies = companies.Select(c => c.Name),
                    pendingResults = journal.Unsent().Count(),
                    updated = DateTimeOffset.UtcNow,
                });
                await Delay(online ? 3 : 15, ct);
            }
        }
        finally
        {
            tally?.Dispose();
        }
    }

    private static async Task<(bool, List<TallyCompany>, string?)> ProbeAsync(ITally? tally, CancellationToken ct)
    {
        if (tally is null || !await tally.IsRunningAsync(ct))
            return (false, [], "Tally was not found. Start TallyPrime and enable its HTTP server.");
        try
        {
            var companies = await tally.CompaniesAsync(ct);
            return (true, companies, companies.Count == 0 ? "No company is open in Tally" : null);
        }
        catch (Exception e) when (e is TallyUnreachableException or TallyUnknownOutcomeException
                                      or TallyRejectedException or System.Xml.XmlException)
        {
            return (false, [], "Tally answered unexpectedly. It may be busy.");
        }
    }

    private static async Task Delay(int seconds, CancellationToken ct)
    {
        try { await Task.Delay(TimeSpan.FromSeconds(seconds), ct); }
        catch (OperationCanceledException) { }
    }
}
