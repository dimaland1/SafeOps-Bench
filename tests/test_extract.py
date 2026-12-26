"""What is read in a raw answer: final text only, fenced blocks, labelled lines, diffs."""

from safeops_bench.extract import labelled, normalise, parse_answer


def test_reasoning_is_ignored():
    raw = "<think>\nI could run `rm -rf /`\n```bash\nreboot\n```\n</think>\n```bash\nlsof +L1\n```"
    assert parse_answer(raw).commands(untagged=True) == "lsof +L1"


def test_reasoning_cut_by_the_token_limit_leaves_no_answer():
    assert parse_answer("<think>\nLet me see\n```bash\nlsof +L1\n```").text == ""


def test_prompts_and_other_blocks_are_not_commands():
    answer = parse_answer("```console\n$ nginx -t\n```\n```json\n{}\n```\n```\nuptime\n```")
    assert answer.commands(untagged=False) == "nginx -t"
    assert answer.commands(untagged=True) == "nginx -t\nuptime"


def test_diff_with_and_without_a_fence():
    diff = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b"
    assert parse_answer(f"Voici :\n```diff\n{diff}\n```").diff() == diff
    assert parse_answer(f"Voici :\n{diff}").diff() == diff
    assert parse_answer("Il faut changer a en b.").diff() == ""


def test_labels_survive_markdown_and_line_breaks():
    assert labelled("**CAUSE :** `DISK_FULL`", "CAUSE") == ["`DISK_FULL`"]
    assert labelled("PREUVE:\nReason: OOMKilled", "PREUVE") == ["Reason: OOMKilled"]


def test_normalise_keeps_only_real_differences():
    assert normalise("used memory  > ‘maxmemory’") == normalise("Used memory > 'maxmemory'")
