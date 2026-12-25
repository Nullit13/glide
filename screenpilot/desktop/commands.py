from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from screenpilot.config import Settings
from screenpilot.models import StopRequested

HARD_BUFFER_LIMIT = 4_000_000
_WIN_NO_WINDOW = 0x08000000
_WIN_NEW_GROUP = 0x00000200
_POWERSHELL_PREFIX = (
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    "$OutputEncoding=[System.Text.Encoding]::UTF8;"
    "$ProgressPreference='SilentlyContinue';"
)


_WRAPPED_POWERSHELL = re.compile(
    r"^\s*(?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-(?:command|c)\s+\"(.*)\"\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)


def unwrap_powershell(command: str) -> str:
    match = _WRAPPED_POWERSHELL.match(command)
    if not match:
        return command
    return match.group(1).replace('\\"', '"')


def truncate_middle(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.6)
    tail = max(0, limit - head)
    omitted = len(text) - head - tail
    return f"{text[:head]}\n… [{omitted} characters omitted] …\n{text[len(text) - tail:] if tail else ''}"


def home_directory() -> str:
    return str(Path.home())


def default_directory(settings: Settings) -> str:
    if settings.command_cwd:
        candidate = os.path.expanduser(settings.command_cwd)
        if os.path.isdir(candidate):
            return candidate
    return home_directory()


def resolve_shell(preference: str) -> tuple[object, str]:
    if sys.platform == "win32":
        choice = preference if preference in {"powershell", "cmd"} else "powershell"
        if choice == "powershell":
            exe = shutil.which("powershell.exe") or shutil.which("pwsh.exe") or shutil.which("pwsh")
            if exe:
                return exe, "powershell"
        return os.environ.get("COMSPEC", "cmd.exe"), "cmd"
    names = {"bash": "bash", "zsh": "zsh", "sh": "sh"}
    if preference in names:
        found = shutil.which(names[preference])
        if found:
            return found, names[preference]
    env_shell = os.environ.get("SHELL", "")
    if env_shell and os.path.basename(env_shell) in {"bash", "zsh", "sh", "dash"} and os.path.exists(env_shell):
        return env_shell, os.path.basename(env_shell)
    for fallback in ("bash", "sh"):
        found = shutil.which(fallback)
        if found:
            return found, fallback
    return "/bin/sh", "sh"


def build_invocation(command: str, preference: str):
    exe, name = resolve_shell(preference)
    if sys.platform == "win32":
        if name == "powershell":
            argv = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _POWERSHELL_PREFIX + command]
            return argv, name
        line = f'"{exe}" /d /s /c "chcp 65001>nul & {command}"'
        return line, name
    return [exe, "-c", command], name


def describe_environment(settings: Settings) -> str:
    _, name = resolve_shell(settings.command_shell)
    system = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
    return f"Operating system: {system}. Shell used by run_command: {name}. Default folder: {default_directory(settings)}."


def kill_tree(process: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                creationflags=_WIN_NO_WINDOW,
                timeout=10,
            )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass


def _reader(stream, sink: bytearray) -> None:
    try:
        while True:
            chunk = stream.read1(8192) if hasattr(stream, "read1") else stream.read(8192)
            if not chunk:
                break
            if len(sink) < HARD_BUFFER_LIMIT:
                sink.extend(chunk)
    except Exception:
        pass


def run_command(
    command: str,
    settings: Settings,
    stop: threading.Event,
    working_directory: str | None = None,
    timeout_seconds: float | None = None,
) -> dict:
    command = str(command or "").strip()
    if not command:
        return {"status": "error", "detail": "The command is empty."}
    directory = os.path.expanduser(working_directory) if working_directory else default_directory(settings)
    if not os.path.isdir(directory):
        return {"status": "error", "detail": f"Working directory does not exist: {directory}"}
    try:
        timeout = float(timeout_seconds) if timeout_seconds else float(settings.command_timeout)
    except (TypeError, ValueError):
        timeout = float(settings.command_timeout)
    timeout = max(1.0, min(600.0, timeout))
    if resolve_shell(settings.command_shell)[1] == "powershell":
        command = unwrap_powershell(command)
    invocation, shell_name = build_invocation(command, settings.command_shell)
    environment = dict(os.environ)
    environment.update({"PYTHONIOENCODING": "utf-8", "NO_COLOR": "1", "TERM": "dumb"})
    options: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": directory,
        "env": environment,
    }
    if sys.platform == "win32":
        options["creationflags"] = _WIN_NO_WINDOW | _WIN_NEW_GROUP
    else:
        options["start_new_session"] = True
    started = time.monotonic()
    try:
        process = subprocess.Popen(invocation, **options)
    except OSError as exc:
        return {"status": "error", "detail": f"Could not start the shell: {exc}"}
    out_buffer, err_buffer = bytearray(), bytearray()
    threads = [
        threading.Thread(target=_reader, args=(process.stdout, out_buffer), daemon=True),
        threading.Thread(target=_reader, args=(process.stderr, err_buffer), daemon=True),
    ]
    for thread in threads:
        thread.start()
    timed_out = False
    while process.poll() is None:
        if stop.is_set():
            kill_tree(process)
            raise StopRequested()
        if time.monotonic() - started > timeout:
            timed_out = True
            kill_tree(process)
            break
        time.sleep(0.03)
    for thread in threads:
        thread.join(1.5)
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        kill_tree(process)
    limit = settings.command_output_limit
    stdout = truncate_middle(out_buffer.decode("utf-8", errors="replace").strip(), limit)
    stderr = truncate_middle(err_buffer.decode("utf-8", errors="replace").strip(), max(500, limit // 2))
    code = process.returncode if process.returncode is not None else -1
    status = "timeout" if timed_out else ("ok" if code == 0 else "failed")
    result = {
        "status": status,
        "exit_code": code,
        "stdout": stdout,
        "stderr": stderr,
        "duration_seconds": round(time.monotonic() - started, 2),
        "working_directory": directory,
        "shell": shell_name,
    }
    if timed_out:
        result["detail"] = f"The command was stopped after {timeout:g} seconds."
    return result
