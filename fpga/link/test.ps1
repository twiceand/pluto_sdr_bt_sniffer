# SPDX-License-Identifier: Apache-2.0
param([string]$Name = '*')
$ErrorActionPreference = 'Stop'
$bin = if ($env:VIVADO_BAT) { Split-Path $env:VIVADO_BAT } else { 'C:/AMDDesignTools/2026.1/Vivado/bin' }
$work = New-Item "$PSScriptRoot/../../build/link-sim" -ItemType Directory -Force
$files = @((Get-ChildItem "$PSScriptRoot/rtl/*.v").FullName)
$files += "$PSScriptRoot/../scan/rtl/rx_lock.v"
$tests = @(Get-ChildItem "$PSScriptRoot/tb/tb_$Name.sv")
if (!$tests) { throw 'Missing testbench' }
Push-Location $work.FullName
try {
    & "$PSScriptRoot/../../.venv/Scripts/python.exe" -B "$PSScriptRoot/vectors.py"
    if ($LASTEXITCODE) { throw 'vector generation' }
    & "$bin/xvlog.bat" -sv @files @($tests.FullName) *> compile.log
    if ($LASTEXITCODE) { Get-Content compile.log -Tail 20; throw 'xvlog failed' }
    foreach ($test in $tests.BaseName) {
        & "$bin/xelab.bat" $test -s $test *> "$test.elab.log"
        if ($LASTEXITCODE) { Get-Content "$test.elab.log" -Tail 15; throw "xelab $test" }
        & "$bin/xsim.bat" $test -runall *> "$test.run.log"
        $log = Get-Content "$test.run.log"
        if ($LASTEXITCODE -or $log -notcontains "PASS $test" -or ($log -match 'Fatal:|ERROR:')) {
            $log | Select-Object -Last 14
            throw "xsim $test"
        }
        Write-Host "PASS $test"
    }
} finally { Pop-Location }
