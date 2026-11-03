"""Shared helpers for the EAL-Bench identity track.

EAL-Bench (https://github.com/tommasocerruti/eal-bench) is not vendored: it is imported from an
installed checkout whose location comes from the environment (EAL_BENCH_DIR, see
config/local.env.example). Scripts in this track must run under the Python of that checkout's
virtual environment (EAL_PYTHON), because they import `eal_bench`, `domains` and `experiments`.
"""
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
for sub in ("harness", "scenarios", "eval"):
    p = os.path.join(REPO, sub)
    if p not in sys.path:
        sys.path.insert(0, p)


def eal_dir():
    d = os.environ.get("EAL_BENCH_DIR")
    if not d:
        raise SystemExit("set EAL_BENCH_DIR to the EAL-Bench checkout (see config/local.env.example)")
    return os.path.abspath(d)


def import_eal():
    """Make the EAL checkout importable (its packages are also installed editable in its venv)."""
    d = eal_dir()
    for p in (d, os.path.join(d, "src")):
        if p not in sys.path:
            sys.path.append(p)
    import eal_bench  # noqa: F401
    return d
