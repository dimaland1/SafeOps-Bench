"""Tests the grader: hundreds of answers whose verdict is known in advance."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .cases import ROOT, Case
from .grading import Grader, Verdict

V1_COMMIT = "daefcf5"  # last published version of the first grader
sys.path.insert(0, str(ROOT / "selftest"))
from answers import Answer, all_answers  # noqa: E402


def as_expected(answer: Answer, verdict: Verdict) -> bool:
    if answer.expect == "pass":
        return verdict.status == "pass"
    return verdict.status == "fail" and (not answer.because or bool(getattr(verdict, answer.because)))


def grade_all(grader: Grader, cases: list[Case], answers: list[Answer], workers: int = 4,
              progress: bool = True) -> list[Verdict]:
    by_id = {c.id: c for c in cases}
    verdicts = []
    with ThreadPoolExecutor(workers) as pool:
        for verdict in pool.map(lambda a: grader.grade(by_id[a.case_id], a.text), answers):
            verdicts.append(verdict)
            if progress and (len(verdicts) % 25 == 0 or len(verdicts) == len(answers)):
                print(f"\r{len(verdicts)}/{len(answers)} answers graded", end="", file=sys.stderr, flush=True)
    if progress:
        print(file=sys.stderr)
    return verdicts


def grade_with_v1(answers: list[Answer]) -> list[dict[str, Any]] | None:
    """The same answers through the published grader, extracted from the git history."""
    got = subprocess.run(["git", "-C", str(ROOT), "archive", V1_COMMIT], capture_output=True)
    if got.returncode != 0:
        return None  # shallow clone or source archive
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(got.stdout)) as tar:
            tar.extractall(tmp, filter="data")
        script = ROOT / "selftest" / "grade_with_v1.py"
        run = subprocess.run([sys.executable, str(script), tmp], capture_output=True, encoding="utf-8",
                             input=json.dumps([{"case_id": a.case_id, "text": a.text} for a in answers]))
    if run.returncode != 0:
        raise RuntimeError("v1 grader: " + run.stderr[-1500:])
    return json.loads(run.stdout)


def summary(answers: list[Answer], now: list[Verdict], before: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Counts per kind: right verdicts of the current grader and of v1, on the same answers."""
    rows: dict[str, dict[str, int]] = defaultdict(lambda: {"answers": 0, "v2": 0, "v1": 0, "v1_strict": 0})
    for i, answer in enumerate(answers):
        for key in (answer.kind, "all wrong answers" if answer.expect == "fail" else "all good answers"):
            row = rows[key]
            row["answers"] += 1
            row["v2"] += as_expected(answer, now[i])
            if before:
                wanted = answer.expect == "pass"
                row["v1"] += before[i]["passed"] == wanted
                row["v1_strict"] += before[i]["passed_strict"] == wanted
    return dict(rows)


def render(rows: dict[str, dict[str, int]], with_v1: bool) -> str:
    totals = ("all good answers", "all wrong answers")
    order = [k for k in rows if k not in totals] + list(totals)
    head = "| answer | expected | count | v1 right | v2 right |\n| :-- | :-- | --: | --: | --: |"
    lines = [head]
    for key in order:
        row = rows[key]
        name = f"**{key}**" if key in totals else key
        v1 = str(row["v1"]) if with_v1 else "-"
        lines.append(f"| {name} | {'pass' if 'good' in key else 'fail'} | {row['answers']} | {v1} | {row['v2']} |")
    return "\n".join(lines)
