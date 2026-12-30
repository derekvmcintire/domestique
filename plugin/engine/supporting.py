"""Manage disposable, ticket-scoped files used for individual source reads."""
import hashlib
import shutil
import tempfile
from pathlib import Path

from .project import require


def directory(store, task):
    identity = hashlib.sha256(f'{task["run"]}\0{task["branch"]}'.encode()).hexdigest()
    path = store / "supporting" / identity
    require(path.resolve() == path, "Supporting material directory must stay inside the run store")
    return path


def temporary(store, task):
    path = directory(store, task)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.stat().st_mode & 0o077 == 0, "Supporting material directory must be private")
    return Path(tempfile.mkdtemp(prefix="read-", dir=path))


def discard(store, task):
    path = directory(store, task)
    if path.exists():
        shutil.rmtree(path)
