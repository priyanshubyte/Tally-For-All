using System.Globalization;
using System.Text.Json;

namespace UniMisk.Tally;

/// <summary>Executes one server job against Tally.</summary>
public class JobProcessor(ITally tally, Journal journal)
{
    public async Task<JobResult> RunAsync(Job job, CancellationToken ct)
    {
        try
        {
            return job.Kind switch
            {
                "list_ledgers" => await ListLedgers(job, ct),
                "post_ledger" => await PostLedger(job, Read<LedgerData>(job), ct),
                "post_voucher" => await PostVoucher(job, Read<VoucherData>(job), ct),
                "reconcile" => await Reconcile(job, ct),
                _ => new JobResult(false, Message: "Please update the connector", ErrorCode: "unsupported_job"),
            };
        }
        catch (TallyUnreachableException e)
        {
            return new JobResult(false, Retryable: true, Message: e.Message, ErrorCode: "tally_unreachable");
        }
        catch (TallyUnknownOutcomeException e)
        {
            // If something was being posted the journal still says so, and the next attempt checks Tally first.
            return new JobResult(false, Retryable: true, Message: e.Message, ErrorCode: "tally_timeout");
        }
        catch (TallyRejectedException e)
        {
            return new JobResult(false, Retryable: true, Message: e.Message, ErrorCode: "tally_error");
        }
        catch (Exception e) when (e is JsonException or FormatException or System.Xml.XmlException or ArgumentException)
        {
            return new JobResult(false, Message: "The connector could not read the data", ErrorCode: "bad_data");
        }
    }

    private static T Read<T>(Job job) =>
        job.Data.Deserialize<T>(Json.Options) ?? throw new JsonException("Empty job");

    private static string Text(Job job, string name) => job.Data.GetProperty(name).GetString()!;

    private async Task<bool> CompanyIsOpen(string company, CancellationToken ct) =>
        (await tally.CompaniesAsync(ct)).Any(c => c.Name == company);

    private static JobResult CompanyClosed(string company) => new(false, Retryable: true,
        Message: $"Open the company '{company}' in Tally", ErrorCode: "company_not_open");

    private async Task<JobResult> ListLedgers(Job job, CancellationToken ct)
    {
        var company = Text(job, "company");
        if (!await CompanyIsOpen(company, ct)) return CompanyClosed(company);
        var ledgers = await tally.LedgersAsync(company, ct);
        return new JobResult(true, Message: $"{ledgers.Count} ledgers read", Data: new { ledgers });
    }

    private async Task<JobResult> PostLedger(Job job, LedgerData data, CancellationToken ct)
    {
        if (!await CompanyIsOpen(data.Company, ct)) return CompanyClosed(data.Company);
        bool Matches(TallyLedger l) => string.Equals(l.Name, data.Name, StringComparison.OrdinalIgnoreCase);

        var exists = (await tally.LedgersAsync(data.Company, ct)).Any(Matches);
        if (exists && !data.AllowUpdate)
            return new JobResult(true, Verified: true, Message: "Ledger already exists in Tally; left unchanged");

        journal.Posting(job.Id);
        var result = await tally.ImportAsync(TallyXml.LedgerImport(data, alter: exists), ct);
        if (!result.Succeeded) return Rejected(result);
        var verified = (await tally.LedgersAsync(data.Company, ct)).Any(Matches);
        return new JobResult(true, Verified: verified, Message: exists ? "Ledger updated" : "Ledger created");
    }

    private async Task<JobResult> PostVoucher(Job job, VoucherData data, CancellationToken ct)
    {
        if (!await CompanyIsOpen(data.Company, ct)) return CompanyClosed(data.Company);
        var date = DateOnly.ParseExact(data.Date, "yyyy-MM-dd", CultureInfo.InvariantCulture);
        var expected = data.Entries.Where(e => e.Debit)
            .Sum(e => decimal.Parse(e.Amount, CultureInfo.InvariantCulture));

        async Task<List<TallyVoucher>> Find() => (await tally.VouchersAsync(data.Company, date, date, ct))
            .Where(v => v.Marker == data.Marker).ToList();

        var existing = await Find();
        if (existing.Count > 0)
            return new JobResult(true, Verified: existing.Count == 1 && existing[0].Amount == expected,
                Message: "Already in Tally; not posted again");

        if (journal.WasPosting(job.Id))
            return new JobResult(false,
                Message: "It is not certain whether Tally received this. Check Tally, then press Retry.",
                ErrorCode: "outcome_unknown");

        var ledgers = (await tally.LedgersAsync(data.Company, ct)).Select(l => l.Name)
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
        var missing = data.Entries.Select(e => e.Ledger).Where(n => !ledgers.Contains(n)).Distinct().ToList();
        if (missing.Count > 0)
            return new JobResult(false, Message: $"Ledger not found in Tally: {string.Join(", ", missing)}",
                ErrorCode: "ledger_missing");

        journal.Posting(job.Id);
        ImportResult result;
        try
        {
            result = await tally.ImportAsync(TallyXml.VoucherImport(data), ct);
        }
        catch (TallyUnreachableException)
        {
            journal.Forget(job.Id); // certainly not delivered, so safe to try again
            throw;
        }
        if (!result.Succeeded) return Rejected(result);

        var readBack = await Find();
        var ok = readBack.Count == 1 && readBack[0].Amount == expected;
        return new JobResult(true, Verified: ok, VoucherId: result.LastVoucherId,
            Message: ok ? "Posted and verified" : "Posted, but could not be verified by reading it back");
    }

    private static JobResult Rejected(ImportResult result) => new(false,
        Message: Truncate(result.LineError ?? "Tally did not accept the entry. See Tally.imp on the Tally computer."),
        ErrorCode: "tally_rejected");

    private static string Truncate(string text) => text.Length > 450 ? text[..450] : text;

    private async Task<JobResult> Reconcile(Job job, CancellationToken ct)
    {
        var company = Text(job, "company");
        if (!await CompanyIsOpen(company, ct)) return CompanyClosed(company);
        var from = DateOnly.ParseExact(Text(job, "from"), "yyyy-MM-dd", CultureInfo.InvariantCulture);
        var to = DateOnly.ParseExact(Text(job, "to"), "yyyy-MM-dd", CultureInfo.InvariantCulture);
        var vouchers = (await tally.VouchersAsync(company, from, to, ct))
            // Vouchers we did not create are only counted; their contents never leave this computer.
            .Select(v => v.Marker is null
                ? (object)new { marker = (string?)null }
                : new { marker = v.Marker, amount = v.Amount.ToString("0.00", CultureInfo.InvariantCulture) })
            .ToList();
        return new JobResult(true, Message: "Read from Tally", Data: new { vouchers });
    }
}
