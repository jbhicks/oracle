# Bundle the Meshtastic docs (Docusaurus Markdown, meshtastic/meshtastic repo) into
# $ORACLE_HOME\corpus\md\meshtastic-docs.md so the indexer can read them (ingest learned .md).
# Linux twin: scripts/meshtastic_docs.sh
#   .\scripts\meshtastic_docs.ps1            # clone/update the docs repo under local\, rebuild the bundle
#   .\scripts\meshtastic_docs.ps1 -Keep      # keep the bundle even if the clone fails (stale is fine)
param([switch]$Keep)
. (Join-Path $PSScriptRoot '_py.ps1')
$Src = Join-Path $env:ORACLE_HOME 'local\meshtastic-src'
$Out = Join-Path $env:ORACLE_HOME 'corpus\md\meshtastic-docs.md'
if (Test-Path (Join-Path $Src '.git')) {
  git -C $Src fetch -q --depth 1 origin
  git -C $Src reset -q --hard origin/HEAD
} else {
  New-Item -ItemType Directory -Force (Split-Path $Src) | Out-Null
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/meshtastic/meshtastic.git $Src
  git -C $Src sparse-checkout set docs
}
if (-not (Test-Path (Join-Path $Src 'docs'))) {
  Write-Error 'clone has no docs\ (offline?)'
  if ($Keep) { exit 0 } else { exit 1 }
}
Push-Location $Repo
try { & $Py -m oracle.meshdocs (Join-Path $Src 'docs') $Out } finally { Pop-Location }
Write-Host 'next: scripts\index.ps1 -Only meshtastic-docs'
