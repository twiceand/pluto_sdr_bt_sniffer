# SPDX-License-Identifier: Apache-2.0
$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (!(Test-Path $python)) { throw "Run setup.ps1 first." }
$dir = Join-Path $env:APPDATA "Wireshark\extcap"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
@"
@echo off
cd /d "$PSScriptRoot" || exit /b 1
"$python" -E -s -B -m host.extcap %*
"@ | Set-Content (Join-Path $dir "pluto_ble.bat") -Encoding Default
