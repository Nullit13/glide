"""Listens to the Telegram bot and runs what the paired account sends."""

from __future__ import annotations

import io
import logging
import secrets
import threading
import time

from glide.remote import store
from glide.remote.api import TelegramApi, TelegramError
from glide.remote.task import Collector, RemoteTask

log = logging.getLogger("glide")

STALE_SECONDS = 300  # an instruction older than this is not run by surprise
APPROVAL_SECONDS = 180
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

HELP = (
    "Send a task in plain words, for example: create a folder called Trip on the desktop.\n\n"
    "/status  what is running\n/stop  cancel the running task\n/screen  a picture of the laptop screen\n/help  this message"
)


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def grab_screen(monitor: int) -> bytes:
    import mss
    from PIL import Image

    with mss.mss() as grabber:
        shot = grabber.grab(grabber.monitors[min(monitor, len(grabber.monitors) - 1)])
    image = Image.frombytes("RGB", shot.size, shot.rgb)
    image.thumbnail((1600, 1600))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=75)
    return out.getvalue()


class TelegramBridge:
    def __init__(self, agent, settings, voice, screen, api_factory=TelegramApi, screenshot=grab_screen) -> None:
        self._agent = agent
        self._settings = settings
        self._voice = voice  # the microphone session, which shares the agent
        self._screen = screen  # on-screen callbacks
        self._api_factory = api_factory
        self._screenshot = screenshot
        self._api = None
        self._data = store.load()
        self._stop = threading.Event()
        self._task_stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._current = ""
        self._started = 0.0
        self._approvals: dict[str, tuple[threading.Event, list]] = {}
        self._wrong_codes = 0
        self.code = new_code()
        self.status = "Off."

    # lifecycle

    @property
    def busy(self) -> bool:
        worker = self._worker
        return bool(worker and worker.is_alive())

    def restart(self) -> None:
        """Apply telegram.json: stop listening, then start again if enabled."""
        self.stop()
        self._data = store.load()
        if not self._data["enabled"] or not self._data["token"]:
            self.status = "Off."
            return
        self._api = self._api_factory(self._data["token"])
        self._stop = threading.Event()
        self.status = "Connecting..."
        threading.Thread(target=self._poll, args=(self._stop, self._api), name="telegram", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self.cancel()

    def cancel(self) -> None:
        self._task_stop.set()

    def unpair(self) -> None:
        self.cancel()
        self._data.update(owner_id=0, owner_name="")
        store.save(self._data)
        self.code, self._wrong_codes = new_code(), 0

    @property
    def owner(self) -> str:
        return self._data["owner_name"] if self._data["owner_id"] else ""

    def _poll(self, stop: threading.Event, api) -> None:
        offset, pause = None, 2.0
        while not stop.is_set():
            try:
                if offset is None:
                    name = api.call("getMe").get("username", "")
                    # Whatever was sent while Glide was closed is dropped, not run now.
                    waiting = api.call("getUpdates", offset=-1, timeout=0)
                    offset = waiting[-1]["update_id"] + 1 if waiting else 0
                    self.status = f"Listening as @{name}."
                updates = api.call(
                    "getUpdates", 40.0, offset=offset, **{"timeout": 25, "allowed_updates": ["message", "callback_query"]}
                ) or []
                pause = 2.0
                for update in updates:
                    offset = update["update_id"] + 1
                    if stop.is_set():
                        return
                    try:
                        self.handle(update)
                    except TelegramError as exc:
                        log.warning("Telegram: %s", exc)
                    except Exception:
                        log.exception("Telegram update failed")
            except TelegramError as exc:
                if exc.code in (401, 404):
                    self.status = "Telegram rejected the bot token. Check it and press Save."
                    return
                if exc.code == 409:
                    self.status = "Another copy of Glide (or another program) is using this bot."
                else:
                    self.status = f"Cannot reach Telegram, retrying. {exc}"
                stop.wait(pause)
                pause = min(pause * 2, 60.0)

    # incoming

    def send(self, text: str, **extra) -> dict | None:
        api, chat = self._api, self._data["owner_id"]
        if api is None or not chat:
            return None
        sent = None
        for start in range(0, len(text), 4000):
            sent = api.call("sendMessage", chat_id=chat, text=text[start : start + 4000], **extra)
        return sent

    def handle(self, update: dict) -> None:
        if "callback_query" in update:
            self._button(update["callback_query"])
            return
        message = update.get("message") or {}
        sender, chat = message.get("from") or {}, message.get("chat") or {}
        text = str(message.get("text") or "").strip()
        if chat.get("type") != "private" or not sender.get("id") or not text:
            return
        if not self._data["owner_id"]:
            self._pair(sender, text)
            return
        if sender["id"] != self._data["owner_id"]:
            return  # strangers get silence
        if time.time() - float(message.get("date") or time.time()) > STALE_SECONDS:
            self.send(f"Not run, because it was sent too long ago: {text[:200]}")
            return
        word = text.split()[0].split("@")[0].lower()
        if self._approvals and text.lower() in ("yes", "no"):
            self._decide(next(iter(self._approvals)), text.lower() == "yes")
        elif word in ("/start", "/help"):
            self.send(HELP)
        elif word == "/stop":
            if self.busy:
                self.cancel()
                self.send("Stopping.")
            else:
                self.send("Nothing is running.")
        elif word == "/status":
            if self.busy:
                self.send(f"Working for {time.time() - self._started:.0f}s on: {self._current}")
            else:
                self.send("Idle.")
        elif word == "/screen":
            self._send_screen()
        elif text.startswith("/"):
            self.send(HELP)
        else:
            self._run(text)

    def _pair(self, sender: dict, text: str) -> None:
        api = self._api
        parts = text.split()
        if len(parts) == 2 and parts[0].lower() == "/pair" and secrets.compare_digest(parts[1].upper().encode(), self.code.encode()):
            name = sender.get("username") or sender.get("first_name") or str(sender["id"])
            self._data.update(owner_id=sender["id"], owner_name=name)
            store.save(self._data)
            self.send("Paired. This computer now takes tasks from you only.\n\n" + HELP)
            return
        if parts[0].lower() == "/pair":
            self._wrong_codes += 1
            if self._wrong_codes >= 5:
                self.code, self._wrong_codes = new_code(), 0
        api.call("sendMessage", chat_id=sender["id"], text="Not paired. Send /pair followed by the code shown in Glide, Settings, Telegram.")

    def _send_screen(self) -> None:
        try:
            picture = self._screenshot(self._settings.screen_index)
        except Exception as exc:
            self.send(f"Could not take a picture (is the laptop locked?): {type(exc).__name__}")
            return
        self._api.send_photo(self._data["owner_id"], picture)

    # tasks

    def _run(self, text: str) -> None:
        if self.busy:
            self.send(f"Still working on: {self._current}\nSend /stop to cancel it.")
            return
        if self._voice is not None and self._voice.busy:
            self.send("The voice session on the laptop is in the middle of something. Try again in a moment.")
            return
        problem = self._ready()
        if problem:
            self.send(problem)
            return
        self._current, self._started = text[:200], time.time()
        self._task_stop = threading.Event()
        self._worker = threading.Thread(target=self._work, args=(text, self._task_stop), name="telegram-task", daemon=True)
        self._worker.start()

    def _ready(self) -> str:
        return "" if self._settings.has_key else "Add the Gemini API key in Glide's settings first."

    def _work(self, text: str, stop: threading.Event) -> None:
        try:
            if self._voice is not None and self._voice.active:
                self._voice.stop()  # an idle microphone session makes way for the phone
                self._voice.join(5.0)
            self.send("Working on it.")
            self._screen.on_log("Running a task from your phone", "notice")
            self._screen.on_log(f"Telegram: {text}", "info")
            collector = Collector(self._screen, self._ask)
            result = RemoteTask(self._agent, self._settings, collector).run(text, stop, self._data["ask_first"])
        except Exception as exc:
            log.exception("Telegram task failed")
            result = f"The task failed: {type(exc).__name__}: {exc}"
        self._screen.on_log("Phone task finished", "notice")
        try:
            self.send(result)
        except TelegramError as exc:
            log.warning("Telegram reply failed: %s", exc)

    # approvals

    def _ask(self, question: str, cancel) -> bool:
        key = secrets.token_hex(4)
        done, answer = threading.Event(), []
        self._approvals[key] = (done, answer)
        try:
            buttons = [[{"text": "Approve", "callback_data": f"y:{key}"}, {"text": "Deny", "callback_data": f"n:{key}"}]]
            self.send(question[:3500], reply_markup={"inline_keyboard": buttons})
            deadline = time.monotonic() + APPROVAL_SECONDS
            while not done.wait(0.1):
                if cancel.is_set() or time.monotonic() > deadline:
                    return False
            return bool(answer and answer[0])
        except TelegramError as exc:
            log.warning("Telegram: %s", exc)
            return False
        finally:
            self._approvals.pop(key, None)

    def _decide(self, key: str, approved: bool) -> bool:
        waiting = self._approvals.pop(key, None)
        if waiting is None:
            return False
        waiting[1].append(approved)
        waiting[0].set()
        return True

    def _button(self, query: dict) -> None:
        if (query.get("from") or {}).get("id") != self._data["owner_id"] or not self._data["owner_id"]:
            return
        verdict, _, key = str(query.get("data") or "").partition(":")
        known = self._decide(key, verdict == "y")
        note = ("Approved" if verdict == "y" else "Denied") if known else "This request has expired"
        self._api.call("answerCallbackQuery", callback_query_id=query.get("id"), text=note)
