"""Web search and share prices, run in their own process.

The libraries behind them (pandas, dateutil) clash with PySide6's import hook on
some installs, so they are never imported inside the app itself.
"""

from __future__ import annotations

import contextlib
import json
import re
import sys

QUOTE_TYPES = {"EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "MUTUALFUND", "CURRENCY", "FUTURE"}


def search(query: str, news: bool, ddgs) -> dict:
    client = ddgs(timeout=10)
    try:
        found = client.news(query, max_results=6) if news else client.text(query, max_results=6)
    except Exception as exc:
        if "no results" not in str(exc).lower():
            raise
        found = []
    results = []
    for item in found or []:
        entry = {
            "title": str(item.get("title") or "")[:200],
            "text": str(item.get("body") or "")[:600],
            "url": str(item.get("href") or item.get("url") or "")[:300],
        }
        if item.get("date"):
            entry["date"] = str(item["date"])[:25]
        results.append(entry)
    if not results:
        raise ValueError("The search returned nothing.")
    return {"results": results}


def _find_symbol(name: str, yf) -> str:
    for match in yf.Search(name, max_results=6, news_count=0).quotes:
        if match.get("symbol") and str(match.get("quoteType", "")).upper() in QUOTE_TYPES:
            return match["symbol"]
    return ""


def _read_quote(symbol: str, yf) -> dict | None:
    ticker = yf.Ticker(symbol)
    history = ticker.history(period="5d", interval="1d", auto_adjust=False)
    if history is None or history.empty:
        return None
    closes = history["Close"].dropna()
    if not len(closes):
        return None
    meta = ticker.get_history_metadata() or {}
    price = float(meta.get("regularMarketPrice") or closes.iloc[-1])
    quote = {
        "symbol": symbol,
        "name": str(meta.get("longName") or meta.get("shortName") or symbol),
        "price": round(price, 4),
        "currency": str(meta.get("currency") or ""),
        "as_of": str(closes.index[-1])[:10],
    }
    if len(closes) > 1:
        previous = float(closes.iloc[-2])
        quote["previous_close"] = round(previous, 4)
        if previous:
            quote["change_percent"] = round((price - previous) / previous * 100, 2)
    return quote


def quote(wanted: str, yf) -> dict:
    """`wanted` is a ticker (NVDA) or a company name (Nvidia)."""
    looks_like_ticker = bool(re.fullmatch(r"[A-Z0-9^][A-Z0-9.\-=^]{0,11}", wanted))
    tried = []
    for step in (("direct", "search") if looks_like_ticker else ("search", "direct")):
        symbol = wanted.upper() if step == "direct" else _find_symbol(wanted, yf)
        if not symbol or symbol in tried or " " in symbol:
            continue
        tried.append(symbol)
        found = _read_quote(symbol, yf)
        if found:
            return found
    return {"asked": wanted, "error": "No price found for this name or ticker."}


def quotes(symbols: list[str], yf) -> dict:
    found = []
    for wanted in symbols:
        try:
            found.append(quote(wanted, yf))
        except Exception as exc:  # one bad name must not lose the others
            found.append({"asked": wanted, "error": f"{type(exc).__name__}: {exc}"[:200]})
    return {"quotes": found}


def main() -> int:
    request = json.loads(sys.stdin.read())
    try:
        with contextlib.redirect_stdout(sys.stderr):  # keep library chatter out of the reply
            if request["op"] == "search":
                from ddgs import DDGS

                reply = search(request["query"], bool(request.get("news")), DDGS)
            else:
                import yfinance

                reply = quotes(list(request["symbols"]), yfinance)
    except ModuleNotFoundError as exc:
        reply = {"error": f"The '{exc.name}' package is missing. Run: pip install -r requirements.txt"}
    except Exception as exc:
        reply = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    sys.stdout.write(json.dumps(reply))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
