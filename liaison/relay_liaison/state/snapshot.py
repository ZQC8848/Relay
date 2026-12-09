"""Keeping a Liaison's memory across restarts and redeploys.

A Liaison's working directory is the disk of whatever container it happens to run in. On
Cloud Run that disk is memory, and it is gone when the instance stops. What the Liaison
knows (its owner's sessions, the summaries it wrote, when the owner last synced) therefore
lives somewhere else and is copied in and out:

    restore   at start, before the first request: download the snapshot and unpack it
    save      after every change (an upload, a summary): pack the directory and upload it

A snapshot is one gzip'd tar of the store directory, at one object name per member. It is
written whole and read whole, so a reader never sees half of one. The packer is
deterministic (sorted names, no timestamps), which lets `save` skip an upload when nothing
changed. Where it goes is LIAISON_SNAPSHOT:

    gs://<bucket>/<prefix>    Cloud Storage; the object is <prefix>/<owner>/store.tar.gz
    file:///<dir>             a local directory, for tests and the local stack
    (unset)                   no snapshots; the store directory is all there is
"""
import asyncio
import gzip
import hashlib
import io
import tarfile
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlparse

import httpx

MAX_BYTES = 200 * 1024 * 1024


def pack(root: Path) -> bytes:
    """The directory as a tar.gz whose bytes depend only on file names and contents."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(p for p in Path(root).rglob("*") if p.is_file()):
            info = tarfile.TarInfo(path.relative_to(root).as_posix())
            data = path.read_bytes()
            info.size, info.mtime, info.mode = len(data), 0, 0o600
            tar.addfile(info, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def unpack(data: bytes, root: Path) -> int:
    """Writes a snapshot's files under `root`. Returns how many. A snapshot is data from
    outside the process: only plain files with relative paths inside `root` are written."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            target = (root / member.name).resolve()
            if not member.isfile() or not target.is_relative_to(root) or member.size > MAX_BYTES:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
            count += 1
    return count


class Backend(Protocol):
    where: str

    async def load(self) -> bytes | None: ...
    async def save(self, data: bytes) -> None: ...


class FileBackend:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.where = f"file://{self.path}"

    async def load(self) -> bytes | None:
        return self.path.read_bytes() if self.path.exists() else None

    async def save(self, data: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(self.path)  # a reader sees the old snapshot or the new one, never part of one


class GcsBackend:
    """One object in Cloud Storage, through the JSON API with the instance's own identity.
    Each call opens its own connection: restore runs before the server's event loop exists."""

    def __init__(self, bucket: str, name: str, transport: httpx.AsyncBaseTransport | None = None, token: str | None = None) -> None:
        self.bucket, self.name = bucket, name
        self.where = f"gs://{bucket}/{name}"
        self._transport = transport
        self._fixed_token = token

    async def _call(self, method: str, url: str, **kwargs) -> httpx.Response:
        from ..vertex import GoogleToken

        async with httpx.AsyncClient(timeout=60, transport=self._transport) as http:
            token = self._fixed_token or await GoogleToken(http).get()
            return await http.request(method, url, headers={"authorization": f"Bearer {token}", **kwargs.pop("headers", {})}, **kwargs)

    async def load(self) -> bytes | None:
        r = await self._call("GET", f"https://storage.googleapis.com/storage/v1/b/{self.bucket}/o/{quote(self.name, safe='')}", params={"alt": "media"})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.content

    async def save(self, data: bytes) -> None:
        r = await self._call("POST", f"https://storage.googleapis.com/upload/storage/v1/b/{self.bucket}/o", params={"uploadType": "media", "name": self.name},
                             headers={"content-type": "application/gzip"}, content=data)
        r.raise_for_status()


def backend_for(url: str, owner: str) -> Backend | None:
    if not url:
        return None
    parsed = urlparse(url)
    member = "".join(c for c in owner.lower() if c.isalnum() or c in "-_") or "member"
    if parsed.scheme == "gs" and parsed.netloc:
        prefix = parsed.path.strip("/")
        return GcsBackend(parsed.netloc, "/".join(x for x in (prefix, member, "store.tar.gz") if x))
    if parsed.scheme == "file" and parsed.path:
        return FileBackend(Path(parsed.path) / member / "store.tar.gz")
    raise ValueError("LIAISON_SNAPSHOT must be gs://<bucket>/<prefix> or file:///<dir>")


class Snapshot:
    """The store directory and where its copy lives."""

    def __init__(self, root: Path, backend: Backend) -> None:
        self.root = Path(root)
        self.backend = backend
        self.where = backend.where
        self._digest: str | None = None
        self._lock = asyncio.Lock()
        self.saved = 0
        self.last_error: str | None = None

    async def restore(self) -> int:
        """Unpacks the snapshot over the store directory. Returns the number of files, 0 when there is none yet."""
        data = await self.backend.load()
        if data is None:
            return 0
        count = unpack(data, self.root)
        self._digest = hashlib.sha256(data).hexdigest()
        return count

    async def save(self) -> bool:
        """Uploads the directory if it differs from the last snapshot. A failed upload is
        reported, not raised: the request that changed the store has already succeeded, and
        the next change tries again."""
        async with self._lock:
            data = await asyncio.to_thread(pack, self.root)
            digest = hashlib.sha256(data).hexdigest()
            if digest == self._digest:
                return False
            try:
                await self.backend.save(data)
            except (httpx.HTTPError, OSError, RuntimeError) as e:
                self.last_error = f"{type(e).__name__}: {str(e)[:160]}"
                return False
            self._digest, self.last_error = digest, None
            self.saved += 1
            return True
