<#
 Oracle bootstrap (Windows). Linux twin: scripts/bootstrap.sh
 Creates $ORACLE_HOME (default C:\Oracle) folders and installs the portable tools it needs:
 aria2 (winget) and kiwix-tools (portable zip, md5-checked). Does NOT install WSL, models or Lemonade.
 Usage: scripts\bootstrap.ps1 [-Persist] [-SkipTools]
#>
param([switch]$Persist, [switch]$SkipTools)
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$env:ORACLE_HOME = $OH
if ($Persist) { [Environment]::SetEnvironmentVariable('ORACLE_HOME', $OH, 'User'); "Persisted ORACLE_HOME=$OH for this user" }
foreach ($d in 'corpus','logs','models','tools','index','local') { New-Item -ItemType Directory -Force -Path (Join-Path $OH $d) | Out-Null }
"ORACLE_HOME=$OH"
if (-not $SkipTools) {
  if (-not (Get-Command aria2c -ErrorAction SilentlyContinue) -and -not (Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages') -Recurse -Filter aria2c.exe -ErrorAction SilentlyContinue)) {
    "Installing aria2 via winget..."; winget install --id aria2.aria2 -e --silent --accept-package-agreements --accept-source-agreements
  } else { 'aria2: present' }
  $kt = Join-Path $OH 'tools\kiwix-tools'
  if (-not (Get-ChildItem $kt -Recurse -Filter kiwix-serve.exe -ErrorAction SilentlyContinue)) {
    $v = '3.8.1'; $zip = Join-Path $OH "tools\kiwix-tools_win-x86_64-$v.zip"; $base = 'https://download.kiwix.org/release/kiwix-tools'
    "Downloading kiwix-tools $v..."; curl.exe -sS -L -o $zip "$base/kiwix-tools_win-x86_64-$v.zip"
    $want = ((curl.exe -sS -L "$base/kiwix-tools_win-x86_64-$v.zip.md5") -join ' ' -split '\s+')[0]
    if ((Get-FileHash -Algorithm MD5 $zip).Hash -ieq $want) { Expand-Archive $zip $kt -Force; 'kiwix-tools installed' } else { Write-Warning 'kiwix-tools md5 mismatch; not extracted' }
  } else { 'kiwix-tools: present' }
}
if (-not (Get-Command python -ErrorAction SilentlyContinue) -or (python --version 2>&1) -notmatch 'Python 3') { "NOTE: real Python 3 not found (only the Store stub?). Install later with: winget install Python.Python.3.12 (needed for the indexing step)" }
"Next: scripts\download.ps1 -Tier 1   (then scripts\status.ps1, scripts\serve.ps1)"
"LLM runtime: install Lemonade (lemonade.msi on Windows) or the llama.cpp Vulkan release; see README."
