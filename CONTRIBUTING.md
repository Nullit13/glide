# Contributing

Thanks for helping improve ScreenPilot.

## Setup

```bash
git clone <your-fork-url>
cd ScreenPilot
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest
```

## Making a change

1. Open an issue first for anything large.
2. Create a branch from `main`.
3. Keep the change focused and add a test for new behaviour.
4. Run `python -m pytest` and make sure it passes.
5. Open a pull request that says what changed, why, and which operating system you tried it on.

## Guidelines

- Tests must never move the real mouse, call the Gemini API, or be able to damage the machine if a safety check fails. Use fakes.
- New settings go in `screenpilot/config.py` and in `SECTIONS` in `screenpilot/ui/settings_window.py`.
- New tools go in `screenpilot/agent/tools.py`, with their handling in `agent/executor.py` and any risk rule in `security/safety.py`.
- Anything that can delete, send, buy or change the system must go through the approval check.
- Never commit API keys, `config.json` or logs.

## Reporting bugs

Include your operating system, Python version, what you said or did, and the relevant lines of `screenpilot.log` with secrets removed.

For security problems, contact the maintainers privately instead of opening a public issue.
