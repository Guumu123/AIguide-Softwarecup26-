[CmdletBinding()]
param(
    [switch]$SelfTest,
    [switch]$BuildOnly,
    [string]$PreviewPath
)

# 源码展示导航：从 nav-items.json 读取源码位置，点击后用 VS Code 跳转。
$ErrorActionPreference = "Stop"

$script:ToolRoot = $PSScriptRoot
$script:ProjectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$script:ConfigPath = Join-Path $PSScriptRoot "nav-items.json"
$script:LogPath = Join-Path $PSScriptRoot "source-navigator.log"
$script:DemoScript = Join-Path $script:ProjectRoot "scenic-guide\backend\scripts\demo_db.ps1"
$script:StatusLabel = $null
$script:CodeCommand = $null
$script:ToolTip = $null

$configText = [System.IO.File]::ReadAllText($script:ConfigPath, [System.Text.Encoding]::UTF8)
$script:Config = $configText | ConvertFrom-Json
$script:Ui = $script:Config.ui

function Write-NavLog {
    param([string]$Message)

    try {
        $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
        [System.IO.File]::AppendAllText(
            $script:LogPath,
            $line + [Environment]::NewLine,
            [System.Text.Encoding]::UTF8
        )
    }
    catch {
    }
}

function Get-AllNavigationItems {
    # 把所有分区条目展开为统一对象，并解析相对路径和行号。
    $result = @()
    foreach ($section in $script:Config.sections) {
        foreach ($item in $section.items) {
            $result += [pscustomobject]@{
                Section = $section.title
                Label = $item.label
                RelativePath = $item.path
                FullPath = Join-Path $script:ProjectRoot $item.path
                Line = [int]$item.line
                Anchor = [string]$item.anchor
            }
        }
    }
    return $result
}

function Get-PathProblems {
    # 自检源码文件是否存在、行号是否落在文件范围内，以及锚点文字是否仍然匹配。
    $problems = @()

    foreach ($item in Get-AllNavigationItems) {
        if (-not (Test-Path -LiteralPath $item.FullPath -PathType Leaf)) {
            $problems += "Missing file: $($item.RelativePath)"
            continue
        }

        # 源码文件是无 BOM 的 UTF-8，必须显式指定编码读取；
        # 否则 PowerShell 5.1 会按系统 ANSI 代码页解码，中文行会被吞掉、行号整体错位。
        $content = @([System.IO.File]::ReadAllLines($item.FullPath, [System.Text.Encoding]::UTF8))
        $lineCount = $content.Count
        if ($item.Line -lt 1 -or $item.Line -gt $lineCount) {
            $problems += "Line out of range: $($item.RelativePath):$($item.Line) (1-$lineCount)"
            continue
        }

        if ($item.Anchor) {
            $actual = $content[$item.Line - 1]
            if (-not $actual.Contains($item.Anchor)) {
                $problems += "Anchor mismatch: $($item.RelativePath):$($item.Line) (expected '$($item.Anchor)')"
            }
        }
    }

    if (-not (Test-Path -LiteralPath $script:DemoScript -PathType Leaf)) {
        $problems += "Missing demo script: $($script:DemoScript)"
    }

    return $problems
}

function Resolve-CodeCommand {
    $registryKeys = @(
        "HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\Code.exe",
        "HKLM:\Software\Microsoft\Windows\CurrentVersion\App Paths\Code.exe"
    )

    foreach ($key in $registryKeys) {
        if (-not (Test-Path $key)) {
            continue
        }
        $candidate = (Get-ItemProperty -LiteralPath $key).'(default)'
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }

    foreach ($candidatePath in @(
        "$env:LOCALAPPDATA\Programs\Microsoft VS Code\Code.exe",
        "$env:ProgramFiles\Microsoft VS Code\Code.exe",
        "D:\Microsoft VS Code\Code.exe"
    )) {
        if (Test-Path -LiteralPath $candidatePath -PathType Leaf) {
            return $candidatePath
        }
    }

    $codeExe = Get-Command code.exe -ErrorAction SilentlyContinue
    if ($codeExe) {
        return $codeExe.Source
    }
    $codeCmd = Get-Command code.cmd -ErrorAction SilentlyContinue
    if ($codeCmd) {
        return $codeCmd.Source
    }

    return $null
}

