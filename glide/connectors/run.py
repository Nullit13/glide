"""Turns a saved action plus the model's values into a command or a request."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from glide.connectors.store import PLACEHOLDER, action_params

# The model picks these values, so nothing a shell could read as syntax gets through.
SAFE_VALUE = re.compile(r"[\w .,:@+=/\-]{0,200}")
NUMBER = re.compile(r"-?\d+(\.\d+)?")


class ConnectorError(ValueError):
    pass


def check_values(connector: dict, action: dict, values: dict) -> dict:
    result = {}
    for name in action_params(connector, action):
        if name not in values:
            raise ConnectorError(f"Missing value '{name}'.")
        value = str(values[name])
        if not SAFE_VALUE.fullmatch(value) or (value.startswith("-") and not NUMBER.fullmatch(value)):
            raise ConnectorError(f"The value for '{name}' has characters that are not allowed.")
        if action.get("space"):
            value = value.replace(" ", str(action["space"]))
        result[name] = value
    return result


def fill(template: str, connector: dict, values: dict, encode: Callable[[str], str] = str) -> str:
    def replace(match: re.Match) -> str:
        name = match.group(1)
        if name in values:
            return encode(values[name])
        if not connector["settings"].get(name):
            raise ConnectorError(f"Fill in '{name}' for {connector['name']} in Settings, under Connectors.")
        return connector["settings"][name]

    return PLACEHOLDER.sub(replace, template)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect must not carry a saved token somewhere else."""

    def redirect_request(self, *args, **kwargs):
        return None


def build_request(connector: dict, spec: dict, values: dict) -> urllib.request.Request:
    url = fill(str(spec.get("url") or ""), connector, values, lambda v: urllib.parse.quote(v, safe=""))
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ConnectorError("The address must start with http:// or https://.")
    body = spec.get("body")
    if body is not None:
        text = body if isinstance(body, str) else json.dumps(body)
        body = fill(text, connector, values, lambda v: json.dumps(v)[1:-1]).encode("utf-8")
    headers = {str(k): fill(str(v), connector, values) for k, v in (spec.get("headers") or {}).items()}
    if body is not None and not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = "application/json"
    return urllib.request.Request(url, data=body, headers=headers, method=str(spec.get("method") or "GET").upper())


def send_request(request: urllib.request.Request) -> dict:
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=10) as response:
            text = response.read(4000).decode("utf-8", "replace")
            return {"status": "ok", "detail": f"HTTP {response.status}", "response": text}
    except urllib.error.HTTPError as exc:
        return {"status": "failed", "detail": f"HTTP {exc.code} {exc.reason}"}
    except (OSError, ValueError) as exc:
        return {"status": "failed", "detail": f"Could not reach the device: {getattr(exc, 'reason', exc)}"}
