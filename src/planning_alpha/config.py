"""Load project configuration (data sources) from config/sources.yaml."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, HttpUrl


def _repo_root() -> Path:
    """The folder holding config/ and excel/.

    From a checkout that is two levels above this file. Once the package is pip-installed
    (as in the Docker image) this file sits in site-packages, so PA_ROOT names the folder.
    """
    env = os.environ.get("PA_ROOT")
    return Path(env) if env else Path(__file__).resolve().parents[2]


REPO_ROOT = _repo_root()
DEFAULT_SOURCES_FILE = REPO_ROOT / "config" / "sources.yaml"


class SourceConfig(BaseModel):
    """One ArcGIS feature layer we snapshot."""

    name: str
    title: str
    url: HttpUrl
    publisher: str
    licence: str
    licence_url: HttpUrl | None = None
    window_note: str = ""
    order_by: str = "OBJECTID"
    page_size: int = Field(default=1000, gt=0, le=10000)
    return_geometry: bool = False
    out_sr: int | None = None
    drop_fields: list[str] = Field(default_factory=list)
    date_fields_epoch_ms: bool = True


def load_sources(path: Path = DEFAULT_SOURCES_FILE) -> dict[str, SourceConfig]:
    """Read every source from the YAML file, keyed by its short name."""
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {name: SourceConfig(name=name, **spec) for name, spec in raw.get("sources", {}).items()}
