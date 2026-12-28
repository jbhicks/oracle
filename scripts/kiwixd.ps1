# kiwix-serve watchdog (Windows). Linux twin: scripts/kiwixd.sh
# Keeps kiwix-serve serving the ZIM corpus on 127.0.0.1:$Port.
# Restarts it if it exits (crash/OOM/kill); rescans the corpus on every
# restart so newly downloaded ZIMs get picked up. Single-instance via mutex.
# Registered as scheduled task "OracleKiwixServe" (ONLOGON) by setup; can
# also be run by hand. Log: $ORACLE_HOME\logs\kiwix-serve.log
param([int]$Port = 8085)

$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$logDir = Join-Path $OH 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'kiwix-serve.log'

function Log([string]$msg) {
    "$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ss') $msg" | Out-File -Append -Encoding utf8 $log
}

$mutex = New-Object System.Threading.Mutex($false, 'OracleKiwixd')
if (-not $mutex.WaitOne(0)) { Log 'watchdog already running; exiting'; exit 0 }

$ks = (Get-Command kiwix-serve -ErrorAction SilentlyContinue).Source
if (-not $ks) {
    $f = Get-ChildItem (Join-Path $OH 'tools') -Recurse -Filter kiwix-serve.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($f) { $ks = $f.FullName }
}
if (-not $ks) { Log 'kiwix-serve not found; exiting'; exit 1 }

Log "watchdog start on 127.0.0.1:$Port ($ks)"
$backoff = 5
while ($true) {
    $zims = @(Get-ChildItem (Join-Path $OH 'corpus') -Recurse -Filter *.zim |
              Where-Object { -not (Test-Path "$($_.FullName).aria2") } |
              ForEach-Object FullName)
    if (-not $zims.Count) { Log 'no complete ZIM files; exiting'; exit 1 }
    $start = Get-Date
    Log "starting kiwix-serve with $($zims.Count) ZIMs"
    & $ks --address 127.0.0.1 --port $Port $zims *>> $log
    $code = $LASTEXITCODE
    $runtime = [int]((Get-Date) - $start).TotalSeconds
    if ($runtime -lt 10) { $backoff = [Math]::Min($backoff * 2, 60) } else { $backoff = 5 }
    Log "kiwix-serve exited code=$code after ${runtime}s; restart in ${backoff}s"
    Start-Sleep -Seconds $backoff
}
