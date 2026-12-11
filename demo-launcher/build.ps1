$ErrorActionPreference = "Stop"

$launcherRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $launcherRoot
$sourcePath = Join-Path $launcherRoot "Program.cs"
$iconPath = Join-Path $launcherRoot "digital-human.ico"
$iconSource = Join-Path $projectRoot "digital-human\avatars\deepfish.png"
$iconBuilder = Join-Path $launcherRoot "make-icon.ps1"
# Output name is now the desktop app name; the launcher only starts the local app.
$outputName = (-join ([char[]](0x666F, 0x533A, 0x5BFC, 0x89C8, 0x6570, 0x5B57, 0x4EBA, 0x540E, 0x53F0))) + ".exe"
$outputPath = Join-Path $projectRoot $outputName

if ($PSVersionTable.PSEdition -ne "Desktop") {
    $windowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path $windowsPowerShell)) {
        throw "Windows PowerShell 5.1 not found: $windowsPowerShell"
    }
    & $windowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $MyInvocation.MyCommand.Path
    exit $LASTEXITCODE
}

if (-not (Test-Path $sourcePath)) {
    throw "Source file not found: $sourcePath"
}

$rebuildIcon = -not (Test-Path -LiteralPath $iconPath)
if (-not $rebuildIcon -and (Test-Path -LiteralPath $iconSource)) {
    $rebuildIcon = (Get-Item -LiteralPath $iconSource).LastWriteTime -gt (Get-Item -LiteralPath $iconPath).LastWriteTime
}
if ($rebuildIcon) {
    & (Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe") `
        -NoProfile -ExecutionPolicy Bypass -File $iconBuilder
    if ($LASTEXITCODE -ne 0) {
        throw "Icon build failed."
    }
}

if (Test-Path $outputPath) {
    Remove-Item -LiteralPath $outputPath -Force
}

$compiler = Join-Path $env:SystemRoot "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path $env:SystemRoot "Microsoft.NET\Framework\v4.0.30319\csc.exe"
}
if (-not (Test-Path -LiteralPath $compiler)) {
    throw "C# compiler not found. Windows .NET Framework 4.x is required."
}

& $compiler `
    /nologo `
    /target:winexe `
    "/out:$outputPath" `
    "/win32icon:$iconPath" `
    /reference:System.dll `
    /reference:System.Core.dll `
    /reference:System.Drawing.dll `
    /reference:System.Windows.Forms.dll `
    $sourcePath

if ($LASTEXITCODE -ne 0) {
    throw "C# compilation failed with exit code $LASTEXITCODE."
}

Write-Host "Built: $outputPath"

