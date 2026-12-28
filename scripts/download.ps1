<#
.SYNOPSIS
  Resumable corpus downloader for the Oracle project (Windows). Linux twin: scripts/download.sh
.DESCRIPTION
  Reads manifest/sources.csv (Kiwix ZIMs and big single files), manifest/books.csv (curated
  book/manual PDFs) and optional $ORACLE_HOME\local\extra_sources.csv (gitignored). Downloads every
  row with tier <= -Tier into $ORACLE_HOME\corpus\<category>\<filename>, lowest tier first.
  Files under -BatchMaxGB are fetched together in one aria2 run (-Jobs parallel downloads); bigger
  files go one at a time. Checks free space before each file or batch, resumes partial files, and
  verifies checksums: sha256_url may be a .sha256 URL, or an inline "md5:<hex>" / "sha256:<hex>".
.PARAMETER Tier       1 = Essentials, 2 = Core, 3 = Library (books, bulk sets), 4 = Archive (huge, opt-in)
.PARAMETER MinFreeGB  Never let the drive drop below this many free GB (default 100)
.PARAMETER DryRun     Print the plan and exit
.PARAMETER Only       Download a single source id
.PARAMETER Jobs       Parallel downloads for the small-file batch (default 6)
.PARAMETER BatchMaxGB Files smaller than this go into the parallel batch (default 1)
#>
param(
  [int]$Tier = 1,
  [int]$MinFreeGB = 100,
  [switch]$DryRun,
  [string]$Only = '',
  [int]$Jobs = 6,
  [double]$BatchMaxGB = 1
)
$ErrorActionPreference = 'Continue'
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$Repo = Split-Path -Parent $PSScriptRoot
$Log = Join-Path $OH 'logs\download.log'
New-Item -ItemType Directory -Force -Path (Join-Path $OH 'logs'), (Join-Path $OH 'corpus'), (Join-Path $OH 'local') | Out-Null
function Log($m) { $l = "{0} {1}" -f (Get-Date -Format 's'), $m; Write-Host $l; Add-Content -Path $Log -Value $l }

# single instance
$Lock = Join-Path $OH 'logs\download.lock'
if (Test-Path $Lock) {
  $old = Get-Content $Lock -ErrorAction SilentlyContinue
  if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) { Write-Host "Already running (pid $old)"; exit 0 }
}
Set-Content $Lock $PID

