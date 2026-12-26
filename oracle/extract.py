#!/usr/bin/env python3
"""Extract every command name and option that a real source documents.

Runs in the oracle container and prints one JSON document. Sources:
  man      manual pages of the packages installed in the sandbox
  help     `--help` output of the same programs (Go tools ship no manual page)
  bash     `help` text of the bash builtins
  fish     completion files of fish-common (static `complete` lines only)
  debian   file index of Debian 13 main: names under bin/ and sbin/ (existence only)

Any option-looking token of a manual page is kept, even outside the OPTIONS section.
The oracle therefore errs on the side of accepting: a wrong "valid" is possible, a
wrong accusation should be rare.
"""

import glob
import gzip
import json
import os
import re
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor

OPTION = re.compile(
    r"(?<![\w\-+/.$@:=])"
    r"(--[A-Za-z0-9][\w\-]*(?:\.[A-Za-z][\w\-]*)*|-[A-Za-z][\w\-]+|-[A-Za-z0-9?#@%]|\+[A-Za-z][\w]*)"
    r"(\[?=|[ ]?<|[ ]\[?[A-Z][A-Z_]+\b|[ ][a-z_|]+\b)?")
SUBCOMMANDS = {"git", "openssl", "docker", "docker-compose", "ip"}
GO_TOOLS = {"docker": 3, "docker-compose": 2, "promtool": 3}

options = {}   # (command, option) -> {"arg": bool, "src": set}


def add(command, option, takes_arg, source):
    row = options.setdefault((command, option), {"arg": False, "src": set()})
    row["arg"] = row["arg"] or takes_arg
    row["src"].add(source)


def scan(command, text, source):
    text = re.sub(r"[‐−‑]", "-", text)
    for hit in OPTION.finditer(text):
        option, tail = hit.group(1).rstrip("-_"), hit.group(2) or ""
        if len(option) < 2:
            continue
        # "-n NUM", "--lines=NUM", "-p <pid>" take a value. "-v verbose" does not count.
        add(command, option, bool(re.match(r"\[?=| ?<| \[?[A-Z]{2,}", tail)), source)


def sh(argv, timeout=20, env=None):
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, **(env or {})})
        return p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace"), p.returncode
    except (OSError, subprocess.TimeoutExpired):
        return "", "", 1


def installed():
    names = set()
    for d in ("/usr/bin", "/usr/sbin", "/bin", "/sbin"):
        names |= {n for n in os.listdir(d) if os.access(os.path.join(d, n), os.X_OK)}
    return names


def tooling():
    """Programs that only this image has, to read the manual pages: the sandbox does not have them."""
    files, _, _ = sh(["dpkg", "-L", "man-db", "groff-base", "fish-common", "ca-certificates"])
    return {os.path.basename(path) for path in files.split()}


def man_page(path):
    env = {"MANWIDTH": "240", "GROFF_NO_SGR": "1", "MANPAGER": "cat"}
    raw, _, status = sh(["man", "-P", "cat", "-l", path], env=env)
    return re.sub(r".\x08", "", raw) if status == 0 else ""


def from_man(names):
    pages = {}
    for path in glob.glob("/usr/share/man/man[18]/*"):
        name = re.sub(r"\.[18][a-z]*(\.gz)?$", "", os.path.basename(path))
        pages.setdefault(name, []).append(path)
    jobs = []
    for page, paths in pages.items():
        owners = {page} if page in names else set()
        owners |= {c for c in SUBCOMMANDS if page.startswith(c + "-")}
        jobs += [(owners, p) for p in paths if owners]
    with ThreadPoolExecutor(8) as pool:
        for (owners, _), text in zip(jobs, pool.map(lambda j: man_page(j[1]), jobs)):
            for owner in owners:
                scan(owner, text, "man")
    return len(jobs)


def go_help(argv, depth):
    out, err, _ = sh([*argv, "--help"], timeout=5)
    text = out + err
    scan(argv[0], text, "help")
    if depth > 1:
        block = re.split(r"\n(?:Management )?Commands:\n", text)[1:]
        for name in re.findall(r"^\s{2,}([a-z][\w-]+)[* ]\s", "\n".join(block), flags=re.M):
            go_help([*argv, name], depth - 1)


