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
from story_to_social.util import S2SError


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


def test_make_provider_without_credentials_falls_back_to_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    def no_creds(self: object, **kw: object) -> None:
        raise anthropic.AnthropicError("no credentials")

    monkeypatch.setattr(anthropic.Anthropic, "__init__", no_creds)
    assert make_provider(load_config()) is None
    with pytest.raises(S2SError, match="ant auth login"):
        make_provider(load_config(sets=["llm.require=true"]))
    assert make_provider(load_config(sets=["llm.provider=none"])) is None
    prov = make_provider(load_config(sets=["llm.provider=ollama", "llm.ollama_model=qwen3:8b"]))
    assert isinstance(prov, OllamaProvider) and prov.model == "qwen3:8b"


def test_client_is_built_without_api_key_so_the_sdk_chain_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    seen: dict[str, object] = {}

    def fake_init(self: object, **kw: object) -> None:
        seen.update(kw)

    monkeypatch.setattr(anthropic.Anthropic, "__init__", fake_init)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    prov = make_provider(load_config())
    assert isinstance(prov, AnthropicProvider)
    assert "api_key" not in seen  # ANTHROPIC_API_KEY is still honoured, by the SDK itself


def test_custom_key_env_var_is_passed_explicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    seen: dict[str, object] = {}
    monkeypatch.setattr(anthropic.Anthropic, "__init__", lambda self, **kw: seen.update(kw))
    monkeypatch.setenv("MY_CLAUDE_KEY", "sk-test-not-real")
    make_provider(load_config(sets=["llm.api_key_env=MY_CLAUDE_KEY"]))
    assert seen["api_key"] == "sk-test-not-real"
    monkeypatch.delenv("MY_CLAUDE_KEY")
    with pytest.raises(S2SError, match="MY_CLAUDE_KEY"):
        make_provider(load_config(sets=["llm.api_key_env=MY_CLAUDE_KEY", "llm.require=true"]))


def test_call_time_missing_credentials_gives_the_friendly_message() -> None:
    class Boom:
        def create(self, **kw: object) -> None:
            raise TypeError('"Could not resolve authentication method. Expected one of api_key"')

    p, _ = _provider(SimpleNamespace(stop_reason="end_turn", content=[]))
    p.client = SimpleNamespace(beta=SimpleNamespace(messages=Boom()))  # type: ignore[assignment]
    with pytest.raises(LLMError, match="ant auth login"):
        p.complete("plan", "s", [{"role": "user", "content": "u"}])


def test_usage_is_recorded() -> None:
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=None)
    p, _ = _provider(
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="x")], usage=usage)
    )
    p.complete("plan", "s", [{"role": "user", "content": "u"}])
    assert p.last_usage["input_tokens"] == 10 and p.last_usage["output_tokens"] == 5
    assert p.last_usage["cache_read_input_tokens"] == 0


def test_default_model_is_sonnet() -> None:
    assert load_config()["llm"]["model"] == "claude-sonnet-5-5"


# --- credential errors (expired sign-in, bad profile, rejected key) ---------------------------------------


def _workload_error() -> Exception:
    from anthropic.lib.credentials._workload import WorkloadIdentityError

    return WorkloadIdentityError("user_oauth refresh failed (HTTP 400): refresh token expired")


def _status_error(cls: type, code: int) -> Exception:
    import httpx2 as httpx

    resp = httpx.Response(code, request=httpx.Request("POST", "http://x"), json={"error": {"message": "bad"}})
    return cls("bad", response=resp, body=None)


@pytest.mark.parametrize(
    "exc",
    [
        _workload_error(),
        anthropic.CredentialsError("Credentials file not found at /home/u/.config/anthropic/x.json"),
        _status_error(anthropic.AuthenticationError, 401),
        _status_error(anthropic.PermissionDeniedError, 403),
        TypeError("Could not resolve authentication method. Expected one of api_key"),
    ],
)
def test_every_credential_failure_gets_the_friendly_hint(exc: Exception) -> None:
    p, _ = _provider(exc)
    with pytest.raises(LLMError) as ei:
        p.complete("plan", "s", [{"role": "user", "content": "u"}])
    assert "ant auth login" in str(ei.value)
    assert "/home/u" not in str(ei.value)


def test_other_type_errors_are_not_swallowed() -> None:
    p, _ = _provider(TypeError("unexpected keyword argument 'x'"))
    with pytest.raises(TypeError):
        p.complete("plan", "s", [{"role": "user", "content": "u"}])


class FakeCount:
    def __init__(self, result: Any) -> None:
        self.result, self.calls = result, 0

    def with_options(self, **kw: Any) -> "FakeCount":
        return self

    @property
    def messages(self) -> "FakeCount":
        return self

    def count_tokens(self, **kw: Any) -> Any:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _checker(result: Any) -> tuple[AnthropicProvider, FakeCount]:
    p = AnthropicProvider.__new__(AnthropicProvider)
    p.model, p._errors = "claude-sonnet-5-5", anthropic
    fake = FakeCount(result)
    p.client = fake  # type: ignore[assignment]
    return p, fake


def test_check_credentials_reports_each_state() -> None:
    import httpx2 as httpx

    assert _checker(SimpleNamespace(input_tokens=1))[0].check_credentials()[0] == "ok"
    assert _checker(_workload_error())[0].check_credentials()[0] == "expired"
    assert _checker(anthropic.CredentialsError("x"))[0].check_credentials()[0] == "none"
    assert _checker(TypeError("Could not resolve authentication method"))[0].check_credentials()[0] == "none"
    assert _checker(_status_error(anthropic.AuthenticationError, 401))[0].check_credentials()[0] == "rejected"
    net = anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))
    assert _checker(net)[0].check_credentials()[0] == "network"


def test_preflight_stops_on_credential_failure_but_not_on_network_trouble() -> None:
    import httpx2 as httpx

    p, _ = _checker(_workload_error())
    with pytest.raises(LLMError, match="ant auth login"):
        p.preflight()
    p, _ = _checker(anthropic.APIConnectionError(request=httpx.Request("POST", "http://x")))
    p.preflight()  # the real call will report network trouble
    _checker(SimpleNamespace(input_tokens=1))[0].preflight()


def test_run_with_required_anthropic_stops_before_ingest(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from story_to_social.pipeline import Job

    prov, fake = _checker(anthropic.CredentialsError("no profile"))
    monkeypatch.setattr("story_to_social.pipeline.make_provider", lambda cfg, replay=None: prov)

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("ingest must not run")

    monkeypatch.setattr(Job, "ingest", boom)
    job = Job(tmp_path / "job", load_config(sets=["llm.require=true"]))
    with pytest.raises(S2SError, match="ant auth login"):
        job.run("v.mp4", None, None)
    assert fake.calls == 1


def test_doctor_reports_a_real_credential_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import argparse

    from story_to_social import cli

    prov, _ = _checker(_workload_error())
    monkeypatch.setattr("story_to_social.llm.AnthropicProvider", lambda *a, **k: prov)
    monkeypatch.setattr(cli, "_cfg", lambda a: load_config())
    monkeypatch.setattr("shutil.which", lambda b: "/bin/x" if b != "ollama" else None)
    cli.cmd_doctor(argparse.Namespace())
    out = capsys.readouterr().out
    assert "anthropic" in out and "expired" in out and "ok      anthropic" not in out
