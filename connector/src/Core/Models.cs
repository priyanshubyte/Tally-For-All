using System.Text.Json;

namespace UniMisk.Tally;

public static class Json
{
    public static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };
}

public record Bill(string Name, string Type, string Amount);

public record Entry(string Ledger, string Amount, bool Debit, bool IsParty, List<Bill>? Bills);

public record VoucherData(string Marker, string Company, string VoucherType, string Date, string? Number,
    string? Narration, string Party, List<Entry> Entries);

public record LedgerData(string Marker, string Company, string Name, string Group, string? Gstin, string? State,
    string? Address, string? Email, string? Phone, bool AllowUpdate);

public record Job(string Id, string Kind, JsonElement Data);

public record JobResult(bool Ok, bool Retryable = false, bool Verified = false, string? Message = null,
    string? ErrorCode = null, string? VoucherId = null, object? Data = null);

public record TallyCompany(string Name, string Guid);

public record TallyLedger(string Name, string Parent);

/// <summary>A voucher read back from Tally. Marker is null for vouchers this platform did not create.</summary>
public record TallyVoucher(string? Marker, string Date, string Type, string Number, decimal Amount);

public record ImportResult(int Created, int Altered, int Errors, int Exceptions, string? LineError, string? LastVoucherId)
{
    public bool Succeeded => Errors == 0 && Exceptions == 0 && LineError is null && Created + Altered > 0;
}
