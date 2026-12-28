# Download progress for Oracle (Windows). Linux twin: scripts/status.sh
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$Repo = Split-Path -Parent $PSScriptRoot
$Log = Join-Path $OH 'logs\download.log'
$lock = Join-Path $OH 'logs\download.lock'
$running = $false
if (Test-Path $lock) { $p = Get-Content $lock; if ($p -and (Get-Process -Id $p -ErrorAction SilentlyContinue)) { $running = $true; "Downloader running (pid $p)" } }
if (-not $running) { "Downloader NOT running" }
$rows = @(Import-Csv (Join-Path $Repo 'manifest\sources.csv')); $x = Join-Path $OH 'local\extra_sources.csv'; if (Test-Path $x) { $rows += @(Import-Csv $x) }
$done = 0; $doneGB = 0; $totGB = 0
foreach ($r in $rows) { $d = Join-Path $OH "corpus\$($r.category)\$($r.filename)"; $totGB += [double]$r.size_gb; if ((Test-Path $d) -and -not (Test-Path "$d.aria2")) { $done++; $doneGB += [double]$r.size_gb } }
"Complete: $done / $($rows.Count) sources (~{0:N1} of ~{1:N1} GB listed)" -f $doneGB, $totGB
"Free on drive: {0:N1} GB" -f ((Get-PSDrive -Name $OH.Substring(0,1)).Free / 1GB)
"--- last aria2 progress line"
if (Test-Path $Log) { Get-Content $Log -Tail 200 | Where-Object { $_ -match '^\[#' } | Select-Object -Last 1 }
"--- last log lines"
if (Test-Path $Log) { Get-Content $Log -Tail 60 | Where-Object { $_.Trim() -and $_ -notmatch "^[=\-\*\[F]|^\s*\*\*\*" } | Select-Object -Last 8 }
