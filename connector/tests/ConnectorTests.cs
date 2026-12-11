using System.Text.Json;
using UniMisk.Tally;
using Xunit;

namespace Tests;

/// <summary>SIMULATED: Tally is replaced by an in-memory fake.</summary>
public class FakeTally : ITally
{
    public List<TallyVoucher> Vouchers = [];
    public List<TallyLedger> Ledgers = [new("Acme", "Sundry Debtors"), new("HDFC Bank", "Bank Accounts")];
    public int Imports;
    public Exception? ImportThrows;
    public bool ApplyBeforeThrowing;
    private string _marker = "";

    public Task<bool> IsRunningAsync(CancellationToken ct) => Task.FromResult(true);
    public Task<List<TallyCompany>> CompaniesAsync(CancellationToken ct) =>
        Task.FromResult(new List<TallyCompany> { new("Test Co", "g") });
    public Task<List<TallyLedger>> LedgersAsync(string company, CancellationToken ct) => Task.FromResult(Ledgers);
    public Task<List<TallyVoucher>> VouchersAsync(string c, DateOnly f, DateOnly t, CancellationToken ct) =>
        Task.FromResult(Vouchers.ToList());

    public Task<ImportResult> ImportAsync(string xml, CancellationToken ct)
    {
        Imports++;
        _marker = TallyXml.Parse(xml).Descendants("VOUCHER").First().Attribute("REMOTEID")!.Value;
        if (ImportThrows is null || ApplyBeforeThrowing)
            Vouchers.Add(new TallyVoucher(_marker, "20260401", "Receipt", "", 100.00m));
        if (ImportThrows is not null) throw ImportThrows;
        return Task.FromResult(new ImportResult(1, 0, 0, 0, null, "7"));
    }
}

public class ConnectorTests : IDisposable
{
    private const string Marker = "UTX:11111111-2222-3333-4444-555555555555";
    private readonly string _dir = Directory.CreateTempSubdirectory().FullName;
    public void Dispose() => Directory.Delete(_dir, true);

    private static VoucherData Receipt(string ledger = "Acme") => new(Marker, "Test Co", "Receipt", "2026-04-01",
        null, "Part & <payment>", "Acme",
        [new("HDFC Bank", "100.00", true, false, null),
         new(ledger, "100.00", false, true, [new("INV-1", "Agst Ref", "100.00")])]);

    private static Job JobFor(VoucherData data) => new(Guid.NewGuid().ToString(), "post_voucher",
        JsonSerializer.SerializeToElement(data, Json.Options));

    [Fact]
    public void VoucherUsesTallySignConventionAndEscapes()
    {
        var xml = TallyXml.Parse(TallyXml.VoucherImport(Receipt()));
        var entries = xml.Descendants("ALLLEDGERENTRIES.LIST").ToList();
        Assert.Equal("-100.00", entries[0].Element("AMOUNT")!.Value);
        Assert.Equal("Yes", entries[0].Element("ISDEEMEDPOSITIVE")!.Value);
        Assert.Equal("100.00", entries[1].Element("AMOUNT")!.Value);
        Assert.Equal("INV-1", entries[1].Element("BILLALLOCATIONS.LIST")!.Element("NAME")!.Value);
        Assert.Equal($"Part & <payment> [{Marker}]", xml.Descendants("NARRATION").Single().Value);
        Assert.Equal("20260401", xml.Descendants("DATE").Single().Value);
    }

    [Fact]
    public void ParsesImportErrorsAndControlCharacters()
    {
        var failed = TallyXml.ParseImport("<RESPONSE><LINEERROR>Voucher totals do not match!</LINEERROR>" +
                                          "<CREATED>0</CREATED><ERRORS>1</ERRORS></RESPONSE>");
        Assert.False(failed.Succeeded);
        Assert.Equal("Voucher totals do not match!", failed.LineError);
        var ledgers = TallyXml.ParseLedgers(
            "<ENVELOPE><LEDGER NAME=\"A\"><PARENT>&#4; Primary</PARENT></LEDGER></ENVELOPE>");
        Assert.Equal("Primary", ledgers.Single().Parent);
    }

    [Fact]
    public void NothingCreatedIsNotSuccess() =>
        Assert.False(TallyXml.ParseImport("<RESPONSE><CREATED>0</CREATED><ERRORS>0</ERRORS></RESPONSE>").Succeeded);

    [Fact]
    public async Task PostsOnceEvenWhenTheSameTransactionIsSentAgain()
    {
        var tally = new FakeTally();
        var processor = new JobProcessor(tally, new Journal(_dir));
        var first = await processor.RunAsync(JobFor(Receipt()), default);
        var second = await processor.RunAsync(JobFor(Receipt()), default);
        Assert.True(first is { Ok: true, Verified: true });
        Assert.True(second.Ok);
        Assert.Equal(1, tally.Imports);
    }

    [Fact]
    public async Task LostResponseIsConfirmedByReadingTallyNotByReposting()
    {
        var tally = new FakeTally { ImportThrows = new TallyUnknownOutcomeException("x"), ApplyBeforeThrowing = true };
        var processor = new JobProcessor(tally, new Journal(_dir));
        var job = JobFor(Receipt());
        var first = await processor.RunAsync(job, default);
        Assert.True(first is { Ok: false, Retryable: true });
        var second = await processor.RunAsync(job, default);
        Assert.True(second.Ok);
        Assert.Equal(1, tally.Imports);
    }

    [Fact]
    public async Task UnknownOutcomeThatCannotBeConfirmedIsNeverRepostedAutomatically()
    {
        var tally = new FakeTally { ImportThrows = new TallyUnknownOutcomeException("x") };
        var processor = new JobProcessor(tally, new Journal(_dir));
        var job = JobFor(Receipt());
        await processor.RunAsync(job, default);
        var second = await processor.RunAsync(job, default);
        Assert.Equal("outcome_unknown", second.ErrorCode);
        Assert.False(second.Retryable);
        Assert.Equal(1, tally.Imports);
    }

    [Fact]
    public async Task MissingLedgerIsNotPosted()
    {
        var tally = new FakeTally();
        var result = await new JobProcessor(tally, new Journal(_dir)).RunAsync(JobFor(Receipt("Nobody")), default);
        Assert.Equal("ledger_missing", result.ErrorCode);
        Assert.Equal(0, tally.Imports);
    }

    [Theory]
    [InlineData("http://example.com", false)]
    [InlineData("https://example.com", true)]
    [InlineData("http://localhost:8720", true)]
    [InlineData("http://127.0.0.1:8720", true)]
    public void ServerMustBeHttpsUnlessLocal(string url, bool allowed)
    {
        if (allowed) Backend.RequireSecure(url);
        else Assert.Throws<ArgumentException>(() => Backend.RequireSecure(url));
    }
}
