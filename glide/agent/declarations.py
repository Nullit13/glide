from __future__ import annotations

from google.genai import errors, types

from glide.agent.tools import TOOL_SPECS, available_tools

_TYPES = {
    "string": types.Type.STRING,
    "number": types.Type.NUMBER,
    "integer": types.Type.INTEGER,
    "boolean": types.Type.BOOLEAN,
    "array": types.Type.ARRAY,
}


def build_tool(allow_control: bool, allow_commands: bool, behavior=None, allow_ui: bool = True, allow_draw: bool = True, extra_specs=()) -> types.Tool:
    allowed = set(available_tools(allow_control, allow_commands, allow_ui, allow_draw))
    declarations = []
    for spec in [*(s for s in TOOL_SPECS if s["name"] in allowed), *extra_specs]:
        properties = {}
        for pname, pdef in spec["params"].items():
            kwargs = {"type": _TYPES[pdef["type"]], "description": pdef["description"]}
            if "enum" in pdef:
                kwargs["enum"] = pdef["enum"]
            if pdef["type"] == "array":
                kwargs["items"] = types.Schema(type=types.Type.STRING)
            properties[pname] = types.Schema(**kwargs)
        options = {"name": spec["name"], "description": spec["description"]}
        if properties:
            options["parameters"] = types.Schema(type=types.Type.OBJECT, properties=properties, required=spec["required"])
        if behavior is not None:
            options["behavior"] = behavior
        declarations.append(types.FunctionDeclaration(**options))
    return types.Tool(function_declarations=declarations)


def media_resolution_value(name: str):
    return getattr(types.MediaResolution, f"MEDIA_RESOLUTION_{name.upper()}", None)


def friendly_error(exc: errors.APIError, model: str) -> str:
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or exc)
    lowered = message.lower()
    if code in (400, 401, 403) and ("api key" in lowered or "api_key" in lowered or code in (401, 403)):
        return "Gemini rejected the API key. Check the API key in Settings."
    if code == 404:
        return f"Model '{model}' was not found. Change the live model in Settings."
    if code == 429:
        return "Gemini rate limit or quota reached. Wait a moment or check your plan."
    return f"Gemini error {code}: {message[:240]}"
