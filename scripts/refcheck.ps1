# Re-verify VERIFIED critical-numbers against their cited sources. Linux twin: scripts/refcheck.sh
#   .\scripts\refcheck.ps1          # fetch, diff, update the baseline
#   .\scripts\refcheck.ps1 -Dry     # report only, do not update the baseline
param([switch]$Dry)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.refcheck')
if ($Dry) { $a += '--dry' }
& $Py @a
exit $LASTEXITCODE
