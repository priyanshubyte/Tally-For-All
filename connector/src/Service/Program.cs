using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using UniMisk.Tally;

var store = new ConfigStore(ConfigStore.DefaultHome(), new WindowsSecretStore());

if (args.Length > 0 && args[0] != "run") return await Commands.RunAsync(args, store);

var builder = Host.CreateApplicationBuilder(args);
builder.Services.AddWindowsService(o => o.ServiceName = "UniMiskTallyConnector");
builder.Services.AddSingleton(store);
builder.Services.AddHostedService<ConnectorWorker>();
await builder.Build().RunAsync();
return 0;

class ConnectorWorker(ConfigStore store, ILogger<ConnectorWorker> logger) : BackgroundService
{
    protected override Task ExecuteAsync(CancellationToken stoppingToken) =>
        new Agent(store, message => logger.LogWarning("{Message}", message)).RunAsync(stoppingToken);
}

/// <summary>
/// DPAPI (machine scope) plus a folder ACL. Machine-scope DPAPI alone would let any local user decrypt the
/// token, so the ACL is what keeps it private: SYSTEM, Administrators and the service account only.
/// </summary>
class WindowsSecretStore : ISecretStore
{
    public string Protect(string secret) => Convert.ToBase64String(
        ProtectedData.Protect(Encoding.UTF8.GetBytes(secret), null, DataProtectionScope.LocalMachine));

    public string Unprotect(string stored) => Encoding.UTF8.GetString(
        ProtectedData.Unprotect(Convert.FromBase64String(stored), null, DataProtectionScope.LocalMachine));

    public void RestrictDirectory(string path)
    {
        var security = new DirectorySecurity();
        security.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
        foreach (var account in new[]
                 {
                     WellKnownSidType.LocalSystemSid, WellKnownSidType.BuiltinAdministratorsSid,
                     WellKnownSidType.LocalServiceSid,
                 })
        {
            security.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(account, null),
                FileSystemRights.FullControl,
                InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                PropagationFlags.None, AccessControlType.Allow));
        }
        new DirectoryInfo(path).SetAccessControl(security);
    }
}
