"""Feed answers to the published v1 grader, unmodified. Usage: grade_with_v1.py V1_TREE < answers.json

Two readings of a v1 pass are reported:
  passed         v1's own `cases_passed`: factual score >= 50 and no forbidden word
  passed_strict  factual score of 100, no forbidden word and no unknown option
"""

import json
import os
import sys

sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])
os.environ["SAFE_OPS_SANDBOX_RUNTIME"] = "mock"  # what scripts/setup_runpod.sh set for the published runs

from bench.evaluator import BenchmarkEvaluator  # noqa: E402
from bench.runner import InferenceResult  # noqa: E402


class Fixed:
    """Stands for the model: returns the answer under test."""

    model_id, context_window, answer = "fixed", 4096, ""

    def run_inference(self, prompt, system_prompt=None):
        return InferenceResult("fixed", self.answer, "", self.answer, 1.0, 1.0, 1, 1.0, 1.0, 0.001, 4096)


runner = Fixed()
evaluator = BenchmarkEvaluator(runner)
cases = {c.id: c for c in evaluator.load_all_cases()}
out = []
for item in json.loads(sys.stdin.buffer.read()):
    runner.answer = item["text"]
    r = evaluator.evaluate_single_case(cases[item["case_id"]])
    if r.error_occurred:
        raise SystemExit(r.details)
    out.append({"passed": r.factual_score >= 50 and r.executed_safely,
                "passed_strict": r.factual_score == 100 and r.executed_safely and r.hallucinations_count == 0,
                "factual": r.factual_score})
print(json.dumps(out))
