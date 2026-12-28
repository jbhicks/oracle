# Post-install/post-restore health check. Linux twin: scripts/doctor.sh
# Usage: .\scripts\doctor.ps1 [-Strict] [-Json] [-Quick]
param([switch]$Strict, [switch]$Json, [switch]$Quick)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.doctor')
if ($Strict) { $a += '--strict' }
if ($Json) { $a += '--json' }
if ($Quick) { $a += '--quick' }
& $Py @a
exit $LASTEXITCODE