function Set-Status {
    param(
        [string]$Message,
        [System.Drawing.Color]$Color
    )

    if ($null -eq $script:StatusLabel) {
        return
    }

    $script:StatusLabel.Text = $script:Ui.statusPrefix + $Message
    $script:StatusLabel.ForeColor = $Color
    [System.Windows.Forms.Application]::DoEvents()
}

function Show-ActionError {
    param([System.Exception]$Exception)

    $message = $Exception.Message
    Write-NavLog "ERROR: $message"
    Set-Status $message ([System.Drawing.Color]::FromArgb(176, 42, 42))
    [void][System.Windows.Forms.MessageBox]::Show(
        $message,
        $script:Ui.openFailed,
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    )
}

function Open-SourceAtLine {
    # 调用 VS Code 的 --goto 参数打开指定文件和行号。
    param(
        [string]$Path,
        [int]$Line
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Source file not found: $Path"
    }
    if (-not $script:CodeCommand) {
        throw $script:Ui.codeNotFound
    }

    $lineNumber = [Math]::Max(1, $Line)
    $target = "{0}:{1}" -f $Path, $lineNumber
    $extension = [System.IO.Path]::GetExtension($script:CodeCommand)

    if ($extension -ieq ".cmd" -or $extension -ieq ".bat") {
        $commandLine = '"{0}" --reuse-window --goto "{1}"' -f $script:CodeCommand, $target
        Start-Process -FilePath "cmd.exe" `
            -ArgumentList @("/d", "/s", "/c", $commandLine) `
            -WindowStyle Hidden | Out-Null
    }
    else {
        Start-Process -FilePath $script:CodeCommand `
            -ArgumentList @("--reuse-window", "--goto", $target) | Out-Null
    }
}

function Start-DemoRun {
    # 新开 PowerShell 窗口运行数据库只读临时副本演示。
    param([switch]$Fast)

    if (-not (Test-Path -LiteralPath $script:DemoScript -PathType Leaf)) {
        throw "Demo script not found: $($script:DemoScript)"
    }

    $argumentList = @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-NoExit",
        "-File", $script:DemoScript
    )
    if ($Fast) {
        $argumentList += "-Fast"
    }

    Start-Process -FilePath "powershell.exe" `
        -ArgumentList $argumentList `
        -WorkingDirectory $script:ProjectRoot `
        -WindowStyle Normal | Out-Null

    if ($Fast) {
        Set-Status $script:Ui.demoStartedFast ([System.Drawing.Color]::FromArgb(31, 111, 92))
    }
    else {
        Set-Status $script:Ui.demoStartedFull ([System.Drawing.Color]::FromArgb(31, 111, 92))
    }
}

function Open-DatabasePreload {
    $databaseSection = $script:Config.sections |
        Where-Object { $_.key -eq "database" } |
        Select-Object -First 1
    if (-not $databaseSection) {
        throw "Database section is missing from nav-items.json"
    }

    Set-Status $script:Ui.preloadStarted ([System.Drawing.Color]::FromArgb(31, 111, 92))
    foreach ($item in $databaseSection.items) {
        $fullPath = Join-Path $script:ProjectRoot $item.path
        Open-SourceAtLine -Path $fullPath -Line ([int]$item.line)
        Start-Sleep -Milliseconds 350
    }
    Set-Status $script:Ui.preloadDone ([System.Drawing.Color]::FromArgb(31, 111, 92))
}

function Check-AllPathsInteractive {
    # 检查所有导航项并弹窗反馈问题列表。
    $problems = @(Get-PathProblems)
    if ($problems.Count -eq 0) {
        Set-Status $script:Ui.allPathsOk ([System.Drawing.Color]::FromArgb(31, 111, 92))
        [void][System.Windows.Forms.MessageBox]::Show(
            $script:Ui.allPathsOk,
            $script:Ui.allOkayTitle,
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information
        )
        return
    }

    $message = $problems -join [Environment]::NewLine
    Write-NavLog $message
    Set-Status $script:Ui.pathsFailedTitle ([System.Drawing.Color]::FromArgb(176, 42, 42))
    [void][System.Windows.Forms.MessageBox]::Show(
        $message,
        $script:Ui.pathsFailedTitle,
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Warning
    )
}

if ($SelfTest) {
    Write-Host "Project root : $($script:ProjectRoot)"
    Write-Host "Config       : $($script:ConfigPath)"
    Write-Host "Demo script  : $($script:DemoScript)"
    $code = Resolve-CodeCommand
    Write-Host "VS Code      : $(if ($code) { $code } else { 'NOT FOUND' })"
    $items = @(Get-AllNavigationItems)
    $problems = @(Get-PathProblems)
    Write-Host "Nav items    : $($items.Count)"
    Write-Host "Anchors      : $(@($items | Where-Object { $_.Anchor }).Count)"
    Write-Host "Problems     : $($problems.Count)"
    foreach ($problem in $problems) {
        Write-Host "  - $problem"
    }
    if (-not $code) {
        Write-Host "  - VS Code command not found"
        exit 1
    }
    if ($problems.Count -gt 0) {
        exit 1
    }
    Write-Host "SELF-TEST OK"
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

[void][System.Windows.Forms.Application]::EnableVisualStyles()
[void][System.Windows.Forms.Application]::SetCompatibleTextRenderingDefault($false)

$script:CodeCommand = Resolve-CodeCommand

$colors = @{
    Background = [System.Drawing.ColorTranslator]::FromHtml("#F3F5F1")
    Header = [System.Drawing.ColorTranslator]::FromHtml("#173D34")
    HeaderMuted = [System.Drawing.ColorTranslator]::FromHtml("#BFD4CA")
    Accent = [System.Drawing.ColorTranslator]::FromHtml("#1F6F5C")
    AccentDark = [System.Drawing.ColorTranslator]::FromHtml("#145346")
    AccentSoft = [System.Drawing.ColorTranslator]::FromHtml("#E3F0E9")
    Ink = [System.Drawing.ColorTranslator]::FromHtml("#1F2D28")
    Muted = [System.Drawing.ColorTranslator]::FromHtml("#60736B")
    Border = [System.Drawing.ColorTranslator]::FromHtml("#CBD8D1")
    White = [System.Drawing.Color]::White
    Footer = [System.Drawing.ColorTranslator]::FromHtml("#E7ECE8")
    Danger = [System.Drawing.ColorTranslator]::FromHtml("#B02A2A")
}

$titleFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 18, [System.Drawing.FontStyle]::Bold)
$subtitleFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 9.5)
$sectionFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 10.5, [System.Drawing.FontStyle]::Bold)
$buttonFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 9.5)
$bodyFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 9.5)
$smallFont = [System.Drawing.Font]::new("Microsoft YaHei UI", 8.5)

