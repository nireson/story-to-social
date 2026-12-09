"""Pluggable text model with strict JSON, validation and repair rounds.

Providers
  anthropic  Claude via the official SDK (default model claude-sonnet-5-5). Credentials come from the SDK's own chain
(ANTHROPIC_API_KEY, or a signed-in 'ant auth login' profile).
  ollama     a local model through Ollama's /api/chat (JSON-constrained output, thinking off).
  replay     canned responses from a JSON file {task: response | [responses...]} for tests and prompt tuning.
  none       no model: callers fall back to rules (labelled "heuristic" in the review page).

Every exchange can be logged to <job>/llm_log/ so prompts can be tuned against real output.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from .util import S2SError, log, write_json


class LLMError(S2SError):
    def __init__(self, msg: str, data: Any = None):
        super().__init__(msg)
        self.data = data  # last parsed (but invalid) model output, if any


PREFERRED_KEYS = ("angles", "cuts", "units")


def extract_json(text: str) -> Any:
    """Pull the JSON object out of a model reply: strips <think> blocks, prefers fenced blocks, then scans
    with raw_decode and returns the best candidate (a dict with angles/cuts/units, else the largest)."""
    t = text or ""
    if "</think>" in t:
        t = t[t.rfind("</think>") + len("</think>") :]
    dec = json.JSONDecoder()
    cands: list[Any] = []
    for block in re.findall(r"```(?:json)?\s*(.*?)```", t, flags=re.S):
        cands += _scan(block, dec)
    if not cands:
        cands = _scan(t, dec)
    if not cands:
        raise ValueError("no JSON object in reply")
    for c in cands:
        if isinstance(c, dict) and any(k in c for k in PREFERRED_KEYS):
            return c
    dicts = [c for c in cands if isinstance(c, dict)]
    return max(dicts, key=lambda d: len(json.dumps(d))) if dicts else cands[0]


def _scan(t: str, dec: json.JSONDecoder) -> list[Any]:
    out: list[Any] = []
    i = 0
    while i < len(t):
        j = min([x for x in (t.find("{", i), t.find("[", i)) if x >= 0], default=-1)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(t, j)
        except json.JSONDecodeError:
            try:  # tolerate trailing commas inside an otherwise valid object
                fixed = re.sub(r",\s*([}\]])", r"\1", t[j:])
                obj, end2 = dec.raw_decode(fixed, 0)
                end = j + max(1, end2)
            except json.JSONDecodeError:
                i = j + 1
                continue
        if isinstance(obj, (dict, list)) and obj:
            out.append(obj)
            i = end
        else:
            i = j + 1
    return out


class Provider(Protocol):
    name: str

    def complete(self, task: str, system: str, messages: list[dict[str, str]]) -> str: ...


CREDENTIAL_HINT = (
    "Claude credentials not found or rejected: set ANTHROPIC_API_KEY or run 'ant auth login' "
    "(your sign-in may have expired)"
)


def _is_expired_login(exc: BaseException) -> bool:
    """The SDK's failure to refresh an 'ant auth login' session. Its class lives in a private module, so
    import it defensively and fall back to matching the class name if that path moves."""
    try:
        from anthropic.lib.credentials._workload import WorkloadIdentityError

        if isinstance(exc, WorkloadIdentityError):
            return True
    except ImportError:
        pass
    return any(c.__name__ == "WorkloadIdentityError" for c in type(exc).__mro__)


def is_credential_error(exc: BaseException) -> bool:
    """Missing, unusable, expired or rejected credentials, as the SDK reports each of them."""
    import anthropic

    if isinstance(exc, anthropic.CredentialsError | anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return True
    if _is_expired_login(exc):
        return True
    # With nothing configured the SDK raises a bare TypeError at request time.
    return isinstance(exc, TypeError) and "authentication method" in str(exc)


class AnthropicProvider:
    """Claude Messages API through the official SDK. Server-side refusal fallback is on, so a policy
    decline is retried on a fallback model inside the same call instead of stopping the job."""

    name = "anthropic"

    def __init__(self, model: str, max_tokens: int = 16000, timeout_s: float = 600, api_key_env: str = ""):
        import anthropic

        self.model = model
        self.max_tokens = max_tokens
        # No api_key unless the user named a different env var (llm.api_key_env): the SDK's own credential
        # chain (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, an 'ant auth login' profile) then decides.
        kw: dict[str, Any] = {"timeout": timeout_s}
        if api_key_env and api_key_env != "ANTHROPIC_API_KEY":
            key = os.environ.get(api_key_env)
            if not key:
                raise LLMError(f"llm.api_key_env names {api_key_env}, which is not set")
            kw["api_key"] = key
        try:
            self.client = anthropic.Anthropic(**kw)
        except (anthropic.AnthropicError, TypeError) as e:  # the SDK raises when no credential can be found
            raise LLMError(CREDENTIAL_HINT) from e
        self._errors = anthropic
        self.last_usage: dict[str, Any] = {}

    def check_credentials(self, timeout: float = 10.0) -> tuple[str, str]:
        """Count tokens for a one-word message, which is free, to learn whether the credentials work.
        Returns (status, detail); status is ok, none, expired, rejected, network or error."""
        a = self._errors
        try:
            self.client.with_options(timeout=timeout, max_retries=0).messages.count_tokens(
                model=self.model, messages=[{"role": "user", "content": "hi"}]
            )
        except a.APIConnectionError as e:
            return "network", type(e).__name__
        except Exception as e:
            if _is_expired_login(e):
                return "expired", "sign-in expired"
            if isinstance(e, a.AuthenticationError | a.PermissionDeniedError):
                return "rejected", f"HTTP {e.status_code}"
            if is_credential_error(e):
                return "none", "no credentials"
            return "error", type(e).__name__  # never str(e): SDK messages can carry file paths
        return "ok", ""

    def preflight(self) -> None:
        """Stop before any work when the credentials are missing, expired or rejected. Network trouble
        or an odd server reply is left for the real call to report."""
        if self.check_credentials()[0] in ("none", "expired", "rejected"):
            raise LLMError(CREDENTIAL_HINT)

    def complete(self, task: str, system: str, messages: list[dict[str, str]]) -> str:
        a = self._errors
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # type: ignore[arg-type]
            )
        except (a.AuthenticationError, a.PermissionDeniedError, a.CredentialsError) as e:
            raise LLMError(CREDENTIAL_HINT) from e
        except TypeError as e:  # the SDK's "Could not resolve authentication method" when nothing is configured
            if is_credential_error(e):
                raise LLMError(CREDENTIAL_HINT) from e
            raise
        except a.RateLimitError as e:
            raise LLMError(f"Claude rate limit for {task}; try again shortly") from e
        except a.APIStatusError as e:
            raise LLMError(f"Claude API error {e.status_code} for {task}: {e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError(f"could not reach the Claude API for {task}: {e}") from e
        except a.AnthropicError as e:  # not an API error: an expired 'ant auth login' fails on token refresh
            if is_credential_error(e):
                raise LLMError(CREDENTIAL_HINT) from e
            raise
        u = getattr(resp, "usage", None)
        self.last_usage = {
            "model": getattr(resp, "model", self.model),
            "input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        }
        if resp.stop_reason == "refusal":
            raise LLMError(f"Claude declined the {task} request")
        if resp.stop_reason == "max_tokens":
            log("  WARNING: the model hit max_tokens; raise llm.max_tokens or reduce plan.angles/targets")
        return "".join(getattr(b, "text", "") for b in resp.content if b.type == "text")


class OllamaProvider:
    """A local model through Ollama's native /api/chat (thinking off, JSON-constrained)."""

    name = "ollama"

    def __init__(
        self, model: str, base_url: str, max_tokens: int = 16000, timeout_s: float = 600, num_ctx: int = 32768
    ):
        self.model, self.base_url = model, base_url.rstrip("/")
        self.max_tokens, self.timeout_s, self.max_ctx = max_tokens, timeout_s, int(num_ctx)
        self.checked = False

    def preflight(self) -> None:
        """Fail fast, with the fix, when the server is down or the model isn't pulled."""
        status, detail = ollama_status(self.base_url, self.model)
        if status == "unreachable":
            raise LLMError(f"ollama is not reachable at {self.base_url} ({detail}). Start it with `ollama serve`.")
        if status == "missing":
            raise LLMError(f"ollama has no model {self.model!r}. Pull it with `ollama pull {self.model}` ({detail}).")
        self.checked = True

    def context_for(self, system: str, messages: list[dict[str, str]]) -> int:
        """Enough context for this prompt plus a full reply (about 3.5 characters a token), rounded up to a
        power of two: a small prompt doesn't pay for a 32k window."""
        chars = len(system) + sum(len(m["content"]) for m in messages)
        need = int(chars / 3.5) + min(self.max_tokens, 8192) + 512
        ctx = 8192
        while ctx < need and ctx < self.max_ctx:
            ctx *= 2
        return min(ctx, self.max_ctx)

    def complete(self, task: str, system: str, messages: list[dict[str, str]]) -> str:
        if not self.checked:
            self.preflight()
        num_ctx = self.context_for(system, messages)
        log(f"  llm {task}: waiting on {self.model} (local, ctx {num_ctx}); this can take a few minutes")
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "think": False,
            "format": "json",
            "options": {"num_predict": self.max_tokens, "num_ctx": num_ctx},
        }
        req = urllib.request.Request(
            self.base_url + "/api/chat",
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise LLMError(f"ollama HTTP {e.code} for {task}: {e.read().decode(errors='replace')[:400]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LLMError(f"ollama unreachable at {self.base_url} for {task} ({e}). Is `ollama serve` running?") from e
        return (data.get("message") or {}).get("content") or ""


def ollama_status(base_url: str, model: str, timeout: float = 5.0) -> tuple[str, str]:
    """("ok" | "missing" | "unreachable", detail) from Ollama's /api/tags."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=timeout) as r:
            tags = json.loads(r.read())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return "unreachable", str(getattr(e, "reason", e))
    names = [m.get("name", "") for m in tags.get("models", [])]
    want = model if ":" in model else model + ":latest"
    if model in names or want in names:
        return "ok", f"{len(names)} models pulled"
    return "missing", f"pulled: {', '.join(names[:6]) or 'none'}"


class ReplayProvider:
    """Canned replies keyed by task; a list is consumed in order (the last one repeats)."""

    name = "replay"

    def __init__(self, replies: dict[str, Any]):
        self.replies = replies
        self.pos: dict[str, int] = {}
        # a replay recorded from a live run names the model that wrote it ("of ollama qwen3.5:9b"), so the
        # review page can say who wrote the titles and cards rather than just "replayed"
        rec = (replies.get("_recorded") or {}).get("planner_model") if isinstance(replies, dict) else None
        self.model = f"of {rec}" if rec else ""

    @classmethod
    def from_file(cls, path: str | Path) -> ReplayProvider:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def complete(self, task: str, system: str, messages: list[dict[str, str]]) -> str:
        v = self.replies.get(task)
        if v is None:
            raise LLMError(f"replay has no response for task {task!r}")
        if isinstance(v, list):
            i = self.pos.get(task, 0)
            self.pos[task] = i + 1
            v = v[min(i, len(v) - 1)]
        return v if isinstance(v, str) else json.dumps(v)


def make_provider(cfg: dict[str, Any], replay: str | None = None) -> Provider | None:
    s = cfg["llm"]
    if replay:
        return ReplayProvider.from_file(replay)
    prov = str(s.get("provider", "anthropic")).lower()
    if prov in ("none", "heuristic", "rules", ""):
        return None
    if prov == "anthropic":
        try:
            return AnthropicProvider(
                s["model"], int(s["max_tokens"]), float(s["timeout_s"]), str(s.get("api_key_env") or "")
            )
        except LLMError as e:
            if s.get("require"):
                raise S2SError(
                    f"--llm anthropic: {e}; or use --llm ollama for a local model, --llm none for rules only"
                ) from e
            log(f"  {e}: no model calls this run, rules only (or use --llm ollama)")
            return None
    if prov == "ollama":
        return OllamaProvider(
            s["ollama_model"],
            s["ollama_url"],
            int(s["max_tokens"]),
            float(s["timeout_s"]),
            int(s.get("num_ctx", 32768)),
        )
    raise S2SError(f"unknown llm.provider {prov!r} (anthropic | ollama | none)")


Validator = Callable[[Any], list[str]]


class LLM:
    """Wraps a provider with JSON extraction, validation and repair rounds. provider=None means rules only."""

    def __init__(self, provider: Provider | None, retries: int = 2, log_dir: Path | None = None):
        self.provider = provider
        self.retries = retries
        self.log_dir = Path(log_dir) if log_dir else None
        self.calls = 0

    @property
    def available(self) -> bool:
        return self.provider is not None

    @property
    def name(self) -> str:
        return self.provider.name if self.provider else "none"

    @property
    def label(self) -> str:
        """Provider and model for the review page ("ollama qwen3.5:9b", "replay")."""
        if self.provider is None:
            return "rules only"
        model = getattr(self.provider, "model", "")
        return f"{self.provider.name} {model}".strip()

    def chat(self, task: str, system: str, messages: list[dict[str, str]]) -> str:
        if self.provider is None:
            raise LLMError(f"no model configured for {task}")
        t0 = time.time()
        text = self.provider.complete(task, system, messages)
        self.calls += 1
        if self.log_dir:
            write_json(
                self.log_dir / f"{self.calls:02d}_{task}.json",
                {
                    "task": task,
                    "provider": self.provider.name,
                    "seconds": round(time.time() - t0, 1),
                    "system": system,
                    "messages": messages,
                    "reply": text,
                    "usage": dict(getattr(self.provider, "last_usage", None) or {}),
                },
            )
        if not text.strip():
            raise LLMError(f"{self.provider.name} returned an empty reply for {task}")
        log(f"  llm {task} via {self.provider.name}: {time.time() - t0:.1f}s")
        return text

    def json(
        self,
        task: str,
        system: str,
        user: str,
        validate: Validator | None = None,
        score: Callable[[Any], float] | None = None,
    ) -> Any:
        """Ask for JSON; on parse or validation failure, send the errors back (up to `retries` rounds).
        With `score` (higher is better) the best invalid reply is attached to the final LLMError."""
        messages = [{"role": "user", "content": user}]
        last_err, last_data, best_data, best_score = "", None, None, None
        for attempt in range(self.retries + 1):
            reply = self.chat(task, system, messages)
            try:
                data = extract_json(reply)
            except (ValueError, json.JSONDecodeError) as e:
                errs = [f"not valid JSON ({e})"]
            else:
                last_data = data
                try:
                    errs = validate(data) if validate else []
                except Exception as e:  # a validator crash is a model-output problem, not ours
                    errs = [f"output structure invalid ({type(e).__name__}: {e})"]
                if not errs:
                    return data
                if score is not None:
                    try:
                        sc = score(data)
                    except Exception:
                        sc = None
                    # ties go to the later round: it answered more of the repair notes
                    if sc is not None and (best_score is None or sc >= best_score):
                        best_data, best_score = data, sc
            last_err = "; ".join(errs[:12])
            if attempt == self.retries:
                break
            messages = [
                *messages,
                {"role": "assistant", "content": reply[:20000]},
                {
                    "role": "user",
                    "content": "Your JSON has problems:\n- "
                    + "\n- ".join(errs[:20])
                    + "\nReturn the complete corrected JSON only, no commentary.",
                },
            ]
            log(f"  {task}: repair round {attempt + 1} of {self.retries} ({_clip(last_err, 200)})")
        raise LLMError(
            f"{task}: model output still invalid after {self.retries} repair rounds: {_clip(last_err, 400)}",
            data=best_data if best_data is not None else last_data,
        )


def _clip(text: str, n: int) -> str:
    """Shorten a list of problems for a log line at an item boundary, never mid-item ("u005 (")."""
    if len(text) <= n:
        return text
    cut = max(text.rfind("; ", 0, n), text.rfind(", ", 0, n))
    return (text[:cut] if cut > n // 3 else text[:n].rsplit(" ", 1)[0]) + " ..."
