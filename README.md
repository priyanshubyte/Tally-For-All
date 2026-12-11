# UniMisk Tally Connect

Universal, multi-tenant bridge between TallyPrime and other applications: one Windows connector, a REST API,
CSV/Excel import and webhooks, with explicit ledger mapping and duplicate protection.

> **Development build.** Tested only against a Tally **simulator**; never run against real TallyPrime or on a real
> Windows install. Do not use with live accounting data. See [docs/STATUS.md](docs/STATUS.md).

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, flow, database |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Coolify instance, access, production plan, backup |
| [docs/ONBOARDING.md](docs/ONBOARDING.md) | Customer instructions |
| [docs/API.md](docs/API.md) | REST API, webhooks, examples |
| [docs/CONNECTOR.md](docs/CONNECTOR.md) | Install, build, behaviour |
| [docs/SECURITY.md](docs/SECURITY.md) | Controls and gaps |
| [docs/TESTING.md](docs/TESTING.md) | How to test, results, real-Tally checklist |
| [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) | Licences, costs, Tally interfaces |
| [docs/STATUS.md](docs/STATUS.md) | Done, pending, blocked |

## Quick start (Linux with Docker)

```bash
sh deploy/build.sh
sh deploy/test.sh
```

The test site is then on `http://127.0.0.1:8725`, with the simulator as Tally.
