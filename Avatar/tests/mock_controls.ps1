# No desktop access. Supply a fake UI Automation tree and invoke pattern.
. (Join-Path $PSScriptRoot '..\cline_controls.ps1')
$walker = [pscustomobject]@{}
$walker | Add-Member ScriptMethod GetParent {param($child) $child.Parent}
$container = @{Current=@{ClassName='bg-(--vscode-sidebar-background) flex flex-col'}}
$wrapper = @{Current=@{ClassName='flex-1 mr-[6px]'}; Parent=$container}
$script:clicks = @()

function New-FakeElement($id, $name, [switch]$button) {
    $info = @{Name=$name; IsOffscreen=$false; IsEnabled=$true;
              ControlType=[System.Windows.Automation.ControlType]::Text}
    if ($button) {
        $info.ControlType = [System.Windows.Automation.ControlType]::Button
        $info.ClassName = 'control'
    }
    $node = [pscustomobject]@{Id=$id; Cached=$info; Current=$info; Parent=$wrapper}
    $node | Add-Member ScriptMethod GetRuntimeId { @($this.Id, 2) }
    $node | Add-Member ScriptMethod GetCurrentPattern { $this }
    $node | Add-Member ScriptMethod Invoke { $script:clicks += $this.Current.Name }
    $node
}

function Get-ClinePanel($prompt) { Read-ClineFooter $elements $doc $prompt }
$doc = New-FakeElement 1 'Cline'
$heading = New-FakeElement 2 'Demo task'
$description = New-FakeElement 3 'Cline wants to execute this command:'
$command = New-FakeElement 4 'python hello_world.py'
$primary = New-FakeElement 5 'Run Command' -button
$secondary = New-FakeElement 6 'Reject' -button
$elements = @($heading, $description, $command, $primary, $secondary)
$request = @{prompt='Demo task'}
if (Get-ClinePanel 'Other task') {throw 'Wrong task accepted'}
$primary.Current.IsEnabled = $false
if (Get-ClinePanel 'Demo task') {throw 'Disabled action accepted'}
$primary.Current.IsEnabled = $true
$wrapper.Current.ClassName = 'chat'
if (Get-ClinePanel 'Demo task') {throw 'Chat button accepted'}
$wrapper.Current.ClassName = 'flex-1'
$panel = Invoke-PanelRequest $request
if ($panel.detail -notlike '*hello_world*' -or $panel.buttons.Count -ne 2) {throw 'Missing preview'}
$click = @{prompt='Demo task';ticket=$panel.ticket;action='Run Command'}
$command.Current.Name = 'different command'
if (!(Invoke-PanelRequest $click).stale -or $script:clicks.Count) {throw 'Changed command invoked'}
$primary.Current.Name = 'Proceed While Running'
$secondary.Current.Name = 'Cancel'
$panel = Invoke-PanelRequest $request
$click.ticket = $panel.ticket
if (!(Invoke-PanelRequest $click).stale) {throw 'Absent button invoked'}
$click.action = 'Proceed While Running'
if (!(Invoke-PanelRequest $click).sent) {throw 'Proceed failed'}
if (!(Invoke-PanelRequest $click).stale) {throw 'Duplicate click'}
if (($script:clicks -join ',') -ne 'Proceed While Running') {throw 'Wrong actions'}
if ($args -contains '-Serve') {
    $script:consumed = $null
    Start-PanelLoop
} else {
    Write-Output 'Simulated Cline controls passed.'
}
