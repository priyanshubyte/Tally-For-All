namespace UniMisk.Tally;

/// <summary>Command line shared by the Windows service executable and the test console.</summary>
public static class Commands
{
    public static async Task<int> RunAsync(string[] args, ConfigStore store)
    {
        string? Option(string name)
        {
            var i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }

        try
        {
            switch (args.FirstOrDefault())
            {
                case "pair":
                {
                    var server = Option("--server");
                    var code = Option("--code");
                    if (server is null || code is null)
                        throw new ArgumentException("Usage: pair --server https://... --code XXXX-XXXX-XXXX [--tally http://127.0.0.1:9000]");
                    var tallyUrl = Option("--tally");
                    if (tallyUrl is not null && new Uri(tallyUrl).Scheme != Uri.UriSchemeHttp)
                        throw new ArgumentException("The Tally address must start with http://");
                    using var backend = new Backend(server);
                    var paired = await backend.PairAsync(code, Environment.MachineName, Agent.Version, default);
                    store.Save(new ConnectorConfig(server, paired.ConnectorId, paired.Token, tallyUrl));
                    Console.WriteLine("Paired successfully.");
                    return 0;
                }
                case "unpair":
                {
                    var config = store.Load();
                    if (config is not null)
                    {
                        try
                        {
                            using var backend = new Backend(config.ServerUrl, config.Token);
                            await backend.UnpairAsync(default);
                        }
                        catch (Exception e) when (e is HttpRequestException or TaskCanceledException
                                                      or ConnectorRevokedException)
                        {
                            Console.WriteLine("Could not tell the server. Remove this connector on the website.");
                        }
                    }
                    store.Delete();
                    Console.WriteLine("Disconnected.");
                    return 0;
                }
                case "status":
                    Console.WriteLine(File.Exists(store.StatusPath) ? File.ReadAllText(store.StatusPath) : "No status yet");
                    return 0;
                default:
                    Console.WriteLine("Commands: pair, unpair, status, run");
                    return 1;
            }
        }
        catch (Exception e) when (e is ArgumentException or InvalidOperationException or HttpRequestException
                                      or UriFormatException or TaskCanceledException or UnauthorizedAccessException)
        {
            Console.Error.WriteLine(e.Message);
            return 2;
        }
    }
}
