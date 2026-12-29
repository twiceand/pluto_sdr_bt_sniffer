# SPDX-License-Identifier: Apache-2.0
# Local console only. Never pass a board password as an argument.
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '../..')
try {
    Write-Host 'Close Wireshark capture and serial clients. Power-cycle the Nano and wait for it to boot.'
    [void](Read-Host 'Press Enter when ready for the RAM-only scan test, or Ctrl+C to cancel')
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    $port = & $python -B -c "from serial.tools.list_ports import comports; ports=[p.device for p in comports() if (p.vid,p.pid)==(0x0456,0xb673)]; print(ports[0] if len(ports)==1 else '')"
    if (!$port) { throw 'Expected one Pluto NANO USB serial console.' }
    Write-Host "Nano PL scan test on $port. RAM only. Leave the serial console at the login prompt."
    & $python -B scripts/nano_spi_iq.py --scan --port $port --load
    if ($LASTEXITCODE) { throw 'RAM load failed. No IQ capture attempted.' }
    Start-Sleep -Seconds 2
    & $python -B -m host.spi_iq
    if ($LASTEXITCODE) { throw 'IQ check failed. See the error above.' }
    & $python -B -m host.scan_test
    if ($LASTEXITCODE) { throw 'Hardware scan failed. Check the status word.' }
} finally {
    Pop-Location
}
