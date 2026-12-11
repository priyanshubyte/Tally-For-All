using UniMisk.Tally;

// Development tool only: the token is stored with file permissions, not encrypted.
var store = new ConfigStore(ConfigStore.DefaultHome(), new FileSecretStore());

if (args.FirstOrDefault() != "run") return await Commands.RunAsync(args, store);

using var stop = new CancellationTokenSource();
Console.CancelKeyPress += (_, e) => { e.Cancel = true; stop.Cancel(); };
await new Agent(store, m => Console.WriteLine($"{DateTime.UtcNow:HH:mm:ss} {m}")).RunAsync(stop.Token);
return 0;

class FileSecretStore : ISecretStore
{
    public string Protect(string secret) => secret;
    public string Unprotect(string stored) => stored;

    public void RestrictDirectory(string path)
    {
        if (!OperatingSystem.IsWindows())
            File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
    }
}
