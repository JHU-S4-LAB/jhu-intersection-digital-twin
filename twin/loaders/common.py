from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any


def read_wrapped_json(path: Path) -> Any:
    """Read a raw_api file and return its 'data' payload. Raises if the probe was not ok.
    An evidence view stores its feeds gzipped under the same name plus `.gz`."""
    path = Path(path)
    gz = path.with_name(path.name + ".gz")
    if not path.exists() and gz.exists():
        with gzip.open(gz, "rt", encoding="utf-8") as f:
            wrapper = json.load(f)
    else:
        with open(path, "r", encoding="utf-8") as f:
            wrapper = json.load(f)
    if not wrapper.get("ok", False):
        raise ValueError(f"{path.name}: probe not ok (status {wrapper.get('status')})")
    return wrapper["data"]


def head_of_wrapped_json(path: Path, n_bytes: int = 4000) -> str:
    """Return the first bytes of a large feed for schema inspection without loading it."""
    with open(path, "rb") as f:
        return f.read(n_bytes).decode("utf-8", "replace")
