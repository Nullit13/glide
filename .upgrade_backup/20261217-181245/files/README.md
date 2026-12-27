# ScreenPilot

A floating, always-on-top control bar that lets Gemini see your screen and operate your mouse and keyboard, with consent, confirmations and a kill switch built in.

Type a task into the bar ("open the Downloads folder and tell me the biggest file", "fill in this form with the details from the open email"). ScreenPilot takes a screenshot, asks Gemini what to do next, executes the returned tool call locally, takes a fresh screenshot and repeats until the task is done, you stop it, or the step limit is reached.

## Highlights

- **Consent first.** Nothing is captured until you approve a clear consent prompt. The eye button pauses viewing instantly, and a right-click revokes consent for the session.
- **Animated top bar.** A frameless, translucent PySide6 bar with a state visualizer (breathing idle orb, scanning viewfinder, orbiting thinking dots, cursor ripple while acting, pulsing approval ring), a glowing animated border, a crossfading status pill, a slide-down activity and settings panel, and an on-screen click ripple where actions land.
- **Real tool calling.** `click_at`, `move_to`, `drag`, `type_text`, `hotkey`, `scroll`, `wait` and `done` are declared as Gemini function tools. Coordinates are normalized to a 0-1000 grid and mapped to your real monitor, so any resolution or DPI works.
- **Safety layers.**
  - Risky actions (delete, send, pay, destructive shell text, credential fields, close-window shortcuts) require your approval. Confirmation mode is configurable: risky only, every action, or never.
  - Global kill key (default `Esc`) halts a running task even while another app has focus. ScreenPilot ignores keys that it injects itself.
  - `pyautogui.FAILSAFE` is on: slam the mouse into a screen corner to abort.
  - The bar refuses clicks on itself, and on Windows it is excluded from screenshots entirely.
  - Observe-only mode (`ALLOW_CONTROL=false`) lets Gemini answer questions about your screen without touching input.
  - The system prompt tells Gemini to treat on-screen text as untrusted data (prompt-injection defense).
- **Robust agent loop.** Retries with backoff on 429/5xx, an automatic fallback model when the primary model name is not found, screenshot history pruning to keep token use low, stall detection when the screen stops changing, thought-signature-safe history handling for Gemini 3 models, and instant cancellation of in-flight requests.
- **Voice-ready.** Prompts enter through a `PromptSource` interface (`input_sources.py`). Text is the first implementation; a microphone source only needs to emit `submitted(str)`.

## Requirements

- Python 3.11 or newer
- A Gemini API key from https://aistudio.google.com/apikey
- Windows 10/11 (best supported), macOS 12+, or Linux on an X11 session

## Install

```bash
cd ScreenPilot
python -m venv .venv
```

Activate the environment:

| Platform | Command |
| --- | --- |
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (cmd) | `.venv\Scripts\activate.bat` |
| macOS / Linux | `source .venv/bin/activate` |

Then install the dependencies:

```bash
pip install -r requirements.txt
```

On Windows you can also just double-click `run.bat`. On macOS and Linux run `./run.sh`. Both create the virtual environment and install dependencies on first launch.

## Add your API key

```bash
copy .env.example .env      # Windows
cp .env.example .env        # macOS / Linux
```

Open `.env` and set `GEMINI_API_KEY`. The model defaults to `gemini-3.5-flash`. To use a Lite or newer Flash variant, change `GEMINI_MODEL` here, or edit the **Model** field in the bar's Settings tab (saved to `~/.screenpilot/settings.json`).

## Run

```bash
python main.py
```

The bar slides in at the top centre of your primary display. Drag it anywhere. Press `Ctrl+C` in the terminal to quit.

## Grant screen permission

1. Click the **eye** button (or just send a prompt). A consent dialog explains what is captured and where it goes.
2. Choose **Allow for this session**. The eye turns teal and the visualizer starts breathing.
3. Click the eye again to **pause** viewing at any time. A running task halts immediately.
4. Right-click the eye and choose **Revoke consent** to forget your approval. You will be asked again before the next task.

Consent never persists between sessions.

Operating system permissions that you may also need:

- **macOS:** System Settings → Privacy & Security → enable your terminal (or Python) under **Screen Recording**, **Accessibility** and **Input Monitoring**. Restart the app afterwards.
- **Windows:** no extra permission. To control elevated (administrator) windows, run ScreenPilot as administrator too.
- **Linux:** use an X11 session. Wayland blocks synthetic input and screen capture for regular apps.

## Using it

Type a task and press Enter. Examples:

- `What is the error message in the window behind this one?` (answer only, no input needed)
- `Open a new browser tab and search for the weather in Osaka`
- `Rename the selected file to report-final`

