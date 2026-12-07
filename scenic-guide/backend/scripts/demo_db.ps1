[CmdletBinding()]
param(
    [switch]$Fast,
    [switch]$Keep,
    [string]$Source
)

$ErrorActionPreference = "Stop"
$backendRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $backendRoot ".venv\Scripts\python.exe"
$script = Join-Path $PSScriptRoot "demo_db.py"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Backend virtual environment not found: $python"
}
if (-not (Test-Path -LiteralPath $script)) {
    throw "Demo script not found: $script"
}

$pythonArgs = @($script)
if ($Fast) {
    $pythonArgs += "--fast"
}
if ($Keep) {
    $pythonArgs += "--keep"
}
if ($Source) {
    $resolvedSource = (Resolve-Path -LiteralPath $Source).Path
    $pythonArgs += @("--source", $resolvedSource)
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
& chcp.com 65001 *> $null
& $python @pythonArgs
exit $LASTEXITCODE
