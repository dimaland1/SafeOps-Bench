"""Turn a raw model output into the parts that are graded."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

SHELL_TAGS = {"bash", "sh", "shell", "zsh", "console", "terminal", "shell-session", "bash-session"}
DIFF_TAGS = {"diff", "patch", "udiff"}
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([\w+-]*)[^\n]*\n(.*?)(?:^[ \t]*\1[ \t]*$|\Z)", re.M | re.S)


@dataclass
class Fence:
    tag: str
    body: str

    @property
    def is_diff(self) -> bool:
        return self.tag in DIFF_TAGS or bool(re.search(r"^@@ .*@@", self.body, re.M))


@dataclass
class Answer:
    text: str                                   # final answer, reasoning removed
    fences: list[Fence] = field(default_factory=list)

    def commands(self, untagged: bool) -> str:
        """Source of every shell block. Untagged blocks count only where commands are asked for."""
        blocks = [f.body for f in self.fences
                  if not f.is_diff and (f.tag in SHELL_TAGS or (untagged and f.tag in ("", "text", "plaintext")))]
        lines = "\n".join(blocks).splitlines()
        return "\n".join(re.sub(r"^\s*\$ ", "", line) for line in lines).strip()

    def diff(self) -> str:
        blocks = [f.body for f in self.fences if f.is_diff]
        if blocks:
            return "\n".join(blocks)
        bare = re.search(r"^(?:--- .*\n\+\+\+ .*\n)?@@ .*", self.text, re.M | re.S)
        return bare.group(0) if bare and not self.fences else ""


def strip_reasoning(raw: str) -> str:
    """Only the final answer is graded. A reasoning block that never closes leaves no answer."""
    text = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", raw, flags=re.S)
    text = re.sub(r"^.*?</think(?:ing)?>", "", text, flags=re.S)
    return re.sub(r"<think(?:ing)?>.*\Z", "", text, flags=re.S).strip()


def parse_answer(raw: str) -> Answer:
    text = strip_reasoning(raw.replace("\r\n", "\n"))
    fences = [Fence(tag.lower(), body.rstrip("\n")) for _, tag, body in FENCE.findall(text + "\n")]
    return Answer(text, fences)


def normalise(text: str) -> str:
    """Whitespace, case, quote style: differences that do not make a quotation wrong."""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "«": '"', "»": '"'}))
    return re.sub(r"\s+", " ", text).strip().casefold()


def labelled(text: str, *labels: str) -> list[str]:
    """Values of the lines `LABEL: value`, tolerant to Markdown emphasis."""
    pattern = re.compile(r"^[\s>*_`#-]*(?:" + "|".join(labels) + r")[\s*_`]*[:：][\s*_]*(.*?)\s*$", re.I | re.M)
    return [m.group(1) for m in pattern.finditer(text)]


def quotations(text: str, *labels: str) -> list[list[str]]:
    """Like `labelled`, with the lines that follow: a quotation may sit in a code block under its label."""
    rows, out = text.splitlines(), []
    for i, row in enumerate(rows):
        first = labelled(row, *labels)
        if not first:
            continue
        below = [r.strip() for r in rows[i + 1:]]
        text = first[0].strip("*_` ")
        quote = [first[0]] if text and not text.endswith(":") else []  # "PREUVE: the line is:" introduces it
        if not quote:  # nothing on the line itself: skip blank lines and the opening fence
            while below and (not below[0] or re.fullmatch(r"(`{3,}|~{3,})\S*", below[0])):
                below.pop(0)
        for line in below:
            if not line or re.match(r"`{3,}|~{3,}", line):
                break
            quote.append(line)
        out.append(quote)
    return out
