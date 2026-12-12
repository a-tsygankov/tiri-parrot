[CmdletBinding()]
param(
    [switch]$Live,
    [string]$AdapterName = 'Wi-Fi',
    [string]$RobotIp,
    [ValidateSet("both", "state", "settings")]
    [string]$ProbeMode = "both"
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-BenchEndpoints {
    $adapter = Get-NetAdapter -Name $AdapterName
    if (@($adapter).Count -ne 1 -or $adapter.Status -ne 'Up') {
        throw 'Select one connected Wi-Fi adapter.'
    }
    $wlan = netsh.exe wlan show interfaces
    $status = $LASTEXITCODE
    $guid = ([guid]$adapter.InterfaceGuid).ToString()
    # Windows lists every WLAN interface. Keep SSIDs within their adapter records.
    $records = @(($wlan -join "`n") -split '(?m)^[ \t]*Name[ \t]*:' | Select-Object -Skip 1)
    $selected = @($records | Where-Object {
        $ids = @($_ -split "`n" | Select-String '^\s*GUID\s*:\s*(\S+)\s*$')
        $ids.Count -eq 1 -and $ids[0].Matches[0].Groups[1].Value -ieq $guid
    })
    $ssidLine = @($selected -split "`n" | Select-String '^\s*SSID\s*:\s*(.+?)\s*$')
    if ($status -ne 0 -or $selected.Count -ne 1 -or $ssidLine.Count -ne 1 -or
        $ssidLine[0].Matches[0].Groups[1].Value -cne $expectedSsid) {
        throw 'The current Wi-Fi SSID could not be verified against the name you entered.'
    }
    $index = $adapter.ifIndex
    $target = $RobotIp
    if (-not $target) {
        $config = Get-CimInstance Win32_NetworkAdapterConfiguration -Filter "InterfaceIndex=$index AND IPEnabled=TRUE"
        if (-not $config -or -not $config.DHCPEnabled -or -not $config.DHCPServer) {
            throw 'No DHCP server address on this adapter. Use -RobotIp only with a separately verified robot IPv4 address.'
        }
        $target = $config.DHCPServer
    }
    $parsed = $null
    if (-not [ipaddress]::TryParse($target, [ref]$parsed) -or
        $parsed.AddressFamily -ne 'InterNetwork' -or $parsed.IPAddressToString -ne $target) {
        throw 'Expected a full dotted-decimal robot IPv4 address.'
    }
    $rows = @(Find-NetRoute -RemoteIPAddress $target)
    $route = @($rows | Where-Object { $_.PSObject.Properties['NextHop'] })
    $source = @($rows | Where-Object { $_.PSObject.Properties['IPAddress'] })
    if ($route.Count -ne 1 -or $source.Count -ne 1 -or
        $route[0].InterfaceIndex -ne $index -or $source[0].InterfaceIndex -ne $index -or
        $route[0].NextHop -ne '0.0.0.0' -or $route[0].DestinationPrefix -eq '0.0.0.0/0' -or
        $source[0].AddressState -ne 'Preferred' -or $source[0].IPAddress -eq $target) {
        throw 'Windows did not select a direct route and preferred source address on the robot adapter.'
    }
    return @{ Bind = $source[0].IPAddress; Robot = $target }
}

Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (-not $Live) {
        python -m tiri_parrot.diagnostics
        if ($LASTEXITCODE) { throw 'Python dry run failed.' }
        return
    }

    $expectedSsid = (Read-Host 'Type the exact robot SSID you selected in Windows').Trim()
    if ([string]::IsNullOrWhiteSpace($expectedSsid)) {
        throw 'Enter the exact Wi-Fi name of your robot.'
    }
    $folder = New-Item -ItemType Directory -Force -Path local
    $report = Join-Path $folder.FullName ("bench-{0}.jsonl" -f [guid]::NewGuid())
    $probes = if ($ProbeMode -eq 'both') { 'state', 'settings' } else { $ProbeMode }
    foreach ($probe in $probes) {
        $peer = Get-BenchEndpoints
        $arguments = @('-m', 'tiri_parrot.diagnostics', '--live', '--bind', $peer.Bind,
                       '--robot', $peer.Robot, '--seconds', '3')
        if ($probe -eq 'settings') { $arguments += '--settings' }
        $response = python @arguments
        $status = $LASTEXITCODE
        if (-not $response) { throw "No diagnostic report for $probe. Stop here." }
        $entry = [ordered]@{probe=$probe; result=($response | ConvertFrom-Json)}
        $line = $entry | ConvertTo-Json -Compress
        Add-Content -LiteralPath $report -Value $line -Encoding UTF8
        Write-Output $line
        Write-Host "Local report: $report"
        if ($status) { throw "$probe failed. Stop here and reconnect to home Wi-Fi." }
    }
}
finally {
    Pop-Location
}
