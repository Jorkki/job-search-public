"""
Pluggable LLM providers — bring your own API key, provider and model.

The analysis prompt is a plain "system prompt + one user turn, JSON back"
exchange, so almost any chat model can serve it. Two client implementations
cover the field:

  * ``AnthropicProvider``        — the official ``anthropic`` SDK
  * ``OpenAICompatibleProvider`` — the official ``openai`` SDK pointed at a
    configurable ``base_url``, which reaches OpenAI, Google Gemini, OpenRouter,
    Groq, Mistral, DeepSeek, xAI and Together, plus local runtimes such as
    Ollama and LM Studio (no API key, no per-job cost).

Configuration is read from the environment, with explicit arguments (i.e. CLI
flags) taking precedence:

  AI_PROVIDER   preset name (default: anthropic)
  AI_MODEL      model id — required for every provider except anthropic
  AI_API_KEY    fallback key, if the provider's own env var is not set
  AI_BASE_URL   override the preset's endpoint; required for `custom`

Only the anthropic preset carries a default model. Model ids elsewhere are
renamed and retired often enough that a hardcoded guess would eventually 404
with no obvious cause, so the other presets ask for AI_MODEL and point at the
vendor's live model list instead.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER = "anthropic"


class ProviderError(RuntimeError):
    """A provider is misconfigured, unavailable, or returned nothing usable."""


@dataclass(frozen=True)
class Preset:
    """Connection details for one known provider."""

    name: str
    label: str
    kind: str                       # "anthropic" | "openai"
    base_url: Optional[str]
    key_env: Tuple[str, ...]
    models_url: str
    default_model: Optional[str] = None
    key_required: bool = True
    notes: str = ""


_PRESET_LIST: Sequence[Preset] = (
    Preset(
        name="anthropic",
        label="Anthropic (Claude)",
        kind="anthropic",
        base_url=None,
        key_env=("ANTHROPIC_API_KEY",),
        models_url="https://docs.claude.com/en/docs/about-claude/models",
        default_model="claude-sonnet-4-6",
    ),
    Preset(
        name="openai",
        label="OpenAI",
        kind="openai",
        base_url="https://api.openai.com/v1",
        key_env=("OPENAI_API_KEY",),
        models_url="https://platform.openai.com/docs/models",
    ),
    Preset(
        name="google",
        label="Google Gemini",
        kind="openai",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        key_env=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        models_url="https://ai.google.dev/gemini-api/docs/models",
        notes="Gemini's OpenAI-compatible endpoint",
    ),
    Preset(
        name="openrouter",
        label="OpenRouter",
        kind="openai",
        base_url="https://openrouter.ai/api/v1",
        key_env=("OPENROUTER_API_KEY",),
        models_url="https://openrouter.ai/models",
        notes="One key, many vendors; model ids look like 'vendor/model'",
    ),
    Preset(
        name="groq",
        label="Groq",
        kind="openai",
        base_url="https://api.groq.com/openai/v1",
        key_env=("GROQ_API_KEY",),
        models_url="https://console.groq.com/docs/models",
    ),
    Preset(
        name="mistral",
        label="Mistral",
        kind="openai",
        base_url="https://api.mistral.ai/v1",
        key_env=("MISTRAL_API_KEY",),
        models_url="https://docs.mistral.ai/getting-started/models/models_overview/",
    ),
    Preset(
        name="deepseek",
        label="DeepSeek",
        kind="openai",
        base_url="https://api.deepseek.com/v1",
        key_env=("DEEPSEEK_API_KEY",),
        models_url="https://api-docs.deepseek.com/quick_start/pricing",
    ),
    Preset(
        name="xai",
        label="xAI (Grok)",
        kind="openai",
        base_url="https://api.x.ai/v1",
        key_env=("XAI_API_KEY",),
        models_url="https://docs.x.ai/docs/models",
    ),
    Preset(
        name="together",
        label="Together AI",
        kind="openai",
        base_url="https://api.together.xyz/v1",
        key_env=("TOGETHER_API_KEY",),
        models_url="https://docs.together.ai/docs/serverless-models",
    ),
    Preset(
        name="ollama",
        label="Ollama (local)",
        kind="openai",
        base_url="http://localhost:11434/v1",
        key_env=("OLLAMA_API_KEY",),
        models_url="https://ollama.com/library",
        key_required=False,
        notes="Runs on your machine — no API key, no per-job cost",
    ),
    Preset(
        name="lmstudio",
        label="LM Studio (local)",
        kind="openai",
        base_url="http://localhost:1234/v1",
        key_env=("LMSTUDIO_API_KEY",),
        models_url="https://lmstudio.ai/docs",
        key_required=False,
        notes="Runs on your machine — no API key, no per-job cost",
    ),
    Preset(
        name="custom",
        label="Custom OpenAI-compatible endpoint",
        kind="openai",
        base_url=None,
        key_env=("AI_API_KEY",),
        models_url="(whatever your endpoint serves)",
        key_required=False,
        notes="Set AI_BASE_URL to your endpoint",
    ),
)

PRESETS: Dict[str, Preset] = {p.name: p for p in _PRESET_LIST}


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

class LLMProvider:
    """The slice of an LLM API the summariser actually needs."""

    def __init__(self, model: str, preset: Preset):
        self.model = model
        self.preset = preset

    @property
    def label(self) -> str:
        return f"{self.preset.label} · {self.model}"

    def complete(self, *, system: str, prompt: str, max_tokens: int) -> str:
        """Send one system + user exchange and return the response text."""
        raise NotImplementedError


class AnthropicProvider(LLMProvider):
    """Claude via the official Anthropic SDK."""

    def __init__(self, model: str, preset: Preset,
                 api_key: Optional[str] = None, base_url: Optional[str] = None):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover — dependency is required
            raise ProviderError(
                "The 'anthropic' package is not installed. Install it with: pip install anthropic"
            ) from exc

        self._anthropic = anthropic
        kwargs: Dict[str, Any] = {}
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        self.client = anthropic.Anthropic(**kwargs)
        super().__init__(model, preset)

    def complete(self, *, system: str, prompt: str, max_tokens: int) -> str:
        try:
            message = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
        except self._anthropic.APIError as exc:
            raise ProviderError(f"Anthropic API error: {exc}") from exc

        stop_reason = getattr(message, "stop_reason", None)
        if stop_reason == "refusal":
            raise ProviderError("Anthropic declined to answer this request (stop_reason=refusal).")
        if stop_reason == "max_tokens":
            logger.warning(
                "Response hit the %d-token limit and is probably truncated — "
                "raise max_tokens if analyses keep failing to parse.", max_tokens,
            )

        text = _first_text_block(message.content)
        if text is None:
            raise ProviderError("Anthropic returned no text content.")
        return text


class OpenAICompatibleProvider(LLMProvider):
    """Any endpoint speaking the OpenAI chat-completions API."""

    def __init__(self, model: str, preset: Preset,
                 api_key: Optional[str] = None, base_url: Optional[str] = None):
        try:
            import openai
        except ImportError as exc:
            raise ProviderError(
                f"Provider '{preset.name}' needs the 'openai' package. "
                'Install it with: pip install -e ".[openai]"'
            ) from exc

        self._openai = openai
        # Local runtimes ignore the key but the SDK insists on a non-empty one.
        self.client = openai.OpenAI(api_key=api_key or "not-needed", base_url=base_url)
        super().__init__(model, preset)

    def complete(self, *, system: str, prompt: str, max_tokens: int) -> str:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        try:
            response = self._create(messages, max_tokens)
        except self._openai.APIError as exc:
            raise ProviderError(f"{self.preset.label} API error: {exc}") from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise ProviderError(f"{self.preset.label} returned no choices.")

        content = choices[0].message.content
        if not content:
            raise ProviderError(f"{self.preset.label} returned an empty response.")
        return content

    def _create(self, messages: List[dict], max_tokens: int):
        """Call chat completions, coping with models that renamed `max_tokens`.

        Newer reasoning models reject `max_tokens` and require
        `max_completion_tokens` instead; the error names the parameter, so
        retry once with it rather than making the user work it out.
        """
        try:
            return self.client.chat.completions.create(
                model=self.model, max_tokens=max_tokens, messages=messages,
            )
        except self._openai.BadRequestError as exc:
            if "max_completion_tokens" not in str(exc):
                raise
            logger.debug("Retrying %s with max_completion_tokens", self.model)
            return self.client.chat.completions.create(
                model=self.model, max_completion_tokens=max_tokens, messages=messages,
            )


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

def resolve(provider: Optional[str] = None, model: Optional[str] = None,
            api_key: Optional[str] = None, base_url: Optional[str] = None) -> LLMProvider:
    """Build the configured provider. Explicit arguments beat environment vars.

    Raises ProviderError with an actionable message when configuration is
    missing or unknown.
    """
    name = (provider or os.getenv("AI_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    preset = PRESETS.get(name)
    if preset is None:
        raise ProviderError(
            f"Unknown AI provider {name!r}. Known providers: {', '.join(PRESETS)}."
        )

    model = model or os.getenv("AI_MODEL") or preset.default_model
    if not model:
        raise ProviderError(
            f"No model set for provider '{name}'. Set AI_MODEL in your .env file "
            f"(or pass --model). Available models: {preset.models_url}"
        )

    base_url = base_url or os.getenv("AI_BASE_URL") or preset.base_url
    if name == "custom" and not base_url:
        raise ProviderError("Provider 'custom' requires AI_BASE_URL to be set in your .env file.")

    key = api_key or _resolve_key(preset)
    if preset.key_required and not key:
        env_names = " or ".join(preset.key_env)
        raise ProviderError(
            f"No API key found for {preset.label}. Set {env_names} (or AI_API_KEY) "
            "in your .env file."
        )

    if preset.kind == "anthropic":
        return AnthropicProvider(model, preset, api_key=key, base_url=base_url)
    return OpenAICompatibleProvider(model, preset, api_key=key, base_url=base_url)


def _resolve_key(preset: Preset) -> Optional[str]:
    """The provider's own env var wins; AI_API_KEY is the generic fallback.

    Provider-specific first, so a stale AI_API_KEY left over from trying
    another provider can't shadow the key you actually meant to use.
    """
    for env_name in preset.key_env + ("AI_API_KEY",):
        value = os.getenv(env_name)
        if value:
            return value
    return None


def _first_text_block(blocks) -> Optional[str]:
    """First text block of an Anthropic response.

    Not simply ``blocks[0]``: models with thinking enabled put a thinking
    block first, and indexing blindly would read the wrong one.
    """
    for block in blocks or []:
        if getattr(block, "type", None) == "text":
            return block.text
    return None
