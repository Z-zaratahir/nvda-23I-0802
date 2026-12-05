"""File model registry: immutable versions, an atomic pointer to the serving one, rollback."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import joblib


class ModelUnavailable(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


class Registry:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def _pointer(self) -> Path:
        return self.root / "current.json"

    def pointer(self) -> dict | None:
        if not self._pointer.exists():
            return None
        return json.loads(self._pointer.read_text(encoding="utf-8"))

    def manifest(self, version: str) -> dict:
        return json.loads((self.root / version / "manifest.json").read_text(encoding="utf-8"))

    def save(self, pipeline, info: dict) -> dict:
        """Store a candidate. It does not serve until promoted."""
        number = 1
        while True:
            folder = self.root / f"nvda-v{number}"
            try:
                folder.mkdir()
                break
            except FileExistsError:
                number += 1
        joblib.dump(pipeline, folder / "model.joblib")
        digest = hashlib.sha256((folder / "model.joblib").read_bytes()).hexdigest()
        manifest = {**info, "model_version": folder.name, "model_sha256": digest,
                    "created_utc": _now(), "status": "candidate"}
        _write_json(folder / "manifest.json", manifest)
        return manifest

    def _mark(self, version: str, **changes) -> None:
        _write_json(self.root / version / "manifest.json", {**self.manifest(version), **changes})

    def promote(self, version: str, gate: dict) -> None:
        if not gate.get("passed"):
            raise ValueError("only a candidate that passed the gate can be promoted")
        self.load(version)  # must be readable before it can serve
        current = self.pointer()
        self._mark(version, status="promoted", gate=gate, promoted_utc=_now())
        previous = current["version"] if current else None
        _write_json(self._pointer, {"version": version, "previous": previous, "since": _now()})

    def reject(self, version: str, gate: dict) -> None:
        self._mark(version, status="rejected", gate=gate)

    def rollback(self, reason: str) -> str:
        current = self.pointer()
        if not current or not current.get("previous"):
            raise ModelUnavailable("no previous model to roll back to")
        target = current["previous"]
        self.load(target)
        self._mark(current["version"], status="rolled_back", rollback_reason=reason)
        _write_json(self._pointer, {"version": target, "previous": None, "since": _now()})
        return target

    def load(self, version: str) -> tuple:
        """(pipeline, manifest) after verifying the file hash."""
        try:
            manifest = self.manifest(version)
            path = self.root / version / "model.joblib"
            if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["model_sha256"]:
                raise ModelUnavailable(f"{version}: hash mismatch")
            return joblib.load(path), manifest
        except ModelUnavailable:
            raise
        except Exception as error:
            raise ModelUnavailable(f"{version}: {type(error).__name__}") from error

    def serving(self) -> tuple:
        """The current model; falls back to the previous one if it cannot be loaded."""
        current = self.pointer()
        if not current:
            raise ModelUnavailable("no model has been promoted")
        try:
            return self.load(current["version"])
        except ModelUnavailable:
            if not current.get("previous"):
                raise
            self.rollback("serving model failed to load")
            return self.load(current["previous"])
