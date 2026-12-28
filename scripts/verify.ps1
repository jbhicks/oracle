# Write/verify SHA-256 checksums for the whole corpus (Windows). Linux twin: scripts/verify.sh
# -Write  create $ORACLE_HOME\corpus\SHA256SUMS ; default: verify against it
param([switch]$Write)
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$root = Join-Path $OH 'corpus'; $sums = Join-Path $root 'SHA256SUMS'
if ($Write) {
  Get-ChildItem $root -Recurse -File | Where-Object { $_.Name -ne 'SHA256SUMS' -and $_.Extension -ne '.aria2' } | ForEach-Object {
    $rel = $_.FullName.Substring($root.Length + 1).Replace('\', '/'); "{0}  {1}" -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $rel
  } | Set-Content $sums; "Wrote $sums"
} else {
  $bad = 0
  Get-Content $sums | ForEach-Object { $h, $f = $_ -split '  ', 2; $p = Join-Path $root $f
    if (-not (Test-Path $p)) { "MISSING $f"; $bad++ } elseif ((Get-FileHash -Algorithm SHA256 $p).Hash.ToLower() -ne $h) { "BAD     $f"; $bad++ } }
  if ($bad) { "$bad problem(s)"; exit 1 } else { 'All files match.' }
}
