"""Runtime settings from the environment. Decision thresholds are not configurable here."""
import math
import os
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    roll_no: str
    mode: str
    dataset_path: Path
    api_url: str
    token: str = field(repr=False)
    session_id: str
    poll_seconds: float
    bars_limit: int
    evidence_path: Path
    state_dir: Path
    model_dir: Path


def load(env: dict | None = None) -> Settings:
    env = os.environ if env is None else env
    mode = env.get("DATA_MODE", "offline")
    if mode not in ("offline", "replay"):
        raise ConfigError(f"DATA_MODE must be offline or replay, got {mode!r}")
    try:
        poll = float(env.get("POLL_SECONDS") or 5)
        limit = int(env.get("BARS_LIMIT") or 750)
    except ValueError as error:
        raise ConfigError("POLL_SECONDS and BARS_LIMIT must be numbers") from error
    if not (math.isfinite(poll) and 0 < poll <= 300) or not 1 <= limit <= 1500:
        raise ConfigError("POLL_SECONDS must be within 0..300 and BARS_LIMIT within 1..1500")
    if mode == "replay":
        required = ("ROLL_NO", "MARKET_API_URL", "MARKET_API_TOKEN", "SESSION_ID")
        missing = [name for name in required if not env.get(name)]
        if missing:
            raise ConfigError("replay mode requires: " + ", ".join(missing))
    return Settings(
        roll_no=env.get("ROLL_NO", ""),
        mode=mode,
        dataset_path=Path(env.get("DATASET_PATH") or "data/nvda.csv"),
        api_url=env.get("MARKET_API_URL", "").rstrip("/"),
        token=env.get("MARKET_API_TOKEN", ""),
        session_id=env.get("SESSION_ID", ""),
        poll_seconds=poll,
        bars_limit=limit,
        evidence_path=Path(env.get("EVIDENCE_PATH") or "state/evidence"),
        state_dir=Path(env.get("STATE_DIR") or "state"),
        model_dir=Path(env.get("MODEL_DIR") or "state/models"),
    )
