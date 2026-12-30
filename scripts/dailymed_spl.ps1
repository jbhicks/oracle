# Fetch DailyMed SPL release zips (NLM public release of the FDA SPL corpus) and bundle each
# into corpus\md\dailymed-<part>.md so the indexer can read them. Photos dominate the zips;
# the text is ~2 MB per part. A books.csv row is appended per part when missing.
# Linux twin: scripts/dailymed_spl.sh
#   .\scripts\dailymed_spl.ps1                                          # all 18 human parts (12 OTC + 6 Rx)
#   .\scripts\dailymed_spl.ps1 dm_spl_release_human_otc_part1.zip       # specific parts only
param([string[]]$Parts)
. (Join-Path $PSScriptRoot '_py.ps1')
$Dir = Join-Path $env:ORACLE_HOME 'local\dailymed'
$MdDir = Join-Path $env:ORACLE_HOME 'corpus\md'
New-Item -ItemType Directory -Force $Dir, $MdDir | Out-Null
$Base = 'https://dailymed-data.nlm.nih.gov/public-release-files'
if ($Parts) { $list = $Parts } else {
  $list = @()
  1..12 | ForEach-Object { $list += "dm_spl_release_human_otc_part$_.zip" }
  1..6  | ForEach-Object { $list += "dm_spl_release_human_rx_part$_.zip" }
}
$Man = Join-Path $Repo 'manifest\books.csv'
foreach ($part in $list) {
  $short = (($part -replace '^dm_spl_release_human_', '') -replace '\.zip$', '') -replace '_part(\d+)$', 'p$1'
  $out = Join-Path $MdDir "dailymed-$short.md"
  $zip = Join-Path $Dir $part
  if ((Test-Path $out) -and (Get-Item $out).Length -gt 0 -and
      (Select-String -Path $Man -Pattern "^dailymed-$short," -Quiet)) {
    Write-Host "skip $part (already bundled)"
    continue
  }
  if (-not (Test-Path $zip) -or (Get-Item $zip).Length -eq 0) {
    Write-Host "fetch $part ..."
    curl.exe -4sL --retry 3 --max-time 3600 "$Base/$part" -o "$zip.part"
    Move-Item -Force "$zip.part" $zip
  }
  Write-Host "bundle $part -> $out"
  Push-Location $Repo
  try { & $Py -m oracle.spldocs $out $zip } finally { Pop-Location }
  $md5 = (Get-FileHash -Algorithm MD5 $out).Hash.ToLower()
  $gb = [math]::Round((Get-Item $out).Length / 1e9, 4)
  if (-not (Select-String -Path $Man -Pattern "^dailymed-$short," -Quiet)) {
    $n = [regex]::Match($short, '\d+$').Value
    $kind = if ($short -like 'otc*') { 'over-the-counter' } else { 'prescription' }
    Add-Content $Man "dailymed-$short,DailyMed SPL $kind drug labels part $n (NLM public release),$Base/$part,medical,$gb,US gov public domain,3,md5:$md5,dailymed-$short.md"
  }
  Remove-Item $zip
}
Write-Host 'next: scripts\index.ps1 -Tier 3   (picks up the new dailymed-* rows)'
