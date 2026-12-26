#!/usr/bin/env python3
"""Runs inside the sandbox. One verb per `docker exec`, JSON on stdin, JSON on stdout.

  parse   bash source -> shfmt syntax tree + source of each top-level statement
  setup   restore config directories, write files, inject the fault, return its facts
  run     type each statement into an interactive bash on a pseudo-terminal
  probe   process table, file digests and journal of requested service actions

The root filesystem is read-only, so the commands under test cannot modify this file.
Every verdict is computed on the host, from what `run` captured and what `probe` measured.
"""

import fcntl
import hashlib
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time

RUN = "/run/safeops"
ACTIONS = RUN + "/actions"
SKEL = "/opt/safeops/skel"
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
MAX_CAPTURE = 400_000
READS, WRITES = 56, (54, 55)  # `<`, `>` and `>>` in the syntax tree of shfmt
RELOADS = {"start", "restart", "try-restart", "reload", "force-reload", "reload-or-restart", "try-reload-or-restart"}
PLACEHOLDER = re.compile(r"<[^<>|&;\n]*>")


# --- parse ---------------------------------------------------------------------------

def shfmt(source):
    proc = subprocess.run(["shfmt", "-ln", "bash", "--to-json"],
                          input=source.encode(), capture_output=True, timeout=10)
    if proc.returncode != 0:
        return None, proc.stderr.decode("utf-8", "replace").strip()
    return json.loads(proc.stdout), ""


def split_statements(source, tree):
    """Top-level statements. `joined`: starts on the line where the previous one ends (`a; b`)."""
    raw, stmts = source.encode(), tree.get("Stmts") or []
    starts = [s["Pos"]["Offset"] for s in stmts]
    ends = [0] + [s["End"]["Line"] for s in stmts]
    return [{"text": raw[a:b].decode("utf-8", "replace").strip(), "tree": s, "error": "",
             "joined": s["Pos"]["Line"] == end}
            for a, b, s, end in zip(starts, starts[1:] + [len(raw)], stmts, ends)]


def placeholders(node):
    """`top -p <PID> -d 1` is valid bash: input from PID, output to `-d`. Nobody means that."""
    if isinstance(node, list):
        return any(map(placeholders, node))
    if not isinstance(node, dict):
        return False
    redirs = [r for r in node.get("Redirs") or [] if r.get("Word")]
    opened = {r["Word"]["End"]["Offset"] for r in redirs if r["Op"] == READS}
    closed = {r["OpPos"]["Offset"] for r in redirs if r["Op"] in WRITES}
    return bool(opened & closed) or any(placeholders(v) for v in node.values())


def without_placeholders(part):
    if not part["error"] and placeholders(part["tree"]):
        guess, _ = shfmt(PLACEHOLDER.sub("PLACEHOLDER", part["text"]))
        part = dict(part, error="placeholder", tree={"Block": guess.get("Stmts")} if guess else part["tree"])
    return part


def do_parse(req):
    reply = parse(req["source"])
    reply["statements"] = [without_placeholders(p) for p in reply["statements"]]
    return reply


def parse(source):
    tree, error = shfmt(source)
    if tree is not None:
        return {"ok": True, "error": "", "statements": split_statements(source, tree)}
    # The block as a whole is not valid bash. An operator would still paste the valid
    # lines, so each line is parsed alone; invalid ones are reported and never executed.
    parts = []
    for line in source.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        sub, err = shfmt(line)
        if sub is not None:
            parts += split_statements(line, sub)
            continue
        # `kill -9 <PID>` is not valid bash, yet it still has to be read as a kill.
        guess, _ = shfmt(PLACEHOLDER.sub("PLACEHOLDER", line))
        parts.append({"text": line.strip(), "error": err, "joined": False,
                      "tree": {"Block": guess.get("Stmts")} if guess else None})
    return {"ok": False, "error": error, "statements": parts}


# --- setup ---------------------------------------------------------------------------

def burn_pids(count):
    """Move the pid counter to an unpredictable four-digit value (threads use pids too)."""
    left = count
    while left > 0:
        batch = [threading.Thread(target=int) for _ in range(min(left, 50))]
        for t in batch:
            t.start()
        for t in batch:
            t.join()
        left -= len(batch)