Press **Esc** (or the red Stop button) at any time to stop. Open the chevron panel to see the activity log, approve or deny confirmations, and edit settings.

## Configuration

All values are optional except `GEMINI_API_KEY`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Your Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Primary model |
| `GEMINI_FALLBACK_MODEL` | `gemini-2.5-flash` | Used automatically if the primary model returns 404 |
| `GEMINI_THINKING_LEVEL` | empty | Optional Gemini 3 thinking level (`low`, `high`) |
| `GEMINI_TEMPERATURE` | empty | Leave empty for the model default (recommended for Gemini 3) |
| `CONFIRM_MODE` | `risky` | `risky`, `always` or `never` |
| `ALLOW_CONTROL` | `true` | `false` makes Gemini observe-only |
| `MAX_STEPS` | `30` | Maximum model turns per task |
| `KILL_KEY` | `esc` | Global emergency-stop key |
| `SCREEN_INDEX` | `1` | Which monitor to capture (1 = primary) |
| `ACTION_SETTLE_SECONDS` | `0.9` | Pause after an action before the next screenshot |
| `CAPTURE_MAX_DIMENSION` | `1440` | Longest screenshot edge sent to Gemini |
| `JPEG_QUALITY` | `80` | Screenshot compression |
| `SCREENSHOT_HISTORY` | `3` | Screenshots kept in the conversation |
| `OVERLAY_WIDTH` | `700` | Bar width in pixels |
| `OVERLAY_TOP_MARGIN` | `10` | Gap from the top of the screen |

Settings changed in the bar's Settings tab (model, confirmations, max steps, control) override `.env`. Use **Reset to .env** to drop the overrides.

## Project layout

```
main.py             Application wiring, logging, signal handling
overlay_ui.py       The top bar, activity panel, settings, consent and confirmation UI
visualizer.py       Animated state visualizer (idle, watching, thinking, acting, awaiting, paused, error)
widgets.py          Painted icon buttons and the crossfading status pill
ripple.py           Click-through on-screen ripple where actions land
theme.py            Palette, status text, stylesheet
screen_controller.py  Screen capture (mss) and input execution (pyautogui), coordinate mapping
gemini_agent.py     Gemini client, tool declarations, the observe-act loop
actions.py          Tool specifications, key normalization, action descriptions
safety.py           Risk assessment and confirmation policy
consent.py          Thread-safe screen-view permission gate
hotkeys.py          Global kill switch (pynput)
task_runner.py      Runs the agent on a worker thread
input_sources.py    Prompt source interface (text now, voice later)
platform_utils.py   Excludes the bar from screen capture on Windows
config.py           .env loading and persisted setting overrides
models.py           Shared enums, dataclasses and exceptions
tests/              Unit tests for coordinates, safety, and the agent loop
```

## How the loop works

1. You submit text. The bar checks the API key and screen permission.
2. A frame is captured with `mss`, downscaled, marked with a red ring at the mouse pointer, and sent with your task.
3. Gemini must answer with a tool call (function calling mode `ANY`).
4. Each call is assessed for risk, optionally confirmed by you, then executed with human-like pointer movement and typing.
5. After a short settle delay a fresh frame is captured and sent back with the tool results.
6. The loop ends when Gemini calls `done`, you stop it, you pause screen view, or the step limit is reached.

## Add a voice input later

Create a `PromptSource` subclass that records and transcribes audio, emit `submitted(text)`, and connect it in `main.py` next to `TextPromptSource`. The rest of the pipeline is unchanged.

## Add a new tool

Add an entry to `TOOL_SPECS` in `actions.py`, a `_do_<name>` method on `ScreenController`, and (if relevant) a rule in `safety.py`.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Troubleshooting

- **"Model not found":** change `GEMINI_MODEL` to a model your key can access. ScreenPilot will try `GEMINI_FALLBACK_MODEL` automatically.
- **Clicks land in the wrong place:** make sure `SCREEN_INDEX` matches the monitor you want, and that display scaling is not changed while a task runs.
- **Esc does nothing:** on macOS grant Input Monitoring; on Linux use X11. The Stop button and the corner failsafe always work.
- **Typing goes into the bar:** the bar refuses to type while it holds focus. Gemini is told to click the target field first.
- **Logs:** `~/.screenpilot/screenpilot.log`.

## Privacy

While a task runs, screenshots of the selected display are sent to the Gemini API. Do not run tasks while sensitive information is visible. Screenshots are not written to disk by ScreenPilot.

## Responsible use

ScreenPilot can click and type on your behalf. Keep an eye on it during tasks, keep confirmations enabled for anything important, and do not use it on systems or accounts where automation is not permitted.
