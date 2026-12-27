# Produce local, synthetic speech only. Choose a new destination outside the repo.
param([Parameter(Mandatory)][string]$Directory, [ValidateRange(1, 500)][int]$Count = 500)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$dir = New-Item -ItemType Directory -Path $Directory
$voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, 16, 1)
$topics = @(
    'How would you measure the success of a new battery design over a twelve hour day?',
    'How would you make a speech recognition system work better in a crowded meeting room?',
    'What are the first things that you would test before building a new wearable computer?',
    'What would happen to the pending questions if the internet connection went down during a presentation?',
    'What should the team do to reduce the delay between a question and a useful answer?'
)
try {
    $voices = @($voice.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name.StartsWith('en') })
    if (!$voices.Count) { throw 'Install an English desktop speech voice first.' }
    for ($i = 0; $i -lt $Count; ++$i) {
        $voice.SelectVoice($voices[$i % $voices.Count].VoiceInfo.Name)
        $voice.Rate = 0
        $voice.SetOutputToWaveFile((Join-Path $dir.FullName "$i.wav"), $format)
        $voice.Speak("Question number $($i + 1). My question is for the engineering team. $($topics[$i % $topics.Count]) Please give us an example from your own experience.")
        $voice.SetOutputToNull()
    }
} finally {
    $voice.Dispose()
}
