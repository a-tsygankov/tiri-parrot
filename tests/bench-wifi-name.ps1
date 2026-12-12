function Get-NetAdapter { [pscustomobject]@{Status='Up'; ifIndex=7; InterfaceGuid='12345678-1234-1234-1234-123456789abc'} }
function netsh.exe {
    $global:LASTEXITCODE = 0
    ' Name : Primary'
    ' GUID : 00000000-1111-2222-3333-444444444444'
    ' SSID : Bench-Fixture'
    ' Name : USB'
    ' GUID : 12345678-1234-1234-1234-123456789abc'
    if ($multipleAdapters) { ' GUID : 00000000-1111-2222-3333-444444444444' }
    if ($fault -ne 'missing-ssid') { ' SSID : Bench-Fixture' }
}
function Read-Host { $enteredName }
function Get-CimInstance { [pscustomobject]@{DHCPEnabled=$true; DHCPServer='192.168.2.1'} }
function Find-NetRoute {
    [pscustomobject]@{InterfaceIndex=7; IPAddress='192.168.2.8'; AddressState='Preferred'}
    $routeIndex = if ($fault -eq 'route-change' -and $queries.Count -gt 0) { 8 } else { 7 }
    [pscustomobject]@{InterfaceIndex=$routeIndex; NextHop='0.0.0.0'; DestinationPrefix='192.168.2.0/24'}
}
function python {
    $global:LASTEXITCODE = 0
    $queries.Add(($args -join ' '))
    if ($fault -eq 'settings-error' -and $args -contains '--settings') {
        $global:LASTEXITCODE = 1
        return '{"fixture":true,"error":"TimeoutError"}'
    }
    '{"fixture":true}'
}
# Capture fixture reports in memory so they cannot enter the operator's report directory.
function Add-Content {
    param($LiteralPath, $Value, $Encoding)
    if (-not $reports.ContainsKey($LiteralPath)) {
        $reports[$LiteralPath] = New-Object 'System.Collections.Generic.List[string]'
    }
    $row = ConvertFrom-Json $Value
    if ($row.result.fixture -ne $true) { throw 'Missing fixture result' }
    if ($fault -eq 'settings-error' -and $row.probe -eq 'settings' -and $row.result.error -ne 'TimeoutError') {
        throw 'Settings error missing from saved fixture'
    }
    $reports[$LiteralPath].Add($row.probe)
}
$fault = 'none'
$reports = @{}
$ErrorActionPreference = 'Stop'
$queries = New-Object 'System.Collections.Generic.List[string]'
$wrapper = Join-Path $PSScriptRoot '../scripts/bench-wifi.ps1'
$multipleAdapters = $false
foreach ($enteredName in '', 'bench-fixture') {
    try { & $wrapper -Live; throw 'Unexpected acceptance' }
    catch { if ($_.Exception.Message -notmatch 'Enter the exact|could not be verified') { throw } }
    if ($queries.Count) { throw 'Probe attempted before matching the network name' }
}
$enteredName = 'Bench-Fixture'
$multipleAdapters = $true
try { & $wrapper -Live; throw 'Unexpected ambiguous network acceptance' }
catch { if ($_.Exception.Message -notmatch 'could not be verified') { throw } }
if ($queries.Count) { throw 'Probe attempted on ambiguous adapter output' }
$multipleAdapters = $false
$fault = 'missing-ssid'
try { & $wrapper -Live; throw 'Accepted SSID from another interface' }
catch { if ($_.Exception.Message -notmatch 'could not be verified') { throw } }
if ($queries.Count) { throw 'Probe attempted without selected SSID' }
$fault = 'none'
& $wrapper -Live
if ($queries.Count -ne 2 -or $queries[0] -ne '-m tiri_parrot.diagnostics --live --bind 192.168.2.8 --robot 192.168.2.1 --seconds 3' -or $queries[1] -ne ($queries[0] + ' --settings')) {
    throw 'Expected the state and settings queries on the verified adapter'
}
'Custom SSID checks passed'

foreach ($mode in 'state', 'settings') {
    $queries.Clear()
    & $wrapper -Live -ProbeMode $mode
    $expected = '-m tiri_parrot.diagnostics --live --bind 192.168.2.8 --robot 192.168.2.1 --seconds 3'
    if ($mode -eq 'settings') { $expected += ' --settings' }
    if ($queries.Count -ne 1 -or $queries[0] -ne $expected) {
        throw "Unexpected query sequence for $mode"
    }
}
'Single-probe checks passed'
$sequences = @($reports.Values | ForEach-Object { $_ -join ',' } | Sort-Object)
if (($sequences -join ';') -ne 'settings;state;state,settings') {
    throw 'Unexpected fixture report grouping'
}
'Fixture report isolation checks passed'

foreach ($fault in 'route-change', 'settings-error') {
    $queries.Clear()
    $reports.Clear()
    $expectedError = if ($fault -eq 'route-change') { 'direct route' } else { 'settings failed' }
    $expectedProbes = if ($fault -eq 'route-change') { 'state' } else { 'state,settings' }
    try { & $wrapper -Live; throw 'Expected supervised run to stop' }
    catch { if ($_.Exception.Message -notmatch $expectedError) { throw } }
    $savedProbes = $reports.Values | ForEach-Object { $_ -join ',' }
    if ($reports.Count -ne 1 -or $savedProbes -ne $expectedProbes -or
        $queries.Count -ne $expectedProbes.Split(',').Length) {
        throw "Unexpected report or query count after $fault"
    }
}
'Interrupted bench report checks passed'
