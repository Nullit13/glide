"""Gmail over IMAP and SMTP with an app password. Reading never marks mail as read."""

from __future__ import annotations

import email
import html
import imaplib
import re
import smtplib
from email import policy
from email.message import EmailMessage


def _login(settings: dict) -> tuple[str, str]:
    address = settings.get("email", "").strip()
    password = settings.get("app_password", "").replace(" ", "")
    if not address or not password:
        raise ValueError("Add your Gmail address and app password in Settings, under Connectors.")
    return address, password


def _inbox(settings: dict) -> imaplib.IMAP4_SSL:
    box = imaplib.IMAP4_SSL("imap.gmail.com", timeout=20)
    box.login(*_login(settings))
    box.select("INBOX", readonly=True)
    return box


def _parse(data) -> email.message.EmailMessage:
    raw = next(part[1] for part in data if isinstance(part, tuple))
    return email.message_from_bytes(raw, policy=policy.default)


def search(settings: dict, query: str = "", limit: int = 5) -> list[dict]:
    box = _inbox(settings)
    try:
        if query:
            box.literal = query.encode("utf-8")  # Gmail's own search syntax, any language
            _, data = box.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        else:
            _, data = box.uid("SEARCH", None, "ALL")
        found = []
        for uid in reversed(data[0].split()[-max(1, min(10, limit)):]):
            _, parts = box.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            message = _parse(parts)
            found.append({"id": uid.decode(), **{k: str(message.get(k, ""))[:200] for k in ("From", "Subject", "Date")}})
        return found
    finally:
        box.logout()


def read(settings: dict, uid: str) -> dict:
    if not uid.isdigit():
        raise ValueError("'id' must come from gmail_search.")
    box = _inbox(settings)
    try:
        _, parts = box.uid("FETCH", uid, "(BODY.PEEK[]<0.300000>)")
        if not parts or not isinstance(parts[0], tuple):
            raise ValueError("That email was not found.")
        message = _parse(parts)
        body = message.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body is not None else ""
        if body is not None and body.get_content_subtype() == "html":
            text = re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", text)
            text = html.unescape(text)
        return {
            "From": str(message.get("From", "")), "Subject": str(message.get("Subject", "")),
            "Date": str(message.get("Date", "")), "body": re.sub(r"\s*\n\s*|[ \t]{2,}", "\n", text).strip()[:4000],
        }
    finally:
        box.logout()


def send(settings: dict, to: str, subject: str, body: str) -> None:
    address, password = _login(settings)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = address, to, subject
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(address, password)
        server.send_message(message)
