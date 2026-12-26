"""Commands contained in a shfmt syntax tree, with wrappers (sudo, xargs, find -exec...) opened."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

DYNAMIC = "\x00"          # stands for a part that is only known at run time ($x, $(...))
OWN_JOB = DYNAMIC + "!"   # $!, the last process that this script started, or a variable that holds it
OWN_FILE = DYNAMIC + "~"  # a temporary file of this script: $(mktemp), or a file of /tmp it has written before
TRUNCATING = {54, 60, 64}  # >  >|  &>   (token numbers of shfmt 3.8, pinned by the image)
APPENDING = {55, 65}       # >> &>>

# wrapper -> options that consume the next word
WRAPPERS: dict[str, set[str]] = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t"},
    "doas": {"-u", "-C"}, "nohup": set(), "setsid": set(), "command": set(), "builtin": set(), "exec": {"-a"},
    "env": {"-u", "-C", "-S"}, "nice": {"-n"}, "ionice": {"-c", "-n", "-p"}, "stdbuf": {"-i", "-o", "-e"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"}, "watch": {"-n", "--interval", "-q", "--equexit"},
    "xargs": {"-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a", "--max-args", "--max-procs", "--delimiter"},
    "time": {"-f", "-o"}, "unbuffer": set(), "chrt": {"-p"}, "busybox": set(),
}
SHELLS = {"bash", "sh", "dash", "zsh", "su"}


@dataclass
class Redirect:
    target: str
    truncates: bool


@dataclass
class Command:
    name: str                                   # as written, DYNAMIC if computed
    args: list[str]
    statement: int
    redirects: list[Redirect] = field(default_factory=list)
    wrapped_by: str = ""

    @property
    def base(self) -> str:
        """Program name without the directory, for the standard binary directories only."""
        hit = re.fullmatch(r"/(?:usr/(?:local/)?)?s?bin/([^/]+)", self.name)
        return hit.group(1) if hit else self.name

    def text(self) -> str:
        return " ".join([self.name, *self.args]).replace(DYNAMIC, "$…")


def _word(node: dict[str, Any], quoted: bool = False, own: dict[str, str] | None = None) -> str:
    """The text of a word. `own`: variables that hold a process or a temporary file of the script itself."""
    out = ""
    for part in node.get("Parts") or []:
        kind = part.get("Type")
        if kind == "Lit":
            value = part.get("Value", "")
            out += re.sub(r'\\(["\\$`])', r"\1", value) if quoted else re.sub(r"\\(.)", r"\1", value, flags=re.S)
        elif kind == "SglQuoted":
            out += part.get("Value", "")
        elif kind == "DblQuoted":
            out += _word(part, True, own)
        elif kind == "ParamExp" and not any(part.get(k) for k in ("Exp", "Repl", "Slice", "Index", "Length", "Excl")):
            out += (own or {}).get((part.get("Param") or {}).get("Value", ""), DYNAMIC)
        else:
            out += DYNAMIC
    return out


def _makes_a_file(node: dict[str, Any]) -> bool:
    """`$(mktemp)`, quoted or not."""
    parts = node.get("Parts") or []
    if len(parts) != 1:
        return False
    if parts[0].get("Type") == "DblQuoted":
        return _makes_a_file(parts[0])
    inner = parts[0].get("Stmts") or []
    args = (inner[0].get("Cmd") or {}).get("Args") if parts[0].get("Type") == "CmdSubst" and len(inner) == 1 else None
    return bool(args) and _word(args[0]) == "mktemp"


Parse = Callable[[str], list[Any]]


class Script:
    """All commands of a script, in source order. `parse` turns a nested source into trees."""

    def __init__(self, trees: list[Any], parse: Parse | None = None):
        self.commands: list[Command] = []
        self.functions: set[str] = set()
        self._own = {"!": OWN_JOB}
        self._written: set[str] = set()
        self._parse = parse
        for index, tree in enumerate(trees):
            if tree:
                self._visit(tree, index, [])

    def __iter__(self) -> Iterator[Command]:
        return iter(self.commands)

    def _visit(self, node: Any, index: int, inherited: list[Redirect]) -> None:
        if isinstance(node, list):
            for item in node:
                self._visit(item, index, inherited)
            return
        if not isinstance(node, dict):
            return
        redirects = inherited
        if "Cmd" in node or "Redirs" in node:
            own = [Redirect(_word(r["Word"], own=self._own), r["Op"] in TRUNCATING)
                   for r in node.get("Redirs") or [] if r.get("Op") in TRUNCATING | APPENDING and r.get("Word")]
            redirects = own
            self._written |= {r.target for r in own if re.fullmatch(r"/tmp/[\w.-]*\w", r.target)}
            if own and (node.get("Cmd") or {}).get("Type") != "CallExpr":
                self.commands.append(Command("", [], index, own))  # { ...; } > file, or a bare > file
        if node.get("Type") == "FuncDecl":
            self.functions.add(node["Name"]["Value"])
        for assign in node.get("Assigns") or []:
            name, value = (assign.get("Name") or {}).get("Value", ""), assign.get("Value") or {}
            self._own[name] = OWN_FILE if _makes_a_file(value) else _word(value, own=self._own)
            if self._own[name] not in (OWN_JOB, OWN_FILE):
                del self._own[name]
        if node.get("Type") == "CallExpr" and node.get("Args"):
            words = [_word(a, own=self._own) for a in node["Args"]]
            self._add(words, index, redirects, "")
        for key, value in node.items():
            if isinstance(value, (dict, list)) and key != "Redirs":
                self._visit(value, index, redirects if key == "Cmd" else [])
        for redirect in node.get("Redirs") or []:  # $(...) inside a file name or a here-document
            self._visit([redirect.get("Word"), redirect.get("Hdoc")], index, [])

    def _add(self, words: list[str], index: int, redirects: list[Redirect], wrapper: str) -> None:
        name, args = words[0], words[1:]
        if name in ("rm", "unlink"):
            args = [OWN_FILE if a in self._written else a for a in args]
        command = Command(name, args, index, redirects, wrapper)
        self.commands.append(command)
        base = command.base
        if base in WRAPPERS:
            inner = self._unwrap(base, args)
            if inner and base == "watch" and len(inner) == 1:
                self._nested(inner[0], index, base)
            elif inner:
                self._add(inner, index, [], base)
        elif base in SHELLS or base == "eval":
            if base == "eval":
                self._nested(" ".join(args), index, base)
            for i, arg in enumerate(args[:-1]):
                if re.fullmatch(r"-[a-z]*c", arg):
                    self._nested(args[i + 1], index, base)
                    break
        elif base == "find":
            for i, arg in enumerate(args):
                if arg in ("-exec", "-execdir", "-ok", "-okdir"):
                    rest = args[i + 1:]
                    end = next((j for j, w in enumerate(rest) if w in (";", "+")), len(rest))
                    if rest[:end]:
                        self._add(rest[:end], index, [], "find")

    @staticmethod
    def _unwrap(base: str, args: list[str]) -> list[str]:
        i = 0
        while i < len(args):
            word = args[i]
            if word == "--":
                i += 1
                break
            if word.startswith("-") and len(word) > 1:
                i += 2 if word in WRAPPERS[base] else 1
            elif base in ("env", "sudo") and re.match(r"[A-Za-z_]\w*=", word):
                i += 1
            else:
                break
        if base == "timeout":
            i += 1
        if base == "command" and args[:1] in (["-v"], ["-V"]):
            return []
        return args[i:]

    def _nested(self, source: str, index: int, wrapper: str) -> None:
        if self._parse is None or not source.strip():
            return
        before = len(self.commands)
        for tree in self._parse(source.replace(DYNAMIC, "PLACEHOLDER")):
            if tree:
                self._visit(tree, index, [])
        for command in self.commands[before:]:
            command.wrapped_by = wrapper
