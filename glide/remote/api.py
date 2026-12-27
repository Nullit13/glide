"""The few Telegram Bot API calls Glide needs. The token never appears in an error message."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid

BASE = "https://api.telegram.org"


class TelegramError(Exception):
    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class TelegramApi:
    def __init__(self, token: str) -> None:
        self._token = token.strip()

    def _open(self, method: str, body: bytes, content_type: str, timeout: float):
        request = urllib.request.Request(
            f"{BASE}/bot{self._token}/{method}", data=body, headers={"Content-Type": content_type}
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                reply = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                description = json.loads(exc.read()).get("description") or exc.reason
            except (ValueError, OSError, AttributeError):
                description = exc.reason
            raise TelegramError(str(description), exc.code) from None
        except Exception as exc:
            text = str(getattr(exc, "reason", exc))
            if self._token:
                text = text.replace(self._token, "***")
            raise TelegramError(f"{type(exc).__name__}: {text}") from None
        if not reply.get("ok"):
            raise TelegramError(str(reply.get("description") or "Telegram refused the request."))
        return reply.get("result")

    def call(self, method: str, wait: float = 20.0, **params):
        """`wait` limits the HTTP request. Everything else is sent to Telegram."""
        return self._open(method, json.dumps(params).encode(), "application/json", wait)

    def send_photo(self, chat_id: int, jpeg: bytes):
        mark = uuid.uuid4().hex
        body = (
            f'--{mark}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
            f'--{mark}\r\nContent-Disposition: form-data; name="photo"; filename="screen.jpg"\r\n'
            "Content-Type: image/jpeg\r\n\r\n"
        ).encode() + jpeg + f"\r\n--{mark}--\r\n".encode()
        return self._open("sendPhoto", body, f"multipart/form-data; boundary={mark}", 60.0)
