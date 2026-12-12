function Get-NetAdapter { [pscustomobject]@{Status='Up'; ifIndex=7; InterfaceGuid='12345678-1234-1234-1234-123456789abc'} }
function netsh.exe {
    $global:LASTEXITCODE = 0
    ' GUID : 12345678-1234-1234-1234-123456789abc'
    if ($multipleAdapters) { ' GUID : 00000000-1111-2222-3333-444444444444' }
    ' SSID : Bench-Fixture'
}
function Read-Host { $enteredName }
function Get-CimInstance { [pscustomobject]@{DHCPEnabled=$true; DHCPServer='192.168.2.1'} }
function Find-NetRoute {
    [pscustomobject]@{InterfaceIndex=7; IPAddress='192.168.2.8'; AddressState='Preferred'}
    [pscustomobject]@{InterfaceIndex=7; NextHop='0.0.0.0'; DestinationPrefix='192.168.2.0/24'}
}
function python {
    $global:LASTEXITCODE = 0
    $queries.Add(($args -join ' '))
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
    $reports[$LiteralPath].Add($row.probe)
}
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
