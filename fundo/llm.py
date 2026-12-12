"""Thin text-generation helper over the agent's key-pooled model call (no tools, no history)."""
import json
import re

from settings import AGNES_FAST_MODEL


def complete(system: str, user: str, fast: bool = False, retries: int = 1) -> str:
    """One no-tools completion. fast=True uses the small model (menus, classification); long documents use the main model."""
    from agent import core  # lazy: agent.tools imports fundo.tools
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    last = None
    for _ in range(retries + 1):
        try:
            msg = core._call_model(msgs, None, model=AGNES_FAST_MODEL if fast else None)
            text = (getattr(msg, "content", None) or "").strip()
            if text:
                return text
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"The AI is busy right now ({type(last).__name__ if last else 'empty answer'}). Please try again in a moment.")


def extract_json(text: str):
    """Pull the first JSON object/array out of a model reply (handles ``` fences and chatter). Raises ValueError."""
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    for opener, closer in (("[", "]"), ("{", "}")):
        i, j = t.find(opener), t.rfind(closer)
        if i != -1 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except ValueError:
                continue
    raise ValueError("no JSON found")


def complete_json(system: str, user: str, fast: bool = False):
    last = None
    for _ in range(2):
        try:
            return extract_json(complete(system + "\nReply with ONLY valid JSON, no commentary.", user, fast=fast))
        except ValueError as e:
            last = e
    raise RuntimeError("The AI gave an unreadable answer. Please try again.") from last
