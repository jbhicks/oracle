# Serve every ZIM in the corpus with kiwix-serve (Windows). Linux twin: scripts/serve.sh
param([int]$Port = 8085)
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$ks = (Get-Command kiwix-serve -ErrorAction SilentlyContinue).Source
if (-not $ks) { $f = Get-ChildItem (Join-Path $OH 'tools') -Recurse -Filter kiwix-serve.exe -ErrorAction SilentlyContinue | Select-Object -First 1; if ($f) { $ks = $f.FullName } }
if (-not $ks) { Write-Error 'kiwix-serve not found. Run scripts\bootstrap.ps1 first.'; exit 1 }
$zims = Get-ChildItem (Join-Path $OH 'corpus') -Recurse -Filter *.zim | Where-Object { -not (Test-Path "$($_.FullName).aria2") } | ForEach-Object FullName
if (-not $zims) { Write-Error 'No complete ZIM files yet.'; exit 1 }
"Serving $($zims.Count) ZIMs on http://localhost:$Port (LAN: http://<this-ip>:$Port)"
& $ks --port $Port @zims