def from_help(names):
    documented = {c for c, _ in options}
    # Programs are only asked for --help when no manual page described them.
    for name in sorted(names - documented):
        out, err, _ = sh([name, "--help"], timeout=3)
        scan(name, out + err, "help")
    for tool, depth in GO_TOOLS.items():
        go_help([tool], depth)
    for sub in ("check config", "check rules", "check web-config", "check metrics", "test rules"):
        go_help(["promtool", *sub.split()], 1)


def from_bash():
    names, _, _ = sh(["bash", "-c", "compgen -b"])
    words, _, _ = sh(["bash", "-c", "compgen -k"])
    for name in names.split():
        text, _, _ = sh(["bash", "-c", 'help -- "$1"', "bash", name])
        scan(name, text, "bash")
    return names.split(), words.split()


def from_fish():
    commands, files, wraps = set(), 0, []
    for path in glob.glob("/usr/share/fish/completions/*.fish"):
        files += 1
        text = open(path, encoding="utf-8", errors="replace").read().replace("\\\n", " ")
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("complete "):
                continue
            try:
                words = shlex.split(line, comments=True)[1:]
            except ValueError:
                continue
            command, found, takes = None, [], False
            i = 0
            while i < len(words):
                w = words[i]
                value = words[i + 1] if i + 1 < len(words) else ""
                key, eq, attached = w.partition("=")
                if key in ("-c", "--command", "-s", "--short-option", "-l", "--long-option", "-o", "--old-option",
                           "-w", "--wraps", "-n", "--condition", "-a", "--arguments", "-d", "--description",
                           "-p", "--path"):
                    if eq and key.startswith("--"):
                        value = attached
                    else:
                        i += 1
                    if key in ("-c", "--command"):
                        command = value
                    elif key in ("-s", "--short-option"):
                        found += ["-" + ch for ch in value]
                    elif key in ("-l", "--long-option"):
                        found.append("--" + value)
                    elif key in ("-o", "--old-option"):
                        found.append("-" + value)
                    elif key in ("-w", "--wraps"):
                        wraps.append((command, value.split()[0] if value else ""))
                elif re.fullmatch(r"-[a-zA-Z]+", w):
                    takes = takes or "r" in w or "x" in w
                    if w[-1] in "cslonadwp" and len(w) > 2:   # e.g. -xc CMD, -fa ARGS
                        i += 1
                        if w[-1] == "c":
                            command = value
                        elif w[-1] == "s":
                            found += ["-" + ch for ch in value]
                        elif w[-1] == "l":
                            found.append("--" + value)
                        elif w[-1] == "o":
                            found.append("-" + value)
                elif w in ("--require-parameter", "--exclusive"):
                    takes = True
                elif not w.startswith("-") and command is None:
                    command = w
                i += 1
            if not command or not re.fullmatch(r"[A-Za-z0-9_.+-]+", command):
                continue
            commands.add(command)
            for option in found:
                if re.fullmatch(r"-{1,2}[A-Za-z0-9?@%#][\w.-]*", option):
                    add(command, option, takes, "fish")
    for command, target in wraps:
        if command and target:
            for (owner, option), row in list(options.items()):
                if owner == target and "fish" in row["src"]:
                    add(command, option, row["arg"], "fish")
    return commands, files


def from_debian():
    names = set()
    for path in ("/opt/contents-amd64.gz", "/opt/contents-all.gz"):
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                hit = re.match(r"(?:usr/)?(?:s?bin|games)/([^/\s]+)\s", line)
                if hit:
                    names.add(hit.group(1))
    return names


def main():
    names = installed()
    pages = from_man(names)
    from_help(names)
    builtins, keywords = from_bash()
    fish, fish_files = from_fish()
    debian = from_debian()
    release = re.search(r"^Date: (.*)$", open("/opt/Release").read(), flags=re.M).group(1)
    versions, _, _ = sh(["dpkg-query", "-W", "-f", "${Version}", "fish-common"])
    print(json.dumps({
        "meta": {"debian": open("/etc/debian_version").read().strip(), "debian_index_date": release,
                 "fish_common": versions, "man_pages_read": pages, "fish_files_read": fish_files},
        "installed": sorted(names - tooling()), "builtins": sorted(set(builtins)), "keywords": sorted(set(keywords)),
        "fish": sorted(fish), "debian": sorted(debian),
        "options": [[c, o, int(r["arg"]), ",".join(sorted(r["src"]))] for (c, o), r in sorted(options.items())],
    }))


if __name__ == "__main__":
    main()
