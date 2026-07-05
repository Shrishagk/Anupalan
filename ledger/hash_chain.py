"""
Tamper-evident, SHA-256 hash-chained audit log.

This is the MVP version of the "Audit trail" row in the tech stack (roadmap item:
permissioned DLT). Every entry's hash incorporates the previous entry's hash, so
altering or deleting a past entry breaks verification for everything chained after it.

This implementation is in-memory, which is enough to prove the mechanism end-to-end
for a hackathon demo. For anything beyond that, swap `_entries` for an append-only
table (or the DLT from the roadmap) behind the same `append` / `verify` interface.
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Optional

GENESIS_HASH = "0" * 64


class HashChain:
    def __init__(self):
        self._entries: list[dict] = []
        self._lock = threading.Lock()

    def append(self, event_type: str, payload: dict) -> dict:
        """Appends a new event and returns the full entry, including its hash."""
        with self._lock:
            prev_hash = self._entries[-1]["curr_hash"] if self._entries else GENESIS_HASH
            entry = {
                "entry_id": f"AUD-{uuid.uuid4().hex[:10].upper()}",
                "event_type": event_type,
                "payload": payload,
                "prev_hash": prev_hash,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            entry["curr_hash"] = self._hash_entry(entry)
            self._entries.append(entry)
            return entry

    def verify(self) -> bool:
        """Walks the whole chain and confirms every hash is consistent with its payload
        and the previous entry's hash. Returns False the moment anything doesn't line up."""
        expected_prev = GENESIS_HASH
        for entry in self._entries:
            if entry["prev_hash"] != expected_prev:
                return False
            recomputed = self._hash_entry({k: v for k, v in entry.items() if k != "curr_hash"})
            if recomputed != entry["curr_hash"]:
                return False
            expected_prev = entry["curr_hash"]
        return True

    def entries_for(self, obligation_id: str) -> list[dict]:
        """All ledger entries whose payload references a given obligation - the raw
        material for AuditAgent.build_evidence_bundle()."""
        return [e for e in self._entries if e["payload"].get("obligation_id") == obligation_id]

    def all_entries(self) -> list[dict]:
        return list(self._entries)

    @staticmethod
    def _hash_entry(entry: dict) -> str:
        canonical = json.dumps(entry, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