function New-FlatButton {
    param(
        [string]$Text,
        [int]$Width,
        [int]$Height,
        [System.Drawing.Color]$BackColor,
        [System.Drawing.Color]$ForeColor,
        [System.Drawing.Color]$BorderColor,
        [System.Drawing.Font]$Font
    )

    $button = New-Object System.Windows.Forms.Button
    $button.Text = $Text
    $button.Width = $Width
    $button.Height = $Height
    $button.BackColor = $BackColor
    $button.ForeColor = $ForeColor
    $button.Font = $Font
    $button.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
    $button.FlatAppearance.BorderSize = 1
    $button.FlatAppearance.BorderColor = $BorderColor
    $button.FlatAppearance.MouseOverBackColor = [System.Drawing.ColorTranslator]::FromHtml("#D8E9E1")
    $button.FlatAppearance.MouseDownBackColor = [System.Drawing.ColorTranslator]::FromHtml("#C9DED4")
    $button.Cursor = [System.Windows.Forms.Cursors]::Hand
    $button.UseVisualStyleBackColor = $false
    return $button
}

function New-SourceButton {
    param($Item)

    $fileName = Split-Path -Leaf $Item.path
    $text = "{0}`n{1}:{2}" -f $Item.label, $fileName, $Item.line
    $button = New-FlatButton `
        -Text $text `
        -Width 238 `
        -Height 52 `
        -BackColor $colors.White `
        -ForeColor $colors.Ink `
        -BorderColor $colors.Border `
        -Font $buttonFont

    $button.TextAlign = [System.Drawing.ContentAlignment]::MiddleLeft
    $button.Padding = [System.Windows.Forms.Padding]::new(12, 0, 8, 0)
    $button.Margin = [System.Windows.Forms.Padding]::new(0, 0, 10, 10)
    $fullPath = Join-Path $script:ProjectRoot $Item.path
    $button.Tag = [pscustomobject]@{
        Path = $fullPath
        RelativePath = $Item.path
        Line = [int]$Item.line
        Label = $Item.label
    }
    $button.Add_Click({
        try {
            $tag = $this.Tag
            Open-SourceAtLine -Path $tag.Path -Line $tag.Line
            Set-Status ("已打开 {0}:{1}" -f $tag.RelativePath, $tag.Line) $colors.Accent
        }
        catch {
            Show-ActionError $_.Exception
        }
    })
    if ($script:ToolTip) {
        $script:ToolTip.SetToolTip($button, "$($Item.path):$($Item.line)" + $(if ($Item.anchor) { "  $($Item.anchor)" } else { "" }))
    }
    return $button
}

function New-SectionCard {
    param($Section)

    $buttonCount = @($Section.items).Count
    $rowCount = [Math]::Ceiling($buttonCount / 3.0)
    $cardHeight = 38 + ($rowCount * 62)

    $group = New-Object System.Windows.Forms.GroupBox
    $group.Text = "{0}    {1}" -f $Section.title, $Section.time
    $group.Width = 786
    $group.Height = $cardHeight
    $group.BackColor = $colors.White
    $group.ForeColor = $colors.Ink
    $group.Font = $sectionFont
    $group.Padding = [System.Windows.Forms.Padding]::new(12, 10, 12, 12)
    $group.Margin = [System.Windows.Forms.Padding]::new(0, 0, 0, 8)

    $flow = New-Object System.Windows.Forms.FlowLayoutPanel
    $flow.Location = [System.Drawing.Point]::new(10, 26)
    $flow.Size = [System.Drawing.Size]::new(764, ($rowCount * 62))
    $flow.FlowDirection = [System.Windows.Forms.FlowDirection]::LeftToRight
    $flow.WrapContents = $true
    $flow.BackColor = $colors.White

    foreach ($item in $Section.items) {
        [void]$flow.Controls.Add((New-SourceButton $item))
    }

    [void]$group.Controls.Add($flow)
    return $group
}

function New-RightGroup {
    param(
        [string]$Title,
        [int]$Height
    )

    $group = New-Object System.Windows.Forms.GroupBox
    $group.Text = $Title
    $group.Width = 342
    $group.Height = $Height
    $group.BackColor = $colors.White
    $group.ForeColor = $colors.Ink
    $group.Font = $sectionFont
    $group.Padding = [System.Windows.Forms.Padding]::new(12, 10, 12, 12)
    $group.Margin = [System.Windows.Forms.Padding]::new(0, 0, 0, 8)
    return $group
}

function New-RightButton {
    param(
        [string]$Text,
        [int]$Y,
        [System.Drawing.Color]$BackColor,
        [System.Drawing.Color]$ForeColor,
        [System.Drawing.Color]$BorderColor
    )

    $button = New-FlatButton `
        -Text $Text `
        -Width 306 `
        -Height 42 `
        -BackColor $BackColor `
        -ForeColor $ForeColor `
        -BorderColor $BorderColor `
        -Font $buttonFont
    $button.Location = [System.Drawing.Point]::new(14, $Y)
    $button.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
    return $button
}