# downloader: aria2 preferred, curl.exe fallback
$aria = (Get-Command aria2c -ErrorAction SilentlyContinue).Source
if (-not $aria) {
  $c = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\aria2c.exe'
  if (Test-Path $c) { $aria = $c }
}
if (-not $aria) { $c = Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages') -Recurse -Filter aria2c.exe -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { $aria = $c.FullName } }
if (-not $aria) { $c = Get-ChildItem (Join-Path $OH 'tools') -Recurse -Filter aria2c.exe -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { $aria = $c.FullName } }
Log "ORACLE_HOME=$OH tier<=$Tier minFree=${MinFreeGB}GB downloader=$(if($aria){$aria}else{'curl.exe'})"

$rows = @()
foreach ($f in (Join-Path $Repo 'manifest\sources.csv'), (Join-Path $Repo 'manifest\books.csv'), (Join-Path $OH 'local\extra_sources.csv')) {
  if (Test-Path $f) { $rows += @(Import-Csv $f) }
}
$rows = @($rows | Where-Object { $_.url -and [int]$_.tier -le $Tier -and (-not $Only -or $_.id -eq $Only) })
# lowest tier first, manifest order within a tier (stable)
$i = 0; $rows = @($rows | ForEach-Object { $_ | Add-Member -NotePropertyName ord -NotePropertyValue ($i++) -PassThru } | Sort-Object { [int]$_.tier }, ord)

function Dest($r) { Join-Path (Join-Path $OH "corpus\$($r.category)") $r.filename }
function Quarantined($r) { Test-Path (Join-Path $OH "local\quarantine\$(Split-Path $r.filename -Leaf)") }
# quarantined = moved aside by verify_books (distribution-restricted); never fetch it again
function Complete($r) { $d = Dest $r; (Quarantined $r) -or ((Test-Path $d) -and -not (Test-Path "$d.aria2")) }
function FreeGB { (Get-PSDrive -Name ($OH.Substring(0,1))).Free / 1GB }

$pending = @($rows | Where-Object { -not (Complete $_) })
$needGB = ($pending | Measure-Object -Property size_gb -Sum).Sum
Log ("Plan: {0} sources, {1} pending, ~{2:N1} GB to fetch, {3:N1} GB free, reserve {4} GB" -f $rows.Count, $pending.Count, $needGB, (FreeGB), $MinFreeGB)
if ($DryRun) { $pending | ForEach-Object { "{0,-40} t{1} {2,8} GB  {3}" -f $_.id, $_.tier, $_.size_gb, $_.name }; Remove-Item $Lock -ErrorAction SilentlyContinue; exit 0 }

function Verify($r) {
  $c = $r.sha256_url
  if (-not $c) { return 'nohash' }
  try {
    if ($c -match '^(md5|sha256):([0-9a-fA-F]+)$') { $alg = $Matches[1].ToUpper(); $want = $Matches[2].ToLower() }
    else {
      $alg = 'SHA256'
      $txt = (Invoke-WebRequest -Uri $c -UseBasicParsing -TimeoutSec 60).Content
      if ($txt -is [byte[]]) { $txt = [Text.Encoding]::ASCII.GetString($txt) }
      $want = ($txt.Trim() -split '\s+')[0].ToLower()
    }
    $got = (Get-FileHash -Algorithm $alg -Path (Dest $r)).Hash.ToLower()
    if ($want -eq $got) { return "$($alg.ToLower())-ok" } else { return "$($alg.ToLower())-MISMATCH want=$want got=$got" }
  } catch { return "verify-error: $($_.Exception.Message)" }
}

function Fetch-One($r) {
  $d = Dest $r
  New-Item -ItemType Directory -Force -Path (Split-Path $d) | Out-Null
  Log "START  $($r.id) $($r.size_gb) GB $($r.url)"
  $ok = $false
  for ($try = 1; $try -le 5 -and -not $ok; $try++) {
    if ($aria) {
      & $aria -c -x 8 -s 8 -k 4M --max-tries=20 --retry-wait=15 --timeout=60 --connect-timeout=30 --disable-ipv6=true `
        --file-allocation=none --auto-file-renaming=false --allow-overwrite=true --user-agent="Mozilla/5.0" `
        --summary-interval=15 --show-console-readout=false --console-log-level=warn `
        -d (Split-Path $d) -o (Split-Path $d -Leaf) $r.url 2>&1 | ForEach-Object { Add-Content -Path $Log -Value "$_" }
    } else {
      & curl.exe -4 -sS -L -C - --retry 20 --retry-delay 15 --retry-all-errors -A "Mozilla/5.0" -o "$d.part" $r.url 2>&1 | ForEach-Object { Add-Content -Path $Log -Value "$_" }
      if ((Test-Path "$d.part") -and ($LASTEXITCODE -eq 0)) { Move-Item "$d.part" $d -Force }
    }
    $ok = Complete $r
    if (-not $ok) { Log "RETRY  $($r.id) attempt $try"; Start-Sleep -Seconds 30 }
  }
  if ($ok) { Log "DONE   $($r.id) $(Verify $r)" } else { Log "FAILED $($r.id)" }
}

# Small files of one tier in a single parallel aria2 run (up to 3 passes for stragglers)
function Fetch-Batch($batch) {
  for ($pass = 1; $pass -le 3; $pass++) {
    $todo = @($batch | Where-Object { -not (Complete $_) })
    if (-not $todo.Count) { break }
    $list = Join-Path $OH 'logs\download-batch.txt'
    $sb = New-Object System.Text.StringBuilder
    foreach ($r in $todo) {
      $d = Dest $r; New-Item -ItemType Directory -Force -Path (Split-Path $d) | Out-Null
      [void]$sb.AppendLine($r.url); [void]$sb.AppendLine("  dir=$(Split-Path $d)"); [void]$sb.AppendLine("  out=$(Split-Path $d -Leaf)")
    }
    [IO.File]::WriteAllText($list, $sb.ToString())
    $gb = ($todo | Measure-Object -Property size_gb -Sum).Sum
    Log ("BATCH  pass {0}: {1} files, ~{2:N2} GB, {3} parallel" -f $pass, $todo.Count, $gb, $Jobs)
    & $aria -i $list -j $Jobs -c -x 2 -s 2 --max-tries=10 --retry-wait=20 --timeout=60 --connect-timeout=30 --disable-ipv6=true `
      --file-allocation=none --auto-file-renaming=false --allow-overwrite=true --user-agent="Mozilla/5.0" `
      --summary-interval=60 --show-console-readout=false --console-log-level=warn --download-result=hide 2>&1 |
      ForEach-Object { Add-Content -Path $Log -Value "$_" }
  }
  foreach ($r in $batch) { if (Complete $r) { Log "DONE   $($r.id) $(Verify $r)" } else { Log "FAILED $($r.id)" } }
}

foreach ($t in @($rows | ForEach-Object { [int]$_.tier } | Sort-Object -Unique)) {
  $tierRows = @($rows | Where-Object { [int]$_.tier -eq $t })
  foreach ($r in $tierRows) { if (Quarantined $r) { Log "QUARAN $($r.id) (local\quarantine)" } elseif (Complete $r) { Log "HAVE   $($r.id) $($r.filename)" } }
  $small = @($tierRows | Where-Object { -not (Complete $_) -and [double]$_.size_gb -lt $BatchMaxGB })
  if ($aria -and $small.Count -gt 1) {
    # take files in manifest order while they fit above the reserve
    $free = FreeGB; $sum = 0.0; $fit = @()
    foreach ($r in $small) {
      if (($free - $sum - [double]$r.size_gb) -lt $MinFreeGB) { Log "SKIP   $($r.id) not enough space (reserve $MinFreeGB GB)"; continue }
      $sum += [double]$r.size_gb; $fit += $r
    }
    if ($fit.Count) { Fetch-Batch $fit }
    $seq = @($tierRows | Where-Object { -not (Complete $_) -and [double]$_.size_gb -ge $BatchMaxGB })
  } else {
    $seq = @($tierRows | Where-Object { -not (Complete $_) })
  }
  foreach ($r in $seq) {
    $free = FreeGB
    if (($free - [double]$r.size_gb) -lt $MinFreeGB) { Log "SKIP   $($r.id) not enough space ($([math]::Round($free,1)) GB free, need $($r.size_gb) GB + $MinFreeGB reserve)"; continue }
    Fetch-One $r
  }
}
Log "FINISHED tier<=$Tier"
Remove-Item $Lock -ErrorAction SilentlyContinue
