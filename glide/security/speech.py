"""Decides from the user's own words whether a reply may be heard.

The model is told when to speak, but does not always obey, so plain commands
are muted here as well. Wording this does not recognise is left to the model.
"""

from __future__ import annotations

import re

_LEAD_IN = re.compile(
    r"^(?:(?:hey|hi|ok|okay|please|so|now|and|then|just|glide|can you|could you|would you|will you|"
    r"i want you to|i need you to|i want to|let'?s|go and|يا|طيب|ممكن|لو سمحت|من فضلك)\b[\s,]*)+"
)
# Phrases that ask to be told, wherever they are in the sentence.
_TALK = re.compile(
    r"\b(tell me|tell us|say|speak|talk|read (?:it |them |this |that )?(?:out|aloud|to me)|read me|and read|let me know|"
    r"explain|summari[sz]e|brief|briefing|answer me|give me|find out|look up|price|check (?:if|whether|my)|search (?:the web|online))\b|(?:^|\s)(قلي|قل لي|قولي|احكي|كلمني|اقرالي|اقرأ لي|اشرح)"
)
_COMMAND = re.compile(
    r"^(open|close|launch|start|run|click|double[- ]click|right[- ]click|press|hit|type|write|scroll|play|pause|stop|resume|"
    r"turn|switch|set|move|drag|minimi[sz]e|maximi[sz]e|go|search|google|create|make|delete|remove|copy|paste|send|draw|"
    r"circle|highlight|show|increase|decrease|mute|unmute|lower|raise|put|add|download|install|uninstall|save|refresh|"
    r"select|clear|new|volume|next|previous|افتح|اقفل|سكر|شغل|طفي|اكتب|اضغط|ارسم|ابحث|دور|روح|وقف|امسح|ارسل)(?=\s|$)"
)
_QUESTION = re.compile(
    r"^(what|why|how|who|when|where|which|whose|is|are|am|was|were|do|does|did|have|has|had|can|could|should|will|would|"
    r"ما|ماذا|كيف|متى|أين|وين|هل|كم|شو|ايش|إيش|مين|ليش|لماذا)(?=\s|'|’|$)"
)


def reply_kind(text: str) -> str:
    """'ask' (speak), 'command' (stay silent) or '' (not recognised)."""
    words = " ".join(str(text or "").lower().split()).strip(" .!,،")
    if not words:
        return ""
    if _TALK.search(words):
        return "ask"
    body = _LEAD_IN.sub("", words)
    if _COMMAND.match(body):
        return "command"
    if _QUESTION.match(body) or words.endswith(("?", "؟")):
        return "ask"
    return ""
