import pandas as pd
import pytest

from planning_alpha.pipeline.units import best_units, parse_units

# Descriptions written in the style Irish councils use. Expected counts set by hand.
CASES = [
    ("Construction of 24 no. apartments", 24),
    ("Permission for 36 no. dwellings and associated site works", 36),
    ("Construction of 24 no. houses and 36 no. apartments", 60),
    ("Development of 60 no. residential units comprising 24 no. houses and 36 no. apartments", 60),
    ("Construction of twenty-four (24) no. two-storey houses", 24),
    ("Construction of 12 no. 3-bed semi-detached houses", 12),
    ("Construction of a 2-storey house", 1),
    ("Construction of a detached dwelling", 1),
    ("Demolition of existing 2 no. houses and construction of 40 no. apartments", 40),
    ("Build to rent scheme of 150 no. BTR units with residential amenity", 150),
    ("A total of 112 residential units (48 houses, 40 apartments and 24 duplexes)", 112),
    ("Construction of 10 no. duplex units and 6 no. townhouses", 16),
    ("Student accommodation comprising 350 no. bed spaces", None),
    ("Change of use from retail to office", None),
    ("Extension to rear of existing dwelling", None),
    ("Construction of 3 no. retail units and 45 no. apartments", 45),
    ("Construction of 4 no. units for light industrial use", None),
    ("Phase 2 of residential development comprising 85 no. homes", 85),
    ("Construction of 2 no. dwelling houses", 2),
]


@pytest.mark.parametrize(("text", "expected"), CASES)
def test_parse_units(text: str, expected: int | None) -> None:
    assert parse_units(text).units == expected


def test_student_beds_are_separate() -> None:
    parsed = parse_units("Student accommodation comprising 350 no. bed spaces")
    assert parsed.student_beds == 350
    assert parsed.units is None


def test_parts_are_recorded() -> None:
    parsed = parse_units("Construction of 24 no. houses and 36 no. apartments")
    assert parsed.parts == {"house": 24, "apartment": 36}
    assert parsed.method == "sum_of_parts"


def test_missing_text() -> None:
    assert parse_units(None).units is None
    assert parse_units(float("nan")).units is None


def test_best_units_prefers_council_count() -> None:
    field = pd.Series([30, None, 0, None], dtype="Int64")
    text = pd.Series(
        [
            "Construction of 99 no. houses",
            "Construction of 12 no. houses",
            "Construction of 8 no. apartments",
            "Change of use to office",
        ]
    )
    out = best_units(field, text)
    assert out["units"].tolist() == [30, 12, 8, pd.NA]
    assert out["units_source"].tolist() == ["field", "parsed", "parsed", "missing"]
