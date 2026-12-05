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
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


class Registry:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def _pointer(self) -> Path:
        return self.root / "current.json"

    def pointer(self) -> dict | None:
        """The serving pointer; a damaged one is rebuilt from the promoted manifests."""
        if not self._pointer.exists():
            return None
        try:
            value = json.loads(self._pointer.read_text(encoding="utf-8"))
            if isinstance(value["version"], str) and "previous" in value:
                return value
        except (ValueError, KeyError, TypeError):
            pass
        return self._recover()

    def _recover(self) -> dict | None:
        promoted = []
        for path in self.root.glob("nvda-v*/manifest.json"):
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
                if manifest["status"] == "promoted":
                    self.load(manifest["model_version"])
                    number = int(manifest["model_version"].rsplit("v", 1)[1])
                    promoted.append((number, manifest["model_version"]))
            except (ValueError, KeyError, TypeError, OSError, ModelUnavailable):
                continue
        if not promoted:
            return None
        versions = [version for _, version in sorted(promoted, reverse=True)]
        value = {"version": versions[0], "previous": (versions[1:] or [None])[0],
                 "since": _now(), "recovered": True}
        _write_json(self._pointer, value)
        return value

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

    def annotate(self, version: str, **changes) -> None:
        self._mark(version, **changes)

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

    def rollback(self, reason: str, to: str | None = None) -> str:
        current = self.pointer()
        if not current or not (to or current.get("previous")):
            raise ModelUnavailable("no previous model to roll back to")
        target = to or current["previous"]
        self.load(target)
        try:
            self._mark(current["version"], status="rolled_back", rollback_reason=reason)
        except (OSError, ValueError, TypeError):
            pass  # the damaged version cannot be annotated; the pointer must still move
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
