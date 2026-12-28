# Shared helper: returns the Oracle venv python, creating the venv on first use. Linux twin: scripts/_py.sh
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$env:ORACLE_HOME = $OH
$Repo = Split-Path $PSScriptRoot -Parent
$Venv = Join-Path $OH 'venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $Py)) {
  $base = (Get-Command py -ErrorAction SilentlyContinue)
  if ($base) { & py -3.12 -m venv $Venv } else { & python -m venv $Venv }
  & $Py -m pip install -q --upgrade pip
  & $Py -m pip install -q -r (Join-Path $Repo 'requirements.txt')
}
$env:PYTHONPATH = $Repo
$env:PYTHONIOENCODING = 'utf-8'
