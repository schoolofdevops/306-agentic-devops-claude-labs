"""Load the skills' and the workspace's scripts by path, so the tests exercise the files learners run."""
import importlib.util
from pathlib import Path

LABS = Path(__file__).resolve().parents[3]


def load(rel: str):
    path = LABS / rel
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
