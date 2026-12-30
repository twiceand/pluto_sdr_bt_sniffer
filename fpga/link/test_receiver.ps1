# SPDX-License-Identifier: Apache-2.0
param([switch]$EdgeCases, [string]$VivadoRoot = 'C:/AMDDesignTools/2026.1/Vivado')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$stage = "$root/build/nano-link-v2"
$tb = "$root/BTLE/verilog/pluto/tb"
$py = "$root/.venv/Scripts/python.exe"
$work = New-Item -ItemType Directory -Force "$root/build/link-vectors/xsim"
$src = @(Get-ChildItem "$stage/b2/rtl/*.v" | ForEach-Object FullName)
if ($src.Count -ne 15) { throw 'Stage the scan candidate first' }
& $py -B "$tb/gen_pluto_rx_vectors.py"
if ($LASTEXITCODE) { throw 'IQ generation failed' }
Copy-Item "$root/BTLE/build/tmp/pluto_rx/v01_ch*.txt" "$root/build/link-vectors/"
$options = @()
if ($EdgeCases) { $options += '--edge' }
& $py -B "$PSScriptRoot/receiver_tb.py" "$work/tb.sv" @options
if ($LASTEXITCODE) { throw 'Testbench generation failed' }
Push-Location $work.FullName
try {
    $lib = "$VivadoRoot/data/ip/xpm"
    & "$VivadoRoot/bin/xvlog.bat" -sv --work btle_xpm "$lib/xpm_cdc/hdl/xpm_cdc.sv" "$lib/xpm_memory/hdl/xpm_memory.sv" "$lib/xpm_fifo/hdl/xpm_fifo.sv"
    if ($LASTEXITCODE) { throw 'XPM compilation failed' }
    & "$VivadoRoot/bin/xvlog.bat" --define BTLE_XPM_SIM @src "$stage/sources/btle_rx_bd_wrap.v" "$tb/axi_lite_bfm.v" "$VivadoRoot/data/verilog/src/glbl.v"
    if ($LASTEXITCODE) { throw 'RTL compilation failed' }
    & "$VivadoRoot/bin/xvlog.bat" -sv "$tb/tb_iio_rx.sv"
    if ($LASTEXITCODE) { throw 'Fixed-mode TB compilation failed' }
    & "$VivadoRoot/bin/xelab.bat" -L btle_xpm -L unisims_ver -L unimacro_ver work.tb_iio_rx work.glbl -s fixed_rx
    if ($LASTEXITCODE) { throw 'Fixed-mode elaboration failed' }
    & "$VivadoRoot/bin/xsim.bat" fixed_rx -runall -log fixed.log
    if ($LASTEXITCODE -or !(Select-String fixed.log -Pattern '^PASS IIO RX: 6/6' -Quiet) -or (Select-String fixed.log -Pattern 'Fatal:|ERROR:' -Quiet)) { throw 'Fixed RX failed' }
    & "$VivadoRoot/bin/xvlog.bat" -sv tb.sv
    if ($LASTEXITCODE) { throw 'TB compilation failed' }
    & "$VivadoRoot/bin/xelab.bat" -L btle_xpm -L unisims_ver -L unimacro_ver work.tb_iio_rx work.glbl -s scan_rx
    if ($LASTEXITCODE) { throw 'Elaboration failed' }
    & "$VivadoRoot/bin/xsim.bat" scan_rx -runall -log scan.log
    if ($LASTEXITCODE -or !(Select-String scan.log -Pattern '^PASS link RX' -Quiet) -or (Select-String scan.log -Pattern 'Fatal:|ERROR:' -Quiet)) { throw 'Scan RX failed' }
} finally { Pop-Location }
