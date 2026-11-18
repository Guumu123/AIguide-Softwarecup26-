[CmdletBinding()]
param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root "logs\demo"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Get-ListenerPid {
    param([int]$Port)
    $line = netstat -ano |
        Select-String -Pattern "[:.]$Port\s" |
        Select-String -Pattern "LISTENING" |
        Select-Object -First 1
    if (-not $line) {
        return $null
    }
    return [int](($line.ToString() -split "\s+")[-1])
}

function Wait-ForPort {
    param([int]$Port, [int]$Seconds = 40)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Get-ListenerPid -Port $Port) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Start-DemoProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$WorkingDirectory
    )
    $stdout = Join-Path $logDir "$Name.out.log"
    $stderr = Join-Path $logDir "$Name.err.log"
    $process = Start-Process `
        -FilePath $FilePath `
        -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdout `
        -RedirectStandardError $stderr `
        -PassThru
    Write-Host "[start] $Name (PID $($process.Id))"
}

$backendRoot = Join-Path $root "guide-pwa\backend"
$backendPython = Join-Path $backendRoot ".venv\Scripts\python.exe"
$avatarRoot = Join-Path $root "app-v2"
$avatarPython = Join-Path $avatarRoot ".venv\Scripts\python.exe"
$adminRoot = Join-Path $root "guide-pwa\admin"

if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found: $backendPython"
}
if (-not (Test-Path $avatarPython)) {
    throw "Digital human virtual environment not found: $avatarPython"
}
if (-not (Test-Path (Join-Path $adminRoot "node_modules"))) {
    throw "Admin dependencies not found. Run npm install in guide-pwa\admin first."
}

if (-not (Get-ListenerPid -Port 8000)) {
    Start-DemoProcess `
        -Name "backend" `
        -FilePath $backendPython `
        -Arguments @(
            "-m", "uvicorn", "app.main:app",
            "--app-dir", $backendRoot,
            "--host", "127.0.0.1",
            "--port", "8000"
        ) `
        -WorkingDirectory $backendRoot
} else {
    Write-Host "[skip] backend already listening on 8000"
}

if (-not (Get-ListenerPid -Port 12393)) {
    Start-DemoProcess `
        -Name "avatar" `
        -FilePath $avatarPython `
        -Arguments @("run_server.py") `
        -WorkingDirectory $avatarRoot
} else {
    Write-Host "[skip] digital human already listening on 12393"
}

if (-not (Get-ListenerPid -Port 5174)) {
    Start-DemoProcess `
        -Name "admin" `
        -FilePath "npm.cmd" `
        -Arguments @("run", "dev") `
        -WorkingDirectory $adminRoot
} else {
    Write-Host "[skip] admin already listening on 5174"
}

$ports = @(8000, 12393, 5174)
foreach ($port in $ports) {
    if (-not (Wait-ForPort -Port $port)) {
        Write-Warning "Port $port did not become ready. Check logs in $logDir."
    }
}

$envFile = Join-Path $root "guide-pwa\.env"
$omniConfigured = $false
if (Test-Path $envFile) {
    $omniConfigured = [bool](
        Get-Content $envFile |
            Where-Object { $_ -match "^\s*DASHSCOPE_API_KEY\s*=\s*\S+" }
    )
}

Write-Host ""
Write-Host "Digital human : http://127.0.0.1:12393"
Write-Host "Admin console : http://127.0.0.1:5174"
Write-Host "Knowledge API : http://127.0.0.1:8000/docs"
Write-Host "Qwen3-Omni    : $(if ($omniConfigured) { 'configured' } else { 'local fallback' })"
Write-Host "Logs          : $logDir"

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:12393"
    Start-Process "http://127.0.0.1:5174"
}
