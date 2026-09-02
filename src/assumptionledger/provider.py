"""Model access for the optional ``llm`` extractor.

Nothing else in this package calls a model. ``extract --extractor rules``, every verifier,
``check``, ``explain`` and ``diff`` are all offline.

One adapter, targeting any OpenAI-compatible ``/v1/chat/completions`` endpoint, which
covers Ollama, vLLM, LM Studio, llama.cpp, OpenRouter and OpenAI itself. Choosing a
provider is a ``--base-url`` change, never a code change, so a contributor with Ollama and
no credit card can run everything here.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "qwen2.5:7b"


class ProviderError(RuntimeError):
    """The model could not be reached, or answered with something unusable."""


class BudgetExceeded(RuntimeError):
    """The run hit ``--max-calls``. Raised before the call is made, never after."""


@dataclass(frozen=True)
class ModelDescriptor:
    """What was asked, precisely enough to re-run it. Mirrors CXS v0.1."""

    provider: str
    base_url: str
    model: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "params": self.params,
        }


class Provider(Protocol):
    """Anything that can turn a chat request into text."""

    descriptor: ModelDescriptor

    def complete(self, messages: Sequence[Mapping[str, str]]) -> str: ...


@dataclass
class ResponseCache:
    """Content-addressed on-disk cache, keyed by provider, model, params and messages."""

    directory: Path
    enabled: bool = True
    hits: int = 0
    misses: int = 0

    @staticmethod
    def key(descriptor: ModelDescriptor, messages: Sequence[Mapping[str, str]]) -> str:
        payload = json.dumps(
            {
                "provider": descriptor.provider,
                "base_url": descriptor.base_url,
                "model": descriptor.model,
                "params": descriptor.params,
                "messages": [dict(m) for m in messages],
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> str | None:
        if not self.enabled:
            return None
        path = self.directory / f"{key}.json"
        if not path.is_file():
            self.misses += 1
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.misses += 1
            return None
        self.hits += 1
        return str(payload.get("text", ""))

    def put(self, key: str, text: str) -> None:
        if not self.enabled:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{key}.json").write_text(json.dumps({"text": text}), encoding="utf-8")


def default_cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME")
    base = Path(root) if root else Path.home() / ".cache"
    return base / "assumptionledger"


@dataclass
class OpenAICompatibleProvider:
    """Talks to ``{base_url}/chat/completions``. Uses stdlib HTTP - no SDK dependency."""

    descriptor: ModelDescriptor
    api_key: str | None = None
    timeout: float = 60.0
    cache: ResponseCache | None = None
    max_calls: int | None = None
    calls_made: int = 0

    def complete(self, messages: Sequence[Mapping[str, str]]) -> str:
        cache_key = ResponseCache.key(self.descriptor, messages)
        if self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached
        if self.max_calls is not None and self.calls_made >= self.max_calls:
            raise BudgetExceeded(f"--max-calls {self.max_calls} reached")

        body = json.dumps(
            {
                "model": self.descriptor.model,
                "messages": [dict(m) for m in messages],
                **self.descriptor.params,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = self.descriptor.base_url.rstrip("/") + "/chat/completions"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"{url} returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"could not reach {url}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ProviderError(f"{url} did not return JSON: {exc}") from exc

        self.calls_made += 1
        try:
            text = str(payload["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"unexpected response shape from {url}") from exc
        if self.cache is not None:
            self.cache.put(cache_key, text)
        return text


@dataclass
class MockProvider:
    """Deterministic, offline provider used by the test suite.

    Returns queued responses in order, then repeats the last one. Records every request so
    a test can assert on the prompt.
    """

    responses: list[str] = field(default_factory=list)
    descriptor: ModelDescriptor = field(
        default_factory=lambda: ModelDescriptor(
            provider="mock", base_url="mock://local", model="mock-1", params={"temperature": 0.0}
        )
    )
    requests: list[list[dict[str, str]]] = field(default_factory=list)

    def complete(self, messages: Sequence[Mapping[str, str]]) -> str:
        self.requests.append([dict(m) for m in messages])
        if not self.responses:
            raise ProviderError("MockProvider has no responses queued")
        index = min(len(self.requests) - 1, len(self.responses) - 1)
        return self.responses[index]


def estimate_tokens(text: str) -> int:
    """Crude 4-characters-per-token estimate, used only by ``--dry-run``.

    Labelled as an estimate everywhere it is printed; it is not a measurement.
    """
    return max(1, len(text) // 4)


def build_provider(
    *,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    cache_dir: Path | None = None,
    use_cache: bool = True,
    max_calls: int | None = None,
) -> OpenAICompatibleProvider:
    descriptor = ModelDescriptor(
        provider="openai-compatible",
        base_url=base_url or os.environ.get("ASSUMPTIONS_BASE_URL") or DEFAULT_BASE_URL,
        model=model or os.environ.get("ASSUMPTIONS_MODEL") or DEFAULT_MODEL,
        params={"temperature": temperature, "max_tokens": max_tokens},
    )
    cache = ResponseCache(
        directory=cache_dir or default_cache_dir(),
        enabled=use_cache,
    )
    return OpenAICompatibleProvider(
        descriptor=descriptor,
        api_key=(
            api_key or os.environ.get("ASSUMPTIONS_API_KEY") or os.environ.get("OPENAI_API_KEY")
        ),
        cache=cache,
        max_calls=max_calls,
    )
