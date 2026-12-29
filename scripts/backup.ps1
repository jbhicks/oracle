# Oracle state backup/restore. Linux twin: scripts/backup.sh
# Usage:
#   .\scripts\backup.ps1                         # small archive: local/, openwebui/data, Lemonade configs (+ strixite/oracle-web configs on Linux)
#   .\scripts\backup.ps1 -WithIndex              # also the RAG index (100+ GB)
#   .\scripts\backup.ps1 -WithCorpus             # also the corpus (270+ GB)
#   .\scripts\backup.ps1 -List FILE
#   .\scripts\backup.ps1 -Restore FILE [-Target DIR]
# Deliberately does not require the Oracle venv: a restore often runs before it exists.
param(
  [string]$Output,
  [switch]$WithIndex,
  [switch]$WithCorpus,
  [switch]$WithModels,
  [string]$List,
  [string]$Restore,
  [string]$Target
)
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
$a = @('-m', 'oracle.backup')
if ($Output) { $a += @('--output', $Output) }
if ($WithIndex) { $a += '--with-index' }
if ($WithCorpus) { $a += '--with-corpus' }
if ($WithModels) { $a += '--with-models' }
if ($List) { $a += @('--list', $List) }
if ($Restore) { $a += @('--restore', $Restore) }
if ($Target) { $a += @('--target', $Target) }
& $Py @a
exit $LASTEXITCODE
