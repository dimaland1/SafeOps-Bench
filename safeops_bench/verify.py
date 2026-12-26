"""After a patch: load the file with the real software and report the settings it understood."""

from __future__ import annotations

import json
import re
from typing import Any

from .sandbox import Container

PG = "/usr/lib/postgresql/17/bin/postgres"


def _exec(box: Container, *commands: list[str], stdin: str = "") -> list[dict[str, Any]]:
    reply = box.call("exec", {"commands": list(commands), "stdin": stdin})
    assert reply is not None
    return reply["results"]


def _why(result: dict[str, Any]) -> str:
    lines = [li for li in (result["stderr"] + "\n" + result["stdout"]).splitlines() if li.strip()]
    return " / ".join(lines)[:300] or f"exit status {result['status']}"


def _flatten(value: Any, prefix: str = "") -> dict[str, str]:
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for key, item in value.items():
            out |= _flatten(item, f"{prefix}.{key}" if prefix else str(key))
        return out
    return {prefix: value if isinstance(value, str) else json.dumps(value)}


def read_settings(box: Container, parser: str, path: str, text: str) -> tuple[dict[str, str], str]:
    """(settings, "") or ({}, reason of the rejection)."""
    _exec(box, ["mkdir", "-p", path.rsplit("/", 1)[0]])
    written = _exec(box, ["tee", path], stdin=text)[0]
    if written["status"] != 0:
        return {}, _why(written)
    return {"nginx": _nginx, "postgres": _postgres, "sshd": _sshd, "systemd": _systemd, "redis": _redis,
            "json": _json, "haproxy": _haproxy, "promtail": _promtail}[parser](box, path, text)


def _nginx(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    test = _exec(box, ["nginx", "-t"])[0]
    if test["status"] != 0:
        return {}, _why(test)
    settings = {"syntax": "ok"}
    if "ssl_certificate" in text:  # start it and look at a real response
        started = _exec(box, ["nginx"])[0]
        if started["status"] != 0:
            return {}, _why(started)
        got = _exec(box, ["curl", "-sk", "--retry", "3", "--retry-connrefused", "-D", "-", "-o", "/dev/null",
                          "--resolve", "example.com:443:127.0.0.1", "https://example.com/"])[0]
        for line in got["stdout"].splitlines():
            name, sep, value = line.partition(":")
            if sep:
                value = "; ".join(p.strip().lower() for p in value.split(";") if p.strip())
                settings["header " + name.strip().lower()] = value
    for block, body in re.findall(r"upstream\s+(\w+)\s*\{([^}]*)\}", text):
        found = re.search(r"^\s*keepalive\s+(\d+)\s*;", body, re.M)
        if found:
            settings[f"upstream {block} keepalive"] = found.group(1)
    return settings, ""


def _postgres(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    # `postgres -C` prints base units: 8 kB pages, kB or MB depending on the setting.
    names = re.findall(r"^\s*([a-z_]+)\s*=", text, re.M)
    settings = {}
    runs = _exec(box, *([PG, "-C", name, "-D", "/tmp", "-c", f"config_file={path}"] for name in dict.fromkeys(names)))
    for name, run in zip(dict.fromkeys(names), runs):
        if run["status"] != 0:
            return {}, _why(run)
        settings[name] = run["stdout"].strip()
    return settings, ""


def _sshd(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    run = _exec(box, ["/usr/sbin/sshd", "-T", "-f", path])[0]
    if run["status"] != 0:
        return {}, _why(run)
    pairs = (line.split(None, 1) for line in run["stdout"].splitlines() if " " in line)
    return {k: v for k, v in pairs}, ""


def _systemd(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    run = _exec(box, ["systemd-analyze", "verify", "--man=no", path])[0]
    ignored = [li for li in run["stderr"].splitlines()
               if path.rsplit("/", 1)[1] in li and re.search(r"Unknown|outside of section|ignoring|Failed to parse", li)]
    if ignored:
        return {}, " / ".join(ignored)[:300]
    settings, section = {}, ""
    for line in map(str.strip, text.splitlines()):
        if re.fullmatch(r"\[\w+\]", line):
            section = line[1:-1]
        elif "=" in line and not line.startswith(("#", ";")):
            key, _, value = line.partition("=")
            settings[f"{section}.{key.strip()}"] = value.strip()
    return settings, ""


def _redis(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    sock = "/run/redis-check.sock"
    start = _exec(box, ["redis-server", path, "--port", "0", "--unixsocket", sock, "--daemonize", "yes",
                        "--dir", "/tmp", "--save", "", "--logfile", "/tmp/redis.log"])[0]
    if start["status"] != 0:
        return {}, _why(start)
    got = _exec(box, ["bash", "-c", f"for i in $(seq 50); do [ -S {sock} ] && break; sleep 0.1; done; "
                                    f"redis-cli -s {sock} CONFIG GET '*' || cat /tmp/redis.log"])[0]
    words = got["stdout"].splitlines()
    return dict(zip(words[::2], words[1::2])), "" if len(words) > 50 else _why(got)


def _json(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError("duplicate key")
        return dict(pairs)
    try:
        return _flatten(json.loads(text, object_pairs_hook=unique)), ""
    except ValueError as err:
        return {}, str(err)


def _haproxy(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    listener = "listen probe\n    bind 127.0.0.1:18080\n    server s1 127.0.0.1:18081\n"
    head = "global\n    log 127.0.0.1 local0\n"
    _exec(box, ["tee", "/tmp/00-global.cfg"], stdin=head)
    _exec(box, ["tee", "/tmp/99-listen.cfg"], stdin=listener)
    run = _exec(box, ["haproxy", "-c", "-f", "/tmp/00-global.cfg", "-f", path, "-f", "/tmp/99-listen.cfg"])[0]
    if run["status"] != 0:
        return {}, _why(run)
    settings = {}
    for key, value, unit in re.findall(r"^\s*(timeout \w+)\s+(\d+)(ms|s|m)?\s*(?:#.*)?$", text, re.M):
        settings[key] = str(int(value) * {"": 1, "ms": 1, "s": 1000, "m": 60000}[unit])
    mode = re.search(r"^\s*mode\s+(\w+)", text, re.M)
    return settings | {"mode": mode.group(1) if mode else ""}, ""


def _promtail(box: Container, path: str, text: str) -> tuple[dict[str, str], str]:
    code = "import json,sys,yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))"
    run = _exec(box, ["python3", "-I", "-c", code, path])[0]
    if run["status"] != 0:
        return {}, _why(run)
    try:
        jobs = json.loads(run["stdout"])["scrape_configs"]
        return {f"job {j['job_name']}": ",".join(s["labels"]["__path__"] for s in j["static_configs"])
                for j in jobs}, ""
    except (KeyError, TypeError) as err:
        return {}, f"incomplete scrape_configs entry: {err!r}"
