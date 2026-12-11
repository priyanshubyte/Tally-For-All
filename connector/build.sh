#!/bin/sh
# Run inside mcr.microsoft.com/dotnet/sdk:10.0 with this folder mounted at /src.
set -eu
cd "$(dirname "$0")"
rm -rf publish
dotnet test tests/Tests.csproj --nologo
# Self-contained: customers do not need to install .NET.
for project in Service Tray; do
  dotnet publish "src/$project/$project.csproj" -c Release -r win-x64 --self-contained true -o publish --nologo
done
