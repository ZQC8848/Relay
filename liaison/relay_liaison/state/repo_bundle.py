"""The team repository for a Liaison that has no checkout mounted.

A Liaison checks claims against git. On a developer machine it is given a clone
(LIAISON_REPO_DIR). On Cloud Run there is no disk to mount, so the repository arrives as a
git bundle (one file, the whole history) and is cloned into the container at start:

    LIAISON_REPO_BUNDLE=gs://<bucket>/<object>    or file:///<path>, for tests

The bundle is read-only team data: every Liaison's account may read it, none may write it.
"""
import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from .snapshot import FileBackend, GcsBackend


def fetch(url: str, dest: Path, backend=None) -> Path | None:
    """Clones the bundle at `url` into `dest`. None when there is no bundle there."""
    parsed = urlparse(url)
    if backend is None:
        if parsed.scheme == "gs" and parsed.netloc and parsed.path.strip("/"):
            backend = GcsBackend(parsed.netloc, parsed.path.strip("/"))
        elif parsed.scheme == "file" and parsed.path:
            backend = FileBackend(Path(parsed.path))
        else:
            raise ValueError("LIAISON_REPO_BUNDLE must be gs://<bucket>/<object> or file:///<path>")
    data = asyncio.run(backend.load())
    if data is None:
        return None
    dest = Path(dest)
    shutil.rmtree(dest, ignore_errors=True)
    with tempfile.NamedTemporaryFile(suffix=".bundle") as f:
        f.write(data)
        f.flush()
        subprocess.run(["git", "clone", "--quiet", f.name, str(dest)], check=True, capture_output=True, timeout=120)
    return dest
