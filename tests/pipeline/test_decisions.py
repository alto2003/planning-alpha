import pandas as pd
import pytest

from planning_alpha.pipeline.decisions import (
    Outcome,
    classify,
    classify_series,
    normalise,
    permission_kind,
    review_table,
)

# The 32 distinct Decision values seen for Dublin City Council (live query, Dec 2026),
# including values the source cut short. Each is labelled by hand.
DUBLIN_CITY_VALUES = [
    ("REVISED DRAWINGS ARTICLE", Outcome.INTERIM),
    ("WITHDRAWN ARTICLE 33 (NO SUB)", Outcome.WITHDRAWN),
    ("CLARIFICATION OF ADDITIONAL INFORMATION", Outcome.INTERIM),
    ("ADDITIONAL INFORMATION", Outcome.INTERIM),
    ("WITHDRAWN ARTICLE 33 (SUB", Outcome.WITHDRAWN),
    ("REQUEST AI EXT OF TIME", Outcome.INTERIM),
    ("WITHDRAWN ARTICLE 33 (NO", Outcome.WITHDRAWN),
    ("REVISED DRAWINGS ARTICLE 35", Outcome.INTERIM),
    ("SPLIT DECISION(RETENTION", Outcome.SPLIT),
    ("REFUSE OUTLINE PERMISSION", Outcome.REFUSED),
    ("SPLIT DECISION(PERMISSION", Outcome.SPLIT),
    ("EXTENSION OF TIME", Outcome.INTERIM),
    ("REFUSE RETENTION PERMISSION", Outcome.REFUSED),
    ("REFUSE RETENTION PERMISSI", Outcome.REFUSED),
    ("GRANT OUTLINE PERMISSION", Outcome.GRANTED),
    ("NO FEE", Outcome.OTHER),
    ("", Outcome.NONE),
    ("GRANT PERMISSION AND RETE", Outcome.GRANTED),
    ("GRANT PERMISSION AND RETENTION PERMISSION", Outcome.GRANTED),
    ("WITHDRAWN AT ABP STAGE", Outcome.APPEAL_WITHDRAWN),
    ("Invalid Application (site", Outcome.INVALID),
    ("SPLIT DECISION(PERMISSION & REFUSAL)", Outcome.SPLIT),
    ("SPLIT DECISION(RETENTION PERMISSION)", Outcome.SPLIT),
    ("CLARIFICATION OF ADDITION", Outcome.INTERIM),
    ("GRANT RETENTION PERMISSIO", Outcome.GRANTED),
    ("GRANT RETENTION PERMISSION", Outcome.GRANTED),
    ("APPLICATION WITHDRAWN", Outcome.WITHDRAWN),
    ("GRANT PERMISSION", Outcome.GRANTED),
    ("APPLICATION DECLARED INVALID", Outcome.INVALID),
    ("GRANT PERMISSION ON FOOT", Outcome.GRANTED),
    ("REFUSE PERMISSION", Outcome.REFUSED),
    ("APPLICATION DECLARED INVA", Outcome.INVALID),
]


def test_all_32_dublin_city_values_are_listed() -> None:
    assert len(DUBLIN_CITY_VALUES) == 32


@pytest.mark.parametrize(("raw", "expected"), DUBLIN_CITY_VALUES)
def test_dublin_city_values(raw: str, expected: Outcome) -> None:
    assert classify(raw) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Conditional Permission", Outcome.GRANTED),
        ("Unconditional", Outcome.GRANTED),
        ("Refused", Outcome.REFUSED),
        ("Grant permission and refuse permission", Outcome.SPLIT),
        ("Further Information Requested", Outcome.INTERIM),
        ("Something nobody has seen", Outcome.UNKNOWN),
    ],
)
def test_other_council_wordings(raw: str, expected: Outcome) -> None:
    assert classify(raw) is expected


def test_padding_and_case_do_not_matter() -> None:
    assert classify("   grant    permission   ") is Outcome.GRANTED
    assert normalise("  a  b ") == "A B"
    assert normalise(None) == ""
    assert normalise(float("nan")) == ""


def test_missing_is_none() -> None:
    assert classify(None) is Outcome.NONE
    assert classify(pd.NA) is Outcome.NONE


def test_permission_kind() -> None:
    assert permission_kind("GRANT RETENTION PERMISSION") == "retention"
    assert permission_kind("REFUSE OUTLINE PERMISSION") == "outline"
    assert permission_kind("GRANT PERMISSION") == "full"


def test_classify_series_matches_classify() -> None:
    s = pd.Series(
        ["GRANT PERMISSION", None, "REFUSE PERMISSION", "GRANT PERMISSION"], dtype="string"
    )
    assert classify_series(s).tolist() == ["granted", "none", "refused", "granted"]


def test_review_table_counts_per_council() -> None:
    df = pd.DataFrame(
        {
            "PlanningAuthority": ["A", "A", "A", "B"],
            "Decision": ["GRANT PERMISSION", "grant permission ", "REFUSE", "Odd text"],
        }
    )
    table = review_table(df)
    row = table[
        (table["PlanningAuthority"] == "A") & (table["decision_normalised"] == "GRANT PERMISSION")
    ]
    assert int(row["count"].iloc[0]) == 2
    assert table.loc[table["PlanningAuthority"] == "B", "outcome"].iloc[0] == "unknown"


def test_appeal_flag_ignores_blank_and_placeholder_references() -> None:
    import pandas as pd

    from planning_alpha.pipeline.decisions import appeal_flag

    refs = pd.Series(
        ["", "   ", None, "n/a", "PL06D.", "ABP-314766-22", "321639-25", ""], dtype="string"
    )
    outcomes = pd.Series(["none"] * 7 + ["refused"])
    assert appeal_flag(refs, outcomes).tolist() == [
        False,
        False,
        False,
        False,
        False,
        True,
        True,
        True,
    ]
