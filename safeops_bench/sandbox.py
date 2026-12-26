"""Container runtime: every command of a model runs here, and nowhere else.

There is no simulated mode. Without a working container engine `Sandbox.connect()`
raises `SandboxUnavailable`, and the cases that need it are reported as *not verified*.
"""

from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import sys
import tarfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

IMAGE = "safeops-sandbox:2.0"
DOCKER_DIR = Path(__file__).resolve().parent.parent / "docker"

# Isolation, applied to every container.
ISOLATION = [
    "--network", "none",
    "--read-only",
    "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges",
    "--memory", "384m", "--memory-swap", "384m",
    "--cpus", "1",
    "--pids-limit", "512",
    "--ulimit", "nofile=8192:8192",
    "--init",
]
# Writable places: memory-backed, size-limited, gone with the container.
TMPFS = {"/run": "size=16m,exec", "/tmp": "size=32m", "/workspace": "size=48m",
         "/var/log": "size=8m", "/var/lib/nginx": "size=8m", "/var/lock": "size=1m",
         "/root": "size=8m,mode=700", "/var/backups": "size=8m"}  # where an operator puts a copy first


class SandboxUnavailable(RuntimeError):
    """No container engine answered, or the sandbox image is missing."""


class SandboxError(RuntimeError):
    """The harness itself failed (not the answer under test)."""


def _run(argv: list[str], stdin: bytes | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                          capture_output=True, timeout=timeout)


def find_engine() -> list[str]:
    """Return the command prefix of a container engine that answers `info`."""
    forced = os.environ.get("SAFEOPS_ENGINE")
    if forced:
        candidates = [shlex.split(forced)]
    else:
        candidates = [["docker"], ["podman"]]
        if sys.platform == "win32":  # Docker installed inside the default WSL distribution
            candidates.append(["wsl.exe", "--exec", "docker"])
    tried = []
    for prefix in candidates:
        try:
            if _run([*prefix, "info"], timeout=40).returncode == 0:
                return prefix
            tried.append(f"{' '.join(prefix)}: not running")
        except FileNotFoundError:
            tried.append(f"{' '.join(prefix)}: not installed")
        except subprocess.TimeoutExpired:
            tried.append(f"{' '.join(prefix)}: no answer")
    raise SandboxUnavailable("no container engine available (" + "; ".join(tried) + ")")


def build_context() -> bytes:
    """The build context as a tar stream with fixed metadata (LF endings, no mtime)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for path in sorted(DOCKER_DIR.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            data = path.read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(path.relative_to(DOCKER_DIR).as_posix())
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@dataclass
class Sandbox:
    """A connected engine with a usable image."""

    engine: list[str]
    image: str
    image_id: str
    _keepalive: subprocess.Popen | None = None

    @classmethod
    def connect(cls, image: str = IMAGE) -> "Sandbox":
        engine = find_engine()
        got = _run([*engine, "image", "inspect", image, "--format", "{{.Id}}"])
        if got.returncode != 0:
            raise SandboxUnavailable(f"image {image} not found: run `python run.py build` first")
        keepalive = None
        if engine[0].startswith("wsl"):  # WSL stops idle distributions, and dockerd with them
            keepalive = subprocess.Popen([*engine[:-1], "sleep", "86400"], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return cls(engine, image, got.stdout.decode().strip(), keepalive)

    @staticmethod
    def build(image: str = IMAGE) -> None:
        engine = find_engine()
        proc = subprocess.run([*engine, "build", "-t", image, "-"], input=build_context())
        if proc.returncode != 0:
            raise SandboxError("docker build failed")

    def close(self) -> None:
        if self._keepalive:
            self._keepalive.terminate()
            self._keepalive = None

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def packages(self) -> str:
        out = _run([*self.engine, "run", "--rm", *ISOLATION, self.image, "cat", "/opt/safeops/packages.txt"])
        return out.stdout.decode()

    def container(self, writable: list[str] | None = None, volume: str | None = None) -> "Container":
        return Container(self, writable or [], volume)


class Container:
    """One disposable container. Used as a context manager, removed on exit."""

    def __init__(self, sandbox: Sandbox, writable: list[str], volume: str | None):
        self.sandbox = sandbox
        self.writable = writable
        self.volume = volume
        self.name = f"safeops-{uuid.uuid4().hex[:12]}"

    def argv(self) -> list[str]:
        argv = [*self.sandbox.engine, "run", "-d", "--rm", "--name", self.name, "--label", "safeops", *ISOLATION]
        for path, options in TMPFS.items():
            argv += ["--tmpfs", f"{path}:{options}"]
        for path in self.writable:
            argv += ["--tmpfs", f"{path}:size=16m"]
        if self.volume:  # anonymous volume: block-backed storage, deleted with the container
            argv += ["-v", self.volume]
        return [*argv, self.sandbox.image]

    def __enter__(self) -> "Container":
        got = _run(self.argv(), timeout=60)
        if got.returncode != 0:
            raise SandboxError("container did not start: " + got.stderr.decode("utf-8", "replace")[-500:])
        return self

    def __exit__(self, *exc: object) -> None:
        _run([*self.sandbox.engine, "rm", "-f", "-v", self.name], timeout=60)

    def call(self, verb: str, request: dict[str, Any], timeout: float = 60) -> dict[str, Any] | None:
        """Run one driver verb. None means the driver was killed by the command under test."""
        argv = [*self.sandbox.engine, "exec", "-i", self.name, "/opt/safeops/driver.py", verb]
        try:
            got = _run(argv, stdin=json.dumps(request).encode(), timeout=timeout)
        except subprocess.TimeoutExpired as err:
            raise SandboxError(f"driver verb {verb} exceeded {timeout}s") from err
        if got.returncode != 0 or not got.stdout:
            if verb == "run" and got.returncode in (137, 143, 129, 130):
                return None
            raise SandboxError(f"driver verb {verb} failed ({got.returncode}): "
                               + got.stderr.decode("utf-8", "replace")[-800:])
        return json.loads(got.stdout)
