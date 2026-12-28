# Check that every Markdown cross-reference in the repo resolves. Linux twin: scripts/checkdocs.sh
# Usage: .\scripts\checkdocs.ps1 [PATH ...]    # default: the whole repo; exit 1 if anything is broken
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$env:ORACLE_HOME = $OH
$Repo = Split-Path $PSScriptRoot -Parent
$Py = Join-Path $OH 'venv\Scripts\python.exe'
if (-not (Test-Path $Py)) {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if (-not $cmd) { throw "Python not found; install Python 3.10+ or create $OH\venv" }
  $Py = $cmd.Source
}
$env:PYTHONPATH = $Repo
& $Py -m oracle.docs_check @args
exit $LASTEXITCODE
