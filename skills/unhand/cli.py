"""Console entry point for the unhand package."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Run the unhand CLI, defaulting to launching the web app when no args are given."""
    scripts_dir = Path(__file__).resolve().parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    if argv is None:
        args = sys.argv[1:] or ["app"]
    elif len(argv) == 0:
        args = ["app"]
    else:
        args = list(argv)

    script_path = scripts_dir / "unhand.py"
    spec = importlib.util.spec_from_file_location("_unhand_cli", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load CLI module at {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.main(args)
