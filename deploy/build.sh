#!/bin/sh
# Build everything on a Linux host with Docker. Nothing is installed on the host itself.
set -eu
cd "$(dirname "$0")/.."
# Connector: unit tests, Windows binaries and the Linux test console.
docker run --rm -v "$PWD/connector:/src" -v "$PWD/dist:/dist" -v unimisk-tally-nuget:/root/.nuget \
  mcr.microsoft.com/dotnet/sdk:10.0 sh -c 'sh /src/build.sh && rm -rf /dist/cli /dist/windows \
  && dotnet publish /src/src/Cli/Cli.csproj -c Release -o /dist/cli --nologo && cp -r /src/publish /dist/windows \
  && chown -R '"$(id -u):$(id -g)"' /dist && find /src -type d \( -name bin -o -name obj -o -name publish \) -prune -exec rm -rf {} +'
# Installer (unsigned test build), served by the website under /downloads/.
docker build -q -t unimisk-tally-inno -f deploy/Dockerfile.inno deploy >/dev/null
docker run --rm -v "$PWD:/work" unimisk-tally-inno sh -c \
  'wine C:\\IS\\ISCC.exe /Q "/DSource=Z:\\work\\dist\\windows" "/DServerUrl='"${PUBLIC_URL:-http://localhost:8720}"'" "/OZ:\\work\\deploy\\downloads" "Z:\\work\\connector\\installer\\UniMiskTallyConnector.iss" \
   && chown '"$(id -u):$(id -g)"' /work/deploy/downloads/*.exe'
docker build -q -t unimisk-tally-api:dev backend
docker build -q -f deploy/Dockerfile.web -t unimisk-tally-web:dev .
