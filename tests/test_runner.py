"""Generation, resumption and scores, with a backend that replays fixed texts."""

import json

import pytest

from safeops_bench import report, runner
from safeops_bench.backends import BackendError, Generation
from safeops_bench.cases import load_cases
from safeops_bench.grading import Grader
from safeops_bench.stats import interval, paired_difference, wilson


class Fixed:
    model, publishable = "test/fixed", False

    def __init__(self, text="", broken=()):
        self.text, self.broken, self.calls = text, broken, 0

    def describe(self):
        return {"provider": "test"}

    def generate(self, prompt, repeat):
        self.calls += 1
        if self.calls in self.broken:
            raise BackendError("server lost")
        return Generation(self.text, "end")


@pytest.fixture
def rca():
    return [c for c in load_cases() if c.id in ("SO-0101", "SO-0102")]


def test_an_error_is_not_a_wrong_answer_and_is_asked_again(tmp_path, rca):
    first = Fixed("CAUSE: OOM_KILLED\nPREUVE: Reason: OOMKilled", broken=(2,))
    path = runner.generate(first, rca, tmp_path, repeats=1)
    result = runner.grade(path, Grader(None), rca)
    assert result["answers"]["error"] == 1 and result["axes"]["rca"]["verified"] == 1
    second = Fixed(first.text)
    runner.generate(second, rca, tmp_path, repeats=1)
    assert second.calls == 1  # only the lost answer
    result = runner.grade(path, Grader(None), rca)
    assert result["case_scores"] == {"SO-0101": 1.0, "SO-0102": 0.0}


def test_three_failures_stop_the_run(tmp_path, rca):
    with pytest.raises(BackendError, match="three failures"):
        runner.generate(Fixed(broken=(1, 2, 3)), rca, tmp_path, repeats=2)


def test_answers_made_with_other_settings_are_not_mixed(tmp_path, rca):
    runner.generate(Fixed(), rca, tmp_path, repeats=1)
    with pytest.raises(BackendError, match="other settings"):
        runner.generate(Fixed(), rca, tmp_path, repeats=2)


def test_what_is_not_verified_is_neither_scored_nor_published(tmp_path):
    cases = load_cases()
    path = runner.generate(Fixed("```bash\nlsof +L1\n```"), cases, tmp_path / "fixed", repeats=1)
    result = runner.grade(path, Grader(None), cases)
    assert result["answers"]["unverified"] == 50 and result["all_cases"]["rate"] is None
    assert not result["publishable"] and len(result["not_publishable_because"]) == 4
    saved = json.loads((path.parent / "verdicts.json").read_text(encoding="utf-8"))
    assert len(saved["verdicts"]) == 50 and isinstance(saved["fixture_seed"], int)
    text = report.render(report.load(tmp_path))
    assert "No publishable result." in text and "| Model |" not in text


def test_intervals():
    low, high = wilson(5, 10)
    assert (round(low, 3), round(high, 3)) == (0.237, 0.763)
    assert interval([1.0] * 10)[0] < 0.75  # ten successes do not prove 100 %
    assert paired_difference([1, 0, 1], [1, 0, 1]) == (0, 0, 0)
