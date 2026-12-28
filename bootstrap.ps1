# Top-level entry: runs scripts\bootstrap.ps1. Linux twin: ./bootstrap.sh
& (Join-Path $PSScriptRoot 'scripts\bootstrap.ps1') @args
