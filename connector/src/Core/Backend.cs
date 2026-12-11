using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;

namespace UniMisk.Tally;

public class ConnectorRevokedException() : Exception("This connector has been disconnected from the website");

/// <summary>Outbound-only HTTPS client for the central service. Nothing ever listens on this computer.</summary>
public sealed class Backend : IDisposable
{
    private readonly HttpClient _http;

    public Backend(string serverUrl, string? token = null)
    {
        var uri = RequireSecure(serverUrl);
        _http = new HttpClient(new SocketsHttpHandler { AllowAutoRedirect = false })
        {
            BaseAddress = uri,
            Timeout = TimeSpan.FromSeconds(30),
        };
        if (token is not null)
            _http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);
    }

    public static Uri RequireSecure(string serverUrl)
    {
        var uri = new Uri(serverUrl.TrimEnd('/') + "/");
        if (uri.Scheme != Uri.UriSchemeHttps && !(uri.Scheme == Uri.UriSchemeHttp && uri.IsLoopback))
            throw new ArgumentException("The server address must start with https://");
        return uri;
    }

    public void Dispose() => _http.Dispose();

    public record Paired(string ConnectorId, string Token);

    private record Problem(string? Detail);

    private record JobList(List<Job> Jobs);

    public async Task<Paired> PairAsync(string code, string machine, string version, CancellationToken ct)
    {
        using var response = await _http.PostAsJsonAsync("api/connector/pair",
            new { code, machineName = machine, version }, Json.Options, ct);
        if (!response.IsSuccessStatusCode)
        {
            string? detail = null;
            try { detail = (await response.Content.ReadFromJsonAsync<Problem>(Json.Options, ct))?.Detail; }
            catch (System.Text.Json.JsonException) { }
            throw new InvalidOperationException(detail ?? $"Pairing failed (HTTP {(int)response.StatusCode})");
        }
        return (await response.Content.ReadFromJsonAsync<Paired>(Json.Options, ct))!;
    }

    private static void Check(HttpResponseMessage response)
    {
        if (response.StatusCode == HttpStatusCode.Unauthorized) throw new ConnectorRevokedException();
        response.EnsureSuccessStatusCode();
    }

    public async Task HeartbeatAsync(object status, CancellationToken ct)
    {
        using var response = await _http.PostAsJsonAsync("api/connector/heartbeat", status, Json.Options, ct);
        Check(response);
    }

    public async Task<List<Job>> JobsAsync(CancellationToken ct)
    {
        using var response = await _http.GetAsync("api/connector/jobs", ct);
        Check(response);
        return (await response.Content.ReadFromJsonAsync<JobList>(Json.Options, ct))!.Jobs;
    }

    /// <summary>Returns false if the server no longer knows the job (so it should be dropped).</summary>
    public async Task ReportAsync(string jobId, JobResult result, CancellationToken ct)
    {
        using var response = await _http.PostAsJsonAsync($"api/connector/jobs/{jobId}/result", result,
            Json.Options, ct);
        if (response.StatusCode is HttpStatusCode.NotFound or HttpStatusCode.UnprocessableEntity) return;
        Check(response);
    }

    public async Task UnpairAsync(CancellationToken ct)
    {
        using var response = await _http.PostAsync("api/connector/unpair", null, ct);
        Check(response);
    }
}
