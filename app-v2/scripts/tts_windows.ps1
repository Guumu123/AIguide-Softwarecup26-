param(
    [Parameter(Mandatory = $true)][string]$Payload,
    [Parameter(Mandatory = $true)][string]$Output
)

$ErrorActionPreference = "Stop"
$text = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($Payload))
Add-Type -AssemblyName System.Speech

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $chineseVoice = $synth.GetInstalledVoices() |
        Where-Object { $_.VoiceInfo.Culture.Name -like "zh-*" } |
        Select-Object -First 1
    if ($chineseVoice) {
        $synth.SelectVoice($chineseVoice.VoiceInfo.Name)
    }
    $synth.Rate = 0
    $synth.SetOutputToWaveFile($Output)
    $synth.Speak($text)
}
finally {
    $synth.Dispose()
}
