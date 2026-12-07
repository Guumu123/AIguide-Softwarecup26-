param(
    [Parameter(Mandatory = $true)][string]$InputPath,
    [Parameter(Mandatory = $true)][string]$OutputPath
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech

$recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object { $_.Culture.Name -like "zh-*" } |
    Select-Object -First 1
if (-not $recognizer) {
    throw "No installed Chinese speech recognizer was found."
}

$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($recognizer.Id)
try {
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $engine.SetInputToWaveFile($InputPath)
    $result = $engine.Recognize()
    $text = if ($result) { $result.Text } else { "" }
    [IO.File]::WriteAllText($OutputPath, $text, [Text.UTF8Encoding]::new($false))
}
finally {
    $engine.Dispose()
}
