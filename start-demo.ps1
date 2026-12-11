[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$SkipDify
)

# 命令行启动器：按端口复用已运行服务，缺失时隐藏启动并等待就绪。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $root "logs\demo"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Get-ListenerPid {
    # 按端口查询正在监听的本机进程，用于判断服务是否已经启动。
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
    # 在限定时间内轮询端口，避免服务尚未就绪就打开页面。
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
    # 隐藏窗口启动进程，并把 stdout/stderr 统一写入 logs/demo。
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

function Test-DifyWeb {
    try {
        $response = Invoke-WebRequest `
            -UseBasicParsing `
            -Uri "http://127.0.0.1/" `
            -TimeoutSec 3 `
            -ErrorAction Stop
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 400
    }
    catch {
        return $false
    }
}

function Test-DockerEngine {
    param([string]$DockerPath = "docker.exe")
    & $DockerPath info *> $null
    return $LASTEXITCODE -eq 0
}

function Wait-DifyWeb {
    param([int]$Seconds = 180)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-DifyWeb) {
            return $true
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Start-Dify {
    # 优先复用已就绪的 Dify；否则启动 Docker Desktop 并执行 Compose。
    if (Test-DifyWeb) {
        Write-Host "[skip] Dify already ready at http://127.0.0.1"
        return $true
    }

    $composeRoot = Join-Path $root "scenic-guide\infra\dify\docker"
    $composeFile = Join-Path $composeRoot "docker-compose.yaml"
    if (-not (Test-Path -LiteralPath $composeFile)) {
        Write-Warning "Dify Compose file not found: $composeFile"
        return $false
    }

    $dockerCommand = Get-Command docker.exe -ErrorAction SilentlyContinue
    $dockerPath = if ($dockerCommand) { $dockerCommand.Source } else { $null }
    if (-not $dockerPath) {
        $dockerFallback = Join-Path $env:ProgramFiles "Docker\Docker\resources\bin\docker.exe"
        if (Test-Path -LiteralPath $dockerFallback) {
            $dockerPath = $dockerFallback
        }
    }
    if (-not $dockerPath) {
        Write-Warning "docker.exe not found. Install Docker Desktop or add it to PATH."
        return $false
    }

    if (-not (Test-DockerEngine -DockerPath $dockerPath)) {
        $dockerDesktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if (-not (Get-Process -Name "Docker Desktop" -ErrorAction SilentlyContinue)) {
            if (-not (Test-Path -LiteralPath $dockerDesktop)) {
                Write-Warning "Docker Desktop not found: $dockerDesktop"
                return $false
            }
            Write-Host "[start] Docker Desktop"
            Start-Process -FilePath $dockerDesktop -WindowStyle Hidden
        }

        Write-Host "[wait] Docker engine (max 180 seconds)"
        $deadline = (Get-Date).AddSeconds(180)
        while ((Get-Date) -lt $deadline -and -not (Test-DockerEngine -DockerPath $dockerPath)) {
            Start-Sleep -Seconds 3
        }
        if (-not (Test-DockerEngine -DockerPath $dockerPath)) {
            Write-Warning "Docker engine did not become ready."
            return $false
        }
    }

    Write-Host "[start] Dify containers"
    Push-Location -LiteralPath $composeRoot
    try {
        $difyLog = Join-Path $logDir "console-dify.log"
        & $dockerPath compose up -d 2>&1 |
            Tee-Object -FilePath $difyLog -Append
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "docker compose up -d failed with exit code $LASTEXITCODE."
            return $false
        }
    }
    finally {
        Pop-Location
    }

    Write-Host "[wait] Dify Web (max 180 seconds)"
    if (-not (Wait-DifyWeb -Seconds 180)) {
        Write-Warning "Dify Web did not become ready. Check $difyLog."
        return $false
    }
    Write-Host "[ready] Dify at http://127.0.0.1"
    return $true
}

$backendRoot = Join-Path $root "scenic-guide\backend"
$backendPython = Join-Path $backendRoot ".venv\Scripts\python.exe"
$avatarRoot = Join-Path $root "digital-human"
$avatarPython = Join-Path $avatarRoot ".venv\Scripts\python.exe"
$adminRoot = Join-Path $root "scenic-guide\admin"

if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found: $backendPython"
}
if (-not (Test-Path $avatarPython)) {
    throw "Digital human virtual environment not found: $avatarPython"
}
if (-not (Test-Path (Join-Path $adminRoot "node_modules"))) {
    throw "Admin dependencies not found. Run npm install in scenic-guide\admin first."
}

# 1. 知识网关：数字人和管理后台都依赖它。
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

# 2. 数字人：Open-LLM-VTuber Web 服务和 Live2D 前端。
if (-not (Get-ListenerPid -Port 12393)) {
    Start-DemoProcess `
        -Name "avatar" `
        -FilePath $avatarPython `
        -Arguments @("run_server.py") `
        -WorkingDirectory $avatarRoot
} else {
    Write-Host "[skip] digital human already listening on 12393"
}

# 3. 管理后台：Vue + Vite 开发服务。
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

# 4. Dify 是可选 RAG 依赖；失败时知识网关会回退本地检索。
$difyReady = $null
if ($SkipDify) {
    Write-Host "[skip] Dify disabled by -SkipDify"
}
else {
    $difyReady = Start-Dify
}

$envFile = Join-Path $root "scenic-guide\.env"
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
Write-Host "Dify          : $(if ($null -eq $difyReady) { 'skipped' } elseif ($difyReady) { 'ready at http://127.0.0.1' } else { 'unavailable; local fallback' })"
Write-Host "Logs          : $logDir"

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:12393"
    Start-Process "http://127.0.0.1:5174"
}
