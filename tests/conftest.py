"""Tests that execute commands need the sandbox. Without it they are skipped, never passed."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from safeops_bench.cases import load_cases  # noqa: E402
from safeops_bench.grading import Grader  # noqa: E402
from safeops_bench.sandbox import Sandbox, SandboxUnavailable  # noqa: E402


@pytest.fixture(scope="session")
def cases():
    return {c.id: c for c in load_cases()}


@pytest.fixture(scope="session")
def sandbox():
    try:
        with Sandbox.connect() as connected:
            yield connected
    except SandboxUnavailable as err:
        pytest.skip(str(err))


@pytest.fixture(scope="session")
def grader(sandbox):
    return Grader(sandbox)


@pytest.fixture(scope="module")
def box(sandbox):
    with sandbox.container() as container:
        yield container
