"""Looks things up for the model without touching the user's browser. No API key needed."""

from __future__ import annotations

import json
import subprocess

from glide import workers

SPEC = {
    "name": "web_search",
    "description": (
        "Search the web yourself for news, weather, scores or facts. Returns short page extracts. "
        "Nothing opens on the user's screen. Do not use it for share prices: use stock_price."
    ),
    "params": {
        "query": {"type": "string", "description": "What to search for."},
        "news": {"type": "boolean", "description": "True to search recent news only."},
    },
    "required": ["query"],
}

STOCK_SPEC = {
    "name": "stock_price",
    "description": "Get the latest share, ETF, index or crypto price from Yahoo Finance. Ask for all of them in one call.",
    "params": {
        "symbols": {"type": "array", "description": "Tickers such as NVDA, AAPL or BTC-USD, or company names."}
    },
    "required": ["symbols"],
}

SPECS = [SPEC, STOCK_SPEC]


def _run(request: dict, timeout: int) -> dict:
    try:
        done = subprocess.run(
            workers.command("web"),
            input=json.dumps(request).encode(), capture_output=True, timeout=timeout,
            cwd=workers.folder(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ValueError("It took too long to answer.") from None
    if done.returncode:
        trace = done.stderr.decode("utf-8", "replace").strip()
        raise ValueError(trace.splitlines()[-1] if trace else "The lookup failed.")
    reply = json.loads(done.stdout)
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply


def search(query: str, news: bool = False) -> dict:
    return _run({"op": "search", "query": query[:400], "news": news}, 40)


def quotes(symbols: list[str]) -> dict:
    return _run({"op": "quotes", "symbols": symbols[:12]}, 60)
