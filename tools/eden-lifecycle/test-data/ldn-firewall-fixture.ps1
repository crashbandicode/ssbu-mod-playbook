# Test-only NetSecurity functions backed by a private JSON inventory. No system policy calls.
$testState = Get-Content -Raw -LiteralPath $testStatePath | ConvertFrom-Json -AsHashtable
function Save-TestState { $testState | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $testStatePath }
class TestFirewallPolicy {
    [bool] FirewallEnabled([int]$id) { return $true }
    [int] DefaultInboundAction([int]$id) { return 0 }
    [bool] BlockAllInboundTraffic([int]$id) { return $false }
}
function New-Object { param($ComObject) [TestFirewallPolicy]::new() }
function Get-NetAdapter {
    [pscustomobject]@{InterfaceAlias='Wi-Fi'; Status='Up'; NdisPhysicalMedium=9; InterfaceIndex=4}
}
function Get-NetConnectionProfile { param($InterfaceIndex) [pscustomobject]@{NetworkCategory=$testState.profile} }
function Get-NetIPAddress {
    param($InterfaceIndex,$AddressFamily)
    [pscustomobject]@{IPAddress='192.168.0.205'; PrefixLength=24}
}
function Get-NetFirewallProfile { param($PolicyStore,$Name) [pscustomobject]@{AllowLocalFirewallRules='True'; AllowInboundRules='True'} }
function Get-NetFirewallRule {
    param($PolicyStore,$Name,[Parameter(ValueFromPipeline)]$Filter)
    process {
        foreach ($r in $testState.rules.Values) {
            if ((!$Name -or $r.Name -eq $Name) -and (!$Filter -or $r.Name -eq $Filter.Name)) { [pscustomobject]$r }
        }
    }
}
function Get-NetFirewallApplicationFilter {
    param($PolicyStore,[Parameter(ValueFromPipeline)]$Rule)
    process {
        if ($Rule) { [pscustomobject]@{Name=$Rule.Name; Program=$Rule.Program} }
        else { foreach ($r in $testState.rules.Values) { [pscustomobject]@{Name=$r.Name; Program=$r.Program} } }
    }
}
function Get-NetFirewallPortFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process { [pscustomobject]@{Protocol=$Rule.Protocol; LocalPort=$Rule.LocalPort; RemotePort='Any'} }
}
function Get-NetFirewallAddressFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process { [pscustomobject]@{LocalAddress='Any'; RemoteAddress=$Rule.RemoteAddress} }
}
function Get-NetFirewallInterfaceFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process { [pscustomobject]@{InterfaceAlias=$Rule.InterfaceAlias} }
}
function Get-NetFirewallServiceFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process { [pscustomobject]@{Service='Any'} }
}
function Get-NetFirewallInterfaceTypeFilter {
    param([Parameter(ValueFromPipeline)]$Rule)
    process { [pscustomobject]@{InterfaceType='Any'} }
}
function New-NetFirewallRule {
    param($PolicyStore,$Name,$DisplayName,$Group,$Program,$Direction,$Action,$EdgeTraversalPolicy,$Profile,$InterfaceAlias,
          $Protocol,$LocalPort,$RemoteAddress,$Enabled)
    if ($PolicyStore -and $PolicyStore -ne 'PersistentStore') { throw 'Unexpected policy store' }
    if ($testState.rules.Contains($Name)) { throw 'Rule collision' }
    if ($testState.failPort -eq $LocalPort -and $Protocol -eq 'TCP') { throw 'Injected partial create' }
    $testState.rules[$Name] = @{} + $PSBoundParameters
    if (!$Enabled) { $testState.rules[$Name].Enabled = 'True' }
    Save-TestState
}
function Remove-NetFirewallRule {
    param($PolicyStore,$Name)
    if ($PolicyStore -ne 'PersistentStore' -or !$testState.rules.Contains($Name)) { throw 'Foreign removal' }
    $testState.rules.Remove($Name)
    Save-TestState
}
