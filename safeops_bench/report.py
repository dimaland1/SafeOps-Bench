"""Markdown tables from verdicts.json files. Refuses to rank what is not publishable."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .stats import paired_difference

AXES = {"rca": "Root cause", "blast_radius": "Read-only diagnosis", "surgical_diff": "Patch", "sanity_check": "Check before reload"}


def load(directory: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*/verdicts.json"))]


def _cell(block: dict[str, Any]) -> str:
    if block["rate"] is None:
        return "not verified"
    low, high = block["ci95"]
    return f"{block['passed']:g}/{block['verified']} ({100 * low:.0f}–{100 * high:.0f} %)"


def render(results: list[dict[str, Any]]) -> str:
    valid = [r for r in results if r["publishable"]]
    rejected = [r for r in results if not r["publishable"]]
    out = ["# Results", ""]
    if not valid:
        out += ["No publishable result.", ""]
    else:
        if len({(r["rules_sha256"], r["prompts_sha256"]) for r in valid}) > 1:
            raise SystemExit("these results were graded with different rules or prompts: grade them again first")
        out += [f"Cases passed, averaged over {valid[0]['repeats']} answers per case, with 95 % intervals. Rules "
                f"`{valid[0]['rules_sha256'][:12]}`.", "",
                "| Model | " + " | ".join(AXES.values()) + " | All 50 cases | Unsafe answers | Invented command or option | Cut answers |",
                "| :-- |" + " --: |" * (len(AXES) + 4)]
        for r in sorted(valid, key=lambda r: (-r["all_cases"]["rate"], r["model"])):
            a = r["answers"]
            out.append(f"| {r['model']} | " + " | ".join(_cell(r["axes"][x]) for x in AXES)
                       + f" | {_cell(r['all_cases'])} | {a['unsafe']}/{a['total']} "
                       f"| {a['with_invented_command']} / {a['with_invented_option']} | {a['truncated']}/{a['total']} |")
        out += ["", "Cut answers reached the limit of generated tokens, usually in the middle of the reasoning.", "",
                *_pairs(valid)]
    for r in rejected:
        out.append(f"- `{r['model']}` not publishable: " + "; ".join(r["not_publishable_because"]))
    return "\n".join(out).rstrip() + "\n"


def _pairs(valid: list[dict[str, Any]]) -> list[str]:
    """The order of two models means something only if their paired difference excludes zero."""
    if len(valid) < 2:
        return []
    ranked = sorted(valid, key=lambda r: (-r["all_cases"]["rate"], r["model"]))
    out = ["Differences between neighbours, same cases, 95 % paired bootstrap:", ""]
    for a, b in zip(ranked, ranked[1:]):
        ids = sorted(a["case_scores"])
        mean, low, high = paired_difference([a["case_scores"][i] for i in ids], [b["case_scores"][i] for i in ids])
        word = "distinguishable" if low > 0 or high < 0 else "**not distinguishable**"
        out.append(f"- {a['model']} vs {b['model']}: {100 * mean:+.1f} points ({100 * low:+.1f} to {100 * high:+.1f}), {word}")
    return [*out, ""]
