"""Runs one typed instruction through the same live agent that voice uses."""

from __future__ import annotations

import asyncio
import threading
import time

from glide.agent.session import OpenMicSession, _SessionState
from glide.models import AgentError, LiveUnavailable, StopRequested

QUIET_SECONDS = 4.0  # nothing more after the model's turn means it has finished
NO_ANSWER_SECONDS = 90.0
LIMIT_SECONDS = 900.0


class NullMic:
    def start(self, on_chunk):
        return None

    def stop(self) -> None:
        pass


class NullSpeaker:
    speaking = False

    def __init__(self, *args) -> None:
        pass

    def play(self, data, rate) -> None:
        pass

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class Collector:
    """Passes everything to the on-screen callbacks and keeps what should go back to the phone."""

    def __init__(self, screen, ask) -> None:
        self._screen = screen
        self._ask = ask
        self._gate = None
        self.answers: list[str] = []
        self.said: list[str] = []
        self.problems: list[str] = []

    def on_state(self, state) -> None:
        self._screen.on_state(state)

    def on_log(self, message: str, kind: str = "info") -> None:
        if kind == "answer":
            self.answers.append(message)
        elif kind == "said":
            self.said.append(message)
        elif kind in ("warn", "error"):
            self.problems.append(message)
        self._screen.on_log(message, kind)

    def on_pointer(self, nx: float, ny: float) -> None:
        self._screen.on_pointer(nx, ny)

    def on_level(self, level: float) -> None:
        pass

    def on_session(self, active: bool, message: str) -> None:
        pass

    def confirm(self, summary: str, reason: str, cancel) -> bool:
        return self._ask(f"Approve this action?\n\n{summary}\n\n{reason}", cancel)

    def request_screen_access(self, cancel) -> bool:
        allowed = self._ask("This task needs to see the laptop screen. Allow it until Glide is closed?", cancel)
        if allowed:
            self._gate.grant()
        return allowed

    def reply(self) -> str:
        lines = self.answers or self.said or self.problems[-1:]
        return "\n".join(dict.fromkeys(line.strip() for line in lines if line.strip())) or "Finished."


class RemoteTask(OpenMicSession):
    def __init__(self, agent, settings, collector: Collector) -> None:
        super().__init__(agent, settings, collector, mic_factory=NullMic, speaker_factory=NullSpeaker)
        collector._gate = agent.gate
        self._task = ""
        self._running = False
        self._sent = False

    @property
    def active(self) -> bool:
        return self._running

    def run(self, task: str, stop: threading.Event, ask_first: bool = True) -> str:
        """Blocks until the task is over. Returns the text to send back."""
        agent, collector = self._agent, self._cb
        self._task, self._sent, self._running = task, False, True
        self._stop, self._state = stop, _SessionState()
        agent.remote = True
        agent.executor.remote_guard = ask_first
        try:
            asyncio.run(self._main(stop, self._state))
            if stop.is_set():
                return "Stopped."
            if self._state.end_reason != "done":
                return f"{collector.reply()}\n\n{self._state.end_reason}".strip()
            return collector.reply()
        except StopRequested:
            return "Stopped."
        except (LiveUnavailable, AgentError) as exc:
            return f"Could not run that: {exc}"
        finally:
            agent.remote = False
            agent.executor.remote_guard = False
            self._running = False

    async def _opened(self, session, state) -> None:
        if not self._sent:
            self._sent = True
            self._agent.executor.set_intent(self._task)
            state.sent_at = time.monotonic()
            await session.send_realtime_input(text=self._task)

    async def _idle_watch(self, state) -> None:
        started = time.monotonic()
        while True:
            await asyncio.sleep(0.2)
            now = time.monotonic()
            if now - started > LIMIT_SECONDS:
                state.end_reason = "The task took too long and was stopped."
                return
            if state.busy or (state.tool_task is not None and not state.tool_task.done()):
                continue
            if state.done or (state.turn_ended_at and now - state.turn_ended_at > QUIET_SECONDS):
                state.end_reason = "done"
                return
            if not state.turn_ended_at and now - state.sent_at > NO_ANSWER_SECONDS:
                state.end_reason = "The model stopped answering."
                return
