"""Expose standalone core modules without running the workbench's eager imports."""

from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[2] / "core")]
