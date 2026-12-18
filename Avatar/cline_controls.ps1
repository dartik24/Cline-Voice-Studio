# One local JSON request per line. Only inspect the selected workspace's Cline footer.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]::Descendants
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$namedCline = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, 'Cline')
$cache = [System.Windows.Automation.CacheRequest]::new()
foreach ($prop in @($element::NameProperty, $element::ClassNameProperty, $element::IsEnabledProperty,
                     $element::ControlTypeProperty, $element::IsOffscreenProperty)) {
    $cache.Add($prop)
}
$workspace = [regex]::Escape((Split-Path -Leaf (Split-Path -Parent $PSScriptRoot)))
$allowed = @('Run Command|Reject','Approve|Reject','Save|Reject','Proceed While Running|Cancel',
             'Proceed While Running','Retry','Proceed Anyways','Resume Task','Cancel')

function Get-ClinePanel([string]$prompt, [switch]$Discover) {
    if (!$Discover -and [string]::IsNullOrWhiteSpace($prompt)) { return }
    $windows = @(Get-Process -Name Code -ErrorAction SilentlyContinue | Where-Object {
        $_.MainWindowTitle -match "(^| - )$workspace( - |$)"
    })
    if ($windows.Count -ne 1) { return }
    $window = $element::FromHandle($windows[0].MainWindowHandle)
    $docs = @($window.FindAll($scope, $namedCline) | Where-Object {
        $_.Current.AutomationId -eq 'RootWebArea' -and !$_.Current.IsOffscreen -and
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Document
    })
    if ($docs.Count -ne 1) { return }
    $cache.Push()
    try { $items = $docs[0].FindAll($scope, [System.Windows.Automation.Condition]::TrueCondition) }
    finally { $cache.Pop() }

    if ($Discover) {
        $inHeader = $false
        foreach ($item in $items) {
            if ($item.Cached.Name -eq 'Collapse task header') { $inHeader = $true }
            elseif ($inHeader -and $item.Cached.ControlType -eq [System.Windows.Automation.ControlType]::Text) {
                return $item.Cached.Name
            }
        }
        return
    }
    Read-ClineFooter $items $docs[0] $prompt
}

function Read-ClineFooter($items, $document, [string]$prompt) {
    $expected = ($prompt -replace '\s+', ' ').Trim()
    $header = $null
    $lines = @()
    $ids = @()
    $footer = $false
    $buttons = [ordered]@{}
    foreach ($item in $items) {
        $info = $item.Cached
        $label = $info.Name
        if ($info.ControlType -eq [System.Windows.Automation.ControlType]::Text) {
            if ($null -eq $header) {
                $header = ($label -replace '\s+', ' ').Trim()
                # Cline sometimes appends follow-up messages after the initial prompt.
                if (!$expected -or ($header -cne $expected -and
                    !$header.StartsWith($expected + ' ', [StringComparison]::Ordinal))) { return }
            } elseif ($label -eq 'Auto-approve:') {
                $footer = $true
            } elseif (!$footer -and $label.Trim()) {
                if ($label -match '^Cline (wants|needs|is (executing|running)|would like) ') {
                    $lines = @()
                    $ids = @($item.GetRuntimeId() -join '.')
                }
                $lines += $label
            }
            continue
        }
        if ($info.ControlType -ne [System.Windows.Automation.ControlType]::Button -or
            $info.ClassName -ne 'control' -or $info.IsOffscreen -or !$info.IsEnabled -or
            $label -cnotin @('Approve','Save','Run Command','Reject','Proceed While Running',
                            'Cancel','Retry','Proceed Anyways','Resume Task')) { continue }
        # Exclude buttons in chat content, editor dialogs and other webviews.
        $parent = $walker.GetParent($item)
        if (!$parent -or $parent.Current.ClassName -notmatch '^flex-[12]( |$)') { continue }
        $container = $walker.GetParent($parent)
        if (!$container -or $container.Current.ClassName -notlike '*vscode-sidebar-background*flex-col*') { continue }
        if ($buttons.Contains($label)) { return }
        $footer = $true
        $buttons[$label] = $item
    }
    $labels = @($buttons.Keys)
    if (!$header -or ($labels -join '|') -cnotin $allowed) { return }
    $detail = ''
    if ($labels[0] -eq 'Proceed While Running') {
        $detail = 'Continue this task while the current command keeps running.'
        # Keep the command identifier stable as terminal output streams.
        $lines = @($lines | Select-Object -First 2)
    } elseif ($labels[0] -eq 'Cancel') {
        $lines = @()
    } elseif ($ids.Count -and $lines.Count -gt 1) {
        $detail = ($lines -join [Environment]::NewLine).Trim()
    } else {
        $detail = 'Review the current request in the Cline panel before choosing.'
    }
    foreach ($button in $buttons.Values) { $ids += ($button.GetRuntimeId() -join '.') }
    $identity = @($header, ($document.GetRuntimeId() -join '.'), $ids, $labels, $lines) |
        ConvertTo-Json -Compress -Depth 5
    $hash = [Security.Cryptography.SHA256]::Create()
    try { $ticket = [Convert]::ToBase64String($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($identity))) }
    finally { $hash.Dispose() }
    if ($detail.Length -gt 12000) { $detail = 'Large request. Review the full details in Cline before choosing.' }
    return @{ ticket=$ticket; buttons=$buttons; detail=$detail }
}

function Invoke-PanelRequest($request) {
    if ($request.discover) { return @{heading=(Get-ClinePanel -Discover)} }
    $panel = Get-ClinePanel $request.prompt
    if ($request.action) {
        if (!$panel -or $request.ticket -cne $panel.ticket -or
            $request.ticket -ceq $script:consumed -or !$panel.buttons.Contains($request.action)) {
            return @{stale=$true}
        }
        $button = $panel.buttons[$request.action]
        $script:consumed = $panel.ticket
        if (!$button.Current.IsEnabled -or $button.Current.IsOffscreen -or
            $button.Current.Name -cne $request.action) { return @{stale=$true} }
        $invoke = $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        $invoke.Invoke()
        return @{sent=$true}
    }
    if (!$panel) { return @{} }
    if ($script:consumed -ceq $panel.ticket) { return @{} }
    $script:consumed = $null
    return @{ ticket=$panel.ticket; buttons=@($panel.buttons.Keys); detail=$panel.detail }
}

function Start-PanelLoop {
    while ($null -ne ($line = [Console]::ReadLine())) {
        try {
            $request = $line | ConvertFrom-Json
            $reply = Invoke-PanelRequest $request
        } catch {
            $reply = @{unavailable=$true}
        }
        $reply.turn = $request.turn
        [Console]::WriteLine(($reply | ConvertTo-Json -Compress))
    }
}

# Tests dot-source the functions and supply synthetic elements.
if ($MyInvocation.InvocationName -ne '.') { Start-PanelLoop }
