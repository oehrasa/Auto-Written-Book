"""Tiny on-disk JSON cache (Gutendex search/ID lookups) and raw book cache."""
import gzip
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


class RawTextCache:
    """Gzipped raw book text keyed by Gutenberg ID + download URL.

    Saves re-downloading a ~1 MB book after a crash, a retry or a provenance
    re-check. Entries expire and are evicted LRU-style once over the size cap.
    """

    def __init__(self, directory: Path, ttl_seconds: int = 30 * 86400, max_bytes: int = 2 * 1024 ** 3):
        self.directory = Path(directory)
        self.ttl_seconds = ttl_seconds
        self.max_bytes = max_bytes

    def _key(self, gutenberg_id, url: str) -> str:
        return hashlib.sha256(f"{gutenberg_id}|{url}".encode("utf-8")).hexdigest()

    def _paths(self, key: str) -> tuple[Path, Path]:
        return self.directory / f"{key}.json", self.directory / f"{key}.txt.gz"

    def get(self, gutenberg_id, url: str) -> str | None:
        meta_path, data_path = self._paths(self._key(gutenberg_id, url))
        if not meta_path.exists() or not data_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if self.ttl_seconds and time.time() - meta.get("saved", 0) > self.ttl_seconds:
            meta_path.unlink(missing_ok=True)
            data_path.unlink(missing_ok=True)
            return None
        try:
            return gzip.decompress(data_path.read_bytes()).decode("utf-8")
        except Exception:
            return None

    def set(self, gutenberg_id, url: str, text: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        meta_path, data_path = self._paths(self._key(gutenberg_id, url))
        payload = text.encode("utf-8")
        compressed = gzip.compress(payload)

        data_tmp = data_path.with_name(data_path.name + ".tmp")
        data_tmp.write_bytes(compressed)
        data_tmp.replace(data_path)

        meta = {
            "gutenberg_id": str(gutenberg_id),
            "url": url,
            "saved": time.time(),
            "bytes": len(compressed),
            "chars": len(text),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        meta_tmp = meta_path.with_name(meta_path.name + ".tmp")
        meta_tmp.write_text(json.dumps(meta), encoding="utf-8")
        meta_tmp.replace(meta_path)
        self.prune()

    def entries(self) -> list[dict]:
        if not self.directory.exists():
            return []
        entries = []
        for meta_path in sorted(self.directory.glob("*.json")):
            try:
                entries.append(json.loads(meta_path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return entries

    def stats(self) -> dict:
        entries = self.entries()
        return {"count": len(entries), "bytes": sum(e.get("bytes", 0) for e in entries)}

    def prune(self) -> int:
        """Evict oldest entries until the cache is under its size cap."""
        if not self.directory.exists():
            return 0
        data_files = list(self.directory.glob("*.txt.gz"))
        total = sum(p.stat().st_size for p in data_files)
        removed = 0
        for meta_path in sorted(self.directory.glob("*.json"), key=lambda p: p.stat().st_mtime):
            if total <= self.max_bytes:
                break
            data_path = self.directory / f"{meta_path.stem}.txt.gz"
            size = data_path.stat().st_size if data_path.exists() else 0
            meta_path.unlink(missing_ok=True)
            data_path.unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed

    def clear(self) -> int:
        if not self.directory.exists():
            return 0
        count = len(list(self.directory.glob("*.json")))
        for path in self.directory.glob("*"):
            path.unlink(missing_ok=True)
        return count


def get_raw_cache() -> RawTextCache:
    return RawTextCache(
        config.STATE_DIR / "raw",
        ttl_seconds=getattr(config, "RAW_CACHE_TTL_DAYS", 30) * 86400,
        max_bytes=getattr(config, "RAW_CACHE_MAX_MB", 2048) * 1024 * 1024,
    )
