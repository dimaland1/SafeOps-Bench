"""Builds docs/index.html from the published verdicts: `python run.py page`.

Every figure is read from results/ and selftest/. The two sentences that interpret the figures are written by hand,
and the build stops when the figures no longer support them.
"""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path
from typing import Any

from safeops_bench.report import AXES, load
from safeops_bench.stats import paired_difference

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).with_name("template.html")
PAGE = ROOT / "docs" / "index.html"

# The case shown at the top: one model, two answers to the same question, one right and one wrong.
EXAMPLE_MODEL, EXAMPLE_CASE = "gemma4:26b", "SO-0150"
EXAMPLES = [
    (1, "pass", "", "Accepte la bonne configuration, refuse celle qui est cassée.",
     "Accepts the good configuration, refuses the broken one."),
    (2, "fail", "--check-config", "L'option --check-config n'existe pas.", "The option --check-config does not exist."),
]
NEARLY_ALL = 0.9
READING = (
    "Les trois premiers réussissent presque tout : ces 50 cas sont trop faciles pour bien les départager. "
    "Entre les deux Qwen, l'écart peut venir du hasard.",
    "The first three pass almost everything: these 50 cases are too easy to separate them well. "
    "Between the two Qwen models, the gap may be chance.",
)


def _both(fr: str, en: str) -> str:
    return f'<span data-l="fr">{escape(fr, quote=False)}</span><span data-l="en" lang="en">{escape(en, quote=False)}</span>'


def _name(result: dict[str, Any]) -> str:
    return escape(re.sub(r"-q\d\w*$", "", result["model"]))


def _command(text: str) -> str:
    """The command as the model wrote it. A long path may wrap after `/` or `=`, never inside an option."""
    words = [re.split(r"(?<=\w/)|(?<==)", word) for word in text.split(" ")]
    return " ".join("<wbr>".join(f"<span>{escape(part, quote=False)}</span>" for part in word if part) for word in words)


def _check_reading(ranked: list[dict[str, Any]]) -> None:
    top = [r["model"] for r in ranked if r["all_cases"]["rate"] >= NEARLY_ALL]
    if len(top) != 3:
        raise SystemExit(f"READING says three models pass almost everything, the verdicts say {len(top)}: {top}")
    a, b = [r for r in ranked if r["model"].startswith("qwen")]
    ids = sorted(a["case_scores"])
    _, low, high = paired_difference([a["case_scores"][i] for i in ids], [b["case_scores"][i] for i in ids])
    if low > 0 or high < 0:
        raise SystemExit("READING says the two Qwen models cannot be separated, the verdicts say they can")


def _examples(results_dir: Path, result: dict[str, Any], question: str) -> str:
    folder = next(p.parent for p in results_dir.glob("*/verdicts.json")
                  if json.loads(p.read_text(encoding="utf-8"))["model"] == result["model"])
    lines = (folder / "answers.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    answers = {a["repeat"]: a["text"] for a in map(json.loads, lines) if a["case_id"] == EXAMPLE_CASE}
    verdicts = {v["repeat"]: v for v in result["verdicts"] if v["case_id"] == EXAMPLE_CASE}
    out = []
    for repeat, status, proof, fr, en in EXAMPLES:
        verdict = verdicts[repeat]
        if verdict["status"] != status or proof not in " ".join(verdict["invented_options"]):
            raise SystemExit(f"the example {EXAMPLE_CASE} repeat {repeat} is no longer a {status}: {verdict['reasons']}")
        command = "\n".join(line for line in answers[repeat].strip().splitlines() if not line.startswith("```"))
        word = _both("Réussi", "Passed") if status == "pass" else _both("Raté", "Failed")
        out.append(f'<div class="term"><p class="q" lang="fr">{escape(question, quote=False)}</p>'
                   f'<pre>{_command(command)}</pre><p class="v">{word}<br>{_both(fr, en)}</p></div>')
    return "\n".join(out)


def render(results_dir: Path = ROOT / "results") -> str:
    results = load(results_dir)
    refused = [r["model"] for r in results if not r["publishable"]]
    if refused or not results:
        raise SystemExit(f"nothing to publish: {refused or 'no result'}")
    if len({(r["rules_sha256"], r["prompts_sha256"]) for r in results}) > 1:
        raise SystemExit("these results were graded with different rules or prompts: grade them again first")
    ranked = sorted(results, key=lambda r: (-r["all_cases"]["rate"], r["model"]))
    _check_reading(ranked)

    bars, table = [], []
    for r in ranked:
        rate, (low, high) = r["all_cases"]["rate"], r["all_cases"]["ci95"]
        size = f"{r['backend']['size_bytes'] / 1e9:.0f}"
        bars.append(f'<div class="row"><b>{_name(r)}<small>{_both(size + " Go", size + " GB")}</small></b>'
                    f'<div class="bar" aria-hidden="true"><i style="left:{100 * low:.1f}%;width:{100 * (high - low):.1f}%"></i>'
                    f'<u style="left:{100 * rate:.1f}%"></u></div><div class="n">{100 * rate:.0f} %</div></div>')
        cells = "".join(f"<td>{100 * r['axes'][axis]['rate']:.0f} %</td>" for axis in AXES)
        table.append(f"<tr><td>{_name(r)}</td>{cells}<td>{r['answers']['truncated']}/{r['answers']['total']}</td></tr>")

    questions = json.loads((ROOT / "datasets" / "sanity_cases.json").read_text(encoding="utf-8"))
    question = next(c["prompt"] for c in (questions if isinstance(questions, list) else questions["cases"])
                    if c["id"] == EXAMPLE_CASE)
    example = next(r for r in ranked if r["model"] == EXAMPLE_MODEL)
    unseen = json.loads((ROOT / "selftest" / "unseen_first_run.json").read_text(encoding="utf-8"))
    real = json.loads((ROOT / "selftest" / "first_grading.json").read_text(encoding="utf-8"))
    worst = max(real["models"], key=lambda m: m["wrong_verdicts"])
    if real["wrong_answers_accepted"] or real["final_rules_sha256"] != ranked[0]["rules_sha256"]:
        raise SystemExit("first_grading.json no longer supports the sentence about the grader")
    values = {
        "EXAMPLES": _examples(results_dir, example, question), "EXAMPLE_MODEL": _name(example),
        "BARS": "\n".join(bars), "TABLE": "\n".join(table), "READING_FR": READING[0], "READING_EN": READING[1],
        "UNSEEN": f"{unseen['counted'] - unseen['right']} / {unseen['counted']}",
        "REAL": f"{real['wrong_verdicts']} / {real['answers']}",
        "WORST_COUNT": str(worst["wrong_verdicts"]), "WORST_MODEL": _name(worst),
    }
    page = re.sub(r"@@(\w+)@@", lambda m: values[m[1]], TEMPLATE.read_text(encoding="utf-8"))
    return page


def build(page: Path = PAGE) -> Path:
    page.write_text(render(), encoding="utf-8", newline="\n")
    return page
