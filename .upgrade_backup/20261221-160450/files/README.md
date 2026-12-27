# ScreenPilot

A floating, always-on-top control bar that lets Gemini see your screen and operate your mouse and keyboard, with consent, confirmations and a kill switch built in.

Type a task into the bar ("open the Downloads folder and tell me the biggest file", "fill in this form with the details from the open email"). ScreenPilot takes a screenshot, asks Gemini what to do next, executes the returned tool call locally, takes a fresh screenshot and repeats until the task is done, you stop it, or the step limit is reached.

## Highlights

- **Commands first.** `run_command` runs PowerShell, cmd, bash or zsh, so tasks such as "create a folder" or "open this URL" finish without screenshots or mouse movement. The screen is used only when needed or when you ask for it.
- **Two agent modes.** `AGENT_MODE=screenshot` (default) is the observe-act loop. `AGENT_MODE=live` keeps a Gemini Live API session open (WebSocket streaming, not WebRTC) and streams screen frames at up to 1 per second, so there is no per-step upload of history.
- **Auto mode.** `AUTO_APPROVE=true` removes every approval prompt. Catastrophic commands (disk formatting, wiping the home folder, shutdown) stay blocked even then.
- **Consent first.** Screen access is requested lazily, only when a task needs it. The eye button pauses viewing and a right-click revokes consent.
- **Quiet bar.** The activity panel never opens by itself. The bar shows your prompt, the live status and a one-line result. A dot on the arrow marks unread activity. Approvals appear as an inline strip.
- **Animated bar.** State visualizer (idle, watching, thinking, running command, acting, approval, error), glowing border, crossfading status and an on-screen click ripple.
- **Safety.** Risky actions and commands need approval (configurable), a global kill key (default Esc), `pyautogui.FAILSAFE`, hard-blocked destructive commands, the bar hides itself from screenshots on Windows, and screen or command output is treated as untrusted data.
- **Fast.** Text-only first turn, no screenshot after command-only steps, adaptive settle instead of a fixed sleep, batching of up to 4 screen actions, low thinking by default, smaller JPEG screenshots, per-step token metrics in the Activity log.

## Modes

| | Screenshot mode | Live mode |
| --- | --- | --- |
| Setting | `AGENT_MODE=screenshot` | `AGENT_MODE=live` |
| Model variable | `GEMINI_MODEL` | `GEMINI_LIVE_MODEL` (`gemini-3.8-live`, `gemini-4-live`) |
| Transport | HTTPS request per step | One WebSocket session |
| Screen input | Screenshot after each screen action | Live frames, at most 1 per second |
| Best for | Reliability | Lowest latency |

Live mode falls back to screenshot mode automatically if the live session cannot start (`LIVE_FALLBACK=true`). Native-audio live models only answer with audio, so ScreenPilot reads their text transcription and ignores the audio. `LIVE_RESPONSE=text` is for models that support text output.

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

