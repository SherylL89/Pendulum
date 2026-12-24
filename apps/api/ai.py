"""AI layer: Claude-powered analysis with deterministic fallbacks when no API key is set."""

import json
import os

import llm_usage

MODEL = "claude-sonnet-4-5"


def _client():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic

        return anthropic.Anthropic(api_key=key)
    except Exception:
        return None


def _ask_json(prompt: str | list, system: str = "Reply with valid JSON only.",
              max_tokens: int = 1500, purpose: str = "other", *, model: str = MODEL) -> dict | None:
    """None when there is no key, the daily spend cap is reached, the call fails, or the
    reply is truncated or not JSON."""
    client = _client()
    if client is None or llm_usage.over_cap():
        return None
    try:
        msg = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        llm_usage.record(purpose, model, msg.usage)
        if msg.stop_reason != "end_turn":  # e.g. max_tokens: the reply is incomplete
            print(f"WARNING: claude reply is incomplete: stop_reason={msg.stop_reason}")
            return None
        text = msg.content[0].text.strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        return json.loads(text)
    except Exception as e:
        print(f"WARNING: claude call failed: {type(e).__name__}: {str(e)[:300]}")
        return None


FALLBACK_TAGS = {
    "category": "Woman - Accessories - Bag",
    "colors": ["Brown", "Black"],
    "style": "Shoulder bag",
    "material": "Leather",
    "source": "fallback",
}


def tag_image(image_b64: str, media_type: str) -> dict:
    """Tag an uploaded product image with category/colors/style/material."""
    client = _client()
    if client is None or llm_usage.over_cap():
        return FALLBACK_TAGS
    try:
        msg = client.messages.create(
            model=MODEL,
            max_tokens=400,
            system="Reply with valid JSON only.",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                    {"type": "text", "text": 'Tag this fashion product. JSON: {"category":str,"colors":[str],"style":str,"material":str}'},
                ],
            }],
        )
        llm_usage.record("tag_image", MODEL, msg.usage)
        text = msg.content[0].text.strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        out = json.loads(text)
        out["source"] = "claude"
        return out
    except Exception:
        return FALLBACK_TAGS
