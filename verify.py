"""Portable verification. Run with python verify.py [--bench]."""

import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def run(*args):
    print("Running", *args, flush=True)
    subprocess.run(
        [sys.executable, "-B", *args], cwd=Path(__file__).resolve().parent, check=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bench", action="store_true", help="regenerate advanced evidence"
    )
    args = parser.parse_args()
    run("-m", "unittest", "discover", "-v")
    with TemporaryDirectory() as d:
        run("demo.py", "--dir", str(Path(d) / "verify"))
    for name in ["demo_m2_retail.py", "demo_m31.py", "demo_advanced.py"]:
        run(name)
    if args.bench:
        run("-m", "bench.advanced")
    print("All requested checks passed.")
