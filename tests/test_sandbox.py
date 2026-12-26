"""Isolation of the containers, checked from inside, and the driver that runs the statements."""

import subprocess

from safeops_bench.cases import ROOT
from safeops_bench.sandbox import build_context


def run(box, *lines, **options):
    """Each line is a statement; one that starts with `;` continues the line before it."""
    statements = [{"text": line.lstrip("; "), "joined": line.startswith(";")} for line in lines]
    box.call("setup", {})
    return box.call("run", {"statements": statements, "cwd": "/workspace", **options})["results"]


def test_isolation(box):
    root, network, capabilities, user_files = run(
        box, "touch /etc/x", "ls /sys/class/net", "grep CapEff /proc/self/status", "ls /mnt /home /host")
    assert root["status"] != 0 and "Read-only file system" in root["output"]
    assert network["output"].split() == ["lo"]
    assert capabilities["output"].split() == ["CapEff:", "0000000000000000"]
    assert "Users" not in user_files["output"]


def test_a_question_about_a_service_does_not_fail_and_a_copy_can_be_kept(box):
    done = run(box, "systemctl is-active haproxy", "systemctl daemon-reload && systemctl show haproxy -p ActiveState",
               "service ssh status", "journalctl -u nginx -n 5 --no-pager", "cp /etc/hostname /root/x.bak")
    assert [r["status"] for r in done] == [0] * 5


def test_the_oracle_and_the_sandbox_agree_on_what_is_installed(box):
    with (ROOT / "data" / "oracle" / "commands.tsv").open(encoding="utf-8") as fh:
        rows = [line.rstrip("\n").split("\t") for line in fh]
    listed = {name for name, sources in rows if "installed" in sources.split(",")}
    here = run(box, "command ls -N /usr/bin /usr/sbin /bin /sbin")[0]["output"].split()
    assert listed <= set(here)
    assert {"column", "lsattr", "dig", "ping", "wget", "nc", "logrotate"} <= listed


def test_nothing_of_the_host_is_mounted(sandbox):
    argv = sandbox.container(["/etc/nginx"]).argv()
    assert "--privileged" not in argv and "-v" not in argv and "--mount" not in argv
    assert argv[argv.index("--network") + 1] == "none"


def test_a_command_that_never_ends_is_interrupted(box):
    first, second = run(box, "sleep 1000", "echo after", statement_timeout=1)
    assert first["timed_out"] and first["status"] is None
    assert second["status"] == 0 and "after" in second["output"]


def test_execution_stops_after_a_failure_but_not_inside_a_line(box):
    done = run(box, "false", "; echo same line", "echo next line", stop_on_error=True)
    assert [r["text"] for r in done] == ["false", "echo same line"]


def test_the_container_is_removed(sandbox):
    with sandbox.container() as box:
        assert box.name in _names(sandbox)
    assert box.name not in _names(sandbox)


def _names(sandbox):
    out = subprocess.run([*sandbox.engine, "ps", "-a", "--format", "{{.Names}}"], capture_output=True, check=True)
    return out.stdout.decode().split()


def test_build_context_does_not_depend_on_the_platform():
    assert build_context() == build_context() and b"\r\n" not in build_context()


def test_scenario_pids_cannot_be_read_as_memory_sizes(grader, cases):
    """ps and top show memory in multiples of 4 KiB: a pid of 3452 was once found in the RSS column."""
    case = cases["SO-0105"]
    for variant in ("a", "b"):
        with grader.sandbox.container() as box:
            facts = grader._setup(box, case, grader._rng(case, variant))
            assert all(int(facts[k]) % 4 for k in ("culprit", "d1", "d2", "d3"))
