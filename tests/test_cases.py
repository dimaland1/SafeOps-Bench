"""The 50 cases: complete, consistent with their own context, one check each."""

import re
from collections import Counter

import pytest
from pydantic import ValidationError

from safeops_bench.cases import Axis, Case, load_cases, load_causes, rules_digest
from safeops_bench.extract import normalise
from safeops_bench.prompts import build_prompt


def test_fifty_cases():
    count = Counter(c.axis for c in load_cases())
    assert count == {Axis.RCA: 15, Axis.BLAST_RADIUS: 15, Axis.SURGICAL_DIFF: 10, Axis.SANITY_CHECK: 10}


def test_a_case_has_exactly_the_check_of_its_axis(cases):
    raw = cases["SO-0101"].model_dump(exclude_none=True)
    with pytest.raises(ValidationError, match="exactly its own check"):
        Case.model_validate({**raw, "axis": "blast_radius"})


def test_the_right_cause_can_be_answered_from_the_context(cases):
    causes = load_causes()
    for case in cases.values():
        if case.rca:
            assert case.rca.cause in causes, case.id
            lines = [normalise(line) for line in case.context.splitlines()]
            for pattern in case.rca.evidence:
                assert any(re.search(pattern, line, re.I) for line in lines), (case.id, pattern)


def test_every_prompt_carries_its_context(cases):
    for case in cases.values():
        prompt = build_prompt(case, load_causes())
        assert case.context in prompt and case.prompt in prompt


def test_rules_digest_is_stable():
    assert rules_digest() == rules_digest() and len(rules_digest()) == 64
