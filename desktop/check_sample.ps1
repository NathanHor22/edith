[CmdletBinding()]
param([Parameter(Mandatory)][string]$Binary, [ValidateSet(0, 30, 50)][int]$SyntheticSize = 0)

# Exercise the packaged Tauri bridge and sample event with Windows UI Automation.
# This smoke test never selects USB or opens a real venue.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$exe = (Resolve-Path -LiteralPath $Binary).Path
if (Get-Process -Name 'edith-desktop' -ErrorAction SilentlyContinue) {
    throw 'Close the existing EDITH window before the sample smoke test.'
}
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--force-renderer-accessibility'
$env:WEBVIEW2_USER_DATA_FOLDER = Join-Path $env:TEMP ('edith-smoke-' + [guid]::NewGuid())
$app = Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe -Parent) -WindowStyle Hidden -PassThru
function Find-EdithControl([string]$Pattern, [switch]$Button, [switch]$Edit) {
    $deadline = [DateTime]::UtcNow.AddSeconds(35)
    do {
        Start-Sleep -Milliseconds 250
        $app.Refresh()
        if ($app.HasExited) {throw 'The app stopped before the smoke test finished.'}
        if (!$app.MainWindowHandle.ToInt64()) {continue}
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
        $nodes = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($node in $nodes) {
            if ($node.Current.Name -like $Pattern -and $node.Current.IsEnabled) {
                if ($Edit -and $node.Current.ControlType -ne [System.Windows.Automation.ControlType]::Edit) {continue}
                if (!$Button -or $node.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button) {
                    return $node
                }
            }
        }
    } while ([DateTime]::UtcNow -lt $deadline)
    $names = @($nodes | ForEach-Object { $_.Current.Name } | Where-Object {$_} | Select-Object -First 32)
    throw "Expected $Pattern. Found $($names -join ' | ')"
}
function Invoke-EdithButton([string]$Pattern) {
    $button = Find-EdithControl $Pattern -Button
    $actionPattern = $null
    if ($button.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$actionPattern)) {
        $actionPattern.Invoke()
    } elseif ($button.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$actionPattern)) {
        # WebView2 exposes aria-pressed mode choices as toggle buttons.
        if ($actionPattern.Current.ToggleState -ne [System.Windows.Automation.ToggleState]::On) {
            $actionPattern.Toggle()
        }
    } else {
        throw "No supported button action for $Pattern"
    }
    Write-Output "Pressed $Pattern"
}
try {
    if ($SyntheticSize) {
        # Only the synthetic test fixture starts this mode. Never log its token.
        $token = [Console]::In.ReadLine()
        if (!$token -or !$token.StartsWith("eop_")) {throw "Missing synthetic operator"}
        $field = Find-EdithControl 'Operator token*' -Edit
        $field.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($token)
        Invoke-EdithButton 'Connect to venue*'
        $null = Find-EdithControl "Badges*$SyntheticSize of $SyntheticSize ready*"
        Invoke-EdithButton 'Question board'
        Invoke-EdithButton 'Start Q&A'
        $null = Find-EdithControl "*Asked $SyntheticSize times*"
        $null = Find-EdithControl '*Where is lunch*'
        Invoke-EdithButton 'End Q&A'
        Invoke-EdithButton 'Disconnect'
        $null = Find-EdithControl 'Connect to venue*'
        Write-Output 'Packaged venue passed'
        return
    }
    Invoke-EdithButton 'Try sample event*'
    Invoke-EdithButton 'Badges*6 ready*'
    Invoke-EdithButton 'Remove 00000001'
    Invoke-EdithButton 'Add back 00000001'
    $null = Find-EdithControl 'Remove 00000001'
    Invoke-EdithButton 'Done'
    Invoke-EdithButton 'Agenda'
    $null = Find-EdithControl 'Event agenda'
    Invoke-EdithButton 'Done'
    Invoke-EdithButton 'Live mic'
    Invoke-EdithButton 'Start Q&A'
    $null = Find-EdithControl 'Mute' -Button
    Invoke-EdithButton 'End Q&A'
    Invoke-EdithButton 'Question board'
    Invoke-EdithButton 'Start Q&A'
    $null = Find-EdithControl '*What surprised you most*'
    $null = Find-EdithControl '*Can the badges still work*'
    Invoke-EdithButton 'End Q&A'
    $null = Find-EdithControl 'Start Q&A'
    Invoke-EdithButton 'Exit sample'
    $null = Find-EdithControl 'Try sample event*'
    Write-Output 'Packaged sample passed'
} finally {
    if (!$app.HasExited) {
        $null = $app.CloseMainWindow()
        if (!$app.WaitForExit(12000)) {throw 'Sample window did not exit.'}
    }
}
