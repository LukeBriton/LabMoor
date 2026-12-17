# Private copy beside the reviewed helper. Run from the original repository root.
param(
    [Parameter(Mandatory)][ValidateSet('A','B','C')][string] $Terminal,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $Review
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
Set-StrictMode -Version Latest
$folder=$PSScriptRoot
$wheel=(Resolve-Path -LiteralPath '.venv/p02-wheel/Scripts/python.exe').Path
$helper=Join-Path $folder 'lost_ack.py'
$Host.UI.RawUI.WindowTitle="LabMoor Gate E - $Terminal"

function Save-WindowRecord([string] $Label, [hashtable] $Data) {
    $Data.at=[DateTimeOffset]::UtcNow.ToString('o')
    $Data.terminal=$PID
    $Data.ticks=[Diagnostics.Stopwatch]::GetTimestamp()
    $Data.hz=[Diagnostics.Stopwatch]::Frequency
    $bytes=[Text.Encoding]::UTF8.GetBytes(($Data | ConvertTo-Json -Compress))
    $path=Join-Path $folder ($Label+'.json')
    $file=[IO.File]::Open($path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try {
        $file.Write($bytes,0,$bytes.Length)
        $file.Flush($true)
    } finally { $file.Dispose() }
}

function Wait-WindowRecord([string] $Label) {
    $path=Join-Path $folder ($Label+'.json')
    $timer=[Diagnostics.Stopwatch]::StartNew()
    while (-not (Test-Path -LiteralPath $path)) {
        if ($timer.Elapsed.TotalSeconds -gt 90) {throw 'Peer unavailable'}
        Start-Sleep -Milliseconds 100
    }
    Start-Sleep -Milliseconds 100
    return Get-Content -LiteralPath $path -Encoding UTF8 -Raw | ConvertFrom-Json
}

function Invoke-GateAction([string] $Label) {
    & $wheel -I -B $helper $Label
    if ($LASTEXITCODE -ne 0) {throw 'Action stopped'}
}

try {
    $manifest=Join-Path $folder 'review.json'
    if ((Get-FileHash -LiteralPath $manifest).Hash -ne $Review) {throw 'Review changed'}
    $hashes=Get-Content -LiteralPath $manifest -Encoding UTF8 -Raw | ConvertFrom-Json -AsHashtable
    foreach ($name in @('lost_ack.py','lost_ack.ps1','pin.json','job.toml')) {
        if ((Get-FileHash -LiteralPath (Join-Path $folder $name)).Hash -ne $hashes[$name]) {
            throw 'Trial inputs changed'
        }
    }
    Save-WindowRecord "$Terminal-open" @{started=(Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks}
    if ($Terminal -eq 'A') {
        Write-Host 'A 仅提交一次，收到答复后本地模拟 SSH_TIMEOUT。窗口关闭后请立即转到 B 确认校对。'
        $ready=Wait-WindowRecord 'B-ready'
        if ($ready.peer -ne $PID -or (Get-Process -Id $ready.terminal).HasExited) {throw 'B unavailable'}
        Invoke-GateAction 'plan'
        Invoke-GateAction 'apply'
    }
    if ($Terminal -eq 'B') {
        Write-Host 'B 等待 A 退出。将离线重复 apply，请尽快审阅并亲自确认首次 reconcile。'
        $opened=Wait-WindowRecord 'A-open'
        $peer=Get-Process -Id $opened.terminal
        if ($peer.StartTime.ToUniversalTime().Ticks -ne $opened.started) {throw 'Wrong process'}
        Save-WindowRecord 'B-ready' @{peer=$peer.Id}
        $peer.WaitForExit()
        Save-WindowRecord 'A-exited' @{peer=$peer.Id; exited=$peer.HasExited}
        if (-not (Test-Path -LiteralPath (Join-Path $folder 'A-complete.json'))) {throw 'A incomplete'}
        Invoke-GateAction 'repeat'
        Invoke-GateAction 'first'
    }
    if ($Terminal -eq 'C') {
        if (-not (Test-Path -LiteralPath (Join-Path $folder 'B-complete.json'))) {throw 'B incomplete'}
        Write-Host 'C 请分别审阅并确认第二次 reconcile 和两次 logs。'
        foreach ($label in @('second','receipt','events','stdout','stderr')) {
            Invoke-GateAction $label
        }
    }
    Save-WindowRecord "$Terminal-complete" @{ok=$true}
} catch {
    Save-WindowRecord "$Terminal-stopped" @{line=$_.InvocationInfo.ScriptLineNumber; kind=$_.Exception.GetType().Name}
    Write-Host '已停止，请保留现场，不要重复操作。'
    exit 5
}
exit 0