1. Send a task. If it needs the screen, a consent dialog explains what is captured and where it goes. You can also click the **eye** button first.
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
| `AGENT_MODE` | `screenshot` | `screenshot` or `live` |
| `AUTO_APPROVE` | `false` | Skip every approval prompt (catastrophic commands stay blocked) |
| `GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Model for live mode |
| `GEMINI_LIVE_FALLBACK_MODEL` | `gemini-3.1-flash-live-preview` | Tried when the main live model cannot be reached |
| `LIVE_FALLBACK` | `true` | Use screenshot mode if live cannot start |
| `LIVE_RESPONSE` | `audio` | `audio` (transcribed) or `text` |
| `LIVE_FPS` | `1.0` | Live frame rate cap (0.2 to 1.0) |
| `LIVE_STREAM` | `auto` | `auto` streams from the start if screen view is on, `always`, or `lazy` |
| `LIVE_TOOL_BEHAVIOR` | `auto` | `auto`, `blocking`, `non_blocking` or `omit` |
| `ALLOW_COMMANDS` | `true` | Declare the `run_command` tool |
| `COMMAND_MODE` | `risky` | `risky`, `always` or `never` approvals for commands |
| `COMMAND_SHELL` | `auto` | `auto`, `powershell`, `cmd`, `bash`, `zsh`, `sh` |
| `COMMAND_CWD` | home folder | Default working folder |
| `COMMAND_TIMEOUT` | `60` | Seconds before a command is killed (max 600) |
| `COMMAND_OUTPUT_LIMIT` | `6000` | Characters of output kept |
| `GEMINI_MEDIA_RESOLUTION` | `medium` | `low`, `medium` or `high` |
| `GEMINI_MAX_OUTPUT_TOKENS` | `2048` | Output cap per step |
| `IMAGE_FORMAT` | `auto` | `auto` or `jpeg` (JPEG) or `webp` (smaller, slower to encode) |
| `SETTLE_MIN_SECONDS` / `SETTLE_MAX_SECONDS` | `0.25` / `1.5` | Adaptive wait after screen actions |
| `MAX_BATCH` | `4` | Screen actions allowed in one turn |
| `INPUT_MODE` | `text` | `text` or `audio` (open-mic voice session with the mini bar) |
| `OPEN_MIC_VAD` | `server` | `server` or `hybrid` end-of-speech detection |
| `OPEN_MIC_SILENCE_MS` | `500` | Silence the server waits for before it answers |
| `VAD_END_MS` / `VAD_THRESHOLD` | `450` / `0.05` | Hybrid mode: silence that ends speech, and the loudness that counts as speech |
| `OPEN_MIC_IDLE_MINUTES` | `5` | Close an idle voice session after this many minutes |
| `MIC_DEVICE` | system default | Microphone device number or name |
| `ACTION_SPEED` | `fast` | `fast` or `human` input timing |
| `UI_AUTOMATION` | `true` | Declare `read_ui`, `click_element` and `type_into` (Windows) |
| `UI_MAX_ITEMS` | `80` | Default number of controls listed by `read_ui` |
| `GEMINI_THINKING` | `low` | `off` (no thinking, fastest), `low`, or `default` (model default, slowest). Also in the Settings tab |
| `GRID_OVERLAY` | `auto` | Labeled 0-1000 grid drawn on frames to improve click accuracy: `auto` (live mode only), `on`, `off` |
| `GEMINI_THINKING_LEVEL` | empty | Optional Gemini 3 thinking level (`low`, `high`) |
| `GEMINI_TEMPERATURE` | empty | Leave empty for the model default (recommended for Gemini 3) |
| `CONFIRM_MODE` | `risky` | `risky`, `always` or `never` |
| `ALLOW_CONTROL` | `true` | `false` makes Gemini observe-only |
| `MAX_STEPS` | `30` | Maximum model turns per task |
| `KILL_KEY` | `esc` | Global emergency-stop key |
| `SCREEN_INDEX` | `1` | Which monitor to capture (1 = primary) |
| `CAPTURE_MAX_DIMENSION` | `1280` | Longest screenshot edge sent to Gemini |
| `JPEG_QUALITY` | `70` | Screenshot compression |
| `SCREENSHOT_HISTORY` | `2` | Screenshots kept in the conversation |
| `OVERLAY_WIDTH` | `700` | Bar width in pixels |
| `OVERLAY_TOP_MARGIN` | `10` | Gap from the top of the screen |

Settings changed in the bar's Settings tab (mode, model, approvals, auto-approve, max steps, control, commands) override `.env`. Use **Reset to .env** to drop the overrides.

## Project layout

```
main.py             Application wiring, logging, signal handling
overlay_ui.py       The top bar, activity panel, settings, consent and confirmation UI
visualizer.py       Animated state visualizer (idle, watching, thinking, acting, awaiting, paused, error)
widgets.py          Painted icon buttons and the crossfading status pill
ripple.py           Click-through on-screen ripple where actions land
theme.py            Palette, status text, stylesheet
voice.py            Microphone stream and speech detector
open_session.py     Persistent live voice session (mic, frames, tool calls, barge-in)
uia.py              Windows UI Automation reader
steplog.py          JSON-lines step log
doctor.py           Calibration and diagnostics
command_runner.py   Shell execution with timeout, cancellation and output limits
tool_executor.py    Shared tool pipeline (consent, approvals, commands, screen actions)
live_agent.py       Gemini Live API agent (streaming mode)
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

## Voice mode: an open live session

`INPUT_MODE=audio` (or the Input setting, or the mic button on the bar) switches to voice mode and shrinks the bar to a tiny pill. Click the orb to open a live session with Gemini, and click it again to end it. While it is open:

- your microphone audio streams to the model continuously, so it hears you directly, with no speech-to-text step in between;
- screen frames stream whenever the screen changes (the Live API accepts at most one frame per second);
- the model acts the moment you finish an instruction, and answers appear as short captions on the pill instead of speech;
- speaking while it is acting interrupts the current action and the model follows the new instruction, and Esc cancels the current action and tells the model;
- the session closes by itself after `OPEN_MIC_IDLE_MINUTES` without speech, and it survives the Live API's time limits through resumption and context compression.

The mini bar shows an orb with a waveform that moves with your voice, a short status, and a small red stop button only while an action runs. Right-click it for the menu (end the voice session, switch to text mode, pause screen view, quit), or double-click it to return to the full text bar. Approvals still appear as Approve and Deny buttons, so use `AUTO_APPROVE=true` or `CONFIRM_MODE=risky` if you do not want to click during voice use.

Voice mode always uses the Live API, whatever `AGENT_MODE` says. An open mic streams audio and video the whole time it is open, so end the session when you are done. Nothing is sent before you click the orb.

