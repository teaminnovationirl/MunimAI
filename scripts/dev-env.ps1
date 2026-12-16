# Dot-source before any build/test command on the Windows dev box:  . D:\munimai\scripts\dev-env.ps1
# Keeps every cache, temp file and tool on D: (C: is nearly full; see docs/AGENTS.md section 2).
$root = 'D:\munimai'
$env:UV_CACHE_DIR = "$root\.caches\uv"
$env:UV_PYTHON_INSTALL_DIR = "$root\.caches\uv-python"
$env:PIP_CACHE_DIR = "$root\.caches\pip"
$env:RUFF_CACHE_DIR = "$root\.caches\ruff"
$env:PNPM_HOME = "$root\.caches\pnpm"
$env:PNPM_STORE_DIR = "$root\.caches\pnpm-store"
$env:npm_config_store_dir = "$root\.caches\pnpm-store"   # the variable pnpm actually reads
$env:NPM_CONFIG_CACHE = "$root\.caches\npm"
$env:TEMP = "$root\.tmp"
$env:TMP = "$root\.tmp"
$env:PLAYWRIGHT_BROWSERS_PATH = "$root\.caches\ms-playwright"
$env:PATH = "$root\.tools\uv-py\Scripts;$root\.tools\npm-global;$env:PATH"
