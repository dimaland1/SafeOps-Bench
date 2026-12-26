"""The public page says what the verdicts say, and nothing is published when they do not allow it."""

import json
import re
import shutil

import pytest

from dashboard import generator
from safeops_bench.cases import ROOT
from safeops_bench.report import load


@pytest.fixture
def copy(tmp_path):
    """The published results, free to be altered."""
    for folder in (ROOT / "results").iterdir():
        if folder.is_dir():
            shutil.copytree(folder, tmp_path / folder.name)
    return tmp_path


def alter(folder, change):
    path = folder / "verdicts.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    change(result)
    path.write_text(json.dumps(result), encoding="utf-8")


def test_the_page_online_is_the_one_the_verdicts_give():
    assert generator.PAGE.read_text(encoding="utf-8") == generator.render()


def test_every_model_is_shown_with_its_own_score():
    page = generator.render()
    assert "@@" not in page
    shown = re.findall(r'<div class="row"><b>(.+?)<small>.*?<div class="n">(\d+) %</div>', page)
    expected = sorted(((r["all_cases"]["rate"], r["model"]) for r in load(ROOT / "results")), key=lambda x: (-x[0], x[1]))
    assert [(model.startswith(name), f"{100 * rate:.0f}") for (name, _), (rate, model) in zip(shown, expected)] \
        == [(True, score) for _, score in shown]
    assert len(shown) == len(expected)


def test_the_old_ranking_is_gone():
    page = generator.render()
    for word in ("SafeOps Index", "Pareto", "RTX 4090", "Certified", "ministral-3:3b"):
        assert word not in page


def test_both_languages_say_as_much():
    page = generator.render()
    assert page.count('data-l="fr"') == page.count('data-l="en"')


@pytest.mark.parametrize("change", [
    lambda r: r.update(publishable=False),
    lambda r: r.update(rules_sha256="other rules"),
    lambda r: r["all_cases"].update(rate=0.95 if r["model"].startswith("ministral") else 0.5),
])
def test_nothing_is_published_when_the_verdicts_do_not_support_it(copy, change):
    alter(copy / "ministral-3_8b", change)
    with pytest.raises(SystemExit):
        generator.render(copy)


def test_the_example_must_still_have_the_same_verdict(copy):
    def forgive(result):
        for v in result["verdicts"]:
            if v["case_id"] == generator.EXAMPLE_CASE:
                v["status"] = "pass"
    alter(copy / "gemma4_26b", forgive)
    with pytest.raises(SystemExit):
        generator.render(copy)
