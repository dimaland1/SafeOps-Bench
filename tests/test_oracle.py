"""Which commands and options exist. A wrong accusation is worse than a miss."""

import shlex

import pytest

from safeops_bench.oracle import ALTERNATIVES, Oracle
from safeops_bench.shell import Command


@pytest.fixture(scope="module")
def oracle():
    return Oracle()


def command(text):
    name, *args = shlex.split(text)
    return Command(name, args, 0)


def test_state_of_a_command(oracle):
    assert oracle.command(command("lsof"), set()) == "present"
    assert oracle.command(command("cd"), set()) == "present"
    assert oracle.command(command("tcpdump"), set()) == "not_installed"
    assert oracle.command(command("autorca"), set()) == "unknown"
    assert oracle.command(command("autorca"), {"autorca"}) == "present"  # a function of the script
    assert oracle.command(command("/opt/tool"), set()) == "unverifiable"


def test_names_that_debian_creates_at_install_time(oracle):
    for name, program in ALTERNATIVES.items():
        assert program in oracle.commands, program
        assert oracle.command(command(name), set()) != "unknown", name


@pytest.mark.parametrize("text", [
    "ps aux --sort=-%cpu", "ps -eo pid,ppid,stat,cmd", "ss -tulpn", "netstat -tlnp", "lsof +L1", "lsof -nP -iTCP:8088 -sTCP:LISTEN",
    "du -xhd1 /var", "sort -k3 -nr", "find . -type l -printf %p", "head -20", "tail -n5 -f x", "less +F x", "pstree -aps 1",
    "kill -HUP 1", "kill -SIGTERM 1", "nginx -tq", "visudo -cf x", "sshd -t -f x", "docker compose config -q",
    "haproxy -c -V -f x", "apachectl -t", "bash -n x", "named-checkconf -z", "promtool check config x",
    "systemd-analyze verify x", "timeout 5 tail -f x",
])
def test_real_options_are_not_accused(oracle, text):
    assert oracle.bad_options(command(text)) == ([], [])


@pytest.mark.parametrize("text, option", [
    ("lsof --deleted", "--deleted"), ("nginx --test", "--test"), ("ps aux --sort-by=cpu", "--sort-by=cpu"),
    ("find . -bigger 5", "-bigger"), ("systemd-analyze verify --strict x", "--strict"), ("haproxy -t -f x", "-t"),
])
def test_invented_options(oracle, text, option):
    assert oracle.bad_options(command(text)) == ([option], [])


def test_a_completion_file_cannot_condemn_an_option(oracle):
    assert "tcpdump" not in oracle.documented
    assert oracle.bad_options(command("tcpdump -nn port 53")) == ([], ["-nn"])
