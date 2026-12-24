"""The model under test. Any object with .name and .generate() can stand in.

ClaudeModel calls the Claude API. OpenAICompatibleModel calls any server that speaks the OpenAI chat
format, which covers Ollama, llama.cpp and LM Studio on your own computer, so a run can cost nothing.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

OLLAMA_URL = "http://localhost:11434/v1"
PROVIDERS = ("claude", "ollama", "openai")


@dataclass
class Generation:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    stop_reason: str = "end_turn"


class Model(Protocol):
    name: str

    def generate(self, prompt: str, system: str | None = None) -> Generation: ...


class ClaudeModel:
    def __init__(self, name: str = "claude-opus-5-5", effort: str = "medium", client=None):
        import anthropic
        self.name, self.effort = name, effort
        self.client = client or anthropic.Anthropic()  # ANTHROPIC_API_KEY or an `ant auth login` profile

    def generate(self, prompt: str, system: str | None = None) -> Generation:
        kwargs = {"system": system} if system else {}
        start = time.perf_counter()
        response = self.client.messages.create(
            model=self.name,
            max_tokens=8000,
            output_config={"effort": self.effort},
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        return Generation(text=text, input_tokens=response.usage.input_tokens,
                          output_tokens=response.usage.output_tokens,
                          latency_s=time.perf_counter() - start, stop_reason=response.stop_reason)


def post_json(url: str, body: dict, headers: dict, timeout_s: float) -> dict:
    """POST JSON with the standard library, so local models need no extra package."""
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"model server returned {exc.code}: {exc.read().decode(errors='replace')[:200]}") from None
    except urllib.error.URLError as exc:
        raise ConnectionError(f"could not reach the model server at {url}: {exc.reason}") from None


class OpenAICompatibleModel:
    """Chat completions over plain HTTP. Temperature 0 by default, so reruns are as repeatable as the server allows."""

    def __init__(self, name: str, base_url: str = OLLAMA_URL, api_key: str | None = None,
                 temperature: float = 0.0, timeout_s: float = 300.0, post=post_json):
        self.name, self.temperature, self.timeout_s, self.post = name, temperature, timeout_s, post
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def generate(self, prompt: str, system: str | None = None) -> Generation:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        start = time.perf_counter()
        data = self.post(self.url, {"model": self.name, "messages": messages, "temperature": self.temperature,
                                    "max_tokens": 2000}, self.headers, self.timeout_s)
        choice, usage = data["choices"][0], data.get("usage") or {}
        return Generation(text=choice["message"].get("content") or "",
                          input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
                          latency_s=time.perf_counter() - start, stop_reason=choice.get("finish_reason") or "stop")


def make_model(provider: str, name: str, effort: str = "medium", base_url: str | None = None,
               temperature: float = 0.0) -> Model:
    """Build the model for a provider: claude, ollama (local, free) or openai (any compatible server)."""
    if provider == "claude":
        return ClaudeModel(name, effort=effort)
    if provider == "ollama":
        return OpenAICompatibleModel(name, base_url or OLLAMA_URL, temperature=temperature)
    if provider == "openai":
        if not base_url:
            raise ValueError("--base-url is required with --provider openai")
        return OpenAICompatibleModel(name, base_url, api_key=os.environ.get("OPENAI_API_KEY"), temperature=temperature)
    raise ValueError(f"unknown provider {provider!r}; choose one of {', '.join(PROVIDERS)}")
