import os
from pathlib import Path

import pytest

from planning_alpha.cli import main


def test_deal_example_prints_brief_numbers(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["deal-example"]) == 0
    out = capsys.readouterr().out
    assert "1.87x" in out
    assert "32.1%" in out
    assert "10.5%" in out
    assert "EUR 7.50m" in out


def test_deal_example_monthly(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["deal-example", "--monthly"]) == 0
    assert "monthly" in capsys.readouterr().out


def test_unknown_source_is_rejected(tmp_path: Path) -> None:
    assert main(["download", "--source", "nope", "--out", str(tmp_path)]) == 2


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("PA_LIVE_TESTS") != "1", reason="set PA_LIVE_TESTS=1")
def test_live_planning_layer_is_reachable() -> None:
    from planning_alpha.config import load_sources
    from planning_alpha.pipeline.arcgis import ArcGISClient

    src = load_sources()["planning"]
    client = ArcGISClient(str(src.url))
    info = client.layer_info()
    names = {f.name for f in info.fields}
    assert {"Decision", "DecisionDate", "NumResidentialUnits", "AppealDecision"} <= names
    assert client.count() > 100_000


def test_validate_and_profile_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.pipeline.test_schemas_and_profile import _snapshot

    raw = tmp_path / "raw"
    _snapshot(raw)
    assert main(["validate", "--root", str(raw), "--source", "planning"]) == 0
    assert "planning: OK" in capsys.readouterr().out
    assert main(["profile", "--root", str(raw), "--out", str(tmp_path / "reports")]) == 0
    assert "Dublin data profile" in capsys.readouterr().out


def test_validate_reports_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import pandas as pd

    from tests.pipeline.test_schemas_and_profile import _snapshot

    path = _snapshot(tmp_path)
    df = pd.read_parquet(path)
    df["PlanningAuthority"] = "Atlantis County Council"
    df.to_parquet(path, index=False)
    assert main(["validate", "--root", str(tmp_path), "--source", "planning"]) == 1
    assert "FAILED" in capsys.readouterr().out
