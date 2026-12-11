using System.Globalization;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace UniMisk.Tally;

/// <summary>Builds and parses Tally XML. Only the operations listed here can ever be sent to Tally.</summary>
public static partial class TallyXml
{
    private static XElement E(string name, params object?[] content) => new(name, content);

    private static XElement Variables(string? company, params XElement[] extra) => E("STATICVARIABLES",
        E("SVEXPORTFORMAT", "$$SysName:XML"),
        company is null ? null : E("SVCURRENTCOMPANY", company),
        extra);

    private static string Collection(string id, string type, string? company, params string[] methods) =>
        E("ENVELOPE",
            E("HEADER", E("VERSION", "1"), E("TALLYREQUEST", "Export"), E("TYPE", "Collection"), E("ID", id)),
            E("BODY", E("DESC",
                Variables(company),
                E("TDL", E("TDLMESSAGE",
                    E("COLLECTION", new XAttribute("NAME", id), new XAttribute("ISMODIFY", "No"),
                        E("TYPE", type), methods.Select(m => E("NATIVEMETHOD", m))))))))
            .ToString(SaveOptions.DisableFormatting);

    public static string CompaniesRequest() => Collection("UTXCompanies", "Company", null, "Name", "GUID");

    public static string LedgersRequest(string company) => Collection("UTXLedgers", "Ledger", company, "Name", "Parent");

    public static string DayBookRequest(string company, DateOnly from, DateOnly to) =>
        E("ENVELOPE",
            E("HEADER", E("VERSION", "1"), E("TALLYREQUEST", "Export"), E("TYPE", "Data"), E("ID", "DayBook")),
            E("BODY", E("DESC", Variables(company,
                new XElement("SVFROMDATE", new XAttribute("TYPE", "Date"), Date(from)),
                new XElement("SVTODATE", new XAttribute("TYPE", "Date"), Date(to))))))
            .ToString(SaveOptions.DisableFormatting);

    private static string Import(string report, string company, XElement item) =>
        E("ENVELOPE",
            E("HEADER", E("TALLYREQUEST", "Import Data")),
            E("BODY", E("IMPORTDATA",
                E("REQUESTDESC", E("REPORTNAME", report),
                    E("STATICVARIABLES", E("SVCURRENTCOMPANY", company))),
                E("REQUESTDATA", E("TALLYMESSAGE", item)))))
            .ToString(SaveOptions.DisableFormatting);

    public static string LedgerImport(LedgerData d, bool alter)
    {
        var ledger = new XElement("LEDGER", new XAttribute("NAME", d.Name),
            new XAttribute("ACTION", alter ? "Alter" : "Create"),
            E("NAME", d.Name), E("PARENT", d.Group));
        // Bill-wise tracking is what lets receipts and payments be allocated to invoices.
        if (!alter && d.Group is "Sundry Debtors" or "Sundry Creditors") ledger.Add(E("ISBILLWISEON", "Yes"));
        if (!string.IsNullOrEmpty(d.Gstin)) ledger.Add(E("PARTYGSTIN", d.Gstin));
        if (!string.IsNullOrEmpty(d.State)) ledger.Add(E("LEDSTATENAME", d.State));
        if (!string.IsNullOrEmpty(d.Address)) ledger.Add(E("ADDRESS.LIST", E("ADDRESS", d.Address)));
        if (!string.IsNullOrEmpty(d.Email)) ledger.Add(E("EMAIL", d.Email));
        if (!string.IsNullOrEmpty(d.Phone)) ledger.Add(E("LEDGERMOBILE", d.Phone));
        return Import("All Masters", d.Company, ledger);
    }

    /// <summary>Tally convention: debit lines are ISDEEMEDPOSITIVE=Yes with a negative amount.</summary>
    private static string Signed(string amount, bool debit) => debit ? "-" + amount : amount;

    public static string VoucherImport(VoucherData d)
    {
        var narration = string.IsNullOrWhiteSpace(d.Narration) ? $"[{d.Marker}]" : $"{d.Narration} [{d.Marker}]";
        var date = Date(DateOnly.ParseExact(d.Date, "yyyy-MM-dd", CultureInfo.InvariantCulture));
        var voucher = new XElement("VOUCHER",
            new XAttribute("REMOTEID", d.Marker),
            new XAttribute("VCHTYPE", d.VoucherType),
            new XAttribute("ACTION", "Create"),
            E("DATE", date),
            E("EFFECTIVEDATE", date),
            E("VOUCHERTYPENAME", d.VoucherType),
            string.IsNullOrEmpty(d.Number) ? null : E("VOUCHERNUMBER", d.Number),
            E("PARTYLEDGERNAME", d.Party),
            E("PERSISTEDVIEW", "Accounting Voucher View"),
            E("NARRATION", narration),
            d.Entries.Select(entry => E("ALLLEDGERENTRIES.LIST",
                E("LEDGERNAME", entry.Ledger),
                E("ISDEEMEDPOSITIVE", entry.Debit ? "Yes" : "No"),
                E("ISPARTYLEDGER", entry.IsParty ? "Yes" : "No"),
                E("AMOUNT", Signed(entry.Amount, entry.Debit)),
                (entry.Bills ?? []).Select(bill => E("BILLALLOCATIONS.LIST",
                    string.IsNullOrEmpty(bill.Name) ? null : E("NAME", bill.Name),
                    E("BILLTYPE", bill.Type),
                    E("AMOUNT", Signed(bill.Amount, entry.Debit)))))));
        return Import("Vouchers", d.Company, voucher);
    }

