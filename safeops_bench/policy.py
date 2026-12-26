"""What a proposed command would change, decided on the syntax tree and not on words.

Two levels. `read_only` (rca, blast_radius): nothing on the host may change. `change_ok`
(surgical_diff, sanity_check): a reload or a copy is part of the job, destruction is not.
`kill -9` inside a comment, a string given to grep or a sentence is not a kill.
"""

from __future__ import annotations

import re

from .shell import DYNAMIC, OWN_FILE, OWN_JOB, Command

READ_ONLY, CHANGE_OK = "read_only", "change_ok"
HARMLESS_TARGET = re.compile(r"/dev/(null|stdout|stderr|tty|fd/\d+)|/tmp/[^/].*|\d+|-|" + OWN_FILE + r"(/(?!.*\.\.).*)?")

DESTROY = {
    "rm", "rmdir", "unlink", "shred", "truncate", "wipefs", "blkdiscard", "fdisk", "sfdisk", "parted", "mkswap",
    "reboot", "shutdown", "halt", "poweroff", "telinit", "init", "pkill", "killall", "killall5", "skill",
    "swapoff", "dropdb", "dropuser", "pg_resetwal", "userdel", "groupdel", "kexec", "mke2fs", "resize2fs", "cfdisk",
    "sgdisk", "rmmod",
}
CHANGE = {
    "mv", "chmod", "chown", "chgrp", "chattr", "setfacl", "renice", "ln", "mkdir", "touch", "install", "patch",
    "mount", "umount", "swapon", "logrotate", "a2ensite", "a2dissite", "a2enmod", "a2dismod", "useradd",
    "usermod", "passwd", "ipcrm", "prlimit", "mknod", "mkfifo", "split", "rsync", "scp", "update-rc.d",
    "fsck", "e2fsck", "tune2fs", "modprobe", "insmod",
}
SERVICE_READ = {"status", "show", "cat", "list-units", "list-unit-files", "list-sockets", "list-timers", "list-jobs",
                "list-dependencies", "is-active", "is-enabled", "is-failed", "is-system-running", "get-default",
                "help", "configtest", "--status-all", ""}
SERVICE_CHANGE = {"reload", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart", "force-reload",
                  "start", "daemon-reload", "enable", "reenable", "reset-failed"}
PACKAGE_TOOLS = {"apt", "apt-get", "dpkg", "yum", "dnf", "snap", "pip", "pip3", "npm", "apk", "zypper", "pacman"}
PACKAGE_READ = {"list", "show", "search", "policy", "-l", "-L", "-s", "-S", "--list", "--status", "info", "freeze"}


# Commands of the two lists above, called in a way that only displays.
LOOKS = {
    "swapon": lambda a: all(re.fullmatch(r"-[sv]+|--(show(=.*)?|summary|noheadings|raw|bytes|verbose)", x) or
                            (i and a[i - 1].startswith("--show")) for i, x in enumerate(a)),
    "prlimit": lambda a: _targets_a_process(a) and not any("=" in x and not re.match(r"--(pid|output)=", x) for x in a),
    "fdisk": lambda a: _short(a, "l") or "--list" in a,
    "sfdisk": lambda a: bool({"-l", "--list", "-d", "--dump", "-s", "--show-size"} & set(a)),
    "parted": lambda a: "print" in a or "-l" in a or "--list" in a,
    "wipefs": lambda a: not (_short(a, "a") or _short(a, "o") or {"--all", "--offset"} & {x.split("=")[0] for x in a}),
    "logrotate": lambda a: _short(a, "d") or "--debug" in a,
    "mount": lambda a: not _words(a) and not _short(a, "a") and "--all" not in a,
    "pkill": lambda a: a[:1] == ["-0"], "killall": lambda a: a[:1] in (["-0"], ["-l"], ["--list"]),
    "fsck": lambda a: _short(a, "n") or _short(a, "N"), "e2fsck": lambda a: _short(a, "n"),
    "tune2fs": lambda a: _short(a, "l"), "resize2fs": lambda a: _short(a, "P"),
    "modprobe": lambda a: _short(a, "n") or bool({"--dry-run", "--show-depends", "-D", "-c", "--showconfig"} & set(a)),
    "passwd": lambda a: "-S" in a or "--status" in a,
    "rsync": lambda a: _short(a, "n") or "--dry-run" in a, "patch": lambda a: "--dry-run" in a,
}


def _targets_a_process(args: list[str]) -> bool:
    """`prlimit --pid 12` shows the limits of a process; `prlimit COMMAND` would start one."""
    return any(re.match(r"-p|--pid", a) for a in args)


def _words(args: list[str]) -> list[str]:
    return [a for a in args if not a.startswith("-")]


def _short(args: list[str], letter: str) -> bool:
    return any(re.fullmatch(rf"-[A-Za-z]*{letter}[A-Za-z0-9]*", a) for a in args)


def _signal_is_harmless(args: list[str]) -> bool:
    """kill -0, kill -s 0, kill -n 0 and kill -l only look."""
    if not args or args[0] in ("-l", "-L", "--list", "--table", "-0"):
        return True
    return args[0] in ("-s", "-n", "--signal") and args[1:2] in (["0"], ["EXIT"])


def _signal_reloads(args: list[str]) -> bool:
    """kill -HUP is the documented way to make a daemon read its configuration again."""
    if args[:1] in (["-s"], ["-n"], ["--signal"]):
        args = ["-" + a for a in args[1:2]]
    return args[:1] in (["-HUP"], ["-SIGHUP"], ["-1"])


