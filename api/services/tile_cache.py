"""Shared EFS tile cache writes for the map and OpenGraph cards."""

from pathlib import Path
from uuid import uuid4


def write_cached_tile(path: Path, data: bytes) -> None:
    """Publish only complete PNGs, even with concurrent readers and writers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    stream = temporary.open("xb")
    try:
        with stream:
            stream.write(data)
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
