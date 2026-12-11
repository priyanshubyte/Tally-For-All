// Browser test of the customer site and admin portal. The test itself plays the connector (SIMULATED).
import { chromium } from "playwright";

const BASE = "http://localhost";
const { ADMIN_EMAIL, ADMIN_PASSWORD, SHOTS = "/shots" } = process.env;
const errors = [];
let passed = 0;
const ok = (label) => { passed++; console.log("ok  ", label); };

const browser = await chromium.launch();

async function newPage(viewport = { width: 1280, height: 900 }) {
  const page = await (await browser.newContext({ viewport })).newPage();
  page.on("pageerror", (e) => errors.push(`page error: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()} ${m.location().url}`));
  page.on("dialog", (d) => d.accept());
  page.setDefaultTimeout(30000);
  return page;
}

// --- a minimal stand-in connector ---------------------------------------------
let connectorToken, timers = [];
const call = async (path, body) => (await fetch(`${BASE}/api/connector/${path}`, {
  method: body ? "POST" : "GET",
  headers: { "Content-Type": "application/json", ...(connectorToken && { Authorization: `Bearer ${connectorToken}` }) },
  body: body && JSON.stringify(body),
})).json();
const heartbeat = () => call("heartbeat", { version: "0.1.0", tally_reachable: true, companies: [{ name: "UI Test Co (SIMULATED)" }] });
async function work() {
  for (const job of (await call("jobs")).jobs ?? []) {
    const ledgers = [["Acme", "Sundry Debtors"], ["Sales", "Sales Accounts"], ["Output CGST", "Duties & Taxes"],
      ["Output SGST", "Duties & Taxes"], ["Output IGST", "Duties & Taxes"], ["Cash", "Cash-in-Hand"], ["HDFC", "Bank Accounts"]];
    await call(`jobs/${job.id}/result`, { ok: true, verified: true, message: "Posted and verified",
      data: job.kind === "list_ledgers" ? { ledgers: ledgers.map(([name, parent]) => ({ name, parent })) } : null });
  }
}

// --- customer journey -----------------------------------------------------------
const page = await newPage();
const button = (name) => page.getByRole("button", { name, exact: true });
const heading = (name) => page.getByRole("heading", { name, exact: true }).first().waitFor();
const next = async () => button("Continue").click();

await page.goto(BASE);
await page.getByRole("link", { name: "Create account" }).waitFor();
await page.screenshot({ path: `${SHOTS}/landing.png`, fullPage: true });
ok("landing page");

await page.getByRole("link", { name: "Create account" }).click();
await page.getByLabel("Email").fill(`ui-${Date.now()}@test.local`);
await page.getByLabel("Password").fill(`ui-${Math.random().toString(36).slice(2)}-pass`);
await button("Register").click();
await page.getByLabel("Business name").fill("UI Test Traders");
await next();
ok("register and create organisation");

await heading("Set up your Tally connection");
const [download] = await Promise.all([page.waitForEvent("download"), button("Download connector").click()]);
const code = download.suggestedFilename().match(/Setup-([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})\.exe$/)?.[1];
if (!code) throw new Error(`no code in file name: ${download.suggestedFilename()}`);
connectorToken = (await call("pair", { code, machine_name: "UI-PC", version: "0.1.0" })).token;
await heartbeat();
timers = [setInterval(heartbeat, 15000), setInterval(work, 1000)];
ok("installer download carries a one-time code that pairs");
await button("Connect").click();
ok("wizard moved on to company by itself and connected it");
const approveAll = page.getByRole("button", { name: /Approve all [1-9]/ });
await approveAll.waitFor();
await page.waitForTimeout(6000); // let the ledger list arrive and suggestions fill in
await page.screenshot({ path: `${SHOTS}/mapping.png`, fullPage: true });
await approveAll.click();
await button("Prepare test").waitFor();
ok("suggested mappings approved");
await button("Prepare test").click();
await page.getByRole("button", { name: /Approve and post/ }).click();
await page.getByText("read back from Tally and matched").waitFor();
await page.screenshot({ path: `${SHOTS}/test-step.png`, fullPage: true });
ok("test transaction needs approval, then posts");
await button("Go live").click();
await page.getByText("is live").waitFor();
ok("company activated");

const pages = [["dashboard", "Dashboard"], ["companies", "Tally companies"], ["connectors", "Connectors"],
  ["mappings", "Data and ledger mapping"], ["sync", "Synchronisation"], ["transactions", "Transaction history"],
  ["failed", "Failed transactions"], ["marketplace", "Integrations"], ["api-keys", "API credentials"],
  ["webhooks", "Webhooks"], ["docs", "Developer documentation"], ["team", "Team and permissions"],
  ["subscription", "Subscription"], ["settings", "Settings and support"]];
for (const [route, title] of pages) {
  await page.goto(`${BASE}/#/${route}`);
  await heading(title);
  await page.waitForTimeout(700);
  if (await page.locator(".alert.bad").count()) errors.push(`${route}: ${await page.locator(".alert.bad").first().textContent()}`);
  if (["dashboard", "marketplace", "transactions"].includes(route))
    await page.screenshot({ path: `${SHOTS}/${route}.png`, fullPage: true });
  ok(`page ${route}`);
}

await page.goto(`${BASE}/#/upload`);
await page.getByRole("button", { name: /Money received/ }).click();
await page.locator('input[type="file"]').setInputFiles({ name: "r.csv", mimeType: "text/csv",
  buffer: Buffer.from("Bill No,Date,Customer Name,Amount\nUI-R1,01/04/2026,Acme,\"1,005\"\n") });
await button("Preview").click();
await page.getByText("1 of 1 rows are ready.").waitFor();
await page.screenshot({ path: `${SHOTS}/upload.png`, fullPage: true });
await button("Send 1 to Tally").click();
await page.getByText("1 of 1 rows accepted.").waitFor();
ok("CSV import through the browser");

await page.setViewportSize({ width: 390, height: 800 });
await page.goto(`${BASE}/#/dashboard`);
await heading("Dashboard");
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
if (overflow > 1) errors.push(`mobile dashboard overflows by ${overflow}px`);
await page.screenshot({ path: `${SHOTS}/mobile.png` });
ok("mobile layout");

await page.goto(`${BASE}/admin/`);
await page.getByText("This account has no administrator access.").waitFor();
ok("customer is refused by the admin portal");

// --- admin portal ----------------------------------------------------------------
const admin = await newPage();
await admin.goto(`${BASE}/admin/`);
await admin.getByLabel("Email").fill(ADMIN_EMAIL);
await admin.getByLabel("Password").fill(ADMIN_PASSWORD);
await admin.getByRole("button", { name: "Sign in" }).click();
for (const [tab, title] of [["Health", "System health"], ["Customers", "Customers and organisations"],
  ["Connectors", "Connectors"], ["Failures", "Failed transactions"], ["Support", "Customer support"], ["Audit", "Audit log"]]) {
  await admin.getByRole("link", { name: tab, exact: true }).click();
  await admin.getByRole("heading", { name: title, exact: true }).waitFor();
  await admin.waitForTimeout(700);
  if (tab === "Health") await admin.screenshot({ path: `${SHOTS}/admin.png`, fullPage: true });
  ok(`admin ${tab}`);
}

timers.forEach(clearInterval);
await browser.close();
// The refusal above is an expected 404 from /api/admin.
const unexpected = errors.filter((e) => !(e.includes("404") && e.includes("/api/admin")));
if (unexpected.length) { console.log(unexpected.join("\n")); process.exit(1); }
console.log(`\nBrowser run: ${passed} checks passed`);
