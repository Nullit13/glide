# ScreenPilot

A small floating voice assistant for your desktop. Start a session, say what you want, and Gemini does it: runs commands, looks at your screen, and uses the mouse and keyboard, with approvals and a stop key.

## Features

- **Voice first.** An open microphone streams straight to the Gemini Live API. Speak while it is working to redirect it.
- **Commands before clicks.** Anything a shell can do is done with a command.
- **Sees the screen only with permission.** Asked the first time it is needed, and can be paused or revoked.
- **Approvals.** Risky actions wait for Approve or Deny. Catastrophic commands are always blocked.
- **Drawing and games.** Highlights, arrows, answer cards and tic-tac-toe on top of your screen.
- **Accurate clicking on Windows** through UI Automation.

## Requirements

- Python 3.11 or newer
- A [Gemini API key](https://aistudio.google.com/apikey)
- A microphone
- Windows 10/11 (best supported), macOS 12+, or Linux on X11

## Run

Windows: double-click `run.bat`. macOS and Linux: `./run.sh`. Both create `.venv` and install dependencies the first time.

Manual setup:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

On first start the settings window opens. Paste your API key and press **Save**.

## Using it

| Do this | To |
| --- | --- |
| Click the orange microphone | Start a session |
| Click the sliders button | Open settings |
| Click the waveform | End the session |
| Click the red square, or press `Esc` | Stop the current action |
| Right-click the pill | Clear drawings, pause screen view, quit |
| Drag the pill | Move it |

## Configuration

All settings are in one `config.json`, created automatically:

| System | Location |
| --- | --- |
| Windows | `%APPDATA%\ScreenPilot\config.json` |
| macOS | `~/Library/Application Support/ScreenPilot/config.json` |
| Linux | `~/.config/screenpilot/config.json` |

Edit it in the settings window, or press **Open config.json** and then **Reload**. Invalid values fall back to their defaults. Logs are written to the same folder. Set the `SCREENPILOT_HOME` environment variable to use a different folder.

The API key is stored as plain text in that file. Do not share it or copy it into the repository.

## Project layout

```
main.py                 Start here
screenpilot/
  app.py                Wiring
  config.py             config.json
  agent/                Live session, tools, prompt, tool execution
  desktop/              Screen, input, commands, windows, microphone, hotkeys
  security/             Risk rules and screen consent
  drawing/              Overlay drawings and tic-tac-toe
  ui/                   Pill, settings window, theme
  diagnostics/          doctor and live_check
tests/
```

## Troubleshooting

```bash
python -m screenpilot.diagnostics.live_check       # which Live model your key can reach
python -m screenpilot.diagnostics.doctor mic       # microphone levels
python -m screenpilot.diagnostics.doctor calibrate # click accuracy
python -m screenpilot.diagnostics.doctor windows   # open windows
python -m screenpilot.diagnostics.doctor ui "Title"  # controls in a window
```

- **HTTP 404 on Live endpoints:** run `pip install -U google-genai websockets`, then `live_check`.
- **macOS:** allow your terminal under Screen Recording, Accessibility, Input Monitoring and Microphone.
- **Linux:** use an X11 session. Wayland blocks synthetic input and screen capture.

## Privacy

During a session your microphone audio is sent to Google's Gemini API. If you allow screen viewing, frames of the selected display are sent too. End the session when you are done.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
