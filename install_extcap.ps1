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

# Install only dedicated Pluto files. Preserve any user edits outside the
# plugin and this named profile, and back up changes on reinstall.
$ws = Join-Path $env:APPDATA 'Wireshark'
$profile = Join-Path $ws 'profiles/PlutoSDR_BLE'
$plugins = Join-Path $ws 'plugins'
$backup = Join-Path $ws ("pluto-backup/" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Force -Path $profile,$plugins | Out-Null

function Install-PlutoFile([string]$Source, [string]$Destination) {
    if (Test-Path -LiteralPath $Destination) {
        if ((Get-FileHash -LiteralPath $Destination).Hash -eq (Get-FileHash -LiteralPath $Source).Hash) {
            return
        }
        New-Item -ItemType Directory -Force -Path $backup | Out-Null
        Copy-Item -LiteralPath $Destination -Destination $backup
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}
Install-PlutoFile "$PSScriptRoot/wireshark/pluto_ble.lua" "$plugins/pluto_ble.lua"
foreach ($name in 'preferences','recent','colorfilters','dfilter_buttons') {
    Install-PlutoFile "$PSScriptRoot/wireshark/PlutoSDR_BLE/$name" "$profile/$name"
}
Write-Host "Wireshark profile installed: $profile"
if (Test-Path -LiteralPath $backup) { Write-Host "Previous Pluto files: $backup" }
