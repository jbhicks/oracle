# Local web UI on http://127.0.0.1:8090 (localhost only). Linux twin: scripts/web.sh
param([int]$Port = 8090, [switch]$Background)
. (Join-Path $PSScriptRoot '_py.ps1')
if ($Background) {
  $logs = Join-Path $OH 'logs'
  $p = Start-Process -FilePath $Py -ArgumentList @('-m', 'oracle.web', '--port', $Port) -WorkingDirectory $Repo -WindowStyle Hidden -PassThru `
       -RedirectStandardOutput (Join-Path $logs 'web.out') -RedirectStandardError (Join-Path $logs 'web.err')
  "Oracle web UI on http://127.0.0.1:$Port (pid $($p.Id))"
} else { & $Py -m oracle.web --port $Port }
