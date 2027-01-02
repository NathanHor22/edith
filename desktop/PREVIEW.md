## EDITH Desktop for Windows x64

[Download the Windows installer](https://github.com/NathanHor22/edith/releases/download/desktop-v0.2.0-preview.1/EDITH-Desktop-0.2.0-Windows-x64-Setup.exe) or select **EDITH-Desktop-0.2.0-Windows-x64-Setup.exe** in Assets. The source archives are for developers.

1. Install and open **EDITH Desktop**.
2. Choose **Try sample event**, then **Start Q&A**. Six virtual badges send scripted questions to the board. Repeated questions share one card.
3. Open **Badges** to remove or restore a badge. End Q&A to clear the cards, then try **Agenda** with a schedule such as `9am Opening` and `10am Closing` on separate lines. **Exit sample** discards the sample event.

The sample needs no hardware, model, Python installation or sign-in. It uses no microphone or PA and does not test speech recognition.

### Using real badges

* **Connect to venue** needs an event already running on this PC, an event ID and an operator token. Wireless live audio, anonymous questions and speaker timing require [venue setup and enrolled badges](https://github.com/NathanHor22/edith/blob/desktop-v0.2.0-preview.1/docs/STAGE.md).
* **USB badge** runs the completed-question trial. Use a compatible badge and a [local Faster-Whisper model folder](https://github.com/NathanHor22/edith/blob/desktop-v0.2.0-preview.1/desktop/README.md). No speech weights, GPU libraries, event credentials or badge firmware are installed.

### Preview limits

This is an unsigned Windows x64 preview. Windows may show an unknown publisher warning. The installer includes the Python runtime and offline WebView2 installer. Compare the installer hash against **SHA256SUMS.txt** using PowerShell.

```powershell
Get-FileHash .\EDITH-Desktop-0.2.0-Windows-x64-Setup.exe -Algorithm SHA256
```

Keep the previous pilot setup available. Installation and rollback on a clean event PC, live PA performance in a hall, full-day battery life and 500 physical badges still need field testing. The current stage has not met the one-minute target for a 499-question burst.
