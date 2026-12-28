# Open WebUI front end (ChatGPT-style) on http://127.0.0.1:8095, localhost only. Linux twin: scripts/openwebui.sh
# Its "oracle" model is Oracle's own RAG pipeline (web UI server, /v1) so answers carry citations.
# Install once: python -m venv $OH\openwebui\venv ; $OH\openwebui\venv\Scripts\pip install open-webui
param([int]$Port = 8095, [switch]$Background, [switch]$Lemonade, [int]$OraclePort = 8090)
$OH = if ($env:ORACLE_HOME) { $env:ORACLE_HOME } else { 'C:\Oracle' }
$Root = Join-Path $OH 'openwebui'
$Exe = Join-Path $Root 'venv\Scripts\open-webui.exe'
if (-not (Test-Path $Exe)) { Write-Error "Open WebUI is not installed: $Exe (see README, 'Open WebUI front end')"; exit 1 }
$Data = Join-Path $Root 'data'
New-Item -ItemType Directory -Force $Data, (Join-Path $OH 'logs') | Out-Null
$urls = "http://127.0.0.1:$OraclePort/v1"; $keys = 'none'
if ($Lemonade) { $urls += ';http://127.0.0.1:13305/api/v1'; $keys += ';none' }   # raw Lemonade models; picking an unloaded one makes Lemonade swap models
$e = @{
  DATA_DIR = $Data; WEBUI_AUTH = 'False'; ENABLE_PERSISTENT_CONFIG = 'False'
  ENABLE_OLLAMA_API = 'False'; ENABLE_OPENAI_API = 'True'; OPENAI_API_BASE_URLS = $urls; OPENAI_API_KEYS = $keys
  OFFLINE_MODE = 'True'; HF_HUB_OFFLINE = '1'; RAG_EMBEDDING_MODEL_AUTO_UPDATE = 'False'; RAG_RERANKING_MODEL_AUTO_UPDATE = 'False'
  ANONYMIZED_TELEMETRY = 'False'; DO_NOT_TRACK = 'True'; SCARF_NO_ANALYTICS = 'True'
  ENABLE_VERSION_UPDATE_CHECK = 'False'; ENABLE_COMMUNITY_SHARING = 'False'; ENABLE_SIGNUP = 'False'
  ENABLE_TITLE_GENERATION = 'False'; ENABLE_TAGS_GENERATION = 'False'; ENABLE_FOLLOW_UP_GENERATION = 'False'
  ENABLE_AUTOCOMPLETE_GENERATION = 'False'; ENABLE_SEARCH_QUERY_GENERATION = 'False'; ENABLE_RETRIEVAL_QUERY_GENERATION = 'False'
  CORS_ALLOW_ORIGIN = "http://127.0.0.1:$Port;http://localhost:$Port"
  # embedded in the Oracle page (CHAT tab on :$OraclePort): oracle model preselected, chat id forwarded so the
  # side panel can match sources to the chat, and only the Oracle page (or Open WebUI itself) may frame it
  DEFAULT_MODELS = 'oracle'; ENABLE_FORWARD_USER_INFO_HEADERS = 'True'
  CONTENT_SECURITY_POLICY = "frame-ancestors 'self' http://127.0.0.1:$OraclePort http://localhost:$OraclePort"
  PYTHONUTF8 = '1'
}
foreach ($k in $e.Keys) { Set-Item -Path "Env:$k" -Value $e[$k] }
# Pip-Boy skin: Open WebUI's index.html loads /static/custom.css and /static/loader.js (empty hooks) and copies
# frontend/static into its static dir at startup, so drop the repo's versions there before each start
$Theme = Join-Path $PSScriptRoot '..\openwebui-theme'
$Pkg = & (Join-Path $Root 'venv\Scripts\python.exe') -c "import importlib.util as u; print(u.find_spec('open_webui').submodule_search_locations[0])"
$Static = Join-Path $Pkg 'frontend\static'
if ((Test-Path $Static) -and (Test-Path $Theme)) {
  foreach ($f in 'custom.css', 'loader.js') { Copy-Item -Force (Join-Path $Theme $f) (Join-Path $Static $f) }
} else { Write-Warning "Oracle theme not applied (missing $Static or $Theme)" }
$args2 = @('serve', '--host', '127.0.0.1', '--port', $Port)
if ($Background) {
  $logs = Join-Path $OH 'logs'
  $p = Start-Process -FilePath $Exe -ArgumentList $args2 -WorkingDirectory $Data -WindowStyle Hidden -PassThru `
       -RedirectStandardOutput (Join-Path $logs 'openwebui.out') -RedirectStandardError (Join-Path $logs 'openwebui.err')
  "Open WebUI on http://127.0.0.1:$Port (pid $($p.Id)); first start takes a minute. Logs: $logs\openwebui.out"
} else { Set-Location $Data; & $Exe @args2 }