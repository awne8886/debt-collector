"""LLM provider calls: OpenRouter, Gemini and Groq with fallback.

Owns request building (_build_provider_request, _gemini_contents), response parsing
and ai_generate_reply, which tries each provider in order. Registers nothing.
Depends on config and quota (stats).
"""

import asyncio
import os
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from core.bot import bot
from features.ai.config import DEFAULT_MODELS, PROVIDER_KEYS, ai_config
from features.ai.quota import _ai_stat


def _gemini_contents(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Build Gemini turns, trimming both ends to satisfy its ordering rules.

    Gemini rejects a request whose first or last turn belongs to the model
    ("Requests ending with a model turn are not supported"), which happens
    whenever the bot spoke last and the newest user message was not stored.
    """
    contents: List[Dict[str, Any]] = [
        {
            "role": "user" if entry["role"] == "user" else "model",
            "parts": [{"text": entry["content"]}],
        }
        for entry in messages
        if str(entry.get("content") or "").strip()
    ]
    while contents and contents[0]["role"] == "model":
        contents.pop(0)
    while contents and contents[-1]["role"] == "model":
        contents.pop()
    if not contents:
        contents = [
            {"role": "user", "parts": [{"text": "(continue the conversation)"}]}
        ]
    return contents


def _build_provider_request(
    provider: str,
    key: str,
    model: str,
    system_prompt: str,
    messages: List[Dict[str, str]],
    max_tokens: int,
    temperature: float,
) -> Optional[Dict[str, Any]]:
    if provider == "openrouter":
        return {
            "name": "openrouter",
            "url": "https://openrouter.ai/api/v1/chat/completions",
            "headers": {
                "Authorization": f"Bearer {key}",
                "HTTP-Referer": "https://github.com/awne8886/debt-collector",
                "X-Title": "Debt Collector Bot",
                "Content-Type": "application/json",
            },
            "payload": {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}] + messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        }
    if provider == "gemini":
        return {
            "name": "gemini",
            "url": (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            ),
            "headers": {"Content-Type": "application/json", "x-goog-api-key": key},
            "payload": {
                "contents": _gemini_contents(messages),
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "generationConfig": {
                    "maxOutputTokens": max_tokens,
                    "temperature": temperature,
                },
            },
            "is_gemini": True,
        }
    if provider == "groq":
        return {
            "name": "groq",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "headers": {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            "payload": {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}] + messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        }
    return None


def _flatten_text(value: Any) -> str:
    """Collapse any provider content shape (None, str, list, dict) into plain text.

    Provider payloads are not guaranteed to carry a string: content comes back as
    None on refusals and reasoning-only turns, and as a list of typed parts on the
    multimodal endpoints. Everything is normalised here so no caller ever runs a
    string method on None.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_flatten_text(item) for item in value)
    if isinstance(value, dict):
        return _flatten_text(value.get("text"))
    return str(value)


def _parse_openai_compatible(data: Dict[str, Any]) -> str:
    """Read the reply out of an OpenAI-shaped response (OpenRouter, Groq).

    message.content is null whenever the upstream model returns a filtered or
    reasoning-only turn, so dict.get(key, "") hands back None rather than the
    default and the following .strip() raises AttributeError.
    """
    choices = data.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return _flatten_text(choices[0].get("text")).strip()
    text = _flatten_text(message.get("content")).strip()
    if not text:
        for fallback in ("reasoning_content", "reasoning"):
            text = _flatten_text(message.get(fallback)).strip()
            if text:
                break
    return text


def _parse_gemini(data: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Return (text, block_reason)."""
    feedback = data.get("promptFeedback") or {}
    if feedback.get("blockReason"):
        return None, str(feedback["blockReason"])
    candidates = data.get("candidates") or []
    if not candidates:
        return None, "NO_CANDIDATES"
    candidate = candidates[0] if isinstance(candidates[0], dict) else {}
    finish = candidate.get("finishReason")
    if finish in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"):
        return None, str(finish)
    parts = ((candidate.get("content") or {}).get("parts")) or []
    text = _flatten_text(parts).strip()
    if not text:
        return None, str(finish or "EMPTY")
    return text, None


async def ai_generate_reply(
    guild_id: int,
    system_prompt: str,
    messages: List[Dict[str, str]],
    config: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Try each configured provider in order. Returns (reply, provider_name)."""
    config = config or ai_config(guild_id)
    session = bot.http_session
    if session is None or session.closed:
        return None, None

    max_tokens = int(config.get("max_tokens") or 300)
    temperature = float(config.get("temperature") or 0.9)
    models = config.get("models") or DEFAULT_MODELS

    attempted = False
    for provider in config["provider_order"]:
        key = os.getenv(PROVIDER_KEYS[provider], "")
        if not key:
            continue
        attempted = True
        request = _build_provider_request(
            provider,
            key,
            models.get(provider) or DEFAULT_MODELS[provider],
            system_prompt,
            messages,
            max_tokens,
            temperature,
        )
        if request is None:
            continue

        for attempt in (1, 2):
            try:
                async with session.post(
                    request["url"],
                    headers=request["headers"],
                    json=request["payload"],
                    timeout=aiohttp.ClientTimeout(total=30.0),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if request.get("is_gemini"):
                            text, blocked = _parse_gemini(data)
                            if blocked:
                                _ai_stat(provider, "blocked", blocked)
                                bot.log_error("ai:blocked", f"{provider}: {blocked}")
                                break
                        else:
                            text = _parse_openai_compatible(data)
                        if text:
                            _ai_stat(provider, "ok")
                            return text, provider
                        _ai_stat(provider, "fail", "empty response")
                        break

                    body = (await resp.text())[:200]
                    if resp.status == 429 or resp.status >= 500:
                        _ai_stat(provider, "fail", f"{resp.status}: {body}")
                        if attempt == 1:
                            await asyncio.sleep(2.0)
                            continue
                        break
                    _ai_stat(provider, "fail", f"{resp.status}: {body}")
                    bot.log_error("ai:api_error", f"{provider} {resp.status}: {body}")
                    break
            except asyncio.TimeoutError:
                _ai_stat(provider, "fail", "timeout")
                if attempt == 1:
                    continue
                break
            except Exception as exc:
                _ai_stat(provider, "fail", str(exc))
                bot.log_error("ai:provider_fail", f"{provider}: {exc}")
                break

    if not attempted:
        bot.log_error("ai:generate", "No AI API keys configured.")
    return None, None