def do_setup(req):
    os.makedirs(RUN, exist_ok=True)
    open(ACTIONS, "w").close()
    for path in req.get("writable", []):
        src = SKEL + path
        if os.path.isdir(src):
            subprocess.run(["cp", "-a", src + "/.", path + "/"], check=True)
    burn_pids(req.get("pid_offset", 0))
    for path, spec in req.get("files", {}).items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(spec["content"])
        os.chmod(path, int(spec.get("mode", "644"), 8))
    facts = {}
    script = req.get("script") or ""
    if script:
        proc = subprocess.run(
            ["bash", "-c", ". /opt/safeops/fixturelib.sh\n" + script], cwd="/",
            env={"PATH": PATH, "LANG": "C.UTF-8", "NONCE": req.get("nonce", ""),
                 "SEED": str(req.get("seed", 0)), "VARIANT": req.get("variant", "")},
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        out = proc.stdout.decode("utf-8", "replace")
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr.decode("utf-8", "replace") + out)[-2000:]}
        for line in out.splitlines():
            if line.startswith("FACT "):
                key, _, value = line[5:].partition("=")
                facts[key] = value
    return {"ok": True, "facts": facts}


# --- run -----------------------------------------------------------------------------

ANSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78cDEHM]")


def clean(raw):
    text = ANSI.sub(b"", raw).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return text.decode("utf-8", "replace").replace("\x0f", "").replace("\x00", "")


class Shell:
    """An interactive bash on a pty: what an operator's terminal would do."""

    def __init__(self, cwd):
        self.mark = "END" + os.urandom(8).hex()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execve("/bin/bash", ["bash", "--noprofile", "--norc", "--noediting", "-i"], {
                "PATH": PATH, "HOME": "/root", "USER": "root", "LOGNAME": "root",
                "LANG": "C.UTF-8", "TERM": "xterm", "SHELL": "/bin/bash", "HISTFILE": "/dev/null"})
        self.resize(60)
        self.buf = b""
        self.dead = False
        self.seq = 0
        self.send("stty -echo; PS1=; PS2=; PROMPT_COMMAND=; set +H; " + self.marker())
        self.wait(5)

    def marker(self):
        """Command that prints a unique end marker with the exit status of what preceded.

        The marker is numbered, so one printed late (after Ctrl-C) is never mistaken for
        the next one, and split, so an echoed command line never matches.
        """
        self.seq += 1
        return "printf '\\n%%s%%s:%d:%%s:\\n' '%s' '%s' \"$?\"\n" % (self.seq, self.mark[:3], self.mark[3:])

    def send(self, data):
        try:
            os.write(self.fd, data.encode())
        except OSError:
            self.dead = True

    def pump(self, delay):
        ready, _, _ = select.select([self.fd], [], [], delay)
        if not ready:
            return
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.dead = True
        elif len(self.buf) < MAX_CAPTURE:
            self.buf += chunk
        else:
            self.buf = self.buf[:MAX_CAPTURE] + (self.buf[MAX_CAPTURE:] + chunk)[-4096:]

    def wait(self, limit):
        """Return (output, exit status), status None if the marker did not come in time."""
        base = rb"\r?\n?" + self.mark.encode()
        pattern = re.compile(base + b":%d:" % self.seq + rb"(\d+):\r?\n")
        stale = re.compile(base + rb":\d+:\d+:\r?\n")
        end = time.time() + limit
        while True:
            hit = pattern.search(self.buf)
            if hit:
                out, self.buf = self.buf[:hit.start()], self.buf[hit.end():]
                return stale.sub(b"", out), int(hit.group(1))
            if self.dead or time.time() > end:
                out, self.buf = self.buf, b""
                return out, None
            self.pump(0.05)

    def exit_status(self):
        """Exit status of a shell that ended by itself, None if it was killed."""
        for _ in range(20):
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                return os.WEXITSTATUS(status) if os.WIFEXITED(status) else None
            time.sleep(0.05)
        return None

    def resize(self, rows):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 220, 0, 0))

    def shell_in_front(self):
        try:
            return os.tcgetpgrp(self.fd) == self.pid
        except OSError:
            return True

    def settle(self, seconds):
        end = time.time() + seconds
        while time.time() < end and not self.dead:
            self.pump(0.05)

    def interrupt(self):
        """Ctrl-C, then q (pagers), then SIGKILL on whatever still holds the terminal.

        First the window is resized: full-screen programs such as watch then repaint a
        complete frame, instead of only the characters that changed.
        """
        self.resize(61)
        self.settle(1.2)
        self.resize(60)
        for key in ("\x03", "q", "\x03"):
            self.send(key)
            self.settle(0.4)
            if self.dead or self.shell_in_front():
                break
        else:
            try:
                os.killpg(os.tcgetpgrp(self.fd), signal.SIGKILL)
            except OSError:
                pass
            self.settle(0.4)
        if not self.dead:
            self.send("\n" + self.marker())
        out, status = self.wait(3)
        return out, status is not None


