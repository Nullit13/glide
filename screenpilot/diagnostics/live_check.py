from __future__ import annotations

import asyncio
import sys
from importlib import metadata

from google import genai
from google.genai import types

from screenpilot.config import config_path, load_settings


def version_of(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "missing"


async def probe(client, model: str) -> str:
    config = types.LiveConnectConfig(response_modalities=["AUDIO"])
    try:
        async with asyncio.timeout(15):
            async with client.aio.live.connect(model=model, config=config):
                return "OK"
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc)[:140]}"


async def main() -> int:
    settings = load_settings()
    print(f"python {sys.version.split()[0]}, google-genai {version_of('google-genai')}, websockets {version_of('websockets')}")
    if not settings.has_key:
        print(f"The API key is missing. Add it to {config_path()}")
        return 1
    models = [settings.live_model]
    if settings.live_fallback_model not in models:
        models.append(settings.live_fallback_model)
    for extra in ("gemini-4-live",):
        if extra not in models:
            models.append(extra)
    working = []
    for model in models:
        for version in (None, "v1alpha"):
            options = types.HttpOptions(api_version=version) if version else None
            client = genai.Client(api_key=settings.api_key, http_options=options)
            outcome = await probe(client, model)
            print(f"{model:36s} {version or 'default':8s} {outcome}")
            if outcome == "OK":
                working.append(model)
    if working:
        print(f'\nSet "live_model": "{working[0]}" in {config_path()}')
        return 0
    print("\nNo Live model could be reached. A 404 usually means the SDK or websockets package is outdated,")
    print("or the key has no Live access. Try: pip install -U google-genai websockets six")
    print("A 1008 close means billing or project access.")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
