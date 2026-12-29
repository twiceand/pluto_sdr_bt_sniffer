# SPDX-License-Identifier: Apache-2.0
# Offline only. The hardware is neither opened nor programmed.
[CmdletBinding()]
param(
    [switch]$SkipRtl,
    [string]$VivadoRoot = 'C:\AMDDesignTools\2026.1\Vivado',
    [string]$Tshark = 'C:\Program Files\Wireshark\tshark.exe'
)
$ErrorActionPreference = 'Stop'
$py = "$PSScriptRoot\.venv\Scripts\python.exe"
$tb = "$PSScriptRoot\BTLE\verilog\pluto\tb"
$rx = "$PSScriptRoot\BTLE\build\tmp\pluto_rx"
$work = Join-Path $PSScriptRoot ('build\check-' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $work | Out-Null
Push-Location $PSScriptRoot
try {
    & $py -B doctor.py --offline
    if ($LASTEXITCODE) { throw 'Host dependency check failed' }
    & $py -B -m unittest discover -s tests
    if ($LASTEXITCODE) { throw 'Python tests failed' }
    & $py -B BTLE/fpga/pluto/verify_candidate.py --inputs-only
    if ($LASTEXITCODE) { throw 'Routed design provenance check failed' }
    if (-not $SkipRtl) {
        & "$tb\run_capture_xsim.ps1" -VivadoRoot $VivadoRoot -Python $py
        & "$tb\run_parallel_xsim.ps1" -VivadoRoot $VivadoRoot -Python $py
        & "$tb\run_iio_xsim.ps1" -VivadoRoot $VivadoRoot -Python $py
        $slots = "$rx\iio_xsim\slots.txt"
    } else {
        $rx = "$PSScriptRoot\examples"
        $slots = "$rx\slots.txt"
    }
    & $py -B scripts/check_slots.py $slots "$work\iio.pcap"
    if ($LASTEXITCODE) { throw 'Native slot check failed' }
    $channels = @(& $Tshark -r "$work\iio.pcap" -Y "btle.crc == 0x17be6c" -T fields -e btle_rf.channel)
    if ($LASTEXITCODE -or ($channels -join ',') -ne '0,0,12,12,39,39') {
        throw 'Unexpected IIO packet contents in TShark'
    }
    foreach ($case in 'capture','parallel') {
        $file = "$work\$case.pcap"
        & $py -B -m host.capture --ndjson "$rx\$case.ndjson" -o $file
        if ($LASTEXITCODE) { throw "Failed to convert $case" }
        $frames = @(& $Tshark -r $file -T fields -e frame.time_epoch -e btle_rf.channel -e btle.advertising_address -e btle.crc -e btle.advertising_header.pdu_type -e btcommon.eir_ad.entry.device_name)
        if ($LASTEXITCODE -or $frames.Count -ne 3) { throw "Expected three packets: $case" }
        $rf = @('0','12','39')
        $times = @()
        foreach ($index in 0..2) {
            $fields = $frames[$index].Split([char]9)
            if ($fields.Count -ne 6 -or $fields[1] -ne $rf[$index] -or
                $fields[2] -ne '01:02:03:04:05:06' -or $fields[3] -ne '0x17be6c' -or
                $fields[4] -ne '0x02' -or $fields[5] -ne 'SDR/Bluetooth/Low/Energy') {
                throw "Bad TShark frame: $($frames[$index])"
            }
            $times += $fields[0]
        }
        $uniqueCount = @($times | Sort-Object -Unique).Count
        if (($case -eq 'parallel' -and $uniqueCount -ne 1) -or
            ($case -eq 'capture' -and $uniqueCount -ne 3)) { throw 'Unexpected timestamp relationship' }
        $frames | Set-Content "$work\$case.tsv" -Encoding utf8
    }
    & $py -B scripts/check_iio.py build/pluto-iio
    if ($LASTEXITCODE) { throw 'IIO firmware check failed' }
    Write-Host "PASS offline checks. Results at $work"
} finally {
    Pop-Location
}
