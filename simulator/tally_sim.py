"""A SIMULATOR of the parts of TallyPrime's XML-over-HTTP interface that the connector uses.

It is NOT Tally. Passing tests against it says nothing definitive about real TallyPrime
behaviour. Test hooks live under /_sim/."""
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape, quoteattr

LOCK = threading.Lock()
DEFAULT_LEDGERS = {
    "Cash": "Cash-in-Hand", "HDFC Bank": "Bank Accounts", "Sales": "Sales Accounts",
    "Output CGST": "Duties & Taxes", "Output SGST": "Duties & Taxes", "Acme Traders": "Sundry Debtors",
    "Gold Suppliers": "Sundry Creditors",
}


def fresh_state():
    names = os.environ.get("SIM_COMPANIES", "Test Company (SIMULATED)").split(";")
    return {"companies": {n: {"ledgers": dict(DEFAULT_LEDGERS), "vouchers": []} for n in names},
            "drop_next_import_response": False, "next_id": 1}


STATE = fresh_state()


def text(el, tag, default=""):
    found = el.find(tag)
    return default if found is None or found.text is None else found.text.strip()


def envelope(inner: str) -> str:
    return f"<ENVELOPE><HEADER><VERSION>1</VERSION><STATUS>1</STATUS></HEADER><BODY>{inner}</BODY></ENVELOPE>"


def result(created=0, altered=0, errors=0, line_error="", last_id=0) -> str:
    error = f"<LINEERROR>{escape(line_error)}</LINEERROR>" if line_error else ""
    return (f"<RESPONSE>{error}<CREATED>{created}</CREATED><ALTERED>{altered}</ALTERED><DELETED>0</DELETED>"
            f"<LASTVCHID>{last_id}</LASTVCHID><ERRORS>{errors}</ERRORS><EXCEPTIONS>0</EXCEPTIONS></RESPONSE>")


def export_collection(root) -> str:
    collection = root.find(".//COLLECTION")
    kind = text(collection, "TYPE") if collection is not None else ""
    if kind == "Company":
        rows = "".join(f"<COMPANY NAME={quoteattr(n)}><NAME>{escape(n)}</NAME><GUID>sim-{i}</GUID></COMPANY>"
                       for i, n in enumerate(STATE["companies"], 1))
    elif kind == "Ledger":
        company = STATE["companies"].get(root.findtext(".//SVCURRENTCOMPANY"))
        if company is None:
            return result(errors=1, line_error="Could not set SVCurrentCompany")
        rows = "".join(f"<LEDGER NAME={quoteattr(n)}><PARENT>{escape(p)}</PARENT></LEDGER>"
                       for n, p in company["ledgers"].items())
    else:
        return result(errors=1, line_error="Unknown collection")
    return envelope(f"<DATA><COLLECTION>{rows}</COLLECTION></DATA>")


def export_daybook(root) -> str:
    company = STATE["companies"].get(root.findtext(".//SVCURRENTCOMPANY"))
    if company is None:
        return result(errors=1, line_error="Could not set SVCurrentCompany")
    start, end = root.findtext(".//SVFROMDATE"), root.findtext(".//SVTODATE")
    messages = "".join(f"<TALLYMESSAGE>{v['xml']}</TALLYMESSAGE>" for v in company["vouchers"]
                       if start <= v["date"] <= end)
    return (f"<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA>"
            f"<REQUESTDATA>{messages}</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")


def import_data(root) -> str:
    company = STATE["companies"].get(root.findtext(".//SVCURRENTCOMPANY"))
    if company is None:
        return result(errors=1, line_error="Could not set SVCurrentCompany")
    created = altered = 0
    for ledger in root.iter("LEDGER"):
        name = ledger.get("NAME", "")
        if name in company["ledgers"]:
            altered += 1
        else:
            created += 1
        company["ledgers"][name] = text(ledger, "PARENT")
    last_id = 0
    for voucher in root.iter("VOUCHER"):
        total = Decimal(0)
        for entry in voucher.findall("ALLLEDGERENTRIES.LIST"):
            name = text(entry, "LEDGERNAME")
            if name not in company["ledgers"]:
                return result(errors=1, line_error=f"Ledger '{name}' does not exist!")
            total += Decimal(text(entry, "AMOUNT", "0"))
        if total != 0:
            return result(errors=1, line_error="Voucher totals do not match!")
        last_id = STATE["next_id"]
        STATE["next_id"] += 1
        company["vouchers"].append({"date": text(voucher, "DATE"), "xml": ET.tostring(voucher, "unicode")})
        created += 1
    return result(created, altered, last_id=last_id)


class Handler(BaseHTTPRequestHandler):
    def reply(self, body: str, status=200, content_type="text/xml; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/_sim/state":
            with LOCK:
                summary = {n: {"ledgers": c["ledgers"], "vouchers": [v["xml"] for v in c["vouchers"]]}
                           for n, c in STATE["companies"].items()}
            return self.reply(json.dumps(summary), content_type="application/json")
        self.reply("<RESPONSE>TallyPrime Server is Running (SIMULATOR)</RESPONSE>")

    def do_POST(self):
        global STATE
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/_sim/reset":
            with LOCK:
                STATE = fresh_state()
            return self.reply("ok")
        if self.path == "/_sim/drop-next-import-response":
            STATE["drop_next_import_response"] = True
            return self.reply("ok")
        try:
            xml = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
            root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", xml))
        except (UnicodeDecodeError, ET.ParseError):
            return self.reply(result(errors=1, line_error="Invalid XML"))
        request = root.findtext("HEADER/TALLYREQUEST", "")
        with LOCK:
            if request == "Import Data":
                answer = import_data(root)
                if STATE["drop_next_import_response"]:
                    # Applied, but the caller never learns the outcome.
                    STATE["drop_next_import_response"] = False
                    self.close_connection = True
                    return
            elif root.findtext("HEADER/TYPE") == "Collection":
                answer = export_collection(root)
            elif root.findtext("HEADER/ID") == "DayBook":
                answer = export_daybook(root)
            else:
                answer = result(errors=1, line_error="Unsupported request")
        self.reply(answer)

    def log_message(self, fmt, *args):
        print(time.strftime("%H:%M:%S"), "SIM", fmt % args, flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("SIM_PORT", "9000"))), Handler).serve_forever()