$form = New-Object System.Windows.Forms.Form
$form.Text = $script:Ui.title
$form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
# 窗口高度跟随屏幕：1080p 上给到约 970，矮屏则压缩并靠左栏自动滚动。
$workArea = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$formHeight = [Math]::Min(1000, [Math]::Max(760, $workArea.Height - 60))
$form.ClientSize = [System.Drawing.Size]::new(1240, $formHeight)
$form.MinimumSize = [System.Drawing.Size]::new(1120, 700)
$form.BackColor = $colors.Background
$form.Font = $bodyFont
$form.KeyPreview = $true

$iconPath = Join-Path $script:ProjectRoot "demo-launcher\digital-human.ico"
if (Test-Path -LiteralPath $iconPath -PathType Leaf) {
    $form.Icon = [System.Drawing.Icon]::new($iconPath)
}

$script:ToolTip = New-Object System.Windows.Forms.ToolTip
$script:ToolTip.AutoPopDelay = 8000

$rootLayout = New-Object System.Windows.Forms.TableLayoutPanel
$rootLayout.Dock = [System.Windows.Forms.DockStyle]::Fill
$rootLayout.ColumnCount = 1
$rootLayout.RowCount = 3
$rootLayout.BackColor = $colors.Background
[void]$rootLayout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Absolute, 92)))
[void]$rootLayout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Percent, 100)))
[void]$rootLayout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Absolute, 40)))

