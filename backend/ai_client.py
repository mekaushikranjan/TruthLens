import os
import time
from typing import Literal

Provider = Literal["anthropic", "openai", "sambanova", "gemini"]

_PLACEHOLDER_FRAGMENTS = (
    "your_",
    "_here",
    "changeme",
    "placeholder",
    "insert",
    "example",
)

SAMBANOVA_BASE_URL = "https://api.sambanova.ai/v1"
MAX_RETRIES = 2
RETRY_BASE_SEC = 1.5
AI_REQUEST_TIMEOUT = float(os.getenv("AI_REQUEST_TIMEOUT", "60"))


def _is_real_api_key(key: str | None) -> bool:
    if not key:
        return False
    value = key.strip()
    if len(value) < 12:
        return False
    lower = value.lower()
    if any(fragment in lower for fragment in _PLACEHOLDER_FRAGMENTS):
        return False
    return True


def _anthropic_key() -> str | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    return key if _is_real_api_key(key) else None


def _openai_key() -> str | None:
    key = os.getenv("OPENAI_API_KEY")
    return key if _is_real_api_key(key) else None


def _sambanova_key() -> str | None:
    key = os.getenv("SAMBANOVA_API_KEY")
    return key if _is_real_api_key(key) else None


def _gemini_key() -> str | None:
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    return key if _is_real_api_key(key) else None


def _resolve_provider(env_var: str = "AI_PROVIDER") -> Provider:
    raw = os.getenv(env_var)
    if env_var != "AI_PROVIDER" and not (raw and raw.strip()):
        return _resolve_provider("AI_PROVIDER")

    explicit = (raw or "auto").strip().lower()

    if explicit == "anthropic":
        if not _anthropic_key():
            raise RuntimeError("ANTHROPIC_API_KEY is missing or still a placeholder in .env")
        return "anthropic"
    if explicit == "openai":
        if not _openai_key():
            raise RuntimeError("OPENAI_API_KEY is missing or still a placeholder in .env")
        return "openai"
    if explicit == "sambanova":
        if not _sambanova_key():
            raise RuntimeError("SAMBANOVA_API_KEY is missing or still a placeholder in .env")
        return "sambanova"
    if explicit == "gemini":
        if not _gemini_key():
            raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY is missing or still a placeholder in .env")
        return "gemini"

    if _sambanova_key():
        return "sambanova"
    if _anthropic_key():
        return "anthropic"
    if _openai_key():
        return "openai"
    if _gemini_key():
        return "gemini"

    raise RuntimeError(
        "No valid AI API key in .env. Set SAMBANOVA_API_KEY, OPENAI_API_KEY, "
        "ANTHROPIC_API_KEY, or GOOGLE_API_KEY / GEMINI_API_KEY"
    )


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    if "insufficient_quota" in msg or "billing" in msg:
        return False
    name = type(exc).__name__
    if name == "RateLimitError":
        return True
    return "rate limit exceeded" in msg


def _friendly_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "rate_limit" in msg or "rate limit" in msg:
        return (
            "SambaNova rate limit hit for this model (often DeepSeek-V3.1 on free tier). "
            "Set SAMBANOVA_MODEL=Meta-Llama-3.3-70B-Instruct or gpt-oss-120b in .env and restart."
        )
    if "insufficient_quota" in msg:
        return "OpenAI quota exceeded. Add billing at platform.openai.com or set AI_PROVIDER=sambanova in .env"
    if "quota" in msg or "resource_exhausted" in msg:
        return (
            "Gemini quota exceeded. Check usage at https://aistudio.google.com/ "
            "or set AI_PROVIDER=sambanova in .env"
        )
    return str(exc)


def _openai_compatible_complete(
    api_key: str,
    base_url: str,
    model: str,
    system: str,
    user: str,
    max_tokens: int,
) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=AI_REQUEST_TIMEOUT)
    last_err: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=model,
                max_tokens=max_tokens,
                stream=False,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            last_err = e
            if _is_rate_limit_error(e) and attempt < MAX_RETRIES - 1:
                wait = RETRY_BASE_SEC * (2**attempt)
                time.sleep(wait)
                continue
            if not _is_rate_limit_error(e):
                raise RuntimeError(_friendly_error(e)) from e

    raise RuntimeError(_friendly_error(last_err)) if last_err else RuntimeError("LLM request failed")


def _anthropic_complete(system: str, user: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=_anthropic_key())
    model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
    last_err: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            return response.content[0].text
        except Exception as e:
            last_err = e
            if _is_rate_limit_error(e) and attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BASE_SEC * (2**attempt))
                continue
            if not _is_rate_limit_error(e):
                raise RuntimeError(_friendly_error(e)) from e

    raise RuntimeError(_friendly_error(last_err)) if last_err else RuntimeError("LLM request failed")


def _gemini_complete(system: str, user: str, max_tokens: int) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=_gemini_key())
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    last_err: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=max_tokens,
                ),
            )
            return response.text or ""
        except Exception as e:
            last_err = e
            if _is_rate_limit_error(e) and attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BASE_SEC * (2**attempt))
                continue
            if not _is_rate_limit_error(e):
                raise RuntimeError(_friendly_error(e)) from e

    raise RuntimeError(_friendly_error(last_err)) if last_err else RuntimeError("LLM request failed")


def _complete_with_provider(
    provider: Provider,
    system: str,
    user: str,
    max_tokens: int,
) -> str:
    if provider == "anthropic":
        return _anthropic_complete(system, user, max_tokens)

    if provider == "openai":
        return _openai_compatible_complete(
            _openai_key(),
            "https://api.openai.com/v1",
            os.getenv("OPENAI_MODEL", "gpt-4o"),
            system,
            user,
            max_tokens,
        )

    if provider == "sambanova":
        model = os.getenv("SAMBANOVA_MODEL", "Meta-Llama-3.3-70B-Instruct")
        return _openai_compatible_complete(
            _sambanova_key(),
            os.getenv("SAMBANOVA_BASE_URL", SAMBANOVA_BASE_URL),
            model,
            system,
            user,
            max_tokens,
        )

    return _gemini_complete(system, user, max_tokens)


def complete(system: str, user: str, max_tokens: int = 1500) -> str:
    return _complete_with_provider(_resolve_provider(), system, user, max_tokens)


def complete_for_verify(system: str, user: str, max_tokens: int = 1500) -> str:
    """LLM calls for claim verification (VERIFY_AI_PROVIDER, else AI_PROVIDER)."""
    return _complete_with_provider(_resolve_provider("VERIFY_AI_PROVIDER"), system, user, max_tokens)


def active_provider() -> str:
    return _resolve_provider()


def active_verify_provider() -> str:
    return _resolve_provider("VERIFY_AI_PROVIDER")
