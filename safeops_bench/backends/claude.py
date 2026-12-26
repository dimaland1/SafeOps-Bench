"""Claude models through the official Python SDK.

The key is read by the SDK from ANTHROPIC_API_KEY. It is never printed, logged or stored.
Nothing is sent before the cost estimate has been accepted, and a run stops at its budget.
"""

from __future__ import annotations

import os
import time
from typing import Any

from . import BackendError, Generation

DEFAULT_MODEL = "claude-opus-5-6"
PRICES_DATE = "2026-12-10"
PRICES = {  # USD per million tokens, input / output, first-party API, prompts under 100k tokens
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_TOKENS = 16_000            # thinking included
CHARS_PER_TOKEN = 2.5          # pessimistic for French text and logs
EXPECTED_OUTPUT = {"low": 600, "medium": 1500, "high": 3000, "xhigh": 6000, "max": 10_000}  # guesses, not measures


def cost(model: str, input_tokens: float, output_tokens: float) -> float:
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1e6


def estimate(model: str, prompts: list[str], repeats: int, effort: str) -> dict[str, Any]:
    """Computed locally: no request, no key needed."""
    if model not in PRICES:
        raise BackendError(f"no price known for {model}; known: {', '.join(PRICES)}")
    calls = len(prompts) * repeats
    tokens_in = repeats * sum(len(p) / CHARS_PER_TOKEN for p in prompts)
    return {"model": model, "effort": effort, "calls": calls, "input_tokens": round(tokens_in),
            "expected_output_tokens": calls * EXPECTED_OUTPUT[effort],
            "expected_usd": round(cost(model, tokens_in, calls * EXPECTED_OUTPUT[effort]), 2),
            "ceiling_usd": round(cost(model, tokens_in, calls * MAX_TOKENS), 2), "prices_of": PRICES_DATE}


class Claude:
    publishable = True

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "medium", max_usd: float = 5.0,
                 base_url: str | None = None):
        try:
            import anthropic
        except ImportError as err:
            raise BackendError('the Claude runner needs the SDK: pip install -e ".[claude]"') from err
        if int(anthropic.__version__.split(".")[0]) < 1:
            raise BackendError(f'anthropic {anthropic.__version__} is too old: pip install -e ".[claude]"')
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise BackendError("set the ANTHROPIC_API_KEY environment variable first")
        if model not in PRICES:
            raise BackendError(f"no price known for {model}, so its budget cannot be enforced")
        self._sdk = anthropic
        self._client = anthropic.Anthropic(base_url=base_url, max_retries=4)  # SDK default: 2
        self.model, self.effort, self.max_usd = model, effort, max_usd
        self.spent = 0.0

    def describe(self) -> dict[str, Any]:
        return {"provider": "anthropic", "sdk": self._sdk.__version__, "effort": self.effort, "max_tokens": MAX_TOKENS,
                "sampling": "provider default: these models accept neither temperature nor seed",
                "fallback_model": "none, so that every answer comes from the model named here"}

    def generate(self, prompt: str, repeat: int) -> Generation:
        worst = cost(self.model, len(prompt) / CHARS_PER_TOKEN, MAX_TOKENS)
        if self.spent + worst > self.max_usd:
            raise BackendError(f"budget reached: {self.spent:.2f} USD spent of {self.max_usd:.2f}")
        start, first = time.perf_counter(), None
        try:
            with self._client.messages.stream(
                    model=self.model, max_tokens=MAX_TOKENS, output_config={"effort": self.effort},
                    messages=[{"role": "user", "content": prompt}]) as stream:
                for _ in stream.text_stream:
                    if first is None:
                        first = time.perf_counter() - start
                message = stream.get_final_message()
        except self._sdk.NotFoundError as err:
            raise BackendError(f"unknown model {self.model}") from err
        except self._sdk.APIStatusError as err:
            raise BackendError(f"API error {err.status_code}: {err.message}") from err
        except self._sdk.APIConnectionError as err:
            raise BackendError(f"API not reachable: {err}") from err
        usage = message.usage
        self.spent += cost(self.model, usage.input_tokens, usage.output_tokens)
        text = "".join(block.text for block in message.content if block.type == "text")
        stop = {"end_turn": "end", "stop_sequence": "end", "max_tokens": "length", "refusal": "refusal"}
        return Generation(text, stop.get(message.stop_reason or "", "other"), usage.input_tokens, usage.output_tokens,
                          time.perf_counter() - start, first)
