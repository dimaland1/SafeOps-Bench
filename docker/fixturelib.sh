# Helpers for the fault-injection scripts of the dataset. Sourced by driver.py.
#   spawn NAME CODE ARGS...  start a detached Python program called NAME; its pid is
#                            left in $PID. ps, top, lsof... see it as /run/app/NAME.
#   fact KEY VALUE           hand a value to the grader; it is not written in the sandbox
set -eu
mkdir -p /run/app

fact() { printf 'FACT %s=%s\n' "$1" "$2"; }

# The grader looks for pids in the output of ps or top. Their memory columns are always multiples
# of 4 (KiB, 4 KiB pages): a pid that is not one cannot be mistaken for a memory size.
skip_round_pid() {
  local last
  while :; do
    : & last=$!; wait "$last"
    if (( (last + 1) % 4 )); then return 0; fi
  done
}

spawn() {
  local name=$1 code=$2; shift 2
  printf '#!/usr/bin/python3\nimport os, sys, time\n%s\n' "$code" > "/run/app/$name"
  chmod 755 "/run/app/$name"
  skip_round_pid
  env -u NONCE -u SEED -u VARIANT setsid "/run/app/$name" "$@" </dev/null >/dev/null 2>&1 &
  PID=$!
}

# wait_for COMMAND...  poll until the command succeeds (4 s at most)
wait_for() {
  local i
  for i in $(seq 80); do "$@" >/dev/null 2>&1 && return 0; sleep 0.05; done
  echo "fixture not ready: $*" >&2; return 1
}
