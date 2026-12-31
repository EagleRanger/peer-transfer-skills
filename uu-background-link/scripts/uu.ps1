# Local wrapper. Keep all window and transport operations in the project itself.
[CmdletBinding()]
param(
    [ValidateSet('status','window','minimize','restore','ensure','verify','routes','inbox','plan','task-status','task-history')][string]$Action='status',
    [ValidateSet('mapping','home')][string]$Target='mapping',
    [ValidateSet('codex','dsh','workbuddy','agy')][string]$Platform='codex',
    [ValidateSet('A>B','B>A')][string]$Direction='A>B',
    [string]$Chat,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$')][string]$Ticket
)
$ErrorActionPreference='Stop'
if($PSVersionTable.PSVersion.Major -lt 7){throw 'PowerShell 7 required'}
$localConfig=Get-Content -LiteralPath (Join-Path $HOME '.config/uu-background-link/host.json') -Raw -Encoding utf8 | ConvertFrom-Json
$base=$localConfig.root
$py=$localConfig.python
$dir=Join-Path $base 'scripts'
if(!(Test-Path -LiteralPath $py -PathType Leaf) -or $localConfig.role -notin @('A','B')){throw 'project unavailable'}
$shared=Join-Path $PSScriptRoot 'uu_link.py'
if($Action -in 'routes','inbox','plan'){
    $params=@($Action)
    if($Action -eq 'plan'){
        $params+=@('--platform',$Platform)
        if($PSBoundParameters.ContainsKey('Direction')){$params+=@('--direction',$Direction)}
        if($Chat){$params+=@('--to',$Chat)}
    }
    & $py -B -X utf8 $shared @params
    if($LASTEXITCODE -ne 0){throw 'route check failed; no delivery'}
    return
}
if($localConfig.role -eq 'B'){
    if($Action -ne 'status'){throw 'Use the existing B-local service adapter for this operation'}
    & $py -B -X utf8 $shared status
    if($LASTEXITCODE -ne 0){throw 'local status unavailable'}
    return
}
if($Action -in 'task-status','task-history'){
    $op=if($Action -eq 'task-history'){'history'}else{'status'}
    & $py -B -X utf8 (Join-Path $dir 'peer_control.py') $op
    if($LASTEXITCODE -ne 0){throw 'check original request; do not resend'}
    return
}
if($Action -in 'window','minimize','restore'){
    if($Action -eq 'window'){$Action='status'}
    & (Join-Path $dir 'uu_window.ps1') -Action $Action -Target $Target
    return
}
if($Action -eq 'verify'){
    if(!$Ticket){throw 'ticket required'}
    & $py -B -X utf8 (Join-Path $dir 'verify_uu_reverse.py') $Ticket
    if($LASTEXITCODE -ne 0){throw 'check original ticket; do not resend'}
    return
}
if($Action -eq 'ensure'){
    & $py -B -X utf8 (Join-Path $dir 'uu_reverse.py') ensure
    return
}
function Read-UUReverseStatus {
    $result=& $py -B -X utf8 (Join-Path $dir 'uu_reverse.py') status
    if($LASTEXITCODE -ne 0){throw 'reverse status unavailable'}
    $result|ConvertFrom-Json
}
$first=Read-UUReverseStatus
$livePath=Join-Path $base 'runtime\direct\live.json'
$start=Get-Content -LiteralPath $livePath -Encoding utf8 -Raw|ConvertFrom-Json
try{$ui=& (Join-Path $dir 'observe_uu_recovery.ps1') -Peer $localConfig.peer_name|ConvertFrom-Json}catch{$ui=$null}
Start-Sleep -Milliseconds 2500
$last=Read-UUReverseStatus
$end=Get-Content -LiteralPath $livePath -Encoding utf8 -Raw|ConvertFrom-Json
$progress=($start.state -eq 'online' -and $end.state -eq 'online' -and
    $end.run -eq $start.run -and $end.sid -eq $start.sid -and $end.seq -gt $start.seq)
[ordered]@{at=(Get-Date -Format o);control=$ui.control;panel=$ui.panel;link=$end.state;
    advancing=$progress;seqFrom=$start.seq;seqTo=$end.seq;drops=$end.drops;
    reverseVerified=($progress -and $first.verified -and $last.verified -and $first.worker.sid -eq $last.worker.sid -and $last.worker.sid -eq $end.sid);
    watchRunning=$last.watch_running;paused=$last.paused}|ConvertTo-Json -Compress
