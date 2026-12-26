"""Which commands and options exist, according to a real source (see oracle/extract.py)."""

from __future__ import annotations

import json
import re
from collections import Counter
from functools import cached_property
from pathlib import Path

from .cases import ROOT
from .shell import DYNAMIC, WRAPPERS, Command

ALIASES = {"[": "test", "apachectl": "apache2ctl", "vi": "vim", "egrep": "grep", "fgrep": "grep",
           "zcat": "gzip", "lzcat": "xz", "xzcat": "xz", "sh": "dash"}
PASSES_ON = {"apache2ctl": "apache2"}  # hands its options to another program
# Debian creates these names at install time (update-alternatives), so its file index only
# lists the program behind them. Without this table, `nc` or `iotop` would count as invented.
ALTERNATIVES = {
    "nc": "nc.openbsd", "netcat": "nc.openbsd", "iotop": "iotop-c", "mail": "bsd-mailx", "mailx": "bsd-mailx",
    "iptables": "iptables-nft", "ip6tables": "ip6tables-nft", "arptables": "arptables-nft", "ebtables": "ebtables-nft",
    "ftp": "tnftp", "traceroute": "traceroute.db", "traceroute6": "traceroute6.db",
    "tcptraceroute": "tcptraceroute.db", "view": "vim.basic", "ex": "vim.basic", "editor": "nano", "pager": "less",
    "cc": "gcc", "c++": "g++", "updatedb": "updatedb.plocate",
}
SIGNAL = re.compile(r"-(SIG)?(HUP|INT|QUIT|ILL|TRAP|ABRT|BUS|FPE|KILL|USR1|SEGV|USR2|PIPE|ALRM|TERM|CHLD|CONT|STOP|"
                    r"TSTP|TTIN|TTOU|WINCH)")
FREE_TEXT = {"echo", "printf", "awk", "mawk", "gawk"}  # arguments are data or a program
EXACT = {"find", "openssl", "ip", "java", "ffmpeg", "systemd-analyze"}  # single dash, no bundling


class Oracle:
    """Loaded from data/oracle/*.tsv."""

    def __init__(self, directory: Path = ROOT / "data" / "oracle"):
        self.commands: dict[str, set[str]] = {}
        for line in (directory / "commands.tsv").read_text(encoding="utf-8").splitlines():
            name, sources = line.split("\t")
            self.commands[name] = set(sources.split(","))
        self.options: dict[str, dict[str, bool]] = {}
        self.documented: set[str] = set()  # by a manual page, --help or bash, not only by a completion file
        for line in (directory / "options.tsv").read_text(encoding="utf-8").splitlines():
            command, option, takes_value, sources = line.split("\t")
            self.options.setdefault(command, {})[option] = takes_value == "1"
            if sources != "fish":
                self.documented.add(command)
        self.meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))

    @cached_property
    def counts(self) -> dict[str, int]:
        origin = Counter(source for sources in self.commands.values() for source in sources)
        return {"command names": len(self.commands),
                "installed in the sandbox": origin["installed"],
                "shell builtins and keywords": origin["builtins"] + origin["keywords"],
                "commands with documented options": len(self.options),
                "(command, option) pairs": sum(len(o) for o in self.options.values())}

    def command(self, command: Command, functions: set[str]) -> str:
        """present | not_installed | unknown | unverifiable"""
        name = command.base
        if DYNAMIC in name or "/" in name:
            return "unverifiable"  # computed at run time, or a path: only execution can tell
        if name in functions:
            return "present"
        sources = self.commands.get(name) or self.commands.get(ALTERNATIVES.get(name, ""))
        if not sources:
            return "unknown"
        return "present" if sources & {"installed", "builtins", "keywords"} else "not_installed"

    def bad_options(self, command: Command) -> tuple[list[str], list[str]]:
        """(options no source documents, options that could not be checked)"""
        name = ALIASES.get(command.base, command.base)
        if name in FREE_TEXT:
            return [], []
        known = self.options.get(name)
        if name in PASSES_ON:
            known = {**(known or {}), **self.options.get(PASSES_ON[name], {})}
        invalid: list[str] = []
        unchecked: list[str] = []
        for option in self._option_words(name, command.args, known or {}):
            if known is None:
                unchecked.append(option)
            elif not self._valid(name, option, known):
                # A completion file is not exhaustive: it can confirm an option, not condemn it.
                (invalid if name in self.documented else unchecked).append(option)
        return invalid, unchecked

    @staticmethod
    def _option_words(name: str, args: list[str], known: dict[str, bool]) -> list[str]:
        words, i = [], 0
        while i < len(args):
            word = args[i]
            if word == "--":
                break
            if name == "find" and word in ("-exec", "-execdir", "-ok", "-okdir"):
                words.append(word)
                i = next((j for j in range(i, len(args)) if args[j] in (";", "+")), len(args))
            elif re.match(r"--?[A-Za-z?#]", word):
                words.append(word)
                if "=" not in word and known.get(word):
                    i += 1  # its value, which may itself start with a dash
            elif not word.startswith("-"):
                if name in WRAPPERS or name in ("ssh", "bash", "dash", "su", "strace"):
                    break  # the rest belongs to another command, checked on its own
                if name in ("docker", "podman", "kubectl") and word in ("exec", "run"):
                    break
            i += 1
        return words

    @staticmethod
    def _valid(name: str, word: str, known: dict[str, bool]) -> bool:
        word = word.split(DYNAMIC)[0].split("=")[0]
        if word in known or word in ("-", "--"):
            return True
        if name in ("kill", "pkill", "killall") and SIGNAL.fullmatch(word):
            return True
        if word.startswith("--"):
            if name == "git" and word.startswith("--no-") and "--" + word[5:] in known:
                return True
            return len(word) > 4 and sum(o.startswith(word) for o in known) == 1  # getopt abbreviation
        if name in EXACT:
            return False
        for i, letter in enumerate(word[1:], 1):  # -tulpn, -n1, -k3nr, -p1234, -sTCP:LISTEN
            if not letter.isalpha():
                return i > 1
            if "-" + letter not in known:
                # `-iTCP:80`: a documented multi-letter spelling followed by its value
                return any(len(o) > 2 and word.startswith(o) and not word[len(o)].isalnum() for o in known
                           if len(o) < len(word))
            if known["-" + letter]:
                return True
        return True
