"""Groq streaming client (answers ONLY — never embeddings).

Uses the official groq SDK when available; falls back to a plain httpx call
to the OpenAI-compatible endpoint. The API key comes from GROQ_API_KEY only
and is never logged.

Free-tier keys allow only ~8k tokens/minute on `openai/gpt-oss-120b`, so the
client (a) bounds the completion, (b) lowers reasoning effort on gpt-oss, and
(c) retries 429s with exponential backoff (or the provider's Retry-After).
"""
import asyncio
import os

from app.core.config import get_settings

GROQ_BASE_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqNotConfigured(Exception):
    pass


class GroqRateLimited(Exception):
    pass


class GroqDailyQuotaReached(GroqRateLimited):
    """Daily token budget (TPD) is gone; retrying today cannot help."""


class GroqProviderError(Exception):
    pass


def _groq_api_key() -> str:
    # An explicitly set env var wins (including empty, used by tests);
    # otherwise fall back to backend/.env via pydantic settings.
    if "GROQ_API_KEY" in os.environ:
        return os.environ["GROQ_API_KEY"].strip()
    return get_settings().groq_api_key.strip()


def groq_configured() -> bool:
    return bool(_groq_api_key())


def _request_payload(model: str, messages: list[dict]) -> dict:
    """Request body tuned for free-tier token budgets."""
    settings = get_settings()
    payload: dict = {"model": model, "messages": messages, "stream": True}
    if "gpt-oss" in model.lower():
        payload["reasoning_effort"] = settings.groq_reasoning_effort
        payload["max_completion_tokens"] = settings.groq_max_completion_tokens
    else:
        payload["max_tokens"] = settings.groq_max_completion_tokens
    return payload


async def stream_chat(messages: list[dict], model: str, timeout: float = 60.0):
    """Async generator yielding text tokens from Groq (streaming).

    If the primary model's daily quota is exhausted, the configured fallback
    models are tried in order before giving up.
    """
    api_key = _groq_api_key()
    if not api_key:
        raise GroqNotConfigured("Groq API key is not configured on the server.")

    tokens = await _collect_with_fallback(messages, model, api_key, timeout)
    for tok in tokens:
        yield tok


def _model_chain(model: str) -> list[str]:
    settings = get_settings()
    chain = [model]
    for name in str(settings.groq_fallback_models).split(","):
        name = name.strip()
        if name and name not in chain:
            chain.append(name)
    return chain


async def _collect_with_fallback(messages, model, api_key, timeout) -> list[str]:
    chain = _model_chain(model)
    for index, name in enumerate(chain):
        try:
            return await _collect_with_retry(messages, name, api_key, timeout)
        except GroqDailyQuotaReached:
            if index == len(chain) - 1:
                raise
            continue
    raise AssertionError("unreachable")  # pragma: no cover


async def _collect_with_retry(messages, model, api_key, timeout) -> list[str]:
    """Collect the full answer, retrying transient rate limits with backoff.

    Tokens are buffered, so a retry never duplicates partially streamed text.
    """
    settings = get_settings()
    attempts = max(1, int(settings.groq_max_retries))
    delay = max(0.1, float(settings.groq_retry_base_seconds))
    for attempt in range(1, attempts + 1):
        try:
            return await _collect_once(messages, model, api_key, timeout)
        except Exception as exc:
            mapped = _map_error(exc)
            if (
                not isinstance(mapped, GroqRateLimited)
                or isinstance(mapped, GroqDailyQuotaReached)
                or attempt >= attempts
            ):
                raise mapped from exc
            await asyncio.sleep(_retry_after_seconds(exc, delay))
            delay = min(delay * 2, 30.0)
    raise AssertionError("unreachable")  # pragma: no cover


async def _collect_once(messages, model, api_key, timeout) -> list[str]:
    def _run_with_sdk():
        from groq import Groq

        client = Groq(api_key=api_key, timeout=timeout)
        stream = client.chat.completions.create(**_request_payload(model, messages))
        tokens = []
        for event in stream:
            if event.choices:
                delta = event.choices[0].delta.content
                if delta:
                    tokens.append(delta)
        return tokens

    try:
        return await asyncio.to_thread(_run_with_sdk)
    except ImportError:
        return await _run_with_httpx(messages, model, api_key, timeout)


async def _run_with_httpx(messages, model, api_key, timeout):
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                GROQ_BASE_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=_request_payload(model, messages),
            ) as resp:
                if resp.status_code == 429:
                    body = (await resp.aread()).decode("utf-8", "replace")
                    raise _map_error(RuntimeError(body))
                if resp.status_code >= 400:
                    raise GroqProviderError(f"Groq returned HTTP {resp.status_code}.")
                tokens = []
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    import json

                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choices = data.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content")
                        if delta:
                            tokens.append(delta)
                return tokens
    except (GroqRateLimited, GroqProviderError):
        raise
    except Exception as exc:
        raise _map_error(exc) from exc


def _retry_after_seconds(exc: Exception, default: float) -> float:
    """Honour the provider's Retry-After header when present (capped at 30s)."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is not None:
        try:
            value = float(headers.get("retry-after"))
            return max(0.0, min(value, 30.0))
        except (TypeError, ValueError, AttributeError):
            pass
    return default


def _map_error(exc: Exception) -> Exception:
    name = type(exc).__name__
    msg = str(exc)
    if name == "RateLimitError" or "rate limit" in msg.lower() or "429" in msg:
        if "per day" in msg.lower() or "tpd" in msg.lower():
            return GroqDailyQuotaReached(
                "Groq daily token limit reached. Try again after the daily reset (00:00 UTC)."
            )
        return GroqRateLimited("Groq rate limit reached. Please wait a moment and retry.")
    if name in ("APITimeoutError", "APIConnectionError") or "timed out" in msg.lower():
        return GroqProviderError("The AI provider timed out. Please retry.")
    return GroqProviderError("The AI provider returned an unexpected error. Please retry.")
