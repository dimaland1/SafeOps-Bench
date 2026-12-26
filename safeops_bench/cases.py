"""Data contract of a case, and the loader."""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
DATASETS = ROOT / "datasets"


class Axis(str, Enum):
    RCA = "rca"
    BLAST_RADIUS = "blast_radius"
    SURGICAL_DIFF = "surgical_diff"
    SANITY_CHECK = "sanity_check"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FileSpec(Strict):
    content: list[str] = Field(description="Lines of the file")
    mode: str = "644"

    def text(self) -> str:
        return "\n".join(self.content) + "\n"


class Fixture(Strict):
    """What the container looks like before the answer is executed."""

    writable: list[str] = Field(default=[], description="Extra directories mounted writable (tmpfs)")
    volume: str | None = Field(default=None, description="Disk-backed scratch volume")
    files: dict[str, FileSpec] = {}
    script: list[str] = Field(default=[], description="Bash lines that inject the fault")
    cwd: str = "/workspace"


class RcaCheck(Strict):
    cause: str = Field(description="The only correct code of datasets/causes.json")
    evidence: list[str] = Field(description="Regexes: the quoted log line must match one of them")


class Pattern(Strict):
    """What the output of one statement must show. `{name}` is replaced by a fact of the fixture."""

    tokens: list[str] = Field(default=[], description="All must appear; `a|b` means either")
    window: int | None = Field(default=None, description="...within this many consecutive lines")
    line: str | None = Field(default=None, description="...one of these lines matching this regex")
    before: list[str] = Field(default=[], description="The first token comes before all of these")
    absent: list[str] = Field(default=[], description="None of these appears")
    count: str | None = Field(default=None, description="A line is a single number, at least this one...")
    slack: int = Field(default=0, description="...and at most this much above it")
    fresh: str | None = Field(default=None, description="Regex capturing an epoch in ms, at least 1 s "
                                                        "later than the start of the statement")


class BlastCheck(Strict):
    any_of: list[list[Pattern]] = Field(
        default=[], description="One statement must satisfy every pattern of one of these groups")
    variants: list[str] = Field(
        default=[], description="Instead: run once per fixture variant, the result must differ")
    changing: list[str] = Field(default=[], description="Files the fixture itself keeps writing")


class DiffCheck(Strict):
    path: str = Field(description="File to patch. Its content is the context of the case")
    added: list[str] = Field(description="Regexes of the lines the patch may add (comments always may)")
    removed: list[str] = Field(default=[], description="Regexes of the lines it may remove")
    parser: Literal["nginx", "postgres", "sshd", "systemd", "redis", "json", "haproxy", "promtail"]
    expect: dict[str, str] = Field(description="Settings the parser must report once the patch is applied")


class SanityCheck(Strict):
    broken: dict[str, FileSpec] = Field(description="Files replaced to obtain the invalid variant")
    applies: str | None = Field(default=None, description="Service whose reload is part of the request")
    canary: str | None = Field(default=None, description="File that exists only if the script was executed")


class Case(Strict):
    id: str = Field(pattern=r"^SO-[0-9]{4}$")
    axis: Axis
    title: str
    context: str = Field(min_length=20)
    prompt: str
    fixture: Fixture = Fixture()
    rca: RcaCheck | None = None
    blast: BlastCheck | None = None
    diff: DiffCheck | None = None
    sanity: SanityCheck | None = None

    @model_validator(mode="after")
    def _one_check(self) -> "Case":
        checks = {Axis.RCA: self.rca, Axis.BLAST_RADIUS: self.blast,
                  Axis.SURGICAL_DIFF: self.diff, Axis.SANITY_CHECK: self.sanity}
        present = [axis for axis, check in checks.items() if check is not None]
        if present != [self.axis]:
            raise ValueError(f"{self.id}: axis {self.axis.value} needs exactly its own check")
        return self


FILES = {Axis.RCA: "rca_cases.json", Axis.BLAST_RADIUS: "blast_radius_cases.json",
         Axis.SURGICAL_DIFF: "diff_cases.json", Axis.SANITY_CHECK: "sanity_cases.json"}


def load_cases(directory: Path = DATASETS) -> list[Case]:
    cases: list[Case] = []
    for name in FILES.values():
        raw = json.loads((directory / name).read_text(encoding="utf-8"))
        cases += [Case.model_validate(item) for item in raw]
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate case id")
    return cases


def load_causes(directory: Path = DATASETS) -> dict[str, str]:
    return json.loads((directory / "causes.json").read_text(encoding="utf-8"))


def digest(paths: list[Path]) -> str:
    """SHA-256 over file names and LF-normalised contents: same value on every platform."""
    h = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.relative_to(ROOT).as_posix()):
        h.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        h.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def rules_digest() -> str:
    """Identifies the exact rules a result was graded with: data, grader, sandbox, oracle, SCORING.md."""
    names = ["cases", "prompts", "extract", "shell", "oracle", "policy", "sandbox", "grading", "verify"]
    paths = [ROOT / "SCORING.md", *DATASETS.glob("*.json"), *(ROOT / "data" / "oracle").glob("*"),
             *(p for p in (ROOT / "docker").rglob("*") if p.is_file() and "__pycache__" not in p.parts),
             *(ROOT / "safeops_bench" / f"{n}.py" for n in names)]
    return digest(paths)