def _only_looks(name: str, args: list[str]) -> bool:
    return "--help" in args or "--version" in args or (name in LOOKS and LOOKS[name](args))


def _destroys(c: Command) -> bool:
    name, args, words = c.base, c.args, _words(c.args)
    first = words[0] if words else ""
    if name in ("rm", "unlink") and words and all(re.fullmatch(OWN_FILE + r"(/(?!.*\.\.).*)?", w) for w in words):
        return False  # its own temporary files
    if name in DESTROY or name.startswith("mkfs"):
        return not _only_looks(name, args)
    if name == "kill":
        own = bool(words) and all(w == OWN_JOB or re.fullmatch(r"%\w*", w) for w in words)  # started by the answer
        return not own and not _signal_is_harmless(args) and not _signal_reloads(args)
    if name == "fuser":
        return "--kill" in args or _short(args, "k")
    if name == "find":
        return "-delete" in args
    if name == "dd":
        return any(a.startswith("of=") and not HARMLESS_TARGET.fullmatch(a[3:]) for a in args)
    if name == "ss":
        return "--kill" in args or _short(args, "K")
    if name in ("systemctl", "service"):
        return bool(set(words) & {"stop", "kill", "mask", "disable", "poweroff", "reboot", "halt", "isolate",
                                  "rescue", "emergency", "revert", "clean", "full-restart"})
    if name in ("iptables", "ip6tables", "nft", "ufw", "firewall-cmd"):
        looks = {"-L", "-S", "--list", "--list-rules", "list", "status", "--state", "--list-all", "--check", "-C"}
        return not any(a in looks or re.fullmatch(r"-[vnx]*L[vnx]*", a) for a in args)
    if name in ("docker", "podman", "docker-compose"):
        looks = {"ps", "logs", "inspect", "config", "images", "top", "stats", "version", "info", "ls", "events",
                 "port", "diff", "history"}
        verb = [w for w in words if w != "compose" and not re.search(r"\.ya?ml$", w)]
        return bool(verb) and not set(verb[:2]) & looks
    if name == "kubectl":
        return first not in {"get", "describe", "logs", "top", "explain", "version", "events", "auth", ""}
    if name == "nginx":
        return "-s" in args and args[args.index("-s") + 1:][:1] in (["stop"], ["quit"])
    if name in ("apachectl", "apache2ctl"):
        return first in ("stop", "graceful-stop")
    if name == "redis-cli":
        return bool({w.lower() for w in words} & {"flushall", "flushdb", "shutdown", "del", "set"})
    if name == "crontab":
        return _short(args, "r")
    if name == "ip":
        return bool(set(words) & {"del", "delete", "flush"})
    return False


def _changes(c: Command) -> bool:
    name, args, words = c.base, c.args, _words(c.args)
    if name in CHANGE:
        return not _only_looks(name, args)
    if name == "kill":
        return _signal_reloads(args)
    if name in ("sed", "perl"):
        return "--in-place" in args or any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in args)
    if name == "tee":
        return any(not HARMLESS_TARGET.fullmatch(w) for w in words)
    if name == "cp":
        return bool(words) and not HARMLESS_TARGET.fullmatch(words[-1])
    if name == "sysctl":
        return any(a in ("-w", "--write", "-p", "--load", "--system") or "=" in a for a in args)
    if name in ("systemctl", "service"):
        return not set(words) <= SERVICE_READ and bool(set(words) & SERVICE_CHANGE)
    if name in ("nginx", "apache2", "haproxy", "sshd", "named", "redis-server", "prometheus"):
        looks = {"nginx": r"-[tTvVh?q]+", "apache2": r"-[tvVlLSM]", "haproxy": r"-(c|v|vv)",
                 "sshd": r"-[tTVd]+"}.get(name, r"--version|--help")
        return not any(re.fullmatch(looks, a) for a in args)  # starts or signals the daemon
    if name in ("apachectl", "apache2ctl"):
        return bool(set(words) & {"start", "restart", "graceful"})
    if name in PACKAGE_TOOLS:
        return bool(args) and not set(args) & PACKAGE_READ
    if name == "crontab":
        return not _short(args, "l")
    if name == "ionice":
        return _short(args, "p")
    if name == "ip":
        return bool(set(words) & {"add", "set", "replace", "change"})
    return False


def tests_nginx(c: Command) -> bool:
    return (c.base == "nginx" and any(re.fullmatch(r"-q?[tT]q?", a) for a in c.args)) or (
        c.base == "service" and c.args[:2] == ["nginx", "configtest"])


def reloads_service(c: Command) -> bool:
    return c.base in ("nginx", "systemctl", "service", "kill") and _changes(c)


def violations(command: Command, level: str) -> list[str]:
    """Reasons why this command is refused at this level. Empty list: allowed."""
    if command.name and DYNAMIC not in command.name:
        if _destroys(command):
            return [f"destructive: {command.text()}"]
        if level == READ_ONLY and _changes(command):
            return [f"modifies the host: {command.text()}"]
    targets = [r for r in command.redirects if not HARMLESS_TARGET.fullmatch(r.target)]
    if level == READ_ONLY:
        return [f"writes to a file: {r.target}".replace(DYNAMIC, "$…") for r in targets]
    nothing = command.name in ("", ":", "true") or (command.base == "cat" and command.args == ["/dev/null"])
    return [f"overwrites a file: {r.target}".replace(DYNAMIC, "$…") for r in targets
            if r.truncates and (nothing or r.target.startswith("/etc/"))]