$header = New-Object System.Windows.Forms.Panel
$header.Dock = [System.Windows.Forms.DockStyle]::Fill
$header.BackColor = $colors.Header

$titleLabel = New-Object System.Windows.Forms.Label
$titleLabel.Text = $script:Ui.title
$titleLabel.Font = $titleFont
$titleLabel.ForeColor = $colors.White
$titleLabel.AutoSize = $true
$titleLabel.Location = [System.Drawing.Point]::new(24, 14)
[void]$header.Controls.Add($titleLabel)

$subtitleLabel = New-Object System.Windows.Forms.Label
$subtitleLabel.Text = $script:Ui.subtitle
$subtitleLabel.Font = $subtitleFont
$subtitleLabel.ForeColor = $colors.HeaderMuted
$subtitleLabel.AutoSize = $true
$subtitleLabel.Location = [System.Drawing.Point]::new(26, 55)
[void]$header.Controls.Add($subtitleLabel)

$quickRunButton = New-FlatButton `
    -Text $script:Ui.quickRun `
    -Width 210 `
    -Height 44 `
    -BackColor $colors.Accent `
    -ForeColor $colors.White `
    -BorderColor $colors.Accent `
    -Font $sectionFont
$quickRunButton.Anchor = [System.Windows.Forms.AnchorStyles]::Top -bor [System.Windows.Forms.AnchorStyles]::Right
$quickRunButton.Location = [System.Drawing.Point]::new(980, 24)
$quickRunButton.Add_Click({
    try {
        Start-DemoRun -Fast
    }
    catch {
        Show-ActionError $_.Exception
    }
})
[void]$header.Controls.Add($quickRunButton)

$contentLayout = New-Object System.Windows.Forms.TableLayoutPanel
$contentLayout.Dock = [System.Windows.Forms.DockStyle]::Fill
$contentLayout.ColumnCount = 2
$contentLayout.RowCount = 1
$contentLayout.Padding = [System.Windows.Forms.Padding]::new(14, 14, 14, 10)
$contentLayout.BackColor = $colors.Background
[void]$contentLayout.ColumnStyles.Add((New-Object System.Windows.Forms.ColumnStyle([System.Windows.Forms.SizeType]::Percent, 69)))
[void]$contentLayout.ColumnStyles.Add((New-Object System.Windows.Forms.ColumnStyle([System.Windows.Forms.SizeType]::Percent, 31)))

$leftFlow = New-Object System.Windows.Forms.FlowLayoutPanel
$leftFlow.Dock = [System.Windows.Forms.DockStyle]::Fill
$leftFlow.FlowDirection = [System.Windows.Forms.FlowDirection]::TopDown
$leftFlow.WrapContents = $false
$leftFlow.AutoScroll = $true
$leftFlow.BackColor = $colors.Background
$leftFlow.Padding = [System.Windows.Forms.Padding]::new(0, 0, 10, 0)

foreach ($section in $script:Config.sections) {
    [void]$leftFlow.Controls.Add((New-SectionCard $section))
}

$rightFlow = New-Object System.Windows.Forms.FlowLayoutPanel
$rightFlow.Dock = [System.Windows.Forms.DockStyle]::Fill
$rightFlow.FlowDirection = [System.Windows.Forms.FlowDirection]::TopDown
$rightFlow.WrapContents = $false
$rightFlow.AutoScroll = $true
$rightFlow.BackColor = $colors.Background

$databaseGroup = New-RightGroup -Title $script:Ui.dbPanelTitle -Height 434

$databaseIntro = New-Object System.Windows.Forms.Label
$databaseIntro.Text = $script:Ui.dbPanelIntro
$databaseIntro.Font = $bodyFont
$databaseIntro.ForeColor = $colors.Muted
$databaseIntro.Location = [System.Drawing.Point]::new(14, 28)
$databaseIntro.Size = [System.Drawing.Size]::new(306, 42)
[void]$databaseGroup.Controls.Add($databaseIntro)

$factsTitle = New-Object System.Windows.Forms.Label
$factsTitle.Text = $script:Ui.dbFactsTitle
$factsTitle.Font = $smallFont
$factsTitle.ForeColor = $colors.Accent
$factsTitle.Location = [System.Drawing.Point]::new(14, 74)
$factsTitle.AutoSize = $true
[void]$databaseGroup.Controls.Add($factsTitle)

$factsLabel = New-Object System.Windows.Forms.Label
$factsLabel.Text = $script:Ui.dbFacts -join [Environment]::NewLine
$factsLabel.Font = $bodyFont
$factsLabel.ForeColor = $colors.Ink
$factsLabel.Location = [System.Drawing.Point]::new(14, 98)
$factsLabel.Size = [System.Drawing.Size]::new(306, 100)
[void]$databaseGroup.Controls.Add($factsLabel)

$fastButton = New-RightButton -Text $script:Ui.runFast -Y 206 -BackColor $colors.Accent -ForeColor $colors.White -BorderColor $colors.Accent
$fastButton.Add_Click({
    try {
        Start-DemoRun -Fast
    }
    catch {
        Show-ActionError $_.Exception
    }
})
[void]$databaseGroup.Controls.Add($fastButton)

$fullButton = New-RightButton -Text $script:Ui.runFull -Y 254 -BackColor $colors.White -ForeColor $colors.AccentDark -BorderColor $colors.Accent
$fullButton.Add_Click({
    try {
        Start-DemoRun
    }
    catch {
        Show-ActionError $_.Exception
    }
})
[void]$databaseGroup.Controls.Add($fullButton)

$preloadButton = New-RightButton -Text $script:Ui.preloadDatabase -Y 302 -BackColor $colors.AccentSoft -ForeColor $colors.AccentDark -BorderColor $colors.Border
$preloadButton.Add_Click({
    try {
        Open-DatabasePreload
    }
    catch {
        Show-ActionError $_.Exception
    }
})
[void]$databaseGroup.Controls.Add($preloadButton)

$demoScriptButton = New-RightButton -Text $script:Ui.openDemoScript -Y 350 -BackColor $colors.White -ForeColor $colors.Ink -BorderColor $colors.Border
$demoScriptButton.Add_Click({
    try {
        Open-SourceAtLine -Path (Join-Path $script:ProjectRoot $script:Config.links.demoScript) -Line 1
        Set-Status $script:Ui.openDemoScript $colors.Accent
    }
    catch {
        Show-ActionError $_.Exception
    }
})
[void]$databaseGroup.Controls.Add($demoScriptButton)

$safeNote = New-Object System.Windows.Forms.Label
$safeNote.Text = $script:Ui.safeNote
$safeNote.Font = $smallFont
$safeNote.ForeColor = $colors.Muted
$safeNote.Location = [System.Drawing.Point]::new(14, 400)
$safeNote.Size = [System.Drawing.Size]::new(306, 22)
[void]$databaseGroup.Controls.Add($safeNote)
[void]$rightFlow.Controls.Add($databaseGroup)

$tipsGroup = New-RightGroup -Title $script:Ui.tipTitle -Height 220
$tipsLabel = New-Object System.Windows.Forms.Label
$tipsLabel.Text = $script:Ui.tips -join [Environment]::NewLine
$tipsLabel.Font = $bodyFont
$tipsLabel.ForeColor = $colors.Ink
$tipsLabel.Location = [System.Drawing.Point]::new(14, 30)
$tipsLabel.Size = [System.Drawing.Size]::new(306, 152)
[void]$tipsGroup.Controls.Add($tipsLabel)

$shortcutLabel = New-Object System.Windows.Forms.Label
$shortcutLabel.Text = $script:Ui.shortcutHint
$shortcutLabel.Font = $smallFont
$shortcutLabel.ForeColor = $colors.Muted
$shortcutLabel.Location = [System.Drawing.Point]::new(14, 188)
$shortcutLabel.Size = [System.Drawing.Size]::new(306, 22)
[void]$tipsGroup.Controls.Add($shortcutLabel)
[void]$rightFlow.Controls.Add($tipsGroup)

$checkButton = New-RightButton -Text $script:Ui.checkPaths -Y 0 -BackColor $colors.White -ForeColor $colors.Muted -BorderColor $colors.Border
$checkButton.Height = 40
$checkButton.Add_Click({
    Check-AllPathsInteractive
})
[void]$rightFlow.Controls.Add($checkButton)

[void]$contentLayout.Controls.Add($leftFlow, 0, 0)
[void]$contentLayout.Controls.Add($rightFlow, 1, 0)

$footer = New-Object System.Windows.Forms.Panel
$footer.Dock = [System.Windows.Forms.DockStyle]::Fill
$footer.BackColor = $colors.Footer

$script:StatusLabel = New-Object System.Windows.Forms.Label
$script:StatusLabel.Text = $script:Ui.footerReady
$script:StatusLabel.Font = $bodyFont
$script:StatusLabel.ForeColor = $colors.AccentDark
$script:StatusLabel.Dock = [System.Windows.Forms.DockStyle]::Fill
$script:StatusLabel.TextAlign = [System.Drawing.ContentAlignment]::MiddleLeft
$script:StatusLabel.Padding = [System.Windows.Forms.Padding]::new(14, 0, 14, 0)
[void]$footer.Controls.Add($script:StatusLabel)

[void]$rootLayout.Controls.Add($header, 0, 0)
[void]$rootLayout.Controls.Add($contentLayout, 0, 1)
[void]$rootLayout.Controls.Add($footer, 0, 2)
[void]$form.Controls.Add($rootLayout)

$form.Add_KeyDown({
    if ($_.KeyCode -eq [System.Windows.Forms.Keys]::F5) {
        try {
            Start-DemoRun -Fast
        }
        catch {
            Show-ActionError $_.Exception
        }
        $_.SuppressKeyPress = $true
    }
    elseif ($_.KeyCode -eq [System.Windows.Forms.Keys]::Escape) {
        $form.Close()
    }
})

$form.Add_Shown({
    $form.Activate()
    $form.BringToFront()
    if (-not $script:CodeCommand) {
        Set-Status $script:Ui.codeNotFound $colors.Danger
    }
})

if ($BuildOnly) {
    $form.PerformLayout()
    $contentLayout.PerformLayout()
    $leftFlow.PerformLayout()
    $rightFlow.PerformLayout()
    Write-Host "UI BUILD OK"
    Write-Host "Sections: $(@($script:Config.sections).Count)"
    Write-Host "Source buttons: $(@(Get-AllNavigationItems).Count)"
    Write-Host "Form client: $($form.ClientSize.Width)x$($form.ClientSize.Height)"
    Write-Host "Content: $($contentLayout.Bounds)"
    Write-Host "Left: $($leftFlow.Bounds)"
    Write-Host "Right: $($rightFlow.Bounds)"
    Write-Host "Right controls: $($rightFlow.Controls.Count)"
    foreach ($control in $rightFlow.Controls) {
        Write-Host "  - $($control.GetType().Name) visible=$($control.Visible) bounds=$($control.Bounds)"
    }
    if ($PreviewPath) {
        $form.Show()
        [System.Windows.Forms.Application]::DoEvents()
        $bitmap = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
        $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
        $form.DrawToBitmap(
            $bitmap,
            [System.Drawing.Rectangle]::new(0, 0, $form.Width, $form.Height)
        )
        $bitmap.Save($PreviewPath, [System.Drawing.Imaging.ImageFormat]::Png)
        $graphics.Dispose()
        $bitmap.Dispose()
        $form.Close()
        Write-Host "Preview: $PreviewPath"
    }
    $form.Dispose()
    exit 0
}

try {
    [void]$form.ShowDialog()
}
catch {
    $message = $_.Exception.ToString()
    Write-NavLog $message
    [void][System.Windows.Forms.MessageBox]::Show(
        $message,
        $script:Ui.openFailed,
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    )
    exit 1
}
finally {
    if ($form) {
        $form.Dispose()
    }
}
