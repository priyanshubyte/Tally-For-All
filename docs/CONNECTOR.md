# Windows connector

C# / .NET 10, self-contained (customers do not install .NET), 64-bit Windows.

## Parts

- `UniMiskTallyService.exe` runs as the service **UniMiskTallyConnector** (account `LocalService`, delayed
  auto-start, restarts on failure). Also a command line: `pair`, `unpair`, `status`.
- `UniMiskTallyTray.exe` shows status and offers connect, disconnect and restart. It holds no secrets.
- Data: `%ProgramData%\UniMisk\TallyConnector\` — `status.json`, and `secure\` (token, job journal).

## Install

Run `UniMiskTallyConnector-Setup.exe` as administrator. Unattended:

```powershell
.\UniMiskTallyConnector-Setup.exe /VERYSILENT /SERVER=https://tally.example.com /CODE=XXXX-XXXX-XXXX
```

Manual pairing (administrator):

```powershell
& "C:\Program Files\UniMisk\TallyConnector\UniMiskTallyService.exe" pair --server https://tally.example.com --code XXXX-XXXX-XXXX
```

`--tally http://host:port` overrides detection (ports 9000, 9001, 9002, 9999 on this computer are tried).

## Build

On a Linux host with Docker, `sh deploy/build.sh` runs the unit tests, publishes the Windows binaries to
`dist/windows` and compiles the installer into `deploy/downloads/` (Inno Setup 6.4.3 under Wine).

## Behaviour

- Heartbeat about every 20 s; jobs fetched about every 3 s, only while Tally is reachable.
- One Tally request at a time.
- Server errors: retried; finished results are kept on disk until accepted.
- Several companies are supported: each job names its company, which must be open in Tally.

## Not done

Code signing, automatic updates, and **any run on a real Windows machine with real TallyPrime** (see
[TESTING.md](TESTING.md)).