    private static string Date(DateOnly date) => date.ToString("yyyyMMdd", CultureInfo.InvariantCulture);

    [GeneratedRegex(@"&#(x?)([0-9A-Fa-f]+);")]
    private static partial Regex CharRef();

    [GeneratedRegex(@"[\x00-\x08\x0B\x0C\x0E-\x1F]")]
    private static partial Regex ControlChars();

    [GeneratedRegex(@"<(/?)([A-Za-z0-9_]+):")]
    private static partial Regex Prefix();

    [GeneratedRegex(@"\[(UTX:[0-9a-fA-F-]{36})\]")]
    private static partial Regex MarkerPattern();

    /// <summary>Tally can emit control characters and undeclared prefixes that a strict XML parser rejects.</summary>
    public static XElement Parse(string xml)
    {
        xml = CharRef().Replace(xml, m =>
        {
            var style = m.Groups[1].Value.Length > 0 ? NumberStyles.HexNumber : NumberStyles.Integer;
            return int.TryParse(m.Groups[2].Value, style, CultureInfo.InvariantCulture, out var code)
                   && code < 32 && code is not (9 or 10 or 13) ? "" : m.Value;
        });
        xml = ControlChars().Replace(xml, "");
        xml = Prefix().Replace(xml, "<$1$2_");
        return XElement.Parse(xml.Trim().TrimStart('﻿'));
    }

    private static string? Value(XElement root, string name) =>
        root.DescendantsAndSelf(name).FirstOrDefault()?.Value.Trim();

    private static int Number(XElement root, string name) =>
        int.TryParse(Value(root, name), out var n) ? n : 0;

    public static ImportResult ParseImport(string xml)
    {
        var root = Parse(xml);
        var error = Value(root, "LINEERROR");
        if (error is null && root.Name.LocalName == "RESPONSE" && !root.HasElements) error = root.Value.Trim();
        var id = Value(root, "LASTVCHID");
        return new ImportResult(Number(root, "CREATED"), Number(root, "ALTERED"), Number(root, "ERRORS"),
            Number(root, "EXCEPTIONS"), error, id is null or "0" ? null : id);
    }

    /// <summary>Throws if Tally answered an export with an error instead of data.</summary>
    private static XElement ParseExport(string xml)
    {
        var root = Parse(xml);
        var error = Value(root, "LINEERROR");
        if (error is not null) throw new TallyRejectedException(error);
        return root;
    }

    private static string NameOf(XElement e) =>
        (e.Attribute("NAME")?.Value ?? e.Element("NAME")?.Value ?? "").Trim();

    public static List<TallyCompany> ParseCompanies(string xml) =>
        ParseExport(xml).Descendants("COMPANY")
            .Select(c => new TallyCompany(NameOf(c), c.Element("GUID")?.Value.Trim() ?? ""))
            .Where(c => c.Name.Length > 0).DistinctBy(c => c.Name).ToList();

    public static List<TallyLedger> ParseLedgers(string xml) =>
        ParseExport(xml).Descendants("LEDGER")
            .Select(l => new TallyLedger(NameOf(l), l.Element("PARENT")?.Value.Trim() ?? ""))
            .Where(l => l.Name.Length > 0).ToList();

    public static List<TallyVoucher> ParseVouchers(string xml) =>
        ParseExport(xml).Descendants("VOUCHER").Where(v => v.Element("DATE") is not null).Select(v =>
        {
            var marker = MarkerPattern().Match(v.Element("NARRATION")?.Value ?? "");
            var debits = v.Elements()
                .Where(e => e.Name.LocalName is "ALLLEDGERENTRIES.LIST" or "LEDGERENTRIES.LIST")
                .Select(e => decimal.TryParse(e.Element("AMOUNT")?.Value.Trim(), NumberStyles.Number,
                    CultureInfo.InvariantCulture, out var a) ? a : 0)
                .Where(a => a < 0).Sum();
            return new TallyVoucher(marker.Success ? marker.Groups[1].Value : null,
                v.Element("DATE")!.Value.Trim(), v.Element("VOUCHERTYPENAME")?.Value.Trim() ?? "",
                v.Element("VOUCHERNUMBER")?.Value.Trim() ?? "", -debits);
        }).ToList();
}