`OPEN_MIC_VAD=server` (default) streams everything and lets Google detect the end of your sentence after `OPEN_MIC_SILENCE_MS`. `OPEN_MIC_VAD=hybrid` detects speech on your computer, streams only while you talk (plus a short lead-in) and tells the server the instant you stop, which saves bandwidth and a few hundred milliseconds. `python doctor.py mic` shows your background level and where the detector would start and stop, so you can tune `VAD_THRESHOLD` and `VAD_END_MS`.

Requires `pip install sounddevice` (the upgrade script installs it). Set `MIC_DEVICE` to a device number or name if the default microphone is wrong.

## Action speed

`ACTION_SPEED=fast` (default) makes input near instant: pointer moves take under 0.1 s with no jitter, short text is typed in one call, longer text is pasted through the clipboard, and the settle wait after an action is capped at 0.8 s. `ACTION_SPEED=human` restores slow, human-like motion for apps that need hover time. In live mode the Activity log shows where each step's time went: `model`, `action` and `frame` seconds.

## Accurate clicking with UI Automation (Windows)

Guessing pixels from a picture is where most missed clicks come from. On Windows, `read_ui` asks the operating system for the real controls of the front window (buttons, text fields, tabs, links, list items) with their exact positions and names, and draws numbered boxes on the live frames. The model then calls `click_element` or `type_into` with a number, and the click lands on the exact center of the control. Two lookalike controls, such as the browser's address bar and a site's own search box, are told apart by name. `click_at` stays as the fallback for canvases, images, video and desktop icons.

Every tool result also carries a `world` field with the foreground window and the open windows, so the model reuses what is already open (for example WhatsApp Web in a browser tab) instead of launching another copy. After each click the result reports which control now has keyboard focus, and typing is refused when focus is on something that is not a text field. Every step is written to `~/.screenpilot/steps.jsonl`.

Requires `pip install uiautomation` (the upgrade script installs it for you). Set `UI_AUTOMATION=false` to turn it off. Some apps expose few controls, and browsers only expose page content when accessibility is active, so results vary.

Diagnostics:

```bash
python doctor.py calibrate
python doctor.py windows
python doctor.py ui "WhatsApp"
```

`calibrate` proves that the 0-1000 grid maps exactly to your screen. `windows` lists what is open. `ui` prints the numbered controls the model would see for a window.

## Window tools and app launching (Windows)

`wait_for_window`, `focus_window` and `list_windows` let the model wait until an app has really appeared before it clicks or types, bring it to the front, and see exact window titles. Commands that launch things are flagged as asynchronous so the model waits first. `powershell -Command "..."` wrappers are unwrapped automatically, because the outer PowerShell would otherwise swallow every `$variable`.

If your task mentions the mouse, keyboard, cursor or clicking, `run_command` is switched off for that task so the work is done on screen. The Activity log shows the outcome of every screen action, including which window the pointer landed on.

## Click accuracy

Live frames carry a faint cyan grid labeled 100 to 900, so the model can read coordinates instead of guessing them. On Windows, ScreenPilot also checks the window under the target before every click and refuses clicks that land on the taskbar when the target is not a taskbar item. The model is told which window each click actually hit, and when the screen did not change after a click, so it can correct itself.

## Thinking modes

`GEMINI_THINKING=off` turns thinking down to the lowest setting each model allows: `minimal` on Gemini 3 Flash models, `low` on Gemini 3 Pro models (they cannot go lower), and a zero budget on Gemini 2.5 Flash. Live models such as `gemini-3.8-live` do not use thinking.

## Troubleshooting live mode

Run `python live_check.py`. It tests your key against each Live model and API version and prints which combination works, then tells you what to put in `.env`. ScreenPilot also probes these combinations by itself, remembers the one that works, and uses `GEMINI_LIVE_FALLBACK_MODEL` (default `gemini-3.1-flash-live-preview`) if the main live model cannot be reached. A 404 usually means an outdated `google-genai` or `websockets` package: `pip install -U google-genai websockets six`.

## Safety for commands

- Blocked outright, even with auto-approve: disk formatting, wiping the filesystem root or home folder, fork bombs, shutdown or restart, registry hive deletion.
- Approval needed in risky mode: deleting, moving or overwriting files, installs and uninstalls, elevated privileges, killing processes, system or registry changes, force pushes, running scripts or executables, downloads.
- Everything else (mkdir, listing, reading, git status, opening URLs) runs without a prompt.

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
- **Esc does nothing:** on Windows the kill key is read directly from the keyboard state, so nothing extra is needed. On macOS grant Input Monitoring; on Linux use X11. The Stop button and the corner failsafe always work.
- **Typing goes into the bar:** the bar refuses to type while it holds focus. Gemini is told to click the target field first.
- **Logs:** `~/.screenpilot/screenpilot.log`.

## Privacy

While a task runs, screenshots of the selected display are sent to the Gemini API. Do not run tasks while sensitive information is visible. Screenshots are not written to disk by ScreenPilot.

## Responsible use

ScreenPilot can click and type on your behalf. Keep an eye on it during tasks, keep confirmations enabled for anything important, and do not use it on systems or accounts where automation is not permitted.
