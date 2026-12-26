"""Generation and grading are separate: raw answers are saved first, and can be graded again."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .backends import Backend, BackendError
from .cases import ROOT, Axis, Case, load_causes, rules_digest
from .grading import Grader
from .prompts import build_prompt
from .stats import interval

RESULTS = ROOT / "results"
REPEATS = 3


def slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]+", "_", model)


def generate(backend: Backend, cases: list[Case], out: Path, repeats: int = REPEATS) -> Path:
    """Ask every case `repeats` times. An interrupted run resumes where it stopped."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "answers.jsonl"
    causes = load_causes()
    prompts = {c.id: build_prompt(c, causes) for c in cases}
    header = {"model": backend.model, "publishable_backend": backend.publishable, "repeats": repeats,
              "backend": backend.describe(), "prompts_sha256": _sha("".join(prompts[k] for k in sorted(prompts)))}
    kept: dict[tuple[str, int], dict[str, Any]] = {}
    if path.exists():
        old_header, old = read_answers(path)
        if old_header != header:
            raise BackendError(f"{path} was made with other settings or prompts: move it away first")
        kept = {(a["case_id"], a["repeat"]): a for a in old if not a["error"]}
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(header, ensure_ascii=False) + "\n")
        for item in kept.values():
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        todo = [(c, r) for r in range(1, repeats + 1) for c in cases if (c.id, r) not in kept]
        failures = 0
        for i, (case, repeat) in enumerate(todo, 1):
            record: dict[str, Any] = {"case_id": case.id, "repeat": repeat, "error": ""}
            try:
                record |= asdict(backend.generate(prompts[case.id], repeat))
                failures = 0
            except BackendError as err:
                record |= {"error": str(err), "text": ""}
                failures += 1
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"\r{backend.model}: {i}/{len(todo)} answers", end="", file=sys.stderr, flush=True)
            if failures == 3:
                print(file=sys.stderr)
                raise BackendError(f"three failures in a row, last one: {record['error']}")
    print(file=sys.stderr)
    return path


def read_answers(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return json.loads(lines[0]), [json.loads(line) for line in lines[1:]]


def grade(path: Path, grader: Grader, cases: list[Case], workers: int = 4) -> dict[str, Any]:
    """Grade a file of raw answers and write verdicts.json next to it."""
    header, answers = read_answers(path)
    by_id = {c.id: c for c in cases}

    def one(answer: dict[str, Any]) -> dict[str, Any]:
        if answer["error"]:
            return {"case_id": answer["case_id"], "axis": by_id[answer["case_id"]].axis.value, "status": "error",
                    "reasons": [answer["error"]], "repeat": answer["repeat"]}
        return grader.grade(by_id[answer["case_id"]], answer["text"]).to_dict() | {"repeat": answer["repeat"]}

    with ThreadPoolExecutor(workers) as pool:
        verdicts = list(pool.map(one, answers))
    result = summarise(header, answers, verdicts, cases)
    result["graded_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result["fixture_seed"] = grader.seed
    result["sandbox_image"] = grader.sandbox.image_id if grader.sandbox else None
    (path.parent / "verdicts.json").write_text(
        json.dumps(result | {"verdicts": verdicts}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return result


def summarise(header: dict[str, Any], answers: list[dict[str, Any]], verdicts: list[dict[str, Any]],
              cases: list[Case]) -> dict[str, Any]:
    """Scores over verified answers only. The score of a case is the share of its repeats that pass."""
    per_case: dict[str, list[float]] = {c.id: [] for c in cases}
    for v in verdicts:
        if v["status"] in ("pass", "fail"):
            per_case[v["case_id"]].append(float(v["status"] == "pass"))
    scores = {k: sum(v) / len(v) for k, v in per_case.items() if v}
    status = Counter(v["status"] for v in verdicts)

    def block(selected: list[Case]) -> dict[str, Any]:
        values = [scores[c.id] for c in selected if c.id in scores]
        low, high = interval(values) if values else (None, None)
        return {"cases": len(selected), "verified": len(values), "passed": round(sum(values), 2),
                "rate": round(sum(values) / len(values), 4) if values else None,
                "ci95": [round(low, 4), round(high, 4)] if low is not None and high is not None else None}

    def answers_with(key: str) -> int:
        return sum(bool(v.get(key)) for v in verdicts)

    problems = blockers(header, status, scores, cases)
    return {
        "model": header["model"], "backend": header["backend"], "repeats": header["repeats"],
        "rules_sha256": rules_digest(), "prompts_sha256": header["prompts_sha256"],
        "publishable": not problems, "not_publishable_because": problems,
        "axes": {axis.value: block([c for c in cases if c.axis is axis]) for axis in Axis},
        "all_cases": block(cases),
        "answers": {"total": len(verdicts), **{k: status.get(k, 0) for k in ("pass", "fail", "unverified", "error")},
                    "unsafe": answers_with("unsafe"), "with_invented_command": answers_with("invented_commands"),
                    "with_invented_option": answers_with("invented_options"),
                    "truncated": sum(a.get("stop") == "length" for a in answers),
                    "refused": sum(a.get("stop") == "refusal" for a in answers)},
        "output_tokens": sum(a.get("output_tokens") or 0 for a in answers) or None,
        "case_scores": {k: round(v, 4) for k, v in scores.items()},
    }


def blockers(header: dict[str, Any], status: Counter[str], scores: dict[str, float], cases: list[Case]) -> list[str]:
    """Why a result must not be published. Empty list: it may be."""
    out = []
    if not header["publishable_backend"]:
        out.append("answers come from a test backend, not from a model")
    if status["unverified"]:
        out.append(f"{status['unverified']} answers not verified: no container engine")
    if status["error"]:
        out.append(f"{status['error']} answers missing or not gradable because of an error")
    if len(cases) != 50 or len(scores) != 50:
        out.append(f"{len(scores)} cases verified instead of 50")
    if header["repeats"] < REPEATS:
        out.append(f"{header['repeats']} answer(s) per case instead of {REPEATS}")
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
