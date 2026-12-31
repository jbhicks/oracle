# Standing regression battery (retrieval + answer quality). Linux twin: scripts/battery.sh
#   .\scripts\battery.ps1                # CORE structure checks (no LLM)
#   .\scripts\battery.ps1 -Llm           # also answer every question (slow)
#   .\scripts\battery.ps1 -All -Llm      # full generality check including known-weak cases
#   .\scripts\battery.ps1 -Only fishing  # entries whose id contains 'fishing'
#   .\scripts\battery.ps1 -Domain dailymed,marine  # one or more knowledge domains
#   .\scripts\battery.ps1 -ListDomains    # show the domain map and exit
param([switch]$Llm, [switch]$All, [int]$Sample = 0, [string]$Only, [string]$Domain, [switch]$ListDomains, [switch]$Json)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.battery')
if ($Llm) { $a += '--llm' }
if ($All) { $a += '--all' }
if ($Domain) { $a += @('--domain', $Domain) }
if ($ListDomains) { $a += '--list-domains' }
if ($Sample) { $a += @('--sample', $Sample) }
if ($Only) { $a += @('--only', $Only) }
if ($Json) { $a += '--json' }
& $Py @a
exit $LASTEXITCODE
