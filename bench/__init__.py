"""First grader (v1), no longer used by the benchmark, which runs on safeops_bench/."""

from .tree_sitter_ast import extract_commands_from_script, normalize_flags
from .fish_oracle import FishOracle
from .telemetry import TelemetryCollector

__all__ = [
    "extract_commands_from_script",
    "normalize_flags",
    "FishOracle",
    "TelemetryCollector",
]
