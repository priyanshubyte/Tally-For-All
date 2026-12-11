# Dependencies and cost

No paid service or third-party integration API is used. Licences below are as commonly published; confirm before
commercial release.

| Component | Use | Licence |
|---|---|---|
| Python, FastAPI, Uvicorn, Pydantic, PyJWT, openpyxl, python-multipart | API | PSF / MIT / BSD / Apache-2.0 |
| psycopg 3 | Database driver | LGPL-3.0 (used unmodified) |
| redis-py, RQ | Queue client | MIT / BSD |
| Valkey | Queue and rate limits | BSD-3 |
| Self-hosted Supabase (Postgres, Auth, gateway, others) | Database and sign-in | Apache-2.0 / PostgreSQL / MIT; some bundled images differ |
| nginx | Web server | BSD-2 |
| React, Vite, TypeScript, swagger-ui | Web | MIT / Apache-2.0 |
| .NET 10 (+ Hosting.WindowsServices, ProtectedData) | Connector | MIT |
| xUnit, pytest, httpx, Playwright | Tests only | Apache-2.0 / MIT / BSD |
| Inno Setup 6 | Installer | Inno Setup licence; the author asks commercial users to buy a licence. **Check before release** |
| Wine | Build only | LGPL |

## Costs

| Item | Cost now | Before release |
|---|---|---|
| Software and hosting (existing own server) | none | none |
| Code-signing certificate | not bought | needed (paid) |
| Public domain and TLS | not set up | domain fee; TLS free via Let's Encrypt |
| Transactional email (verification, invites) | none | own SMTP server or a provider |
| TallyPrime | the customer's own licence | customers need TallyPrime; confirm with Tally whether your commercial model needs a partner agreement |

## Tally licensing and interfaces

- XML over HTTP is documented by Tally ([XML integration](https://help.tallysolutions.com/xml-integration/),
  [prerequisites](https://help.tallysolutions.com/pre-requisites-for-integrations/),
  [samples](https://help.tallysolutions.com/sample-xml/)).
- Native JSON arrived in TallyPrime 7.0
  ([JSON integration](https://help.tallysolutions.com/tally-prime-integration-using-json-1/)); not used here.
- No official statement was found either way on an extra licence for third-party XML integration, or on using the
  "Tally" name in a product. **Both need written confirmation from Tally.**
