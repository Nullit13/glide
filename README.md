# Glide

A voice-driven desktop assistant. Tell Glide what you want done, by microphone or from your phone, and it carries out the task on your computer using Google's Gemini models: running commands, reading the screen, and operating the mouse and keyboard, with approval prompts and a stop key.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Remote control with Telegram](#remote-control-with-telegram)
- [Connectors and briefs](#connectors-and-briefs)
- [Configuration](#configuration)
- [Security and privacy](#security-and-privacy)
- [Building a standalone executable](#building-a-standalone-executable)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [License](#license)

## Features

| Area | What Glide does |
| --- | --- |
| Voice | Continuous conversation through the Gemini Live API. Interrupt or redirect it at any time. |
| Desktop control | Runs shell commands, manages windows, clicks and types. Uses UI Automation on Windows. |
| Remote control | Accepts tasks from a paired Telegram account while the computer is on. |
| Lookups | Web search and market prices without opening a browser. |
| Connectors | Gmail, Google Calendar, Android TV, WLED, Home Assistant and custom actions. |
| Briefs | Named routines described in plain language, such as a morning summary. |
| On-screen overlay | Highlights, shapes, lists and timelines drawn over the desktop. |
| Safety | Approval prompts, blocked destructive commands, screen access only with permission. |

## Requirements

- Windows 10 or 11 (primary platform), macOS 12 or later, or Linux with X11
- Python 3.11 or later
- A [Gemini API key](https://aistudio.google.com/apikey)
- A microphone for voice sessions

## Installation

```bash
git clone <repository-url> Glide
cd Glide
python -m venv .venv
.venv\Scripts\activate           # macOS and Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Alternatively, run `run.bat` on Windows or `./run.sh` on macOS and Linux. Both create the virtual environment and install dependencies on first use.

On first start the settings window opens. Enter your API key and select **Save**.

## Usage

| Action | Result |
| --- | --- |
| Select the microphone button | Start a voice session |
| Select the waveform | End the session |
| Press `Esc` or select the stop button | Stop the current action |
| Select the sliders button | Open settings |
| Right-click the control bar | Clear drawings, pause screen access, quit |
| Drag the control bar | Move it |

Example requests:

- "Create a folder named Reports on the desktop."
- "What is on my calendar today?"
- "Search the web for the latest news about Nvidia."
- "What is Apple's share price?"

**Spoken replies.** The setting **When to speak** offers `always` (also narrates tasks), `sometimes` (answers questions, stays quiet for commands; the default) and `never`.

**Profile.** The **Profile** tab stores your name, age and any background you want Glide to take into account.

## Remote control with Telegram

Glide can receive tasks from your phone through a bot that you own.

1. In Telegram, open **@BotFather**, send `/newbot`, and copy the token.
2. In Glide, open **Settings > Telegram**, paste the token, enable **Let my phone control this computer**, and select **Save**.
3. Open your bot on the phone and send the pairing message shown in that tab, for example `/pair ABCD2345`.

Then send tasks as ordinary messages.

| Command | Result |
| --- | --- |
| `/status` | Show the running task |
| `/stop` | Cancel the running task |
| `/screen` | Receive a picture of the computer's screen |
| `/help` | List the commands |

Behaviour to be aware of:

- Glide must be running, and the computer must be awake. A locked screen prevents screen reading and mouse or keyboard input.
- Only the paired account is obeyed. Messages from anyone else are ignored.
- Risky actions send Approve and Deny buttons to your phone. This applies even when approvals are turned off on the computer, unless you disable it in the Telegram tab.
- Messages sent while Glide was closed, or delayed by more than five minutes, are not executed.
- One task runs at a time.

## Connectors and briefs

Open **Settings > Connectors**, add a connector, complete its fields, enable it, save, and start a new session.

| Connector | Notes |
| --- | --- |
| Custom | Describe how to control something in your own words, with saved commands or HTTP requests. |
| Gmail | Needs an app password (requires 2-Step Verification). Sending always asks first. |
| Google Calendar | Needs the calendar's secret iCal address. Read-only; new events open in the browser for you to save. |
| Android TV | Needs `adb` on the `PATH` and network debugging enabled on the TV. |
| LED strip | For WLED devices. Use Custom for other brands. |
| Home Assistant | Needs the server address and a long-lived access token. |

A connector action is a `command` or an `http` request. `{name}` is replaced by a saved setting, or otherwise by a value the model supplies. Add `"confirm": true` to require approval.

In the **Briefs** tab, give a routine a name and describe its steps, for example: "Show today's calendar, summarise the last five emails, and report the prices of NVDA and AAPL." Say or send the name to run it.

Web search uses the `ddgs` package, and market prices come from Yahoo Finance through `yfinance`. Neither needs an API key. Both are unofficial services: prices may be delayed, and either may be temporarily unavailable.

## Configuration

Settings are stored in `config.json`, created automatically.

| System | Folder |
| --- | --- |
| Windows | `%APPDATA%\Glide` |
| macOS | `~/Library/Application Support/Glide` |
| Linux | `~/.config/glide` |

The same folder holds connectors, briefs, the profile, the Telegram pairing and `glide.log`. Set the `GLIDE_HOME` environment variable to use another location. Settings from the application's previous name, ScreenPilot, are copied over on first start.

## Security and privacy

Glide can act on your computer, so treat access to it as access to the computer.

- The API key, connector credentials and the Telegram bot token are stored as plain text in the data folder. Do not share or commit that folder.
- Anyone who controls your Telegram account can send tasks to a paired computer. Enable two-step verification in Telegram, and use **Unpair phone** if a phone is lost.
- Telegram bot chats are not end-to-end encrypted. Task text, results and screen pictures pass through Telegram's servers.
- Microphone audio, typed tasks and, when permitted, screen frames are sent to Google's Gemini API.
- Model output can be wrong. Review approval prompts before accepting them.

## Building a standalone executable

Build on the operating system you are targeting. For Windows, from the project root:

```powershell
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name Glide --collect-all ddgs --collect-all primp --collect-all curl_cffi --collect-all yfinance --collect-all recurring_ical_events --collect-all icalendar --collect-all tzdata --collect-all uiautomation --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 --hidden-import comtypes.stream main.py
```

The result is `dist\Glide.exe`. It runs without Python installed, and each user enters their own API key on first start. Settings are kept in the user's data folder, not inside the executable.

- Test the executable on a computer without Python, including a voice session, a web search and a calendar request.
- Unsigned executables can trigger Windows SmartScreen and antivirus warnings.
- A single-file executable takes a few seconds to start because it unpacks itself.
- Custom connector commands that call `python` or other tools still require those tools on the user's computer.

## Development

```bash
pip install -r requirements.txt
python -m pytest
```

```
main.py               Entry point
glide/
  app.py              Application wiring
  config.py           Settings
  agent/              Live session, tools, prompt, tool execution
  desktop/            Screen, input, commands, windows, audio, hotkeys
  remote/             Telegram bot and phone tasks
  connectors/         External services
  drawing/            Overlay drawings
  security/           Risk rules and screen consent
  ui/                 Control bar, settings window, theme
  diagnostics/        Diagnostic tools
tests/
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Troubleshooting

```bash
python -m glide.diagnostics.live_check         # which Live model your key can reach
python -m glide.diagnostics.doctor mic         # microphone levels
python -m glide.diagnostics.doctor calibrate   # click accuracy
python -m glide.diagnostics.doctor windows     # open windows
python -m glide.diagnostics.doctor ui "Title"  # controls in a window
```

| Problem | What to do |
| --- | --- |
| HTTP 404 from the Live service | Run `pip install -U google-genai websockets`, then `live_check`. |
| Glide cuts you off | Raise **Silence before reply (ms)** in settings. |
| The Telegram bot does not answer | Check the status line in the Telegram tab. Only one running copy can use a bot. |
| macOS input or capture fails | Grant Screen Recording, Accessibility, Input Monitoring and Microphone access. |
| Linux input or capture fails | Use an X11 session. Wayland blocks synthetic input and screen capture. |

## License

Released under the [MIT License](LICENSE).
