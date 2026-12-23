# Starts the live simulator (docs/LIVE-SIM.md) and opens it in the browser. Never moves a real robot.
#   powershell -ExecutionPolicy Bypass -File scripts\run-sim.ps1 [-Update] [-Restart] [-Phone] [-Small] [-IntelGraphics] [more live_sim options]
# The first run makes .venv, installs the Python packages, downloads the cat models and builds the page.
# Needs Python 3.11 or newer and Node.js 22 or newer.
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$Update,     # first get the newest version from GitHub, when the checkout is on main
    [switch]$Restart,    # stop the simulator that already runs from this folder
    [switch]$Phone,      # let an iPhone on the same Wi-Fi be the camera through Safari
    [switch]$Small,      # only the small, fast model (4 MB instead of 213 MB)
    [switch]$IntelGraphics,  # run RT-DETR and RF-DETR Nano on the Intel graphics (OpenVINO)
    [switch]$SetupOnly,  # prepare everything, do not start
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

function Invoke-Step([string]$What, [scriptblock]$Step) {
    Write-Host $What
    & $Step
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}

if ($Update) {
    $branch = git branch --show-current
    if ($branch -ne "main") {
        Write-Host "Not updating: the checkout is on '$branch', not on main."
    } else {
        $before = git rev-parse HEAD
        Write-Host "Getting the newest version"
        $ErrorActionPreference = "Continue"  # git reports progress as errors
        git pull --ff-only --quiet
        $pulled = $LASTEXITCODE -eq 0
        $ErrorActionPreference = "Stop"
        if (-not $pulled) { Write-Warning "Could not update. Building the version that is here." }
        if ((git rev-parse HEAD) -ne $before) {  # this script may have changed too
            $again = @{} + $PSBoundParameters
            $again.Remove("Update") | Out-Null
            & $PSCommandPath @again
            exit $LASTEXITCODE
        }
    }
}

$python = Join-Path $Root ".venv\Scripts\python.exe"
if ($Restart) {  # before installing: a running simulator keeps package files locked
    $running = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($python) -and $_.CommandLine.Contains("tiri_parrot.live_sim") })
    foreach ($process in $running) {
        $oldPort = if ($process.CommandLine -match "--port[ =](\d+)") { $Matches[1] } else { "8770" }
        $state = (curl.exe -s -N --max-time 2 "http://127.0.0.1:$oldPort/api/state") -join ""
        if ($state -match '"recording": \{') {
            throw "The simulator is recording. Press 'Stop recording' on its page, then start this again."
        }
    }
    if ($running) { Write-Host "Stopping the simulator that was running" }
    foreach ($process in $running) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
    foreach ($process in $running) { Wait-Process -Id $process.ProcessId -Timeout 10 -ErrorAction SilentlyContinue }
}

if (-not (Test-Path $python)) {
    Invoke-Step "Making .venv" { python -m venv .venv }
}
$marker = Join-Path $Root ".venv\tiri-sim-requirements.txt"  # what was installed last
$wanted = (Get-Content requirements-vision.txt, requirements-sim.txt) -join "`n"
if (-not (Test-Path $marker) -or ((Get-Content $marker -Raw).TrimEnd() -ne $wanted.TrimEnd())) {
    Invoke-Step "Installing Python packages" { & $python -m pip install --disable-pip-version-check -q -r requirements-sim.txt }
    Set-Content -Path $marker -Value $wanted
}

if ($IntelGraphics) {
    & $python -c "import importlib.util, sys; sys.exit(importlib.util.find_spec('openvino') is None)"
    if ($LASTEXITCODE -ne 0) {
        Invoke-Step "Installing OpenVINO" { & $python -m pip install --disable-pip-version-check -q -r requirements-openvino.txt }
        & (Join-Path $Root ".venv\Scripts\opt_in_out.exe") --opt_out | Out-Null  # no usage statistics to Intel
    }
    $env:TIRI_VISION_DEVICE = "intel-graphics"
}

$models = [ordered]@{ "yolox-nano" = "yolox_nano.onnx" }
if (-not $Small) {
    $models["yolox-tiny"] = "yolox_tiny.onnx"
    $models["rtdetr"] = "rtdetr_v2_r18vd.onnx"
    $models["rfdetr-nano"] = "rfdetr_nano.onnx"
}
foreach ($name in $models.Keys) {
    if (-not (Test-Path (Join-Path "local\models" $models[$name]))) {
        Invoke-Step "Downloading the $name model" { & $python -m tiri_parrot.video fetch-model --name $name }
    }
}

Push-Location ui
try {
    $lock = "node_modules\.package-lock.json"
    if (-not (Test-Path $lock) -or (Get-Item $lock).LastWriteTime -lt (Get-Item package-lock.json).LastWriteTime) {
        Invoke-Step "Installing the page's build tools" { npm.cmd ci --no-fund --no-audit }
    }
    Invoke-Step "Building the page" { npm.cmd run build --silent }
} finally {
    Pop-Location
}
if ($SetupOnly) { Write-Host "Ready."; exit 0 }

if (-not ($Rest -match "^--port")) {  # another program may have the usual port
    $used = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
    $port = @(8770) + (8772..8789) | Where-Object { $used -notcontains $_ } | Select-Object -First 1
    if ($port -ne 8770) { Write-Host "Port 8770 is in use by another program; using $port." }
    $Rest = @($Rest | Where-Object { $_ }) + @("--port", "$port")
}

$simArgs = @("-m", "tiri_parrot.live_sim", "--open")
if ($Phone) { $simArgs += "--phone" }
if ($Rest) { $simArgs += $Rest }
& $python @simArgs
