# Standing regression battery (retrieval + answer quality). Linux twin: scripts/battery.sh
#   .\scripts\battery.ps1                # CORE structure checks (no LLM)
#   .\scripts\battery.ps1 -Llm           # also answer every question (slow)
#   .\scripts\battery.ps1 -All -Llm      # full generality check including known-weak cases
#   .\scripts\battery.ps1 -Only fishing  # entries whose id contains 'fishing'
param([switch]$Llm, [switch]$All, [int]$Sample = 0, [string]$Only, [switch]$Json)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.battery')
if ($Llm) { $a += '--llm' }
if ($All) { $a += '--all' }
if ($Sample) { $a += @('--sample', $Sample) }
if ($Only) { $a += @('--only', $Only) }
if ($Json) { $a += '--json' }
& $Py @a
exit $LASTEXITCODE
