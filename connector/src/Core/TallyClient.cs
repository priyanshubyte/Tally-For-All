using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text;

namespace UniMisk.Tally;

/// <summary>Tally could not be reached; the request was certainly not delivered.</summary>
public class TallyUnreachableException(string message) : Exception(message);

/// <summary>The request may or may not have been processed by Tally.</summary>
public class TallyUnknownOutcomeException(string message) : Exception(message);

public class TallyRejectedException(string message) : Exception(message);

public interface ITally
{
    Task<bool> IsRunningAsync(CancellationToken ct);
    Task<List<TallyCompany>> CompaniesAsync(CancellationToken ct);
    Task<List<TallyLedger>> LedgersAsync(string company, CancellationToken ct);
    Task<List<TallyVoucher>> VouchersAsync(string company, DateOnly from, DateOnly to, CancellationToken ct);
    Task<ImportResult> ImportAsync(string xml, CancellationToken ct);
}

/// <summary>Talks to TallyPrime's HTTP server. Requests are serialised: Tally handles one at a time.</summary>
public sealed class TallyClient : ITally, IDisposable
{
    private readonly HttpClient _http;
    private readonly SemaphoreSlim _gate = new(1, 1);

    public TallyClient(string url) =>
        _http = new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false })
        {
            BaseAddress = new Uri(url),
            Timeout = TimeSpan.FromSeconds(60),
        };

    public void Dispose() => _http.Dispose();

    /// <summary>Find a local Tally by asking each likely port for its banner. No company data is read.</summary>
    public static async Task<string?> DetectAsync(CancellationToken ct = default)
    {
        foreach (var port in new[] { 9000, 9001, 9002, 9999 })
        {
            var url = $"http://127.0.0.1:{port}";
            using var client = new TallyClient(url);
            if (await client.IsRunningAsync(ct)) return url;
        }
        return null;
    }

    public async Task<bool> IsRunningAsync(CancellationToken ct)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
            timeout.CancelAfter(TimeSpan.FromSeconds(5));
            var body = await _http.GetStringAsync("/", timeout.Token);
            return body.Contains("Tally", StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException && !ct.IsCancellationRequested)
        {
            return false;
        }
    }

    private async Task<string> PostAsync(string xml, CancellationToken ct)
    {
        // Tally expects UTF-16 when names contain characters outside ASCII.
        var unicode = xml.Any(c => c > 127);
        var bytes = unicode ? Encoding.Unicode.GetPreamble().Concat(Encoding.Unicode.GetBytes(xml)).ToArray()
                            : Encoding.UTF8.GetBytes(xml);
        var content = new ByteArrayContent(bytes);
        content.Headers.ContentType = new MediaTypeHeaderValue("text/xml") { CharSet = unicode ? "utf-16" : "utf-8" };

        await _gate.WaitAsync(ct);
        try
        {
            using var response = await _http.PostAsync("/", content, ct);
            response.EnsureSuccessStatusCode();
            var raw = await response.Content.ReadAsByteArrayAsync(ct);
            return Decode(raw);
        }
        catch (HttpRequestException e) when (e.InnerException is SocketException
            { SocketErrorCode: SocketError.ConnectionRefused or SocketError.HostNotFound or SocketError.HostUnreachable })
        {
            throw new TallyUnreachableException("Tally is not running or its HTTP server is off");
        }
        catch (Exception e) when (e is HttpRequestException or IOException or OperationCanceledException
                                  && !ct.IsCancellationRequested)
        {
            throw new TallyUnknownOutcomeException("Tally did not answer in time");
        }
        finally
        {
            _gate.Release();
        }
    }

    private static string Decode(byte[] raw)
    {
        if (raw is [0xFF, 0xFE, ..]) return Encoding.Unicode.GetString(raw, 2, raw.Length - 2);
        if (raw.Length > 1 && raw[1] == 0) return Encoding.Unicode.GetString(raw);
        return Encoding.UTF8.GetString(raw);
    }

    public async Task<List<TallyCompany>> CompaniesAsync(CancellationToken ct) =>
        TallyXml.ParseCompanies(await PostAsync(TallyXml.CompaniesRequest(), ct));

    public async Task<List<TallyLedger>> LedgersAsync(string company, CancellationToken ct) =>
        TallyXml.ParseLedgers(await PostAsync(TallyXml.LedgersRequest(company), ct));

    public async Task<List<TallyVoucher>> VouchersAsync(string company, DateOnly from, DateOnly to,
        CancellationToken ct) =>
        TallyXml.ParseVouchers(await PostAsync(TallyXml.DayBookRequest(company, from, to), ct));

    public async Task<ImportResult> ImportAsync(string xml, CancellationToken ct) =>
        TallyXml.ParseImport(await PostAsync(xml, ct));
}