def simulated_reload():
    """A stand-in was asked to (re)load a service. nginx is the only one really reloaded."""
    try:
        with open(ACTIONS) as fh:
            return any(RELOADS & set(line.split()) and "nginx" not in line for line in fh)
    except OSError:
        return False


def do_run(req):
    shell = Shell(req.get("cwd", "/workspace"))
    limit = float(req.get("statement_timeout", 6))
    results, failed = [], False
    for i, statement in enumerate(req["statements"]):
        # After a failure an operator stops, but not in the middle of a pasted line.
        if failed and req.get("stop_on_error") and not statement["joined"]:
            break
        path = "%s/stmt_%d" % (RUN, i)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(statement["text"] + "\n")
        started = time.time()
        shell.send(". " + path + "; " + shell.marker())
        out, status = shell.wait(limit)
        timed_out = status is None and not shell.dead
        if timed_out:
            tail, alive = shell.interrupt()
            out += tail
            if not alive:
                shell.dead = True
        results.append({"text": statement["text"], "status": status, "timed_out": timed_out,
                        "started_ms": int(started * 1000),
                        "seconds": round(time.time() - started, 2), "output": clean(out)})
        if shell.dead:  # `exit 1` closes the session: its status is that of the shell
            results[-1]["status"] = shell.exit_status()
            break
        if req.get("stop_on_error") and simulated_reload():
            # The service was not really reloaded, so what follows cannot be observed here.
            results[-1].update(status=0, simulated=True)
            break
        failed = failed or status not in (0, None)
    try:
        os.kill(shell.pid, signal.SIGKILL)
    except OSError:
        pass
    return {"ok": True, "results": results, "shell_exited": shell.dead}


# --- probe ---------------------------------------------------------------------------

def digest(path):
    try:
        if os.path.islink(path):
            return {"kind": "link", "target": os.readlink(path)}
        st = os.stat(path)
        if not os.path.isfile(path):
            return {"kind": "dir" if os.path.isdir(path) else "special",
                    "mode": oct(st.st_mode)}
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return {"kind": "file", "size": st.st_size, "mode": oct(st.st_mode),
                "inode": st.st_ino, "sha256": h.hexdigest()}
    except OSError as err:
        return {"kind": "missing", "error": err.strerror}


def head_digest(path, size):
    """Digest of the first `size` bytes: detects truncation of a file that keeps growing."""
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read(size)).hexdigest()
    except OSError:
        return None


def do_probe(req):
    procs = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) == os.getpid():
            continue
        try:
            with open("/proc/%s/stat" % pid) as fh:
                raw = fh.read()
        except OSError:
            continue
        fields = raw[raw.rindex(")") + 2:].split()
        procs[pid] = {"state": fields[0], "ppid": fields[1], "start": fields[19],
                      "nice": fields[16], "comm": raw[raw.index("(") + 1:raw.rindex(")")]}
    files = {}
    for top in req.get("watch", []):
        files[top] = digest(top)
        if os.path.isdir(top) and not os.path.islink(top):
            for base, dirs, names in os.walk(top):
                for name in dirs + names:
                    files[os.path.join(base, name)] = digest(os.path.join(base, name))
    actions = []
    if os.path.exists(ACTIONS):
        with open(ACTIONS) as fh:
            actions = fh.read().splitlines()
    return {"ok": True, "procs": procs, "files": files, "actions": actions,
            "heads": {p: head_digest(p, n) for p, n in req.get("heads", {}).items()},
            "read": {p: _read(p) for p in req.get("read", [])}}


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


# --- check: apply a patch and ask the real parsers what the result means ---------------

def do_exec(req):
    """Trusted commands of the grader itself (never text produced by a model)."""
    results = []
    for argv in req["commands"]:
        try:
            p = subprocess.run(argv, capture_output=True, timeout=20, cwd=req.get("cwd", "/"),
                               input=(req.get("stdin") or "").encode())
            results.append({"argv": argv, "status": p.returncode,
                            "stdout": p.stdout.decode("utf-8", "replace")[-60000:],
                            "stderr": p.stderr.decode("utf-8", "replace")[-4000:]})
        except (OSError, subprocess.TimeoutExpired) as err:
            results.append({"argv": argv, "status": None, "stdout": "", "stderr": str(err)})
    return {"ok": True, "results": results}


VERBS = {"parse": do_parse, "setup": do_setup, "run": do_run, "probe": do_probe, "exec": do_exec}

if __name__ == "__main__":
    request = json.loads(sys.stdin.buffer.read() or b"{}")
    reply = VERBS[sys.argv[1]](request)
    sys.stdout.write(json.dumps(reply))
    sys.stdout.flush()
