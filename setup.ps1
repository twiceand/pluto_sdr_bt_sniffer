# SPDX-License-Identifier: Apache-2.0
# Per-project Windows x64 installation. No admin rights or driver changes.
[CmdletBinding()]
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$venv = Join-Path $PSScriptRoot '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$iio = Join-Path $venv 'iio'
$archive = Join-Path $iio 'Windows.zip'
$url = 'https://github.com/analogdevicesinc/libiio/releases/download/v0.26/Windows.zip'
$sha256 = '4AD4A8C6B3F7145922C122DCFC51D693F0D3F9A0054FB2228814CE58C538A6CA'

if (-not (Test-Path $py)) {
    & $Python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create the Python virtual environment.' }
}
& $py -c "import platform,sys; sys.exit(not (sys.platform == 'win32' and sys.version_info[:2] == (3,12) and platform.machine() == 'AMD64' and sys.maxsize > 2**32))"
if ($LASTEXITCODE -ne 0) { throw 'Use 64-bit Python 3.12 on Windows x64.' }
if (Select-String -Path "$venv\pyvenv.cfg" -Pattern '^include-system-site-packages = true' -Quiet) {
    throw 'This .venv uses global packages. Use an isolated project environment.'
}
& $py -m pip install --disable-pip-version-check --only-binary=:all: -r "$PSScriptRoot\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
& $py -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Python dependency check failed.' }

New-Item -ItemType Directory -Force -Path $iio | Out-Null
if (-not (Test-Path $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $sha256) {
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
}
if ((Get-FileHash -LiteralPath $archive).Hash -ne $sha256) {
    throw 'Unexpected Windows.zip SHA256. Do not use this archive.'
}
& tar.exe -xf $archive -C $iio Windows-VS-2019-x64
if ($LASTEXITCODE -ne 0) { throw 'libiio extraction failed.' }
& $py -B "$PSScriptRoot\doctor.py" --offline
if ($LASTEXITCODE -ne 0) { throw 'Pluto host environment check failed.' }
& $py -B -m unittest discover -s "$PSScriptRoot\tests" -v
if ($LASTEXITCODE -ne 0) { throw 'Offline tests failed.' }
Write-Host 'Ready. Run: . .\activate.ps1'
