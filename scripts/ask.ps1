# Ask the library from the command line. Linux twin: scripts/ask.sh
#   .\scripts\ask.ps1 how do I treat a deep cut      (-NoLLM for sources only)
param([switch]$NoLLM, [Parameter(ValueFromRemainingArguments = $true)][string[]]$Question)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.query') + $Question
if ($NoLLM) { $a += '--no-llm' }
& $Py @a
