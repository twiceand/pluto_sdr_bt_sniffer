# SPDX-License-Identifier: Apache-2.0
# Dot-source this script in the PowerShell session used for Pluto development.
if (-not (Test-Path "$PSScriptRoot\.venv\iio\Windows-VS-2019-x64\libiio.dll")) {
    throw 'Run .\setup.ps1 first.'
}
. "$PSScriptRoot\.venv\Scripts\Activate.ps1"
$env:Path = "$PSScriptRoot\.venv\iio\Windows-VS-2019-x64;$env:Path"
