# Check downloaded library PDFs (manifest/books.csv) open and are not distribution-restricted. Linux twin: scripts/verify_books.sh
#   .\scripts\verify_books.ps1              # report only -> logs\verify_books.csv
#   .\scripts\verify_books.ps1 -Quarantine  # also move restricted files to local\quarantine
param([switch]$Quarantine, [string]$Only)
. (Join-Path $PSScriptRoot '_py.ps1')
$a = @('-m', 'oracle.verify_books')
if ($Quarantine) { $a += '--quarantine' }
if ($Only) { $a += @('--only', $Only) }
& $Py @a
