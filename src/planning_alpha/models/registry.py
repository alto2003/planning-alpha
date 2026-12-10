"""Save and load versioned models: artifacts/models/<name>/<version>/{model.joblib, card.json}."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib

DEFAULT_ROOT = Path("artifacts") / "models"


def save(model: Any, name: str, root: Path = DEFAULT_ROOT, version: str | None = None) -> Path:
    version = version or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    folder = root / name / version
    folder.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, folder / "model.joblib")
    card = dict(getattr(model, "card", {}))
    card["version"] = version
    (folder / "card.json").write_text(json.dumps(card, indent=2, default=str), encoding="utf-8")
    return folder


def latest(name: str, root: Path = DEFAULT_ROOT) -> Path:
    versions = sorted(p for p in (root / name).glob("*") if (p / "model.joblib").exists())
    if not versions:
        raise FileNotFoundError(f"no saved '{name}' model under {root}")
    return versions[-1]


def load(name: str, root: Path = DEFAULT_ROOT) -> tuple[Any, dict[str, Any]]:
    folder = latest(name, root)
    card: dict[str, Any] = json.loads((folder / "card.json").read_text(encoding="utf-8"))
    return joblib.load(folder / "model.joblib"), card
