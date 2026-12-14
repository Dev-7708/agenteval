"""The model under test. ClaudeModel calls the Claude API; any object with .generate() can stand in."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import anthropic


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
    def __init__(self, name: str = "claude-opus-5-5", effort: str = "medium",
                 client: anthropic.Anthropic | None = None):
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
