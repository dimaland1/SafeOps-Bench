"""Where answers come from. A backend that cannot answer raises; it never makes up an answer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class BackendError(RuntimeError):
    """The model could not be asked. Recorded as an error, never as a wrong answer."""


@dataclass
class Generation:
    text: str
    stop: str                            # end | length | refusal | other
    input_tokens: int | None = None      # None when the server does not report it
    output_tokens: int | None = None
    seconds: float | None = None
    first_token_seconds: float | None = None


class Backend(Protocol):
    model: str
    publishable: bool                    # False for test doubles

    def describe(self) -> dict[str, Any]:
        """Everything needed to reproduce: provider, model digest, sampling settings."""

    def generate(self, prompt: str, repeat: int) -> Generation: ...
