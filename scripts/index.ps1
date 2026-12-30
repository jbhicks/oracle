# Build / update the RAG index (incremental, resumable). Linux twin: scripts/index.sh
#   .\scripts\index.ps1 -Tier 1                 # Essentials, foreground
#   .\scripts\index.ps1 -Watch 10 -Background   # everything, keeps picking up new downloads; log: logs\index.log
#   .\scripts\index.ps1 -Status
param([int]$Tier = 9, [string]$Only, [double]$Watch = 0, [double]$Hours = 0, [switch]$Background, [switch]$Status, [switch]$Ref)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.ingest', '--tier', $Tier)
if ($Only) { $a += @('--only', $Only) }
if ($Watch) { $a += @('--watch', $Watch) }
if ($Hours) { $a += @('--hours', $Hours) }
if ($Status) { & $Py -m oracle.ingest --status; exit }
if ($Ref) { & $Py -m oracle.ingest --ref; exit }   # index only reference/*.md; safe while the main indexer runs
if ($Background) {
  # Linux twin wraps this in `systemd-run --user --scope` so an oomd kill of the caller's cgroup
  # cannot take the indexer down with it. Start-Process already detaches on Windows and there is
  # no oomd here, so no wrapper is needed — same flags, same observable behavior.
  $logs = Join-Path $OH 'logs'
  $p = Start-Process -FilePath $Py -ArgumentList $a -WorkingDirectory $Repo -WindowStyle Hidden -PassThru `
       -RedirectStandardOutput (Join-Path $logs 'index.out') -RedirectStandardError (Join-Path $logs 'index.err')
  "Indexer started in background (pid $($p.Id)). Progress: logs\index.log or .\scripts\index.ps1 -Status"
} else { & $Py @a }
