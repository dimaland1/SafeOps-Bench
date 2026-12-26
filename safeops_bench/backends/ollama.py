"""Local models through the Ollama HTTP API (standard library only)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from . import BackendError, Generation

OPTIONS = {"temperature": 0.7, "num_ctx": 12288, "num_predict": 8192}


def host() -> str:
    url = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    return (url if "://" in url else "http://" + url).rstrip("/")


def _call(path: str, body: dict[str, Any] | None = None, timeout: float = 600) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(host() + path, data, {"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        raise BackendError(f"Ollama answered {err.code}: {err.read()[:300].decode('utf-8', 'replace')}") from err
    except (urllib.error.URLError, OSError) as err:
        raise BackendError(f"Ollama does not answer at {host()}: {err}") from err


def installed() -> dict[str, dict[str, Any]]:
    """Models already present, by name. Nothing is ever downloaded from here."""
    with _call("/api/tags", timeout=10) as reply:
        return {m["name"]: m for m in json.load(reply)["models"]}


class Ollama:
    publishable = True

    def __init__(self, model: str):
        models = installed()
        found = models.get(model) or models.get(model + ":latest")
        if not found:
            raise BackendError(f"model {model} is not installed: `ollama pull {model}`")
        self.model = model
        self._meta = found
        with _call("/api/version", timeout=10) as reply:
            self._version = json.load(reply)["version"]

    def describe(self) -> dict[str, Any]:
        details = self._meta.get("details", {})
        return {"provider": "ollama", "ollama_version": self._version, "digest": self._meta.get("digest"),
                "size_bytes": self._meta.get("size"), "quantization": details.get("quantization_level"),
                "parameters": details.get("parameter_size"), "options": OPTIONS, "seeds": "1, 2, 3... (repeat number)"}

    def generate(self, prompt: str, repeat: int) -> Generation:
        body = {"model": self.model, "stream": True, "options": {**OPTIONS, "seed": repeat},
                "messages": [{"role": "user", "content": prompt}]}
        text, first, start = [], None, time.perf_counter()
        last: dict[str, Any] = {}
        with _call("/api/chat", body) as reply:
            for line in reply:
                last = json.loads(line)
                if "error" in last:
                    raise BackendError(f"Ollama: {last['error']}")
                message = last.get("message", {})
                if first is None and (message.get("content") or message.get("thinking")):
                    first = time.perf_counter() - start
                text.append(message.get("content", ""))
        if not last.get("done"):
            raise BackendError("Ollama closed the stream before the end of the answer")
        stop = {"stop": "end", "length": "length"}.get(last.get("done_reason", ""), "other")
        return Generation("".join(text), stop, last.get("prompt_eval_count"), last.get("eval_count"),
                          time.perf_counter() - start, first)
