"""Append-only JSON Lines evidence files with the fields the contract requires."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Journal:
    def __init__(self, folder: Path, roll_no: str):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.roll_no = roll_no

    def _append(self, name: str, record: dict) -> None:
        with open(self.folder / name, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")  # ASCII escapes survive odd input
            handle.flush()
            os.fsync(handle.fileno())

    def agent_event(self, session_id, event_id, action, outcome, model_version, details) -> None:
        self._append("agent_events.jsonl", {
            "timestamp_utc": now(), "roll_no": self.roll_no, "session_id": session_id,
            "event_id": event_id, "action": action, "outcome": outcome,
            "model_version": model_version, "details": details,
        })

    def prediction_attempt(self, session_id, event_id, attempt_no, payload, http_status,
                           receipt, error) -> None:
        self._append("predictions.jsonl", {
            "timestamp_utc": now(), "roll_no": self.roll_no, "session_id": session_id,
            "event_id": event_id, "attempt_no": attempt_no, "payload": payload,
            "http_status": http_status, "receipt": receipt, "error": error,
        })

    def evidence_attempt(self, payload, http_status, receipt, error) -> None:
        self._append("agent_receipts.jsonl", {
            "payload": payload, "http_status": http_status, "receipt": receipt,
            "timestamp_utc": now(), "error": error,
        })

    def snapshot(self, session_id: str, event_id: str, raw: bytes) -> str:
        """Keep each distinct received snapshot; never overwrite an earlier one."""
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in f"{session_id}__{event_id}")
        folder = self.folder / "snapshots"
        folder.mkdir(exist_ok=True)
        number = 0
        while True:
            path = folder / (f"{safe}.json" if number == 0 else f"{safe}.{number}.json")
            if not path.exists():
                path.write_bytes(raw)
                break
            if path.read_bytes() == raw:
                break
            number += 1
        return f"snapshots/{path.name}"
