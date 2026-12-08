from types import SimpleNamespace
from typing import Any

import anthropic
import pytest

from story_to_social.config import load_config
from story_to_social.llm import (
    LLM,
    AnthropicProvider,
    LLMError,
    OllamaProvider,
    ReplayProvider,
    extract_json,
    make_provider,
)


def test_extract_json_variants() -> None:
    assert extract_json('<think>hmm {"x": 1}</think>\n```json\n{"angles": []}\n```') == {"angles": []}
    assert extract_json('Sure! {"units": [1, 2,],} trailing') == {"units": [1, 2]}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_repair_round_sends_errors_back() -> None:
    prov = ReplayProvider({"plan": [{"angles": "nope"}, {"angles": [1]}]})
    llm = LLM(prov, retries=2)
    seen: list[Any] = []

    def validate(d: Any) -> list[str]:
        seen.append(d)
        return [] if isinstance(d.get("angles"), list) else ["angles must be a list"]

    assert llm.json("plan", "sys", "user", validate=validate) == {"angles": [1]}
    assert len(seen) == 2


def test_gives_up_with_best_data() -> None:
    llm = LLM(ReplayProvider({"plan": {"angles": "nope"}}), retries=1)
    with pytest.raises(LLMError) as e:
        llm.json("plan", "s", "u", validate=lambda d: ["bad"], score=lambda d: 1.0)
    assert e.value.data == {"angles": "nope"}


class FakeMessages:
    def __init__(self, reply: Any):
        self.reply = reply
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def _provider(reply: Any) -> tuple[AnthropicProvider, FakeMessages]:
    p = AnthropicProvider.__new__(AnthropicProvider)
    msgs = FakeMessages(reply)
    p.model, p.max_tokens, p._errors = "claude-sonnet-5-5", 16000, anthropic
    p.client = SimpleNamespace(beta=SimpleNamespace(messages=msgs))  # type: ignore[assignment]
    return p, msgs


def test_anthropic_provider_request_shape() -> None:
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"angles": []}')])
    p, msgs = _provider(reply)
    out = p.complete("plan", "system prompt", [{"role": "user", "content": "hi"}])
    assert out == '{"angles": []}'
    assert msgs.kwargs["model"] == "claude-sonnet-5-5"
    assert msgs.kwargs["system"] == "system prompt"
    assert msgs.kwargs["fallbacks"] == "default"
    assert "temperature" not in msgs.kwargs


def test_anthropic_refusal_is_an_llm_error() -> None:
    p, _ = _provider(SimpleNamespace(stop_reason="refusal", content=[]))
    with pytest.raises(LLMError, match="declined"):
        p.complete("plan", "s", [{"role": "user", "content": "u"}])


def test_make_provider_without_key_falls_back_to_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert make_provider(load_config()) is None
    assert make_provider(load_config(sets=["llm.provider=none"])) is None
    prov = make_provider(load_config(sets=["llm.provider=ollama", "llm.ollama_model=qwen3:8b"]))
    assert isinstance(prov, OllamaProvider) and prov.model == "qwen3:8b"


def test_default_model_is_sonnet() -> None:
    assert load_config()["llm"]["model"] == "claude-sonnet-5-5"
