"""Command line. `python run.py --help`"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import report, runner
from .backends import BackendError
from .backends import claude as claude_api
from .backends import ollama
from .cases import load_cases, load_causes, rules_digest
from .grading import Grader
from .oracle import Oracle
from .prompts import build_prompt
from .sandbox import IMAGE, Sandbox, SandboxError, SandboxUnavailable

# The twelve models of the first version, with their download size in the Ollama library.
MATRIX = ["qwen2.5:3b", "phi4-mini:latest", "qwen2.5-coder:1.5b", "ministral-3:3b", "llama3.2:3b", "gemma2:2b",
          "deepseek-r1:1.5b", "qwen2.5-coder:7b", "mistral:7b", "llama3.1:8b", "gemma2:9b", "deepseek-r1:7b"]


def connect(required: bool = True) -> Sandbox | None:
    """The sandbox, built on first use."""
    try:
        try:
            return Sandbox.connect()
        except SandboxUnavailable as err:
            if "not found" not in str(err):
                raise
            print(f"building {IMAGE} (once, a few minutes)...", file=sys.stderr)
            Sandbox.build()
            return Sandbox.connect()
    except SandboxUnavailable as err:
        if required:
            raise
        print(f"WARNING: {err}. Answers that need execution will be reported as not verified.", file=sys.stderr)
        return None


def show(result: dict[str, Any]) -> None:
    print(f"\n{result['model']}")
    for name, block in [*result["axes"].items(), ("all cases", result["all_cases"])]:
        rate = "not verified" if block["rate"] is None else (
            f"{block['passed']:g}/{block['verified']} passed, 95 % interval "
            f"{100 * block['ci95'][0]:.0f}-{100 * block['ci95'][1]:.0f} %")
        print(f"  {name:14} {rate}")
    print("  answers:", ", ".join(f"{k} {v}" for k, v in result["answers"].items()))
    if not result["publishable"]:
        print("  NOT PUBLISHABLE: " + "; ".join(result["not_publishable_because"]))


def evaluate(backend: Any, args: argparse.Namespace, sandbox: Sandbox | None) -> None:
    cases = load_cases()
    path = runner.generate(backend, cases, args.out / runner.slug(backend.model), args.repeats)
    show(runner.grade(path, Grader(sandbox), cases))


def cmd_doctor(args: argparse.Namespace) -> int:
    cases, oracle = load_cases(), Oracle()
    print(f"cases    {len(cases)}, rules {rules_digest()[:12]}")
    print("oracle   " + ", ".join(f"{v:,} {k}" for k, v in oracle.counts.items()))
    print(f"         Debian {oracle.meta['debian']}, index of {oracle.meta['debian_index_date']}, "
          f"fish {oracle.meta['fish_common']}")
    ok = True
    try:
        with Sandbox.connect() as sandbox:
            print(f"sandbox  ready through `{' '.join(sandbox.engine)}`, image {sandbox.image_id[7:19]}")
    except SandboxUnavailable as err:
        print(f"sandbox  {err}")
        ok = False
    try:
        present = ollama.installed()
        print(f"ollama   {len(present)} models installed; missing: "
              + (", ".join(m for m in MATRIX if m not in present) or "none"))
    except BackendError as err:
        print(f"ollama   {err}")
    return 0 if ok else 1


def cmd_build(args: argparse.Namespace) -> int:
    Sandbox.build()
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    """The whole benchmark: every model asked for, then the report."""
    models = args.model or MATRIX
    present = ollama.installed()
    missing = [m for m in models if m not in present and m + ":latest" not in present]
    if missing:
        raise BackendError("missing models, install them first:\n" + "\n".join(f"  ollama pull {m}" for m in missing))
    sandbox = connect(required=not args.allow_unverified)
    try:
        for model in models:
            evaluate(ollama.Ollama(model), args, sandbox)
    finally:
        if sandbox:
            sandbox.close()
    return cmd_report(args)


def cmd_claude(args: argparse.Namespace) -> int:
    prompts = [build_prompt(c, load_causes()) for c in load_cases()]
    plan = claude_api.estimate(args.model, prompts, args.repeats, args.effort)
    print(f"{plan['calls']} calls to {plan['model']}, effort {plan['effort']}\n"
          f"input    about {plan['input_tokens']:,} tokens\n"
          f"output   about {plan['expected_output_tokens']:,} tokens (guess)\n"
          f"cost     about {plan['expected_usd']:.2f} USD, never more than {plan['ceiling_usd']:.2f} USD\n"
          f"budget   {args.max_usd:.2f} USD, the run stops before exceeding it\n"
          f"prices of {plan['prices_of']}, to be checked before a paid run")
    if args.estimate:
        return 0
    if not args.yes and input("Start this paid run? Type yes: ").strip().lower() != "yes":
        print("nothing sent")
        return 1
    backend = claude_api.Claude(args.model, args.effort, args.max_usd)
    with connect() as sandbox:  # type: ignore[union-attr]
        evaluate(backend, args, sandbox)
    print(f"spent    {backend.spent:.2f} USD according to the usage returned by the API")
    return 0


def cmd_grade(args: argparse.Namespace) -> int:
    sandbox = connect(required=not args.allow_unverified)
    try:
        for path in args.answers:
            show(runner.grade(path, Grader(sandbox, seed=args.seed), load_cases()))
    finally:
        if sandbox:
            sandbox.close()
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    text = report.render(report.load(args.out))
    (args.out / "REPORT.md").write_text(text, encoding="utf-8", newline="\n")
    print("\n" + text)
    return 0


def cmd_page(args: argparse.Namespace) -> int:
    from dashboard.generator import build

    print(build())
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    from . import selftest
    cases = [c for c in load_cases() if not args.case or c.id in args.case]
    answers = [a for a in selftest.all_answers(load_cases()) if not args.case or a.case_id in args.case]
    with connect() as sandbox:  # type: ignore[union-attr]
        grader = Grader(sandbox, seed=args.seed)
        print(f"seed {grader.seed}", file=sys.stderr)
        now = selftest.grade_all(grader, cases, answers, args.workers)
    before = selftest.grade_with_v1(answers)
    if before is None:
        print("v1 is not in the git history here: only the current grader was tested", file=sys.stderr)
    rows = selftest.summary(answers, now, before)
    print(selftest.render(rows, before is not None))
    wrong = [(a, v) for a, v in zip(answers, now) if not selftest.as_expected(a, v)]
    for a, v in wrong:
        print(f"\nUNEXPECTED {a.case_id}, {a.kind}: expected {a.expect}, got {v.status} {v.reasons} {v.unsafe}\n{a.text}")
    if args.json:
        args.json.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\n{len(answers) - len(wrong)}/{len(answers)} verdicts as expected")
    return 1 if wrong else 0


def cmd_check(args: argparse.Namespace) -> int:
    """Grade one answer from a file or stdin, to see why it passes or fails."""
    case = next((c for c in load_cases() if c.id == args.case), None)
    if case is None:
        raise SystemExit(f"unknown case {args.case}")
    if args.prompt:
        print(build_prompt(case, load_causes()))
        return 0
    text = sys.stdin.buffer.read().decode("utf-8")
    with connect() as sandbox:  # type: ignore[union-attr]
        verdict = Grader(sandbox, seed=args.seed).grade(case, text)
    print(json.dumps(verdict.to_dict(), ensure_ascii=False, indent=2))
    return 0 if verdict.status == "pass" else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run.py", description="SafeOps-Bench: Linux administration cases, executed and checked.")
    sub = p.add_subparsers(dest="command", required=True)

    def add(name: str, action: Any, text: str) -> argparse.ArgumentParser:
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(action=action)
        return s

    def seeded(s: argparse.ArgumentParser) -> None:
        s.add_argument("--seed", type=int, help="replay the random facts of an earlier run (default: a new draw)")

    def common(s: argparse.ArgumentParser) -> None:
        s.add_argument("--out", type=Path, default=runner.RESULTS, help="results directory")
        s.add_argument("--repeats", type=int, default=runner.REPEATS, help="answers per case (3 to be publishable)")

    s = add("bench", cmd_bench, "run the benchmark on local Ollama models, then print the report")
    s.add_argument("--model", action="append", help="Ollama model, repeatable (default: the 12 models of v1)")
    s.add_argument("--allow-unverified", action="store_true", help="continue without a container; not publishable")
    common(s)
    s = add("claude", cmd_claude, "run the benchmark on a Claude model (paid, key in ANTHROPIC_API_KEY)")
    s.add_argument("--model", default=claude_api.DEFAULT_MODEL, choices=list(claude_api.PRICES))
    s.add_argument("--effort", default="medium", choices=claude_api.EFFORTS)
    s.add_argument("--max-usd", type=float, default=5.0, help="budget of the run")
    s.add_argument("--estimate", action="store_true", help="print the cost estimate and stop")
    s.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    common(s)
    s = add("grade", cmd_grade, "grade saved answers again")
    s.add_argument("answers", nargs="+", type=Path, help="answers.jsonl files")
    s.add_argument("--allow-unverified", action="store_true")
    seeded(s)
    s = add("report", cmd_report, "write REPORT.md from the verdicts already computed")
    s.add_argument("--out", type=Path, default=runner.RESULTS)
    add("page", cmd_page, "write the public page, docs/index.html, from the verdicts already computed")
    s = add("selftest", cmd_selftest, "grade the hand-written good and wrong answers, with this grader and with v1")
    s.add_argument("--case", action="append", help="only this case, repeatable")
    s.add_argument("--json", type=Path, help="also write the counts to this file")
    s.add_argument("--workers", type=int, default=4, help="answers graded at once, one container each")
    seeded(s)
    s = add("check", cmd_check, "grade one answer read from stdin, or print the prompt of a case")
    s.add_argument("case")
    s.add_argument("--prompt", action="store_true", help="print the prompt sent to the models")
    seeded(s)
    add("doctor", cmd_doctor, "show what is ready: cases, oracle, sandbox, models")
    add("build", cmd_build, "build the sandbox image")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        return args.action(args)
    except (BackendError, SandboxUnavailable, SandboxError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
