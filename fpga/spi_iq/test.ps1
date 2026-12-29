# SPDX-License-Identifier: Apache-2.0
$ErrorActionPreference = 'Stop'
$bin = if ($env:VIVADO_BAT) { Split-Path $env:VIVADO_BAT } else { 'C:/AMDDesignTools/2026.1/Vivado/bin' }
$build = Join-Path $PSScriptRoot '../../build'
$rtl = Join-Path $build 'nano-spi-iq-r3/b2/rtl'
$work = New-Item (Join-Path $build 'spi-test') -ItemType Directory -Force
Push-Location $work.FullName
try {
    & "$bin/xvlog.bat" -sv "$PSScriptRoot/rx_probe_spi.v" "$PSScriptRoot/tb_probe.sv" "$PSScriptRoot/tb_probe_axi.sv" "$rtl/btle_sync2.v" "$rtl/btle_rx_axi.v"
    if ($LASTEXITCODE) { throw 'xvlog' }
    foreach ($test in 'tb_probe','tb_probe_axi') {
        & "$bin/xelab.bat" $test -s $test
        if ($LASTEXITCODE) { throw "xelab $test" }
        $output = & "$bin/xsim.bat" $test -runall
        $output
        $marker = if ($test -eq 'tb_probe') {'SPI_PROBE_PASS'} else {'SPI_AXI_PASS'}
        if ($LASTEXITCODE -or $output -notcontains $marker) { throw "xsim $test" }
    }
} finally { Pop-Location }
