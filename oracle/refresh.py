"""Rebuild data/oracle/ from scratch: `python oracle/refresh.py` (needs Docker and network)."""

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from safeops_bench.sandbox import find_engine  # noqa: E402

TAG = "safeops-oracle:2.0"


def main() -> None:
    engine = find_engine()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name in ("Dockerfile", "extract.py"):
            data = (ROOT / "oracle" / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    subprocess.run([*engine, "build", "-t", TAG, "-"], input=buf.getvalue(), check=True)
    out = subprocess.run([*engine, "run", "--rm", "--network", "none", TAG], capture_output=True, check=True).stdout
    write(json.loads(out))


def write(data: dict) -> None:
    out = ROOT / "data" / "oracle"
    out.mkdir(parents=True, exist_ok=True)
    origin: dict[str, list[str]] = {}
    for source in ("installed", "builtins", "keywords", "fish", "debian"):
        for name in data[source]:
            origin.setdefault(name, []).append(source)
    with (out / "commands.tsv").open("w", encoding="utf-8", newline="\n") as fh:
        for name in sorted(origin):
            fh.write(f"{name}\t{','.join(origin[name])}\n")
    with (out / "options.tsv").open("w", encoding="utf-8", newline="\n") as fh:
        for command, option, arg, sources in data["options"]:
            fh.write(f"{command}\t{option}\t{arg}\t{sources}\n")
    (out / "meta.json").write_text(json.dumps(data["meta"], indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
