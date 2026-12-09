"""Persistent import queue with resume support.

State lives in the user's state dir (not the published repo), so a crash or
restart can pick up where it left off.
"""
import json
import time
import uuid
from pathlib import Path

from . import config

PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
STATUSES = (PENDING, RUNNING, DONE, FAILED)


class ImportQueue:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else config.STATE_DIR / "import_queue.json"
        self.items: list[dict] = []
        self.load()

    def load(self) -> list[dict]:
        self.items = []
        if self.path.exists():
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
                self.items = [item for item in payload.get("items", []) if item.get("id")]
            except Exception:
                self.items = []
        return self.items

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        payload = {"updated": time.time(), "items": self.items}
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, kind: str, source: str, group: str | None = None, base: str | None = None, note: str = "") -> dict:
        # Don't queue the same source twice while it's still pending/running.
        for item in self.items:
            if item["kind"] == kind and item["source"] == source and item["status"] in (PENDING, RUNNING):
                return item
        now = time.time()
        item = {
            "id": uuid.uuid4().hex[:12],
            "kind": kind,
            "source": source,
            "group": group,
            "base": base,
            "note": note,
            "status": PENDING,
            "attempts": 0,
            "error": None,
            "created": now,
            "updated": now,
        }
        self.items.append(item)
        self.save()
        return item

    def get(self, item_id: str) -> dict | None:
        return next((item for item in self.items if item["id"] == item_id), None)

    def mark(self, item_id: str, status: str, error: str | None = None) -> dict | None:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        item = self.get(item_id)
        if item is None:
            return None
        item["status"] = status
        item["error"] = error
        item["updated"] = time.time()
        if status == RUNNING:
            item["attempts"] += 1
        self.save()
        return item

    def next_pending(self) -> dict | None:
        return next((item for item in self.items if item["status"] == PENDING), None)

    def retry_failed(self) -> int:
        count = 0
        for item in self.items:
            if item["status"] == FAILED:
                item["status"] = PENDING
                item["error"] = None
                count += 1
        if count:
            self.save()
        return count

    def by_status(self, status: str) -> list[dict]:
        return [item for item in self.items if item["status"] == status]

    def clear(self, status: str = DONE) -> int:
        before = len(self.items)
        self.items = [item for item in self.items if item["status"] != status]
        if len(self.items) != before:
            self.save()
        return before - len(self.items)
