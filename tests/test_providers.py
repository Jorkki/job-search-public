"""
Unit tests for app.ai.providers.

No network: the SDK clients are stubbed out, so these cover configuration
resolution and response parsing only.
"""

from unittest.mock import MagicMock, patch

import pytest

from app.ai.providers import (
    PRESETS,
    AnthropicProvider,
    OpenAICompatibleProvider,
    ProviderError,
    _first_text_block,
    resolve,
)


AI_ENV_VARS = ("AI_PROVIDER", "AI_MODEL", "AI_API_KEY", "AI_BASE_URL")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Start every test from a known-empty AI configuration."""
    for name in AI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    for preset in PRESETS.values():
        for env_name in preset.key_env:
            monkeypatch.delenv(env_name, raising=False)


def _text_block(text):
    block = MagicMock()
    block.type = "text"
    block.text = text
    return block


def _thinking_block():
    block = MagicMock()
    block.type = "thinking"
    block.thinking = "hmm"
    return block


# ---------------------------------------------------------------------------
# resolve()
# ---------------------------------------------------------------------------

class TestResolve:
    def test_defaults_to_anthropic(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
        with patch("app.ai.providers.AnthropicProvider") as mock_cls:
            resolve()
        model, preset = mock_cls.call_args.args
        assert preset.name == "anthropic"
        assert model == "claude-sonnet-4-6"

    def test_unknown_provider_is_rejected(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "definitely-not-a-provider")
        with pytest.raises(ProviderError, match="Unknown AI provider"):
            resolve()

    def test_non_anthropic_provider_requires_a_model(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "openai")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        with pytest.raises(ProviderError, match="No model set"):
            resolve()

    def test_missing_key_names_the_env_var(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "groq")
        monkeypatch.setenv("AI_MODEL", "some-model")
        with pytest.raises(ProviderError, match="GROQ_API_KEY"):
            resolve()

    def test_local_providers_need_no_key(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "ollama")
        monkeypatch.setenv("AI_MODEL", "llama3")
        with patch("app.ai.providers.OpenAICompatibleProvider") as mock_cls:
            resolve()
        assert mock_cls.call_args.kwargs["base_url"] == "http://localhost:11434/v1"

    def test_custom_provider_requires_a_base_url(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "custom")
        monkeypatch.setenv("AI_MODEL", "my-model")
        with pytest.raises(ProviderError, match="AI_BASE_URL"):
            resolve()

    def test_explicit_args_beat_environment(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "anthropic")
        monkeypatch.setenv("AI_MODEL", "from-env")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        with patch("app.ai.providers.OpenAICompatibleProvider") as mock_cls:
            resolve(provider="openai", model="from-args")
        model, preset = mock_cls.call_args.args
        assert (preset.name, model) == ("openai", "from-args")

    def test_base_url_env_overrides_the_preset(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "openai")
        monkeypatch.setenv("AI_MODEL", "some-model")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        monkeypatch.setenv("AI_BASE_URL", "http://proxy.internal/v1")
        with patch("app.ai.providers.OpenAICompatibleProvider") as mock_cls:
            resolve()
        assert mock_cls.call_args.kwargs["base_url"] == "http://proxy.internal/v1"

    def test_provider_specific_key_wins_over_generic(self, monkeypatch):
        """A stale AI_API_KEY must not shadow the provider's own variable."""
        monkeypatch.setenv("AI_PROVIDER", "anthropic")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-correct")
        monkeypatch.setenv("AI_API_KEY", "sk-leftover-from-another-provider")
        with patch("app.ai.providers.AnthropicProvider") as mock_cls:
            resolve()
        assert mock_cls.call_args.kwargs["api_key"] == "sk-ant-correct"

    def test_generic_key_is_used_when_no_specific_one_is_set(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "deepseek")
        monkeypatch.setenv("AI_MODEL", "deepseek-chat")
        monkeypatch.setenv("AI_API_KEY", "sk-generic")
        with patch("app.ai.providers.OpenAICompatibleProvider") as mock_cls:
            resolve()
        assert mock_cls.call_args.kwargs["api_key"] == "sk-generic"


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

