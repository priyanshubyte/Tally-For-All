# Customer onboarding

You need: the Windows computer where TallyPrime runs, administrator rights on it, and your company open in Tally.

## Turn on Tally's connection (once)

In TallyPrime: **F1 (Help) > Settings > Connectivity > Client/Server configuration**. Set *TallyPrime acts as* to
**Both** or **Server**, port **9000**, then restart Tally. (Menu wording can differ by release.)
Never forward this port on your router: it has no password.

## Steps

1. Open the website, **Create account**, and name your organisation.
2. Press **Download connector** and open the downloaded file. Nothing needs typing: the file name carries a one-time
   code that works for one hour, so do not rename it. It is a test build, so Windows warns that the publisher is
   unknown (**More info > Run anyway**).
3. The website moves on when your computer is found. Press **Connect** on your company.
4. Check each suggested ledger and **Approve**. Nothing posts through an unapproved mapping.
5. Prepare the \u20b91.00 test invoice, **Approve and post**, then **Go live**. Delete the test voucher in Tally.
   Leave *Post automatically* off to approve each entry yourself.

To connect your own software, create a key under **API credentials**.

## If something goes wrong

| You see | Do this |
|---|---|
| Connector offline | Check the computer is on, has internet, and the service *UniMisk Tally Connector* is running |
| Tally not reachable | Open TallyPrime and check the connectivity setting above |
| Open the company 'X' in Tally | Open that company; waiting entries continue by themselves |
| Needs mapping | **Mapping** page: choose the ledger and approve |
| It is not certain whether Tally received this | Look in Tally's Day Book for the entry, then **Retry** (retry checks first) |
| Tally rejected it | Read the message; `Tally.imp` in the Tally folder has more detail |

An unlicensed (Educational) TallyPrime accepts vouchers dated only on the 1st, 2nd or last day of a month.

To disconnect: tray icon > **Disconnect this computer**, or **Connectors** on the website. Uninstalling also disconnects.
