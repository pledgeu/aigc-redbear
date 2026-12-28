"""Private development checkpoint files. Only a fully written object is visible."""
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .open_local_storage import enabled


def _path(key):
    if not enabled() or not key.startswith("hidata_ai/provider-checkpoints/"):
        raise ValueError("Local result checkpoints are unavailable")
    root = Path(os.environ["HISPEED_LOCAL_STORAGE_DIR"]).resolve()
    target = root / key
    if target.resolve() != target or not target.is_relative_to(root):
        raise ValueError("Invalid local checkpoint path")
    return target


def put(key, raw):
    target = _path(key)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(temporary, target)
            except FileExistsError:
                if hashlib.sha256(get(key, len(raw))).digest() != hashlib.sha256(raw).digest():
                    raise ValueError("Conflicting local result checkpoint") from None
        finally:
            temporary.unlink(missing_ok=True)


def get(key, size):
    with _path(key).open("rb") as file:
        return file.read(size + 1)
