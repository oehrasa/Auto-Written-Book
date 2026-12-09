"""Tiny on-disk JSON cache (Gutendex search/ID lookups)."""
import hashlib
import json
import time
from pathlib import Path

from . import config


class DiskCache:
    def __init__(self, directory: Path, ttl_seconds: int = 6 * 3600):
        self.directory = Path(directory)
        self.ttl_seconds = ttl_seconds

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.json"

    def get(self, key: str):
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if self.ttl_seconds and time.time() - payload.get("saved", 0) > self.ttl_seconds:
            path.unlink(missing_ok=True)
            return None
        return payload.get("value")

    def set(self, key: str, value) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"saved": time.time(), "value": value}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def clear(self) -> int:
        if not self.directory.exists():
            return 0
        removed = 0
        for path in self.directory.glob("*.json"):
            path.unlink(missing_ok=True)
            removed += 1
        return removed


def get_cache(namespace: str, ttl_seconds: int = 6 * 3600) -> DiskCache:
    return DiskCache(config.STATE_DIR / "cache" / namespace, ttl_seconds)
