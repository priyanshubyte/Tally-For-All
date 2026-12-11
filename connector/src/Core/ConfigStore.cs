using System.Text.Json;

namespace UniMisk.Tally;

/// <summary>How the connector token is protected at rest, and who may read the private folder.</summary>
public interface ISecretStore
{
    string Protect(string secret);
    string Unprotect(string stored);
    void RestrictDirectory(string path);
}

public record ConnectorConfig(string ServerUrl, string ConnectorId, string Token, string? TallyUrl);

/// <summary>Layout: {home}/secure (config and journal, restricted) and {home}/status.json (read by the tray).</summary>
public class ConfigStore(string home, ISecretStore secrets)
{
    public string Home { get; } = home;
    public string SecureDirectory => Path.Combine(Home, "secure");
    public string JournalDirectory => Path.Combine(SecureDirectory, "jobs");
    public string StatusPath => Path.Combine(Home, "status.json");
    private string ConfigPath => Path.Combine(SecureDirectory, "config.json");

    public static string DefaultHome() =>
        Environment.GetEnvironmentVariable("UTX_HOME")
        ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
            "UniMisk", "TallyConnector");

    public ConnectorConfig? Load()
    {
        if (!File.Exists(ConfigPath)) return null;
        var stored = JsonSerializer.Deserialize<ConnectorConfig>(File.ReadAllText(ConfigPath), Json.Options)!;
        return stored with { Token = secrets.Unprotect(stored.Token) };
    }

    public void Save(ConnectorConfig config)
    {
        Directory.CreateDirectory(SecureDirectory);
        secrets.RestrictDirectory(SecureDirectory);
        File.WriteAllText(ConfigPath,
            JsonSerializer.Serialize(config with { Token = secrets.Protect(config.Token) }, Json.Options));
    }

    public void Delete()
    {
        if (Directory.Exists(SecureDirectory)) Directory.Delete(SecureDirectory, recursive: true);
        File.Delete(StatusPath);
    }

    public void WriteStatus(object status)
    {
        try
        {
            Directory.CreateDirectory(Home);
            var temp = StatusPath + ".tmp";
            File.WriteAllText(temp, JsonSerializer.Serialize(status, Json.Options));
            File.Move(temp, StatusPath, overwrite: true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            // The status file is only a convenience for the tray icon.
        }
    }
}