class TestAnthropicProvider:
    def _provider(self):
        p = AnthropicProvider.__new__(AnthropicProvider)
        p._anthropic = MagicMock()
        p._anthropic.APIError = RuntimeError  # never raised in these tests
        p.client = MagicMock()
        p.model = "claude-sonnet-4-6"
        p.preset = PRESETS["anthropic"]
        return p

    def test_returns_text_block(self):
        p = self._provider()
        message = MagicMock(stop_reason="end_turn", content=[_text_block("hello")])
        p.client.messages.create.return_value = message
        assert p.complete(system="s", prompt="p", max_tokens=100) == "hello"

    def test_skips_leading_thinking_block(self):
        """Thinking-enabled models put a thinking block first — don't read blindly."""
        p = self._provider()
        message = MagicMock(
            stop_reason="end_turn",
            content=[_thinking_block(), _text_block('{"ok": true}')],
        )
        p.client.messages.create.return_value = message
        assert p.complete(system="s", prompt="p", max_tokens=100) == '{"ok": true}'

    def test_refusal_raises(self):
        p = self._provider()
        p.client.messages.create.return_value = MagicMock(
            stop_reason="refusal", content=[],
        )
        with pytest.raises(ProviderError, match="refusal"):
            p.complete(system="s", prompt="p", max_tokens=100)

    def test_no_text_content_raises(self):
        p = self._provider()
        p.client.messages.create.return_value = MagicMock(
            stop_reason="end_turn", content=[_thinking_block()],
        )
        with pytest.raises(ProviderError, match="no text content"):
            p.complete(system="s", prompt="p", max_tokens=100)


class TestOpenAICompatibleProvider:
    def _provider(self):
        p = OpenAICompatibleProvider.__new__(OpenAICompatibleProvider)
        p._openai = MagicMock()
        p._openai.APIError = RuntimeError
        p._openai.BadRequestError = _FakeBadRequest
        p.client = MagicMock()
        p.model = "some-model"
        p.preset = PRESETS["openai"]
        return p

    def test_returns_message_content(self):
        p = self._provider()
        p.client.chat.completions.create.return_value = _chat_response("hello")
        assert p.complete(system="s", prompt="p", max_tokens=100) == "hello"

    def test_sends_system_and_user_turns(self):
        p = self._provider()
        p.client.chat.completions.create.return_value = _chat_response("ok")
        p.complete(system="sys text", prompt="user text", max_tokens=100)
        messages = p.client.chat.completions.create.call_args.kwargs["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        assert messages[0]["content"] == "sys text"
        assert messages[1]["content"] == "user text"

    def test_retries_with_max_completion_tokens(self):
        """Newer reasoning models reject max_tokens by name."""
        p = self._provider()
        p.client.chat.completions.create.side_effect = [
            _FakeBadRequest("Unsupported parameter: use 'max_completion_tokens' instead"),
            _chat_response("ok"),
        ]
        assert p.complete(system="s", prompt="p", max_tokens=100) == "ok"
        second_call = p.client.chat.completions.create.call_args_list[1]
        assert second_call.kwargs["max_completion_tokens"] == 100
        assert "max_tokens" not in second_call.kwargs

    def test_other_bad_requests_are_not_retried(self):
        p = self._provider()
        p.client.chat.completions.create.side_effect = _FakeBadRequest("model not found")
        with pytest.raises(_FakeBadRequest):
            p.complete(system="s", prompt="p", max_tokens=100)
        assert p.client.chat.completions.create.call_count == 1

    def test_empty_response_raises(self):
        p = self._provider()
        p.client.chat.completions.create.return_value = _chat_response(None)
        with pytest.raises(ProviderError, match="empty response"):
            p.complete(system="s", prompt="p", max_tokens=100)


class _FakeBadRequest(Exception):
    """Stand-in for openai.BadRequestError."""


def _chat_response(content):
    choice = MagicMock()
    choice.message.content = content
    return MagicMock(choices=[choice])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def test_first_text_block_handles_empty_content():
    assert _first_text_block([]) is None
    assert _first_text_block(None) is None


def test_every_preset_is_self_consistent():
    for name, preset in PRESETS.items():
        assert preset.name == name
        assert preset.kind in ("anthropic", "openai")
        assert preset.key_env, f"{name} declares no API key env var"
        # Only anthropic ships a default model — see the module docstring.
        if name != "anthropic":
            assert preset.default_model is None
